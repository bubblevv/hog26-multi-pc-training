"""Full battles in the shared lab. Keep verified display data in memory only."""
from collections import OrderedDict
from contextlib import contextmanager
from functools import lru_cache
import threading

from hog_engine import duel
from . import engine as e, matches, replay
from .check import sprites


def native_bridge(lane, *, clean=False):
    """Fixed single-Hog opener. Taps use the defender's coordinates in both seats."""
    duel.check(lane in ('left', 'right'), '请选择左桥或右桥')
    moves = ([[0, 1, 0, 1, 17], [21, 0, 4, 3, 10], [22, 0, 2, 3, 10]] if lane == 'left' else
             [[0, 1, 0, 16, 17], [40, 0, 2, 16, 10], [41, 0, 4, 14, 11]])
    if clean:
        # Native timing sweep. Preserve the attack and queue from the old examples.
        moves[1:] = ([[39, 0, 4, 3, 11], [44, 0, 2, 3, 9]] if lane == 'left' else
                     [[38, 0, 4, 14, 12], [47, 0, 2, 16, 10]])
    return dict(order=[[4, 0, 2, 1, 5, 3, 6, 7], list(range(8))], opening=moves)


def library_id(record):
    name = record['opponent']
    if 'bridge' in record:
        name = 'bridge-' + ('left' if record['bridge']['moves'][0][3] == 1 else 'right')
    level = '-16' if record.get('level') == 16 else ''
    clean = ('bridge' in record and all(game['wave'][0] == 0 for game in record['games']))
    return f"full-{record['engine']}{level}-{name}-{record['seed']}" + ('-clean' if clean else '')


def entry(name, record):
    if 'lesson' in record:
        from hog_engine.native_lesson import summary
        return dict(id=name, seed=record['seed'], engine=record['engine'], **summary(record),
                    hand=[e.S.ORDER[i] for i in record['order'][0][:4]], size=len(matches.compact(record)))
    enemy = 'hog-rider' if record['opponent'] == 'mirror' else record['opponent']
    title = '速猪镜像' if enemy == 'hog-rider' else '速猪对' + e.S.CATALOG[enemy]['name_zh']
    if 'bridge' in record:
        lane = '左桥' if record['bridge']['moves'][0][3] == 1 else '右桥'
        title = lane + ' · 冰人＋小骷髅防野猪'
    if record.get('level'):
        title = '16 级 · ' + title
    return dict(id=name, seed=record['seed'], title=title, enemy=enemy, engine=record['engine'],
                hand=[e.S.ORDER[i] for i in record['order'][0][:4]],
                winners=[g['winner'] for g in record['games']], size=len(matches.compact(record)))


@lru_cache(maxsize=1)
def native_units():
    names = sprites()['types']
    types = {'skeletons':'Skeleton', 'minions':'Minion', 'graveyard':'Skeleton',
             'barbarian-barrel':'Barbarian'}
    out = {}
    for key, card in e.S.CATALOG.items():
        name = types.get(key, card['source_key'])
        out[card['id']] = (key, e.keys()[key], names.index(name) if name in names else -card['id'])
    return out


def native_frame(game, previous):
    """Only map observed objects. No RoyaleSim step or synthetic damage."""
    seat = game.seat
    players = game.state['players'][::1-2*seat]
    hand = [game.decks[0].index(c['cardId']) for c in players[0]['hand']]
    draw = game.decks[0].index(players[0]['nextCard']['cardId'])
    units, shots, spells, areas = [], [], [], []
    old = {u[0]:u for u in previous['units']} if previous else {}
    for obj in game.state['objects']:
        uid, owner, cid = obj['nativeObjectId'], obj['owner'], obj['cardId']
        if owner not in (0, 1) or 5000000 <= uid < 5000006:
            continue
        side = owner ^ seat
        key, src, kind = native_units().get(cid, (None, -1, -1))
        x, y, tx, ty = [obj[n]/1000 for n in ('x','y','targetX','targetY')]
        if seat:
            y, ty = 32-y, 32-ty
        hp = obj['hp']
        if hp is None:
            if 3000000 <= uid < 4000000:
                areas.append([side, src, x, y, 0])
            elif key and e.S.CATALOG[key]['type'] == 'spell':
                spells.append([side, src, 2, x, y, tx, ty, 0])
            else:
                shots.append([side, x, y, tx, ty, src, uid, -1, 0])
        elif hp > 0 and key:
            last = old.get(uid)
            dx, dy = (x-last[4], y-last[5]) if last else (0, 0)
            if not (dx or dy):
                dx, dy = last[9:11] if last else (0, 1-2*side)
            flying = key in ('minions','baby-dragon')
            units.append([uid, side, kind, src, x, y, hp, obj['maxHp'], 0, dx, dy, 0,
                          int(flying), 0, .5, -1])
    return dict(hp=game.hp(), mana=[p['elixirRaw']/10 for p in players], hand=hand, draw=draw,
                units=units, shots=shots, spells=spells, areas=areas)


