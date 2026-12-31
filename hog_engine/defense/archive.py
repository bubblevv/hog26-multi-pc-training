"""Read-only adapter for the verified 1229 replay set, never a training source.

The current generator has different taps for the same seeds. Reuse the recorded
scripts and verify the archived inputs and shards independently of that generator.
"""
import hashlib
from pathlib import Path

from . import data, waves as w

_MODEL_VERSION = '52b4c8e7b5a106a5fc1f9c04eef9bf6b53555e5bad85f4fa986c5b289398f685'
_BASIS = 'a541cd90dc59db7c6fb0c5f4840bbe96c9f093772ed1aa2b8556738e18562aa8'
_GROUPS = {
    'positions': '3df43390c710442ed832ec0bfcf7bc0f2426b43b37f18a710646bb77098387d4',
    'audit-1': 'b2abdfcf05b4a89e52ddf51121483fb493c158e10c35fd7c5056fb7e12acdacb',
    'audit-2': '5490d782f183b424e6f3373bb3ef840403507d6bc03de98bbbb3847c5db84d92',
    'review-1': '64b66060bfaddd0c6e27b7be6daa6e1e87f4d70a700484e8c152727ab31dba22',
    'review-2': '25b1bc8f198ad5ef753bd78f74443d728fe20651d1381893e897fc58f3e4deb3',
    'examples': 'a3e3fc233a8df2ea627a84c6b34a1667b8e7f2af3a9ac1f01cc8cff209de3027',
    'refined-examples': '1d135e9918ec5a6f13ebb08b99dc234d05d18ce74c66a7e2e44dbd3a84fe1511',
}


def model_version(out):
    if Path(out).resolve() != w.OUT.resolve():
        return None
    files = [Path(w.e.__file__), data.ROOT/'deck.json', data.ROOT/'data/battle_cards.json',
             data.BASE, out/'single.npz', out/'combo.npz', out/'verified-deployments.json.gz']
    key = w.e.S.L.VERSION + ''.join(data.sha(path) for path in files)
    if hashlib.sha256(key.encode()).hexdigest() != _BASIS:
        raise ValueError('旧版复盘的引擎、卡表、权重或落点回执有变化')
    return _MODEL_VERSION


def files(out, group):
    if not model_version(out):
        raise ValueError('仅用于已核验的旧版复盘')
    paths = sorted((out/group).glob('*.json.gz'))
    key = ''.join(p.name + data.sha(p) for p in paths)
    if hashlib.sha256(key.encode()).hexdigest() != _GROUPS[group]:
        raise ValueError(f'旧版复盘分片有变化 {group}')
    return paths


def library(out):
    from . import evaluate
    matches = {}
    for stage in (1,2):
        report = data.read(out/f'stage-{stage}-audit.json')
        review = data.read(out/f'stage-{stage}-review.json')
        audits = files(out, f'audit-{stage}')
        reviews = files(out, f'review-{stage}')
        for path, checked in zip(audits, reviews, strict=True):
            detail = data.read(checked, review['id'])
            if path.name != checked.name or detail['source'] != data.sha(out/f'eval-{stage}'/path.name):
                raise ValueError('扩搜记录与旧评测不一致')
            extra = {r['seed']:r for r in detail['rows']}
            for row in evaluate.results([(report['id'],path)]):
                seed = row['wave'][0]
                if seed in matches:
                    raise ValueError('旧评测有重复起手')
                matches[seed] = stage, row, extra.get(seed), report['budget']
        if sum(v[0]==stage for v in matches.values()) != report['checks']['pairs']:
            raise ValueError('旧评测组数不符')
    return matches


def examples(out, refined=False):
    from . import refine_examples
    manifest = data.read(out/'examples.json')
    result = {}
    for path in files(out, 'examples'):
        entry = data.read(path, manifest['id'])
        row = entry['row']
        row['pair'] = {k:tuple(w.Outcome(*data.tuples(o)) for o in pair)
                       for k,pair in row['pair'].items()}
        result[row['wave'][0]] = entry
    if not refined:
        return result, {}
    tag = data.read(out/'refined-examples.json')['id']
    current = {int(p.name.split('.')[0]):refine_examples.read_example(
        p, tag, result[int(p.name.split('.')[0])]) for p in files(out, 'refined-examples')}
    return result, current
