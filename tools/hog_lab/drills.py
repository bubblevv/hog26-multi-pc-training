"""Turn audited Hog defence instructions into a single in-memory replay."""
from functools import lru_cache
from threading import Lock

from hog_engine.defense import (archive, audit, combos, data, evaluate, examples, policy, positions,
                                practice, refine_examples, review, transition, waves as w)
from .replay import frame, levels, tile

_solve_lock = Lock()  # policy rollouts share one process-local simulator


def library(out=w.OUT):
    times = tuple((p, p.stat().st_mtime_ns) for p in sorted(out.glob('stage-*-*.json')))
    return _load(out, times)


@lru_cache(1)
def _load(out, times):
    if times and archive.model_version(out):
        return archive.library(out)
    matches = {}
    for stage in (1, 2):
        summary = out/f'stage-{stage}-audit.json'
        if not summary.is_file():
            continue
        report = data.read(summary)
        budget = report['budget']
        jobs = list(audit.tasks(out, stage, budget))
        if report['id'] != jobs[0][0]:
            raise ValueError('权重或引擎已变化，请重新核验本阶段')
        extra = {}
        diagnostic = out/f'stage-{stage}-review.json'
        if diagnostic.is_file():
            for tag, path, _, src, _ in review.tasks(out, stage, budget):
                detail = data.read(path, tag)
                if detail['source'] != data.sha(src):
                    raise ValueError('扩搜记录与原评测不一致')
                extra.update((r['seed'], r) for r in detail['rows'])
        for row in evaluate.results(jobs):
            wave = w.Wave(*data.tuples(row['wave']))
            matches[wave.seed] = (stage, row, extra.get(wave.seed), budget)
        if sum(a[0]==stage for a in matches.values()) != report['checks']['pairs']:
            raise ValueError('验收场景缺失或重复')
    return matches


def relocate(original, moved):
    anchor = data.tuples(original['wave'])
    wave = data.tuples(moved['wave'])
    if (anchor[:3] != wave[:3] or anchor[3] != data.tuples(moved['anchor'])
            or [m[:3] for m in wave[3]] != [m[:3] for m in anchor[3]]
            or wave[3] == anchor[3]
            or data.tuples(moved['fixed']) != data.tuples(original['plans']['trained'])):
        raise ValueError('变位对照的起手、进攻牌或原防守不一致')
    return dict(wave=wave, pair=moved['pair'], plans=dict(adapt=moved['adapt'],fixed=moved['fixed']))


def relocations(out=w.OUT):
    path = out/'positions.json'
    if not path.is_file() or not (out/'stage-1-audit.json').is_file():
        return {}
    return _relocations(out, path.stat().st_mtime_ns, (out/'stage-1-audit.json').stat().st_mtime_ns)


@lru_cache(1)
def _relocations(out, stamp, audit_stamp):
    matches = library(out)
    if archive.model_version(out):
        tag = data.read(out/'positions.json')['id']
        result = {}
        for row in evaluate.results([(tag,p) for p in archive.files(out,'positions')]):
            seed = row['wave'][0]
            result.setdefault(seed, []).append(relocate(matches[seed][1],row))
        return result
    jobs = list(positions.tasks(out, data.read(out/'stage-1-audit.json')['budget']))
    if positions.report(jobs) != data.read(out/'positions.json'):
        raise ValueError('变位对照摘要与逐场数据不一致')
    result = {}
    waves = (s for job in jobs for _,group in positions.grid(job[2]) for s in group)
    for row, expected in zip(evaluate.results(jobs), waves, strict=True):
        if data.tuples(row['wave']) != expected:
            raise ValueError('变位场景或顺序不符')
        original = matches[expected.seed][1]
        result.setdefault(expected.seed, []).append(relocate(original, row))
    return result


def targets(row, detail):
    pair = row['pair']['trained' if 'trained' in row['pair'] else 'adapt']
    reply = detail and detail['reply']
    extra = None
    robust = False
    if reply:
        hold, hog = reply['hold'], reply['hog']
        extra = [b[1]-a[1] for a,b in zip(hold, hog, strict=True)]
        robust = (len(extra)==2 and min(extra)>0 and
                  all(b[0]<=a[0] for a,b in zip(hold,hog)))
        if robust != reply['safe']:
            raise ValueError('拦截前后塔损或伤害增量不符')
    return dict(complete=all(r.loss==0 and r.healthy>0 and r.counter>0 for r in pair),
                robust=robust, extra=extra)


