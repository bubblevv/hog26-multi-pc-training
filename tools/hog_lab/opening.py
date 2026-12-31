"""Serve and render the fixed-deck opening-point pilot."""
from functools import lru_cache

from hog_engine.defense import data as defense_data
from hog_engine.defense import waves as defense_waves
from hog_engine.defense.opening import OUT

MANIFEST = OUT / 'opening-data.json'
GROUPS = OUT / 'opening-groups.json.gz'


def load():
    if not MANIFEST.is_file() or not GROUPS.is_file():
        raise FileNotFoundError('开局试训数据不存在，请先运行 hog_engine.defense.opening')
    return _read(MANIFEST.stat().st_mtime_ns, GROUPS.stat().st_mtime_ns)


@lru_cache(1)
def _read(report_time, groups_time):
    doc = defense_data.read(MANIFEST)
    groups = defense_data.read(GROUPS)
    if len(groups) != doc['groups']:
        raise ValueError('开局试训组数与报告不一致')
    by_seed = {}
    for row in doc['rows']:
        index = row['group_index']
        group = groups[index]
        seed, deck, mana, red = group['wave']
        if (not group['held'] or row['seed'] != seed or row['hand'] != deck[:4]
                or row['next'] != deck[4] or row['mana'] != mana or row['enemy'] != red[0][1]
                or row['point'] != red[0][3:] or row['best_index'] != group['reference']):
            raise ValueError('开局报告和留出起手不一致')
        if seed in by_seed:
            raise ValueError('开局试训种子重复')
        by_seed[seed] = (row, group)
    return doc, by_seed


def catalog():
    doc, _ = load()
    return doc


def _request_value(request, key, default=None):
    value = request.get(key, default)
    if type(value) is not int:
        raise ValueError(f'{key} 参数无效')
    return value


def replay(_doc, request):
    if not isinstance(request, dict):
        raise ValueError('开局回放请求无效')
    seed = _request_value(request, 'seed')
    seat = _request_value(request, 'seat', 0)
    if seat not in (0, 1):
        raise ValueError('席位只能是 0 或 1')
    _, by_seed = load()
    if seed not in by_seed:
        raise ValueError('没有找到这组开局起手')
    row_info, group = by_seed[seed]
    variant = request.get('variant', 'model')
    if variant in ('model', 'trained'):
        prefix = 'model'
        action_index = row_info['model_index']
    elif variant in ('best', 'reference', 'label'):
        prefix = 'best'
        action_index = row_info['best_index']
    elif variant == 'wait':
        prefix = 'wait'
        action_index = 0
    else:
        raise ValueError('方案只能是 model、reference 或 wait')
    if not 0 <= action_index < len(group['actions']):
        raise ValueError('开局解牌索引超出范围')

    plans, raw_pair = group['actions'][action_index]
    if (plans != row_info.get(prefix+'_plan', []) or
            [r[0] for r in raw_pair] != row_info[prefix+'_loss'] or
            any(r[2] != row_info.get(prefix+'_cost', 0) for r in raw_pair)):
        raise ValueError('开局方案与报告不一致')
    # Compact training records store aggregate survivor stats only.
    pair = tuple(defense_waves.Outcome(*result, ()) for result in raw_pair)
    plan = tuple(tuple(move) for move in plans)
    row = dict(wave=defense_data.tuples(group['wave']),
               pair={'trained': pair}, plans={'trained': plan})
    # Import lazily so the normal static report and server startup do not load
    # the full drill library until a rendered opening is requested.
    from . import drills
    result = drills.expand(row, None, 'trained', seat)
    result['opening'] = dict(group_index=row_info['group_index'], seed=seed, variant=variant,
                             overflow=group['overflow_milli'][action_index][seat],
                             action_index=action_index, point=row_info['point'],
                             enemy=row_info['enemy'], model_index=row_info['model_index'],
                             best_index=row_info['best_index'])
    return result
