"""Replay frozen decisions and extend each defence until the last incoming shot resolves."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / "output/hog_engine/hog26_specialist_battle_replay_1228"
DEST = B.parent / "null_royale_1228/audit"
sys.path.insert(0, str(B))
sys.path.insert(0, str(ROOT))
import collect_battle as archived

S = archived.S


def simulate(seat, recipe, threat_cell=8, tracks=None, until=0, placements=None):
    game = S.Match(archived.record['seed'], seat, 'royal-giant', shuffle=False,
                   forms=True, deck=archived.enemy)
    order = [archived.record['decision']['hand'] + ['ice-spirit', *archived.tail], archived.enemy]
    archived.tempo.reset(game, [[game.by_slug[c] for c in deck] for deck in order])
    state = game.state
    tower_hp = state['players'][seat]['tower_hp']
    enemy_hp = sum(state['players'][1-seat]['tower_hp'])
    frames, launches, events = [], [], []
    previous = sum(tower_hp)
    dead = None
    while state['tick'] < 1400:
        t = state['tick']
        if seat == 0:
            frames.append(archived.frame(game, state))
            if tracks is not None:
                tracks.append(dict(
                    tick=t,
                    facing={str(e[0]):e[17] for e in state['entities'] if e[4]<0 and e[7]>0},
                    shots=[game.names[p[7]] if p[7]>=0 else 'tower' for p in state['projectiles']]))
        hp = sum(state['players'][seat]['tower_hp'])
        if hp != previous:
            events.append([t, previous-hp])
        previous = hp
        if t > 91 and not any(e[1] != seat and e[4] < 0 and e[7] > 0 for e in state['entities']):
            if dead is None:
                dead = t
            if t>=until and not any(x[0] != seat for x in state['projectiles']):
                break
        cmd = None
        if t == 90:
            cmd = 1-seat, 0, *S.L.centre(threat_cell, 14, 1-seat)
        elif t in recipe:
            act = recipe[t]
            key = S.ORDER[((act-1) % 48)//6]
            slot = state['players'][seat]['hand'].index(game.by_slug[key])
            cmd = seat, slot, *game.point(act, seat, state)
        state = game.advance(state, [cmd] if cmd else [], 1)
        if cmd:
            assert game.log[-1]['tick'] == t
            if placements is not None:
                x,y = game.log[-1]['xy']
                placements.append(dict(tick=t,side=int(cmd[0]!=seat),key=game.log[-1]['card'],
                                       action=recipe.get(t),cost={90:6,100:3,120:4}[t],
                                       x=archived.xyz(x),y=archived.xyz(y if not seat else 32*S.L.TILE-y)))
            if t > 90:
                assert game.log[-1]['card'] == key
                launches.append([t, act])
    else:
        raise AssertionError("Reached test cap with unresolved attack")
    outcome = dict(plays=launches, hits=events, loss=sum(tower_hp)-previous, death=dead, end=t)
    if placements is not None:
        outcome['enemy_tower_loss']=enemy_hp-sum(state['players'][1-seat]['tower_hp'])
    return frames, outcome


def lane_comparisons():
    """Fix the cannon and move only the Musketeer one cell horizontally."""
    traces, results = {}, {}
    for cell in (3, 8, 14):
        for gun in (19, 20, 22, 23):
            for musk in (8, 11):
                name = f'lane-{cell}-{gun}-{musk}'
                recipe = {100: gun, 120: musk}
                tracks, plays, reversed_plays = [], [], []
                frames, first = simulate(0, recipe, cell, tracks, placements=plays)
                _, second = simulate(1, recipe, cell, placements=reversed_plays)
                assert first == second and plays == reversed_plays, name
                assert [p['key'] for p in plays] == ['royal-giant','cannon','musketeer']
                assert [p['x'] for p in plays] == [cell+.5,8.5 if gun<22 else 9.5,8.5 if musk==8 else 9.5]
                assert [p['y'] for p in plays] == [17.5,10.5 if gun in (19,22) else 9.5,7.5]
                for f,track in zip(frames,tracks,strict=True):
                    assert f['tick']==track['tick']
                    for key in ('hand','costs','enemyElixir','kings'):
                        del f[key]
                    for u in f['units']:
                        u['facing']=track['facing'][str(u['id'])]
                        del u['box'],u['radius']
                    for shot,source in zip(f['shots'],track['shots'],strict=True):
                        shot.append(source)
                tower=2 if cell==14 else 1
                assert first['loss']==frames[0]['hp'][tower]-frames[-1]['hp'][tower]
                target_ids={s[5] for f in frames for s in f['shots'] if s[6]=='musketeer'}
                rg=frames[1]['units'][0]['id']
                assert first['enemy_tower_loss']==sum(frames[0]['hp'][3:])-sum(frames[-1]['hp'][3:])
                first.update(musketeer_targets_rg=rg in target_ids,
                             placements=plays, paired=True)
                traces[name]=dict(frames=frames,plays=plays,tower=tower,outcome=first)
                results[name]=first
    for filename, obj in [('lanes.json',traces), ('lane-results.json',results)]:
        path=DEST/filename
        if '--check' in sys.argv:
            # Object order can change when a field moves into the paired-seat checks.
            assert json.loads(path.read_bytes())==obj, filename
        else:
            path.write_text(json.dumps(obj,separators=(',',':')),encoding='utf8')
    return results


def verify_scenario(battle, record, matrix, weights, digest, units):
    assert archived.weights.resolve() == weights.resolve()
    assert archived.digest() == digest == battle['archive'] == record['archive_sha256']
    assert matrix['archive_sha256_before'] == matrix['archive_sha256_after'] == digest
    assert record['engine'] == battle['engine'] == S.L.VERSION
    assert (battle['model'],battle['moves'],battle['tickMs']) == ('warmup',98,50)
    assert archived.record == record
    ref = next(x for x in matrix['threats'] if x['threat_card']=='royal-giant' and x['position_cell']==[8,14])
    assert ref['own_hand'] == record['decision']['hand']
    assert ref['own_elixir_milli'] == record['decision']['elixir']
    assert ref['top_actions'][0]['action'] == record['selected_action']
    checks = {}
    for mode, stored in battle['runs'].items():
        data, a = archived.run(mode, 0, save=True)
        _, b = archived.run(mode, 1)
        assert a == dict(b, seat=0) and [a,b] == stored['seats']
        for key in data:
            assert data[key] == stored[key], (mode,key)
        checks[mode] = dict(frames=len(data['frames']), end=a['end'], cost=a['cost'], loss=a['loss'])
    actions = battle['runs']['auto']['decisions'][0]['top']
    for a,b in zip(actions, record['decision']['top_actions'], strict=True):
        assert a['action']==b['action'] and abs(a['prob']-b['probability']) < 2e-6
    original = battle['runs']['single']['frames']
    for x in record['snapshots']:
        y = original[x['tick']-90]
        assert x['players'][0]['tower_hp'] == y['hp'][:3] and x['players'][1]['tower_hp'] == y['hp'][3:]
        assert x['players'][0]['hand'] == y['hand'] and x['players'][0]['elixir'] == y['elixir']
        for old,new in zip(x['entities'],y['units'],strict=True):
            assert [old['id'],old['card'],old['hp']] == [new['id'],new['key'],new['hp']]
            # The old coordinate origin is the first tile centre for every entity.
            assert all(abs(old[axis]+0.5-new[axis]) < 1e-6 for axis in ('x','y'))
    recipes = {'single': {100:19}, 'back': {100:20}, 'frontPair': {100:19,120:8}, 'pair': {100:20,120:8}}
    comparisons = {}
    more = {}
    motion = {}
    for cell in (3,8,14):
        group = {}
        mirrored = {'rightFront': {100:22,120:11}, 'rightBack': {100:23,120:11}}
        for mode, recipe in (recipes | mirrored).items():
            tracks = [] if cell == 8 and mode in recipes else None
            frames, left = simulate(0, recipe, cell, tracks)
            _, right = simulate(1, recipe, cell)
            assert left == right, (cell, mode, left, right)
            if cell==8 and mode in recipes:
                motion['rearPair' if mode=='pair' else mode] = tracks
                if mode in ('single','back'):
                    assert frames[:len(original)] == battle['runs'][mode]['frames']
                elif mode=='pair':
                    assert frames == battle['runs']['pair']['frames'][:len(frames)]
                more[mode] = frames
            group[mode] = left
        comparisons[str(cell)] = group
    for key in ('auto','pair'):
        source = battle['runs'][key]
        recipe = {p['tick']:p['action'] for p in source['plays'] if not p['side']}
        motion[key] = []
        frames, _ = simulate(0, recipe, 8, motion[key], source['frames'][-1]['tick'])
        assert frames == source['frames']
    motion_path = DEST/'motion.json'
    motion_data = json.dumps(motion, separators=(',',':'))
    if '--check' in sys.argv:
        assert motion_path.read_text('utf8') == motion_data
    else:
        motion_path.write_text(motion_data,encoding='utf8')
    lanes = lane_comparisons()
    for cell,group in comparisons.items():
        for mode in ('frontPair','pair','rightFront','rightBack'):
            (_,gun),(_,musk)=group[mode]['plays']
            lane=lanes[f'lane-{cell}-{gun}-{musk}']
            assert all(lane[key]==value for key,value in group[mode].items())
    assert archived.digest() == digest
    result = dict(seed=record['seed'], matrix_seed=ref['seed'], matched_samples=len(record['snapshots']),
                  paired_replays=checks, first_choice=actions, extended_by_enemy_cell=comparisons,
                  sim_tile_y=14, same_hand_and_queue=True, seats=[0,1])
    out = DEST/'extended.json'
    raw = json.dumps(more, separators=(',',':'))
    if '--check' in sys.argv:
        assert out.read_text('utf8') == raw
    else:
        out.write_text(raw, encoding='utf8')
    return result

