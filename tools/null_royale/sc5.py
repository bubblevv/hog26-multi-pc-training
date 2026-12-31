"""Offline readers for the selected SC5 / SCTX files supplied with this project."""
from pathlib import Path
from struct import unpack_from
import csv
import io
import lzma
import sys
from zipfile import ZipFile

from PIL import Image
import zstandard as zstd

HERE = Path(__file__).resolve().parents[2] / 'output/hog_engine/null_royale_1228/art2d'
RAW = HERE.parent / 'raw/assets/sc'
APK = HERE.parents[3] / 'user-provided/nulls-royale.apk'
sys.path.insert(0, str(HERE / 'deps'))
import texture2ddecoder


def asset(path):
    if path.startswith('sc/'):
        f = RAW / path[3:]
        if f.is_file():
            return f.read_bytes()
    with ZipFile(APK) as archive:
        return archive.read('assets/' + path)


def rows(path):
    d = asset(path)
    if d.startswith(b'\x5d\0'):
        d = lzma.decompress(d[:9] + bytes(4) + d[9:], format=lzma.FORMAT_ALONE)
    return list(csv.reader(io.StringIO(d.decode('utf-8-sig'))))


def u32(d, pos=0):
    return unpack_from('<I', d, pos)[0]


def atlas(stem):
    d = asset('sc/' + stem + '.sctx')
    assert d[8:12] == b'SCTX'
    t = Table(d, target(d, 4))
    fmt, w, h, size = t.get(1), t.get(2, 'H'), t.get(3, 'H'), t.get(7)
    p = 4 + u32(d)
    assert (w, h) == unpack_from('<HH', d, p + 28)
    p += 4 + u32(d, p)
    blocks = zstd.ZstdDecompressor().decompress(d[p:])
    k = {204: 4, 208: 6, 212: 8}[fmt]
    assert size == len(blocks) == ((w+k-1)//k)*((h+k-1)//k)*16
    bgra = texture2ddecoder.decode_astc(blocks, w, h, k, k)
    return Image.frombytes('RGBA', (w, h), bgra, 'raw', 'BGRA')


def save_atlas(stem):
    im = atlas(stem)
    path = HERE / 'atlases' / (stem + '.png')
    path.parent.mkdir(exist_ok=True)
    im.save(path)
    return im

def target(d, p):
    return p + u32(d, p)


class Table:
    """A FlatBuffers table addressed relative to a single SC block buffer."""
    def __init__(self, d, p):
        self.d, self.p = d, p
        v = p - unpack_from('<i', d, p)[0]
        sz, self.length = unpack_from('<HH', d, v)
        self.fields = unpack_from('<%dH' % ((sz-4)//2), d, v+4)

    def get(self, i, fmt='I', default=0):
        if i >= len(self.fields) or not self.fields[i]:
            return default
        return unpack_from('<'+fmt, self.d, self.p + self.fields[i])[0]

    def addr(self, i):
        return target(self.d, self.p + self.fields[i])

    def vec(self, i):
        if i >= len(self.fields) or not self.fields[i]:
            return 0, 0
        p = self.addr(i)
        return p+4, u32(self.d, p)

    def data(self, i, fmt):
        p, n = self.vec(i)
        return unpack_from(f'<{n}{fmt}', self.d, p)

    def tables(self, i):
        p, n = self.vec(i)
        return [Table(self.d, target(self.d, p+4*k)) for k in range(n)]

    def strings(self, i):
        p, n = self.vec(i)
        loc = [target(self.d, p+4*k) for k in range(n)]
        return [self.d[t+4:t+4+u32(self.d, t)].decode() for t in loc]


def blocks(name):
    sc = asset('sc/' + name + '.sc')
    assert sc[:6] == b'SC\x05\0\0\0'
    start = 10 + u32(sc, 6)
    header = Table(sc, target(sc, 10))
    body = zstd.ZstdDecompressor().decompress(sc[start:])
    p = 0
    result = []
    while p < len(body):
        result.append(Table(body, target(body, p+4)))
        p += 4 + u32(body, p)
    assert p == len(body)
    return header, result
