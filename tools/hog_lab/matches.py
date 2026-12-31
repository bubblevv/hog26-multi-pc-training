"""Versioned, portable 2.6 battle instructions. Never persist rendered frames."""
import json
import os
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from hog_engine import duel
from hog_engine.defense import waves as w
from .drills import simulate
from .protocol import identifier

LIBRARY = w.e.OUT / 'matches'
FORMAT = 'hog26.match/1'
LIMIT = 64 * 1024
RULES = dict(format=FORMAT, engine=w.e.S.L.VERSION, table=w.e.S.L.TABLE)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value, limit):
    return type(value) is int and 0 <= value <= limit


def text(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable()


def moves(script, deck):
    require(isinstance(script, list) and len(script) <= 256, '出牌指令列表无效')
    previous = -1
    for action in script:
        require(isinstance(action, list) and len(action) == 4, '每步需要时刻、卡牌和落点')
        tick, key, x, y = action
        require(number(tick, 6199) and tick > previous, '同一方每刻最多出一张牌，请按时间递增排列')
        require(isinstance(key, str) and key in deck, '出牌与卡组不一致')
        require(number(x, 17) and number(y, 31), '落点超出战场')
        previous = tick


def validate(record, *, checked=True):
    if checked and isinstance(record, dict) and record.get('format') == duel.FORMAT:
        return duel.validate(record)
    require(isinstance(record, dict) and all(record.get(k) == v for k, v in RULES.items()),
            '对局格式、引擎或卡表版本不一致，请使用对应版本复盘')
    require(set(record) == set(RULES) | {'title','note','seed','start','level','mana','decks','attack','routes'},
            '对局字段不完整或含额外数据')
    require(text(record['title'], 64) and (record['note'] == '' or text(record['note'], 320)),
            '对局名称或说明无效')
    require(number(record['seed'], 2**32-1) and number(record['start'], 6000)
            and type(record['level']) is int and record['level'] in (11, 16), '种子、时钟或等级无效')
    mana = record['mana']
    require(isinstance(mana, list) and len(mana) == 2 and all(number(n, 10000) for n in mana),
            '需要双方起始圣水，单位为千分之一费')
    decks = record['decks']
    require(isinstance(decks, list) and len(decks) == 2, '需要双方牌序')
    keys = []
    for i, deck in enumerate(decks):
        require(isinstance(deck, list) and len(deck) == 8, '每方需要八张牌')
        cards = set()
        for card in deck:
            require(isinstance(card, list) and len(card) == 3, '每张牌需要卡名、形态和觉醒进度')
            key, form, cycle = card
            require(isinstance(key, str) and isinstance(form, str) and (key, form) in w.e.VARIANTS,
                    '未知卡牌或形态')
            require(number(cycle, w.CAT[key]['forms'][form].get('cycles', 0)), '觉醒进度无效')
            if i == 0:
                require(key in w.ORDER and form == w.e.FORMS[w.e.S.FORMS[w.ORDER.index(key)]],
                        '己方必须使用固定 2.6 速猪及指定形态')
            cards.add(key)
        require(len(cards) == 8, '卡组有重复牌')
        keys.append(cards)
    moves(record['attack'], keys[1])
    require(record['attack'], '对方至少需要一手出牌')
    routes = record['routes']
    require(isinstance(routes, list) and 1 <= len(routes) <= 24, '需要 1 至 24 套路线')
    seen = set()
    for route in routes:
        fields = {'id', 'label', 'moves', 'pair'} if checked else {'id', 'label', 'moves'}
        require(isinstance(route, dict) and set(route) == fields, '路线字段错误')
        tag = identifier(route['id'])
        require(tag not in seen and text(route['label'], 32), '路线编号重复或名称无效')
        seen.add(tag)
        moves(route['moves'], keys[0])
        if checked:
            pair = route['pair']
            require(isinstance(pair, list) and len(pair) == 2 and
                    all(isinstance(v, list) and len(v) == 4 and all(number(n, 100000) for n in v)
                        for v in pair), '缺少两席的塔损、打塔、费用或清场时刻')
    return record


def from_wave(wave, title, plans, note=''):
    """Convert any defense Wave and named {id: (label, plan)} to portable inputs."""
    require(len(wave.blue)==8 and all(number(c,7) for c in wave.blue)
            and sorted(wave.blue)==list(range(8)), '速猪牌序无效')
    require(all(number(c,7) for _,plan in plans.values() for _,c,_,_ in plan), '速猪出牌编号无效')
    ids, flags, cycles, mana = w.sides(wave, 0)
    slugs = {v:k for k,v in w.e.keys().items()}
    decks = [[[slugs[c], w.e.FORMS[f], n] for c,f,n in zip(*side, strict=True)]
             for side in zip(ids, flags, cycles, strict=True)]
    routes = [dict(id=tag, label=label, moves=[[t,w.ORDER[c],x,y] for t,c,x,y in plan])
              for tag,(label,plan) in plans.items()]
    return dict(**RULES, title=title, note=note, seed=wave.seed, start=w.START, level=16,
                mana=mana, decks=decks, attack=[[t,key,x,y] for t,key,_,x,y in wave.red], routes=routes)


def expand(record, route, seat):
    """One independent engine per play, without a model or source training run."""
    require(number(seat, 1), '请选择原席或换边')
    ids = w.e.keys()
    decks = record['decks']
    setup = ([[ids[k] for k,_,_ in deck] for deck in decks],
             [[w.e.FORMS.index(f) for _,f,_ in deck] for deck in decks],
             [[n for _,_,n in deck] for deck in decks], record['mana'])
    if seat:
        setup = tuple(a[::-1] for a in setup)
    red = {t:(k,x,y) for t,k,x,y in record['attack']}
    blue = {t:(k,x,y) for t,k,x,y in route['moves']}
    run = simulate(record['seed'], seat, setup, red, blue, level=record['level'], start=record['start'])
    _,key,x,_ = record['attack'][0]
    form = next(f for k,f,_ in decks[1] if k == key)
    run['record'] = dict(key=key, form=form, lane=14 if x >= 9 else 3, seat=seat)
    return run


def result(run):
    return [*run['actual'], run['clear']]


def certify(record):
    """Recompute both seats before publishing. Leave the caller's data unmodified."""
    validate(record, checked=False)
    routes = [dict(route, pair=[result(expand(record, route, seat)) for seat in (0,1)])
              for route in record['routes']]
    return validate(dict(record, routes=routes))


def compact(record):
    raw = json.dumps(record, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    require(len(raw) <= LIMIT, '对局文件超过 64 KiB')
    return raw


def save(name, record, folder=None):
    """Publish a checked match atomically. Identical saves are idempotent."""
    raw = compact(validate(record))
    if folder is None and record['format'] == duel.FORMAT:
        folder = LIBRARY / ('lessons' if 'lesson' in record else 'full')
    path = (LIBRARY if folder is None else Path(folder)) / (identifier(name)+'.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        require(path.read_bytes() == raw, '已有不同内容的同名对局，请换一个编号')
        return path
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(raw)
    try:
        os.link(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return path


def read(name, folder=None):
    path = (LIBRARY if folder is None else Path(folder)) / (identifier(name)+'.json')
    try:
        if folder is None and not path.exists():
            path = LIBRARY / ('lessons' if name.startswith('full-native-16-skill-') else 'full') / path.name
        require(not path.is_symlink() and path.stat().st_size <= LIMIT, '请使用不超过 64 KiB 的本地对局文件')
        return validate(json.loads(path.read_bytes()))
    except FileNotFoundError:
        raise ValueError('找不到这份对局，请刷新对局库') from None
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        raise ValueError('对局 JSON 无法解析') from None


@lru_cache(maxsize=1024)
def _summary(path, stamp):
    """Cache list labels only. Playback always reads and validates the file again."""
    rec = read(path.stem, path.parent)
    if rec['format'] == duel.FORMAT:
        from .duels import entry
        return entry(path.stem, rec)
    return dict(id=path.stem, title=rec['title'], seed=rec['seed'],
                hand=[k for k,_,_ in rec['decks'][0][:4]],
                enemy=rec['attack'][0][1], point=rec['attack'][0][2:],
                cost=rec['routes'][0]['pair'][0][2],
                loss=max(r[0] for r in rec['routes'][0]['pair']))


def catalog(_doc, request):
    require(request in ({}, {'scope': 'full'}), '列表请求无效')
    items, errors = [], []
    paired = (LIBRARY/'full', LIBRARY/'lessons')
    folders = paired if request else (LIBRARY, *paired)
    for folder in folders:
        if not folder.is_dir():
            continue
        with os.scandir(folder) as entries:
            for item in sorted(entries,key=lambda f:f.name):
                if not item.name.lower().endswith('.json'):
                    continue
                try:
                    st=item.stat(follow_symlinks=False)
                    stamp=(st.st_mtime_ns,st.st_ctime_ns,st.st_size,st.st_ino,st.st_mode)
                    items.append(_summary(Path(item.path),stamp))
                except (ValueError, OSError) as exc:
                    errors.append(f'{item.name} · {exc}')
    return dict(items=items, errors=errors)


def replay(_doc, request, *, service=None):
    require(isinstance(request, dict) and ('id' in request) != ('match' in request),
            '请选择一份本机对局或导入对局文件')
    record = read(request['id']) if 'id' in request else validate(request['match'])
    compact(record)
    if record['format'] == duel.FORMAT:
        from .duels import Service
        require(request.get('route') in (None, 'full'), '整局没有所选路线')
        return (service or Service()).play(record, request.get('seat', 0))
    tag = request.get('route', record['routes'][0]['id'])
    route = next((r for r in record['routes'] if r['id'] == tag), None)
    require(route is not None, '这份对局没有所选路线')
    seat = request.get('seat', 0)
    run = expand(record, route, seat)
    require(result(run) == route['pair'][seat], '塔损、用费或清场时刻与存档不符，已停止播放')
    run.update(match=record, route=tag)
    return run


def export(doc, request):
    """Save a selected opening or defense line as an independent, paired match."""
    from . import drills, opening
    from hog_engine.defense.data import tuples
    require(isinstance(request,dict) and isinstance(request.get('selection'),dict), '缺少对局选择')
    source, selection = request.get('source'), request['selection']
    require(source in ('opening','defense'), '未知的对局来源')
    if source == 'opening':
        run = opening.replay(doc, selection)
        label = {'model':'模型解','reference':'参考解','wait':'不出牌'}[run['opening']['variant']]
    else:
        run = drills.play(doc, selection)
        label = '已选路线'
    wave = w.Wave(*tuples(run['wave']))
    title = ('开局' if source=='opening' else '解牌')+' · '+w.CAT[run['record']['key']]['name_zh']
    plan = [(e['t'],w.ORDER.index(e['key']),*e['tap']) for e in run['events'] if not e['side']]
    inputs = from_wave(wave,title,{'saved':(label,plan)},'保留所选席位的出牌指令，固定同一套操作换边复算。')
    # A counterpush can add an opponent response after the initial attack.
    inputs['attack'] = [[e['t'],e['key'],*e['tap']] for e in run['events'] if e['side']]
    record = certify(inputs)
    method = 'trained' if source=='opening' else selection.get('method','trained')
    require(record['routes'][0]['pair'][run['record']['seat']][:3] ==
            run['scores'][method][run['record']['seat']], '导出结果与当前回放不一致')
    compact(record)
    return record