def best_singles(matches):
    """One trained line per enemy form. Only use held-out, audited games."""
    winners = {}
    for seed,(stage,row,_,_) in matches.items():
        if stage != 1:
            continue
        key = tuple(row['wave'][3][-1][1:3])
        pair = row['pair']['trained']
        # On equal tower loss favour a healthy force that actually counterattacks.
        priority = examples.priority(pair, row['pair']['wait'], seed)
        if key not in winners or priority < winners[key]:
            winners[key] = priority
    return {v[-1] for v in winners.values()}


def with_previous(current, original):
    row, old = current['row'], original['row']
    if row['wave'] != old['wave']:
        raise ValueError('两版示范起手不一致')
    if row['plans']['trained'] == old['plans']['trained']:
        return current
    return dict(current, row=dict(row,
        plans=dict(row['plans'], previous=old['plans']['trained']),
        pair=dict(row['pair'], previous=old['pair']['trained'])))


@lru_cache(1)
def _examples(stamp):
    if archive.model_version(w.OUT):
        base, revised = archive.examples(w.OUT, bool(stamp[1]))
        return {key:with_previous(v, base[key]) for key,v in revised.items()} if revised else base
    base = examples.load(w.OUT)
    if not stamp[1]:
        return base
    return {seed:with_previous(current, base[seed])
            for seed,current in refine_examples.load(w.OUT).items()}


def demonstrations():
    manifest = w.OUT/'examples.json'
    refined = w.OUT/'refined-examples.json'
    if not manifest.is_file():
        return {}
    return _examples((manifest.stat().st_mtime_ns, refined.stat().st_mtime_ns if refined.is_file() else None))


def delay_summary(pair, detail):
    late = detail and detail.get('delays')
    if not late:
        return None
    failed = [tick for tick,v in enumerate(late,1) if v is not None and
              any(loss > r.loss for loss,r in zip(v, pair, strict=True))]
    worst = max((max(v) for v in late if v is not None), default=None)
    return dict(first=failed[0] if failed else None, worst=worst,
                failed=len(failed), invalid=late.count(None))


def index(_doc, _request):
    entries = []
    varied = relocations()
    matches = library()
    best = best_singles(matches)
    demos = demonstrations() if isinstance(_request,dict) and _request.get('examples') else {}
    def entries_for_display():
        for seed,(stage,row,detail,_) in matches.items():
            yield seed,stage,row,detail,None
        for seed,demo in demos.items():
            yield seed,5,demo['row'],demo['detail'],demo['source']
    for seed,stage,row,detail,demo in entries_for_display():
        pair = row['pair']['trained']
        control = row['pair']['standard' if demo else 'control']
        novel = stage==2 and seed >= w.COMBO_SEED+100*len(combos.PROGRAMS)
        goal = targets(row, detail)
        delay = delay_summary(pair, detail) if demo else None
        entries.append(dict(wave=row['wave'],stage=stage,novel=novel,
                            demo=demo,best=not demo and seed in best,
                            delay=delay, sensitive=bool(delay and delay['failed']),
                            revised='previous' in row['plans'],
                            plan=row['plans']['trained'] if demo or seed in best else None,
                            cost=pair[0].cost,hp=min(r.hp for r in pair),counter=min(r.counter for r in pair),
                            complete=goal['complete'],robust=goal['robust'],varied=not demo and seed in varied,
                            leakier=w.score(pair)[:2] > w.score(control)[:2],
                            loss=max(r.loss for r in pair), healthy=all(r.healthy for r in pair),
                            push=bool(row['push'] and row['push']['accept']),
                            block=bool(detail and detail['reply']),
                            safer=w.score(pair)[:2] < w.score(control)[:2]))
    return entries


def edit(wave, changes):
    if not isinstance(changes, dict) or set(changes) != {'blue','mana','cells'}:
        raise ValueError('只可改变速猪牌序、圣水和敌方点按格')
    blue, mana, cells = (changes[k] for k in ('blue','mana','cells'))
    if (not isinstance(blue, list) or any(type(c) is not int for c in blue)
            or sorted(blue)!=list(range(8)) or type(mana) is not int or not 0<=mana<=10000):
        raise ValueError('牌序或初始费用无效')
    if (not isinstance(cells, list) or len(cells) != len(wave.red) or
            any(not isinstance(xy, list) or len(xy)!=2 or
                not all(type(v) is int and 0<=v<cap for v,cap in zip(xy,(18,32))) for xy in cells)):
        raise ValueError('每张敌牌需要地图内的一对坐标')
    red = tuple((*move[:3],*xy) for move,xy in zip(wave.red,cells))
    return wave._replace(blue=tuple(blue),mana=mana,red=red)