def expand(record, seat, connection=None, progress=None):
    frames, hits, ranks = [], [], {}
    native = record['engine'] == duel.NATIVE
    indices = {e.keys()[k]:i for i,k in enumerate(e.S.ORDER)}

    def visit(game, tick):
        if progress and tick % 100 == 0:
            progress(game, tick)
        if native:
            f = native_frame(game, frames[-1] if frames else None)
            if not tick:
                level = record.get('level', 1)
                ranks.update(tower_levels=[level]*2, king_levels=[level]*2)
        else:
            f = replay.frame(game.state, seat, indices)
            if not tick:
                ranks.update(replay.levels(game.state, seat))
        if frames:
            hits.extend([tick,i,a-b] for i,(a,b) in enumerate(zip(frames[-1]['hp'], f['hp'])) if a != b)
        frames.append(f)

    events = duel.replay(record, seat, connection, visit)
    info = entry('', record)
    first = next(v for v in events if v['side'] and v['tap'] is not None)
    actual = [sum(frames[0]['hp'][i:i+3])-sum(frames[-1]['hp'][i:i+3]) for i in (0,3)]
    actual.append(sum(v['cost'] for v in events if not v['side']))
    return dict(match=record, full=info, frames=frames, events=events, hits=hits, actual=actual,
                route='full', clear=len(frames)-1, ended=True, **ranks,
                record=dict(key=info['enemy'], form='base', lane=14 if first['tap'][0]>=9 else 3, seat=seat))


class Service:
    """Serialize one dedicated engine. A JSON file cannot choose a device or executable."""
    def __init__(self, native=None, *, describe_client=None):
        self.native = native
        self.describe_client = describe_client
        self.lock = threading.Lock()
        self.cache = OrderedDict()
        self.status = ''

    @contextmanager
    def session(self, engine):
        if engine != duel.NATIVE:
            yield None
            return
        duel.check(self.native is not None, '原生局请双击「速猪原生对战.cmd」后打开')
        self.status = '正在准备独立的 MuMu 原生引擎'
        try:
            with self.native() as connection:
                yield connection
        except (RuntimeError, OSError) as exc:
            raise ValueError(f'原生引擎未完成推演，未改用本地模拟。{exc}') from exc
        finally:
            self.status = ''

    def _remember(self, key, run):
        self.cache[key] = run
        if len(self.cache) > 2:
            self.cache.popitem(last=False)

    def _progress(self, game, tick, *, verifying=False):
        if tick % 100 == 0:
            prefix = '复核' if verifying else ''
            seat = '换边' if game.seat else '原席'
            self.status = f'{prefix}{seat} · 已推演 {tick/20:.0f} 秒'

    def play(self, record, seat):
        duel.validate(record)
        duel.check(duel.integer(seat, 1), '请选择原席或换边')
        if record['engine'] != duel.NATIVE:
            return expand(record, seat)
        if self.describe_client:
            # A handoff from the full-card page only needs to validate the file.
            # Never start the simulation VM or return web animation frames here.
            return self.describe_client(record, seat)
        duel.check('lesson' not in record, '请从速猪原生对战平台打开专项')
        key = record['checksum'], seat
        with self.lock:
            if key not in self.cache:
                with self.session(duel.NATIVE) as connection:
                    run = expand(record, seat, connection, self._progress)
                self._remember(key, run)
            self.cache.move_to_end(key)
            return self.cache[key]

    def create(self, _doc, data):
        duel.check(isinstance(data, dict) and data.keys() == {'engine','opponent','seed'}, '新建参数错误')
        engine, opponent, seed = data['engine'], data['opponent'], data['seed']
        options = {}
        if engine == duel.NATIVE and opponent in ('bridge-left', 'bridge-right'):
            options = native_bridge(opponent.split('-')[1],clean=True)
            opponent = 'mirror'
        duel.validate_options(engine, opponent, seed)
        def publish():
            with self.session(engine) as connection:
                record = duel.simulate(engine, opponent, seed, connection,
                                       self._progress if engine == duel.NATIVE else None, **options)
                # Independently replay both command streams before publishing the tiny file.
                for seat in (0, 1):
                    if engine == duel.NATIVE:
                        def verify(game, tick):
                            self._progress(game, tick, verifying=True)
                        if self.describe_client:
                            duel.replay(record, seat, connection, verify)
                        else:
                            run = expand(record, seat, connection, verify)
                            self._remember((record['checksum'], seat), run)
                    else:
                        duel.replay(record, seat)
            return matches.save(library_id(record), record)
        if engine == duel.NATIVE:
            with self.lock:
                path = publish()
        else:
            path = publish()
        return dict(id=path.stem, size=path.stat().st_size)
