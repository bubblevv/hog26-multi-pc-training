"""Verify the local pinned model or explicitly install with --download."""
import argparse
import hashlib
from urllib.request import Request, urlopen

from field_units import MODEL_HASH, MODEL_PATHS, UnitDetector

REVISION = 'f485dc2d99f2b6f1a5fe91f2483dd9e2d408701f'
URL = f'https://huggingface.co/PBatch23888/clashroyale/resolve/{REVISION}/units_tiles.onnx'
SIZE = 16_288_517


def install():
    path = MODEL_PATHS[0]
    if path.exists():
        raise FileExistsError(f'Refusing to replace existing model {path}')
    path.parent.mkdir(parents=True, exist_ok=True)
    req = Request(URL, headers={'User-Agent': 'hog26-offline-vision/1'})
    with urlopen(req, timeout=60) as r:
        data = r.read(SIZE+1)
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != MODEL_HASH:
        raise ValueError('Unexpected model length or SHA-256')
    with path.open('xb') as f:
        f.write(data)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--download', action='store_true', help='download only if no local model exists')
    if p.parse_args().download and not any(path.is_file() for path in MODEL_PATHS):
        install()
    d = UnitDetector()
    if d.error:
        raise SystemExit(d.error)
    s = d.session
    if ([(i.name, i.type, i.shape) for i in s.get_inputs()] !=
            [('images', 'tensor(uint8)', [1, 480, 352, 3])] or
            {o.name: o.shape for o in s.get_outputs()} !=
            {'tile_probs': [1, 220, 64, 36], 'foot_offsets': [1, 2, 64, 36]}):
        raise ValueError('Unexpected detector signature')
    print('Verified', d.path, MODEL_HASH)


if __name__ == '__main__':
    main()