@lru_cache(16)
def _solve(wave, stage, budget, weights):
    single, combo = practice.load(w.OUT, stage==2)
    decision = policy.decide(wave, single, combo, budget, follow=True, isolated=stage==1)
    pair = tuple(audit.replay(wave, decision.plan, seat, decision.push, stage==1)
                 for seat in (0,1))
    if any(r[:9] != a[:9] or r.defenders != a.defenders for r,a in zip(pair,decision.results)):
        raise ValueError('清场复核未通过')
    row = dict(wave=wave, pair=dict(trained=pair), plans=dict(trained=decision.plan),
               push=decision.push, turns=decision.turns)
    reply = None
    if decision.push and decision.push['accept']:
        reply = transition.challenge(wave, decision.plan, decision.push)
    return row, dict(wider=None, reply=reply)


@lru_cache(48)
def _delayed_pair(wave, plan):
    return tuple(audit.replay(wave, plan, seat, isolated=True) for seat in (0,1))


def play(_doc, request):
    if not isinstance(request,dict) or type(request.get('seed')) is not int:
        raise ValueError('请选择已复核的起手')
    if request.get('demo'):
        demo = demonstrations().get(request['seed'])
        if not demo:
            raise ValueError('未收录这组示范')
        stage, row, detail, budget = 1, demo['row'],demo['detail'],8
        choices = []
    else:
        saved = library().get(request['seed'])
        if not saved:
            raise ValueError('没有找到已复核的起手')
        stage, row, detail, budget = saved
        choices = relocations().get(request['seed'], [])
    cells = [item['wave'][3][-1][3:] for item in [row,*choices]] if choices else []
    slot = request.get('place', 0)
    if type(slot) is not int or not 0<=slot<=len(choices) or (slot and 'edit' in request):
        raise ValueError('请选择已核对的变位或单独试牌')
    if slot:
        row, detail = choices[slot-1], None
    elif 'edit' in request:
        wave = edit(w.Wave(*data.tuples(row['wave'])),request['edit'])
        path = w.OUT/('single.npz' if stage==1 else 'combo.npz')
        with _solve_lock:
            row, detail = _solve(wave, stage, budget, data.sha(path))
    method = request.get('method','adapt' if slot else 'trained')
    delays = detail.get('delays', []) if detail and request.get('demo') else []
    if method == 'late':
        tick = request.get('delay')
        if type(tick) is not int or not 1 <= tick <= len(delays) or delays[tick-1] is None:
            raise ValueError('请选择已验证的示范延时')
        plan = tuple((t+tick,c,x,y) for t,c,x,y in row['plans']['trained'])
        with _solve_lock:
            pair = _delayed_pair(w.Wave(*data.tuples(row['wave'])), plan)
        if [r.loss for r in pair] != delays[tick-1]:
            raise ValueError('延时重放和记录中的塔损不一致')
        row = dict(row, plans=dict(row['plans'], late=plan), pair=dict(row['pair'], late=pair))
    response = expand(row,detail,method,request.get('seat',0))
    return dict(response,place=slot,cells=[] if 'edit' in request else cells,delays=delays)


def branches(row, review, seat):
    """Build comparable branches. Keep both seats' results with each plan."""
    routes = {}
    for name, pair in row['pair'].items():
        plan = row['plans'][name]
        if name == 'warmup':
            plan = plan[seat]
        routes[name] = (plan, None, [list(r[:3]) for r in pair], pair)
    if review and review['wider']:
        wide = review['wider']
        routes['wider'] = (wide['plan'], None, [list(r[:3]) for r in wide['pair']], wide['pair'])
    push = row.get('push')
    if push and push['accept']:
        plan, _, _, pair = routes['trained']
        with_hog = [*plan, push['move']]
        routes['hog'] = (with_hog, None, [list(a[:3]) for a in push['after']], pair)
        reply = review and review['reply']
        if reply:
            for name, line, key, cost in [('block', plan, 'hold', 0), ('blockhog', with_hog, 'hog', 4)]:
                scores = [[a[0], a[1], r[2]+cost] for a, r in zip(reply[key], pair, strict=True)]
                routes[name] = (line, reply['reply'], scores, pair)
    return routes


