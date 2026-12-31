"""Export the inspected local art to standard self-contained glTF 2.0 binaries."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import struct
import sys

import numpy as np
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "output/hog_engine/null_royale_1228/python_libs"))
import texture2ddecoder

from odin import Odin


def texture(path):
    data = path.read_bytes()
    if data[:12] != b"\xabKTX 20\xbb\r\n\x1a\n":
        raise ValueError(f"Expected KTX2: {path}")
    fmt, _, w, h, depth, layers, faces, _, compression = struct.unpack_from("<9I", data, 12)
    if (depth, layers, faces, compression) != (0, 0, 1, 0):
        raise ValueError("Expected an uncompressed single KTX2 surface")
    block = {157: 4, 158: 4, 165: 6, 166: 6, 171: 8, 172: 8}[fmt]
    offset, length = struct.unpack_from("<QQ", data, 80)
    if length != ((w + block - 1) // block) * ((h + block - 1) // block) * 16:
        raise ValueError("Unexpected ASTC buffer size")
    raw = texture2ddecoder.decode_astc(data[offset:offset + length], w, h, block, block)
    return Image.frombytes("RGBA", (w, h), raw, "raw", "BGRA").convert("RGB")


def colour(diffuse, mask, team):
    # Bake the shader's blue-channel team mask, keeping the original KTX2 alongside.
    if team is None or mask is None:
        return diffuse
    strength = np.asarray(mask.resize(diffuse.size).getchannel("B"), dtype=float)[:, :, None] / 255
    tint = np.asarray(team, dtype=float) / 255
    return Image.fromarray(np.rint(np.asarray(diffuse) * (1 + strength * (tint - 1))).astype("uint8"))


def pad(data, fill=b"\0"):
    return data + fill * (-len(data) % 4)


def chunk(data, kind):
    return struct.pack("<I4s", len(data), kind) + data


class Writer:
    def __init__(self, assets: Path, source: Path, team):
        self.assets = assets.resolve()
        self.inputs = {}
        self.rig = Odin(self.track(source))
        self.blob = bytearray()
        self.doc = {
            "asset": {"version": "2.0", "generator": "Local FLA2 art conversion"},
            "scene": 0, "scenes": [{"nodes": []}], "nodes": [], "meshes": [],
            "accessors": [], "bufferViews": [], "materials": [], "textures": [], "images": [],
        }
        self.targets = {}
        self.omitted = set()
        self.vertex_count = self.triangles = 0
        self.materials(team)
        self.geometry()
        self.skeleton()

    def track(self, path):
        path = path.resolve()
        name = path.relative_to(self.assets).as_posix()
        self.inputs[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        return path

    def add(self, name, item):
        group = self.doc.setdefault(name, [])
        group.append(item)
        return len(group) - 1

    def buffer(self, data, target=None):
        view = {"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(data)}
        if target:
            view["target"] = target
        self.blob.extend(pad(data))
        return self.add("bufferViews", view)

    def accessor(self, array, kind=5126, bounds=False, target=None):
        dtype = {5126: "<f4", 5123: "<u2", 5121: "u1", 5125: "<u4"}[kind]
        data = np.asarray(array, dtype=dtype).reshape(len(array), -1)
        if not np.isfinite(data).all():
            raise ValueError("Invalid numeric data")
        desc = {"bufferView": self.buffer(data.tobytes(), target), "componentType": kind,
                "count": len(array), "type": {1: "SCALAR", 2: "VEC2", 3: "VEC3",
                                             4: "VEC4", 16: "MAT4"}[data.shape[1]]}
        if bounds:
            desc.update(min=data.min(axis=0).tolist(), max=data.max(axis=0).tolist())
        return self.add("accessors", desc)

    def materials(self, team):
        for mat in self.rig.metadata["materials"]:
            tex = mat["variables"]["textures"]

            def read(name):
                src = self.track(self.assets / tex[name].split("#")[0])
                return texture(src)

            diffuse = read("diffuseTex")
            mask = read("teamColorTex") if "teamColorTex" in tex and team else None
            pixels = colour(diffuse, mask, team)
            png = io.BytesIO()
            pixels.save(png, "PNG")
            img = self.add("images", {"mimeType": "image/png", "bufferView": self.buffer(png.getvalue())})
            idx = self.add("textures", {"source": img})
            pbr = {"baseColorTexture": {"index": idx}, "metallicFactor": 0.0, "roughnessFactor": 0.74}
            self.add("materials", {"name": mat["name"], "pbrMetallicRoughness": pbr, "doubleSided": True})

    def geometry(self):
        for mesh in self.rig.root.children(12):
            parts = []
            for primitive in mesh.children(3):
                attrib, indices, material = self.rig.primitive(primitive)
                self.vertex_count += len(attrib["POSITION"])
                self.triangles += len(indices) // 3
                attrs = {k: self.accessor(v, 5121 if k == "JOINTS_0" else 5126, k == "POSITION", 34962)
                         for k, v in attrib.items()}
                index_id = self.accessor(indices, 5123 if indices.max() < 65535 else 5125, target=34963)
                parts.append({"attributes": attrs, "indices": index_id, "material": material})
            self.add("meshes", {"primitives": parts})

    def skeleton(self):
        roots = []
        scene = self.doc["scenes"][0]["nodes"]
        for i, n in enumerate(self.rig.nodes):
            item = {"name": n.name, **{k: v.tolist() for k, v in n.trs().items()}}
            if n.slot(5) is not None:
                item["mesh"] = n.integer(5)
                self.doc["meshes"][item["mesh"]]["name"] = n.name
            self.targets[self.rig.key(i)] = i
            self.add("nodes", item)
        for i, n in enumerate(self.rig.nodes):
            parent = self.rig.parents[i]
            if n.slot(9) is not None:
                # glTF applies joint transforms in scene space. Skinned nodes stay at identity.
                self.doc["nodes"][i]["skin"] = n.integer(9)
                scene.append(i)
            elif parent is None:
                roots.append(i)
            else:
                self.doc["nodes"][parent].setdefault("children", []).append(i)
        for skin in self.rig.root.children(17):
            joints = skin.vector(3, "<u4").tolist()
            ibm = self.rig.data(skin.integer(2)).reshape(len(joints), 16)
            self.add("skins", {"joints": joints, "inverseBindMatrices": self.accessor(ibm)})
        scene.append(self.add("nodes", {"name": "Z-up to Y-up", "children": roots,
                                         "rotation": [-0.7071067811865476, 0, 0, 0.7071067811865476]}))

    def bind_battle_rig(self, reference):
        """Match the smaller hero mesh to the shared animation skeleton by path and inverse bind."""
        full = Odin(self.track(reference))
        def bind_matrices(model):
            result = {}
            for skin in model.root.children(17):
                indices = skin.vector(3, "<u4")
                data = model.data(skin.integer(2)).reshape(-1, 16)
                for idx, matrix in zip(indices, data, strict=True):
                    result[model.key(idx)] = matrix
            return result
        src = bind_matrices(full)
        dest = bind_matrices(self.rig)
        prefix = ("Group", "toEngineGrp", "EngineJoints")
        # LOD1 omits the grouping node named Root. Retain its transformation
        # because the deployment clip assigns it nonidentity values.
        idx = self.targets[prefix + ("Root_M",)]
        parent = self.doc["nodes"][self.targets[prefix]]
        parent["children"].remove(idx)
        new = self.add("nodes", {"name": "Root", "children": [idx]})
        parent["children"].append(new)
        self.targets[prefix + ("Root",)] = new
        for key in tuple(self.targets):
            if key[:4] != prefix + ("Root_M",):
                continue
            origin = prefix + ("Root",) + key[3:]
            if key in dest and not np.array_equal(src[origin], dest[key]):
                raise ValueError(f"Bind pose mismatch for {key}")
            self.targets[origin] = self.targets[key]
        if any(k[:4] != prefix + ("Root_M",) for k in dest):
            raise ValueError("Unknown hero bone parent")
        for i in range(len(full.nodes)):
            key = full.key(i)
            if key in self.targets:
                continue
            if any(k[:len(key)] == key for k in self.targets):
                raise ValueError(f"Unmapped intermediate bone: {key}")
            self.omitted.add(key)
        return len(dest)

    def clip(self, path, name):
        source = Odin(self.track(path))
        times, tracks = source.animation()
        channels, samplers = [], []
        timeline, constant = None, None
        for index, props in enumerate(tracks):
            key = source.key(index)
            if key in self.omitted:
                continue
            dest = self.targets.get(key)
            if dest is None:
                if any(v.ndim > 1 for v in props.values()):
                    raise ValueError(f"Unmatched animated bone: {source.key(index)}")
                continue
            if "skin" in self.doc["nodes"][dest]:
                continue
            original = self.rig.nodes[dest].trs() if dest < len(self.rig.nodes) else {}
            for prop, values in props.items():
                if values.ndim == 1:
                    if prop in original and np.allclose(values, original[prop], atol=1e-6):
                        continue
                    if constant is None:
                        constant = self.accessor(times[:1], bounds=True)
                    input_id = constant
                    values = values[None, :]
                else:
                    if timeline is None:
                        timeline = self.accessor(times, bounds=True)
                    input_id = timeline
                channels.append({"sampler": len(samplers), "target": {"node": dest, "path": prop}})
                samplers.append({"input": input_id, "output": self.accessor(values)})
        if not channels or timeline is None:
            raise ValueError(f"No motion in {path.name}")
        self.add("animations", {"name": name, "channels": channels, "samplers": samplers})
        return {"name": name, "frames": len(times), "seconds": round(float(times[-1]), 5),
                "channels": len(channels)}

    def write(self, target):
        self.doc["buffers"] = [{"byteLength": len(self.blob)}]
        spec = pad(json.dumps(self.doc, separators=(",", ":"), allow_nan=False).encode(), b" ")
        chunks = chunk(spec, b"JSON") + chunk(self.blob, b"BIN\0")
        result = struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks
        target.write_bytes(result)
        return {"file": target.name, "sha256": hashlib.sha256(result).hexdigest(), "bytes": len(result),
                "vertices": self.vertex_count, "triangles": self.triangles,
                "joints": sum(len(s["joints"]) for s in self.doc.get("skins", [])),
                "textures": len(self.doc["textures"]), "inputs": self.inputs}


RED = (255, 55, 54)
BLUE = (40, 139, 255)
# The two hero rigs are kept distinct from the ordinary troop variants.
ROSTER = [
    ("royal-giant", "characters/royalgiant", "chr_royalgiant_rig_lod0", RED),
    ("hero-musketeer", "characters/hero/hero_musketeer", "hero_musketeer_lod0_rig", BLUE),
    ("musketeer", "characters/musketeer", "chr_musketeer_rig_lod1", BLUE),
    ("skeleton", "characters/skeleton", "chr_skeleton_rig_lod1", BLUE),
    ("hero-ice-golem", "characters/hero/hero_icegolem", "hero_icegolem_lod0_rig", BLUE),
    ("royal-giant-shot", "characters/royalgiant", "pjt_royalgiant_rig", None),
]


def export(root: Path):
    assets = root / "raw/assets"
    out = root / "models"
    out.mkdir(parents=True, exist_ok=True)
    catalog = []
    tasks = ROSTER + [(p.stem, "maps", p.stem, None) for p in sorted((assets / "sc3d/maps").rglob("*.glb"))]
    for name, folder, stem, tint in tasks:
        directory = assets / "sc3d" / folder
        source, = directory.rglob(stem + ".glb")
        writer = Writer(assets, source, tint)
        clips = []
        if tint:
            for clip in sorted(directory.rglob("*.glb")):
                if not clip.parent.name.startswith("animation") or "_meta_" in clip.stem or "pose" in clip.stem:
                    continue
                clips.append(writer.clip(clip, clip.stem.split("_", 2)[-1]))
        item = writer.write(out / (name + ".glb"))
        item.update(clips=clips, teamRGB=tint)
        catalog.append(item)
        print(name, item["vertices"], item["triangles"], item["joints"], len(clips), flush=True)
    from bindings import extract_bindings
    binding = extract_bindings(root)
    writer = Writer(assets, assets / binding["mesh"], BLUE)
    n = writer.bind_battle_rig(assets / "sc3d/characters/hero/hero_musketeer/model/hero_musketeer_lod0_rig.glb")
    clips = [writer.clip(assets / path, Path(path).stem.removeprefix("hero_musketeer_"))
             for path in binding["animations"]]
    item = writer.write(out / "hero-musketeer-battle.glb")
    item.update(clips=clips, teamRGB=BLUE, matched_bind_matrices=n, prefab=binding["prefab"])
    catalog.append(item)
    print(item["file"], n, "matched bind matrices,", len(clips), "clips")
    (out / "catalog.json").write_text(json.dumps(catalog, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Extraction directory containing raw/assets/sc3d")
    export(parser.parse_args().root)
