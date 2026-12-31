"""Offline card index for the December training split. No player data is stored."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
import re

from recent import OUT, ROOT, download, key, save

REGISTRY = ROOT / '.lib/arena-ec28641b59e0/include/core/CardRegistry.h'
LOCAL = ROOT / '.lib/cr_dec/game_data.json'
SAMPLE = 'data/battles/2026/12/22/battles_2026-12-22_T00.ndjson.gz'
BLOB = '48bc8377dc8d2ab5508a1774819f940654791d7e'
REPO = 'Gleidisonjr/royale-analytics-data'
REF = 'f71e78a6fa7520616dc95596e7551ed0661bacc5'
URL = f'https://raw.githubusercontent.com/{REPO}/{REF}/{SAMPLE}'
OLD = ('https://raw.githubusercontent.com/RoyaleAPI/cr-api-data/'
       'd5461b0a59bff33c4da2fc845b07275b66b2d6ff/docs/json/cards.json')
OLD_HASH = 'c23faae5a5d2397f9adf36cc2dae87e5074d13cd8afe57a1de89006629a988b5'
BLOG = 'https://supercell.com/en/games/clashroyale/blog/'
NOTES = {
    'dec': BLOG + 'release-notes/december-2026-balance-changes/',
    'aug': BLOG + 'news/final-august-balance-changes-826/',
    'apr_season': BLOG + 'news/new-season-balloon-festival/',
    'may_season': BLOG + 'news/new-season-siege-and-swish/',
    'jul_season': BLOG + 'release-notes/new-season-honor-and-exile/',
    'sep_season': BLOG + 'release-notes/new-season-minion-academy/',
    'oct_season': BLOG + 'release-notes/new-season-shocktober/',
    'nov_season': BLOG + 'release-notes/new-season-king-vs-king/',
    'dec_season': BLOG + 'release-notes/new-season-fight-the-holiday-spirit/',
    'cn_news': 'https://cr.qq.com/web2023/news-list.html',
    'cn_oct': 'https://cr.qq.com/web2023/news-detail.html?newsid=18960611',
    'cn_nov': 'https://cr.qq.com/web2023/news-detail.html?newsid=18960641',
}
# Additional forms explicitly named by these international balance notes. This
# list is a lower bound, not an attempt to infer variants from base deck names.
EXTRA = {
    'dec': ('archer-queen-ev1', 'elite-barbarians-ev1', 'ice-wizard-hero',
            'valkyrie-hero', 'bowler-hero'),
    'aug': ('berserker-hero', 'tombstone-hero'),
    'apr_season': ('balloon-hero',),
    'may_season': ('dark-prince-hero',),
    'oct_season': ('electro-wizard-hero', 'electro-giant-ev1'),
    'nov_season': ('giant-ev1', 'mirror-ev1'),
}
CN_MENTIONS = {
    'cn_oct': {'electro-wizard-hero': '精英闪电法师', 'electro-giant-ev1': '觉醒雷电巨人'},
    'cn_nov': {'giant-ev1': '觉醒巨人', 'mirror-ev1': '镜像法术觉醒',
               'minion-giant': '亡灵巨人', 'ice-wizard-hero': '精英寒冰法师'},
}
# API id, cost inferred from mean elixir, example line (1-based, losing deck),
# number of matching observations in the pinned sample. See verify_sources().
NEW = {
    'ronin': (26000106, 5, 46, 127),
    'minion-giant': (26000107, 4, 3, 276),
    'barbarian-king': (26000108, 7, 5, 263),
}
NEW_INFO = {
    'ronin': dict(type='troop', rarity='legendary', announcement='jul_season'),
    'minion-giant': dict(type='troop', announcement='sep_season'),
    'barbarian-king': dict(type='troop', rarity='champion', announcement='dec_season'),
}
VARIABLE = {'mirror': 'previous card + 1', 'spirit-empress': '3 ground / 6 airborne'}
OLD_COSTS = {'monk': (4, 5), 'void': (3, 5)}


def parse_registry(source):
    """Read only registered cards, excluding helper factories and summoned units."""
    source = re.sub(r'//[^\n]*|/\*.*?\*/', '', source, flags=re.S)
    stats = r'(?:troop|building|spell)\(\s*(\d+),\s*"([^"]+)",\s*(\d+)\.0f'
    # Hero Barbarian Barrel registers a named variable after setting isHero.
    for var, value in re.findall(r'CardStats\s+(\w+)\s*=\s*([^;]+);', source):
        if re.match(stats, value):
            source = source.replace(f'add({var});', f'add({value});')
    sim, costs, seen = {}, {}, set()

    def add(name, form, ident, cost):
        slug = key(name)
        if ident in seen or form in sim.setdefault(slug, {}):
            raise ValueError(f'Duplicate registration: {slug} {form} {ident}')
        if costs.setdefault(slug, cost) != cost:
            raise ValueError(f'Inconsistent registry cost for {slug}')
        sim[slug][form] = ident
        seen.add(ident)

    for ident, name, cost in re.findall(r'\badd\(\s*' + stats, source):
        form = 'hero' if name.startswith('Hero ') else 'base'
        add(name.removeprefix('Hero '), form, int(ident), int(cost))
    for evo, base, name, cost in re.findall(r'\baddEvolution\(\s*(\d+),\s*' + stats, source):
        if sim.get(key(name), {}).get('base') != int(base):
            raise ValueError(f'Invalid evolution parent for {name}')
        add(name, 'ev1', int(evo), int(cost))
    if any('base' not in forms for forms in sim.values()):
        raise ValueError('Missing registry base form')
    return sim, costs


def local_cards():
    table = json.loads(LOCAL.read_text('utf8'))['cards']
    return {'mini-pekka' if k == 'minipekka' else key(k): v for k, v in table.items()}


def build(summary):
    train = summary['splits']['train']
    if (summary['repo'], summary['revision'], summary['blobs'][SAMPLE]) != (REPO, REF, BLOB):
        raise ValueError('Recheck the source evidence before changing dataset revision')
    sim, costs = parse_registry(REGISTRY.read_text('utf8'))
    local = local_cards()
    if set(train['cards']) != set(local) | set(NEW) or set(sim) - set(train['cards']):
        raise ValueError('Unexpected card pool, review uncovered names')
    cards = {}
    for name, count in sorted(train['cards'].items()):
        if name in NEW:
            cid, cost, line, observations = NEW[name]
            entry = dict(**NEW_INFO[name], source='sample', cost_source='deck_mean',
                         evidence=dict(line=line, side='loser', observations=observations))
        else:
            raw = local[name]
            cid, cost = raw['id'], raw['cost']
            entry = dict(source='local', cost_source='local', type=raw['type'], rarity=raw['rarity'])
        if name in VARIABLE:
            entry['cost_rule'] = VARIABLE[name]
            entry['registry_display_cost'] = costs[name]
        elif name in costs and costs[name] != cost:
            if OLD_COSTS.get(name) != (costs[name], cost):
                raise ValueError(f'Cost mismatch for {name}')
            entry['registry_original_cost'] = costs[name]
        entry.update(id=cid, cost=cost, sim=sim.get(name, {}), train_slots=count)
        cards[name] = entry
    if len({row['id'] for row in cards.values()}) != len(cards):
        raise ValueError('Duplicate API id')
    gaps = {}
    for note, variants in EXTRA.items():
        for variant in variants:
            name, form = variant.rsplit('-', 1)
            if form not in cards[name]['sim']:
                gaps[variant] = note
                cards[name].setdefault('missing_forms', {})[form] = note
    missing = sorted(name for name, row in cards.items() if 'base' not in row['sim'])
    excluded = sum(n for deck, (n, _) in train['opponents'].items()
                   if set(deck.split(',')) & set(missing))
    forms = Counter(f for row in cards.values() for f in row['sim'])
    coverage = dict(cards=len(cards), sim=dict(forms), missing_base=missing,
                    missing_forms=gaps, missing_local=sorted(NEW),
                    train_hog_views=train['hog_views'], unsupported_opponent_views=excluded,
                    unsupported_slots=sum(cards[name]['train_slots'] for name in missing),
                    total_slots=sum(train['cards'].values()))
    return dict(cards=cards, coverage=coverage, region='international', china_sync='unverified',
                china_announcements=CN_MENTIONS,
                train_dates=sorted(train['dates']), sources=dict(
                    sample=dict(url=URL, blob=BLOB, revision=REF),
                    legacy=dict(url=OLD, sha256=OLD_HASH, role='historical cross-check only'),
                    local=dict(path=LOCAL.relative_to(ROOT).as_posix(),
                               sha256=hashlib.sha256(LOCAL.read_bytes()).hexdigest()),
                    sim=dict(path=REGISTRY.relative_to(ROOT).as_posix(),
                             sha256=hashlib.sha256(REGISTRY.read_bytes()).hexdigest()), **NOTES))


def with_battle_stats(catalog):
    """Join the reference by API ID without expanding the frozen simulator's support."""
    from hog_engine.cards import load_catalog
    battle = load_catalog()
    cards = {}
    if catalog['cards'].keys() != battle['cards'].keys():
        raise ValueError('Battle catalog and training card pools differ')
    for slug, row in catalog['cards'].items():
        ref = battle['cards'][slug]
        mappings = {form: spec['sim_id'] for form, spec in ref['forms'].items()
                    if spec['sim_id'] is not None}
        if (row['id'] != ref['id'] or row['sim'] != mappings
                or (ref['cost'] is not None and row['cost'] != ref['cost'])):
            raise ValueError(f'Card identity or cost mismatch for {slug}')
        cards[slug] = dict(row, battle=ref)
    return dict(catalog, cards=cards, battle_reference={k: v for k, v in battle.items() if k != 'cards'})