def expand(row, review, method, seat):
    if type(seat) is not int or seat not in (0,1):
        raise ValueError('请选择原席或换边')
    wave = w.Wave(*data.tuples(row['wave']))
    routes = branches(row, review, seat)
    if not isinstance(method, str) or method not in routes:
        raise ValueError('这一起手没有所选路线')
    moves, reply, scores, pair = routes[method]
    defence = [w.Outcome(*data.tuples(r)) for r in pair]
    red = {t:(key,x,y) for t,key,form,x,y in wave.red}
    blue = {t:(w.ORDER[c],x,y) for t,c,x,y in moves}
    if reply:
        red[reply[0]] = reply[1:]
    run = simulate(wave.seed, seat, w.sides(wave, seat), red, blue, minimum=defence[seat].clear)
    if run.pop('actual') != scores[seat]:
        raise ValueError('回放与已核验的结算不符')
    run.pop('clear')
    turns = []
    if method in ('trained', 'hog', 'block', 'blockhog') and row.get('turns'):
        turns = practice.phases(row['turns'])
        if tuple(m for turn in turns for m in turn['played']) != tuple(row['plans']['trained']):
            raise ValueError('实际出牌与亮牌后决策不同')
        for turn in turns:
            state = run['frames'][turn['tick']]
            if tuple(state['hand']) != tuple(turn['hand']) or state['mana'][0] != turn['mana']:
                raise ValueError('亮牌时手牌或费用与回放不符')
    _,key,form,x,_ = wave.red[-1]
    return dict(record=dict(key=key,form=form,seat=seat,lane=14 if x>=9 else 3),
                **run,
                scores={k:v[2] for k,v in routes.items()}, defence=defence, wave=wave,
                targets=targets(row, review), turns=turns)


def simulate(seed, seat, setup, red, blue, *, minimum=0, level=16, start=w.START):
    """Expand a script at 20 Hz with an isolated engine for each request."""
    decks, flags, cycles, mana = setup
    battle = w.e.new_battle()
    battle.reset(seed, decks, 0, start, mana, None, [], forms=flags, evo_counts=cycles,
                 levels=[[level]*8]*2, tower_levels=[level]*2, king_levels=[level]*2)
    ids = w.e.keys()
    index = {ids[k]:i for i,k in enumerate(w.ORDER)}
    last_enemy = max(red)
    last = max(last_enemy, max(blue, default=0), minimum)
    clear = None
    frames, hits, events = [], [], []
    for tick in range(6201):
        s = w.decode(battle.state_json(extra=True))
        if tick == 0:
            ranks = levels(s, seat)
            ranks['unit_levels'] = [level]*2
            initial = [sum(s['players'][n]['tower_hp']) for n in (seat, 1-seat)]
            for n, player in enumerate(s['players']):
                if player['hand']+player['queue'] != decks[n] or player['elixir_milli'] != mana[n]:
                    raise ValueError('回放起手、队列或初始费用不一致')
        if s['tick'] != tick+start:
            raise ValueError('逐刻推演不同步')
        f = frame(s, seat, index)
        if frames:
            for i,(a,b) in enumerate(zip(frames[-1]['hp'], f['hp'])):
                if a != b:
                    hits.append([tick,i,a-b])
        frames.append(f)
        if clear is None and tick > last_enemy and not w.threats(s, 1-seat):
            clear = tick
        if s['game_over'] or (tick > last and not any(
                w.e.active(s, team) or w.pending_damage(s, team) for team in (0,1))):
            break
        cmds, labels = [], []
        for team in (0,1):
            action = (blue if team==seat else red).get(tick)
            if not action:
                continue
            key,x,y = action
            p = s['players'][team]
            if ids[key] not in p['hand']:
                raise ValueError(f'第 {tick} 刻 {key} 不在手中，请检查牌序和补牌时间')
            slot = p['hand'].index(ids[key])
            cmds.append((team,slot,*w.e.S.L.centre(x,y,seat)))
            labels.append(dict(t=tick, key=key, side=seat^team, cost=p['hand_costs'][slot],
                               tap=[x,y], skill=False))
        for event,receipt in zip(labels,battle.step(cmds,1),strict=True):
            cid, err, at, px, py = receipt
            if err or at != tick+start or cid != ids[event['key']]:
                raise ValueError(f'第 {tick} 刻出牌未通过引擎复核，请核对费用和落点')
            event['at'] = [tile(px),tile(32*w.e.TILE-py if seat else py)]
            events.append(event)
    else:
        raise ValueError('回放未能完整结算')
    actual = [initial[0]-sum(f['hp'][:3]), initial[1]-sum(f['hp'][3:]),
              sum(a['cost'] for a in events if not a['side'])]
    if len(events) != len(red)+len(blue):
        raise ValueError('对局提前结束，部分出牌没有执行')
    return dict(frames=frames, events=events, hits=hits, ended=s['game_over'],
                actual=actual, clear=clear if clear is not None else tick, **ranks)
