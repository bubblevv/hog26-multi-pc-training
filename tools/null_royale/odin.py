"""Read the FLA2 + BIN subset used by the supplied 15.535.13 art files.

Only the unpacked local files are read. Unknown layouts fail explicitly.
No Android application code is used.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct

from flatbuffers import flexbuffers
import numpy as np


@dataclass(frozen=True)
class Record:
    data: bytes
    pos: int

    def slot(self, index):
        table = self.pos - struct.unpack_from("<i", self.data, self.pos)[0]
        size = struct.unpack_from("<H", self.data, table)[0]
        off = 4 + 2 * index
        if off >= size:
            return None
        value = struct.unpack_from("<H", self.data, table + off)[0]
        return self.pos + value if value else None

    def integer(self, index, default=0, fmt="I"):
        address = self.slot(index)
        return default if address is None else struct.unpack_from("<" + fmt, self.data, address)[0]

    def vector(self, index, dtype):
        address = self.slot(index)
        if address is None:
            return np.empty(0, dtype=dtype)
        vec = address + self.integer(index)
        length = struct.unpack_from("<I", self.data, vec)[0]
        return np.frombuffer(self.data, dtype, length, vec + 4)

    def children(self, index):
        addresses = self.vector(index, "<u4")
        if not len(addresses):
            return []
        start = self.slot(index) + self.integer(index) + 4
        return [Record(self.data, start + 4 * i + int(offset)) for i, offset in enumerate(addresses)]

    def extra(self, index):
        src = self.vector(index, "u1")
        if not len(src):
            return {}
        return flexbuffers.Loads(bytearray(src)).get("SC_odin_format") or {}

    @property
    def name(self):
        return self.vector(6, "u1").tobytes().decode("utf-8")

    def trs(self):
        values = {}
        for index, key in [(7, "rotation"), (8, "scale"), (10, "translation")]:
            v = self.vector(index, "<f4").astype(float)
            if len(v):
                if key == "rotation":
                    v /= np.linalg.norm(v)
                values[key] = v
        return values


def unpack_weights(packed):
    # Same bit fields and scale as the local uber_pbr / crystal vertex shaders.
    w = np.stack((packed >> 21, (packed >> 10) & 2047, packed & 1023), axis=1) / 4095.0
    return np.column_stack((1 - w.sum(axis=1), w))


def unpack_runs(data, width, total):
    """Positive word counts introduce literal frames, negative counts repeat the preceding pose."""
    frames = np.empty((total, width), dtype=np.float32)
    i = row = 0
    while i < len(data):
        n = int(data[i])
        i += 1
        end = row + abs(n)
        if n == 0 or end > total or (n < 0 and row == 0):
            raise ValueError("Invalid animation run")
        if n < 0:
            frames[row:end] = frames[row - 1]
        else:
            frames[row:end] = data[i:i + n * width].reshape(n, width)
            i += n * width
        row = end
    if row != total or i != len(data):
        raise ValueError("Incomplete animation track")
    return frames


class Odin:
    def __init__(self, path: Path):
        self.path = path
        raw = path.read_bytes()
        magic, version, size, length, tag = struct.unpack_from("<4sIII4s", raw)
        if (magic, version, size, tag) != (b"glTF", 2, len(raw), b"FLA2"):
            raise ValueError(f"Not a supported FLA2 file: {path.name}")
        count, tag = struct.unpack_from("<I4s", raw, length + 20)
        self.binary = raw[length + 28:]
        if tag != b"BIN\0" or len(self.binary) != count:
            raise ValueError(f"Bad BIN chunk in {path.name}")
        self.root = Record(raw[20:length + 20], struct.unpack_from("<I", raw, 20)[0])
        self.metadata = self.root.extra(6)
        self.accessors = self.root.children(0)
        self.views = self.root.children(3)
        self.nodes = self.root.children(13)
        self.parents = [n.extra(2).get("parent") for n in self.nodes]

    def block(self, index):
        v = self.views[index]
        start, size = v.integer(2), v.integer(1)
        if start + size > len(self.binary):
            raise ValueError("Invalid vertex buffer range")
        return memoryview(self.binary)[start:start + size]

    def data(self, index):
        acc = self.accessors[index]
        types = {5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
        dtype = types[acc.integer(2, fmt="H")]
        return np.frombuffer(self.block(acc.integer(0)), dtype, offset=acc.integer(1))

    def key(self, index):
        path = []
        while index is not None:
            path.append(self.nodes[index].name.split("|")[-1])
            index = self.parents[index]
            if len(path) > len(self.nodes):
                raise ValueError("Cyclic bone chain")
        return tuple(reversed(path))

    def primitive(self, record):
        index = record.integer(3)
        indices = self.data(index)[:self.accessors[index].integer(3)]
        if len(indices) % 3 or not len(indices):
            raise ValueError("Expected triangles")
        used, remap = np.unique(indices, return_inverse=True)
        md = self.metadata["meshDataInfos"][record.extra(1)["meshDataInfoIndex"]]
        block = self.block(self.metadata["bufferView"])
        attrs = {}
        formats = {30: ("<f4", 3), 3: ("u1", 4), 36: ("<u4", 1),
                   12: ("i1", 4), 22: ("<i2", 2), 29: ("<f4", 2)}
        for stream in md["vertexDescriptors"]:
            for desc in stream["attributes"]:
                name, fmt = desc["name"], desc["format"]
                if name not in {"a_pos", "a_normal", "a_uv0", "a_boneindex", "a_boneweights"}:
                    continue
                dtype, width = formats[fmt]
                values = np.ndarray((int(used[-1]) + 1, width), dtype, block,
                                    stream["offset"] + desc["offset"],
                                    (stream["stride"], np.dtype(dtype).itemsize))[used]
                if name == "a_pos":
                    attrs["POSITION"] = values
                elif name == "a_normal":
                    n = values[:, :3].astype(float)
                    attrs["NORMAL"] = n / np.linalg.norm(n, axis=1, keepdims=True)
                elif name == "a_uv0":
                    attrs["TEXCOORD_0"] = values / 32767.0 if fmt == 22 else values
                elif name == "a_boneindex":
                    attrs["JOINTS_0"] = values
                elif name == "a_boneweights":
                    attrs["WEIGHTS_0"] = unpack_weights(values[:, 0])
        if "JOINTS_0" in attrs:
            # Clear unused joint indices as required by the glTF interoperability recommendations.
            attrs["JOINTS_0"][attrs["WEIGHTS_0"] == 0] = 0
        return attrs, remap.reshape(-1), record.integer(4)

    def animation(self):
        info = self.metadata["animation"]
        packed = info["packed"]
        count = int(info["keyframeCount"])
        base = self.data(packed["nodeAccessor"]).reshape(-1, 8)
        data = self.data(packed["dataAccessor"])
        if len(base) != len(packed["nodes"]):
            raise ValueError("Inconsistent packed node count")
        tracks = [n.trs() for n in self.nodes]
        offset = 0
        for item, reference in zip(packed["nodes"], base):
            flags = item["flags"]
            if flags == 0 and item["dataSize"] == 0:
                continue
            if flags & ~30 or item["frameCount"] != count:
                raise ValueError("Unsupported animation flags or length")
            w = 4 * bool(flags & 2) + 3 * bool(flags & 4) + (3 if flags & 16 else 1) * bool(flags & 8)
            end = offset + item["dataSize"]
            frames = unpack_runs(data[offset:end], w, count)
            offset = end
            dest = tracks[item["nodeIndex"]]
            if flags & 2:
                q = frames[:, :4].astype(float)
                q /= np.linalg.norm(q, axis=1, keepdims=True)
                # Match quaternion signs for stable interpolation at the loop boundary.
                signs = np.where((q[1:] * q[:-1]).sum(axis=1) < 0, -1, 1)
                q[1:] *= np.cumprod(signs)[:, None]
                dest["rotation"] = q
                frames = frames[:, 4:]
            if flags & 4:
                dest["translation"] = reference[:3] + frames[:, :3] * reference[6]
                frames = frames[:, 3:]
            if flags & 8:
                dest["scale"] = reference[3:6] + frames * reference[7]
        if offset != self.accessors[packed["dataAccessor"]].integer(3):
            raise ValueError("Animation stream did not end at declared accessor size")
        return np.arange(count) / info["frameRate"], tracks