def verify_sources(catalog):
    """Optional online check of public data. No raw rows are written to disk."""
    old = json.loads(download(OLD, 100_000, sha=OLD_HASH))
    cards = catalog['cards']
    common = [r for r in old if r['key'] in cards]
    if len(common) != 109 or any(cards[r['key']]['id'] != r['id'] for r in common):
        raise ValueError('Unexpected legacy card id mapping')
    raw = download(URL, 15_000_000, blob=BLOB)
    observed, counts, examples = set(), Counter(), set()
    for line, text in enumerate(gzip.decompress(raw).splitlines(), 1):
        row = json.loads(text)
        if row['battle_time'][:8] != '20261222':
            continue
        if row['game_mode'] != 'Ranked1v1_NewArena' and not (
                row['game_mode'] == 'Ladder' and min(row.get(k + '_starting_trophies') or 0
                                                    for k in ('winner', 'loser')) >= 12000):
            continue
        for side in ('winner', 'loser'):
            deck = [key(n) for n in row[side + '_deck_names']]
            ids = list(map(int, row[side + '_deck']))
            if len(deck) != 8 or [cards[n]['id'] for n in deck] != ids:
                raise ValueError(f'Unexpected API id on line {line}')
            observed.update(deck)
            unknown = NEW.keys() & set(deck)
            if VARIABLE.keys() & set(deck) or len(unknown) > 1:
                continue
            total = row[side + '_elixir_avg'] * 8
            if total != sum(cards[n]['cost'] for n in deck):
                raise ValueError(f'Unexpected deck cost on line {line}')
            counts.update(unknown)
            if side == 'loser':
                examples.update(n for n in unknown if NEW[n][2] == line)
    if observed != cards.keys() or counts != Counter({n: v[3] for n, v in NEW.items()}) or examples != NEW.keys():
        raise ValueError('Incomplete evidence for catalog')
    print('Verified public API ids, deck averages and legacy overlap', dict(counts))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-sources', action='store_true', help='recheck public archives online')
    parser.add_argument('--battle', action='store_true',
                        help='join level-11 stats in catalog_battle.json, preserving catalog.json')
    args = parser.parse_args()
    result = build(json.loads((OUT / 'international.json').read_text('utf8')))
    if args.verify_sources:
        verify_sources(result)
    if args.battle:
        save('catalog_battle.json', with_battle_stats(result))
    else:
        save('catalog.json', result)
    print(result['coverage'])
