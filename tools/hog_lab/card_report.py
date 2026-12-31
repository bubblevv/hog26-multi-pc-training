"""Export the two audited single-card galleries as one offline review table."""
import json
from collections import defaultdict
from pathlib import Path

from hog_engine.defense import data, evaluate, waves as w
from . import drills

FORMS = {'base': '', 'ev1': '觉醒', 'hero': '精英'}
REPLAY = 'http://127.0.0.1:8767/defense.html'


def own(index):
    return w.CAT[w.ORDER[index]]['name_zh']


def held_stats(samples, variants, expected=None):
    groups = defaultdict(list)
    for s in samples:
        if s['stage'] == 1:
            groups[tuple(s['wave'][3][-1][1:3])].append(s)
    result = {}
    for variant in variants:
        rows = groups[variant]
        reference = expected[variant] if expected is not None else evaluate.held_out(variant)
        if sorted(data.tuples(r['wave']) for r in rows) != sorted(reference):
            raise ValueError(f'{variant} 的留出场景缺失、重复或发生变化')
        worst = max(rows, key=lambda r:r['loss'])
        result[variant] = dict(zero=sum(not r['loss'] for r in rows),
                               complete=sum(r['complete'] for r in rows),
                               worst=worst['wave'][0] if worst['loss'] else None)
    return result


def delay_seat(pair, delays):
    for losses in delays:
        if losses:
            for seat,(loss,actual) in enumerate(zip(losses,pair,strict=True)):
                if loss > actual.loss:
                    return seat
    return None


def deal(wave):
    seed, blue, mana, red = wave
    _, key, form, _, _ = red[-1]
    return dict(
        title=FORMS[form]+w.CAT[key]['name_zh'], form=form, key=key, seed=seed,
        hand=[own(i) for i in blue[:4]], draw=own(blue[4]), mana=mana/1000,
        attack=[f"{t/20:.2f} 秒 {FORMS[f]}{w.CAT[k]['name_zh']} ({x}, {y})" for t,k,f,x,y in red])


def solution(plan, pair):
    return dict(
        defence=[f'{t/20:.2f} 秒 {own(i)} ({x}, {y})' for t,i,x,y in plan] or ['留费，不出牌'],
        cost=pair[0].cost, loss=[r.loss for r in pair], hp=[r.hp for r in pair],
        counter=[r.counter for r in pair], healthy=[r.healthy for r in pair],
        clear=[f'{r.clear/20:.2f}' for r in pair], balance=[r.mana/1000 for r in pair],
        guards=[[f'{own(i)} {hp}/{cap}' for i,hp,cap,*_ in r.defenders] for r in pair])


def held_game(row, review):
    """Keep diagnostics on the original deal and out of the official score."""
    pair = row['pair']['trained']
    game = dict(deal(row['wave']), **solution(row['plans']['trained'],pair),
                seat=int(pair[1].loss > pair[0].loss), wider=None, improved=False)
    if not review:
        return game
    if review['seed'] != game['seed'] or list(review['loss']) != game['loss']:
        raise ValueError('补搜的种子或原始塔损与验收不一致')
    wide = review['wider']
    if wide:
        after = tuple(w.Outcome(*r) for r in wide['pair'])
        if len(after)!=2 or list(wide['loss']) != [r.loss for r in after]:
            raise ValueError('补搜的两席塔损与重放不一致')
        game['wider'] = dict(solution(wide['plan'], after), count=wide['count'])
        game['improved'] = w.score(after)[:2] < w.score(pair)[:2]
    return game


def held_games():
    groups = defaultdict(list)
    for stage,row,review,_ in drills.library().values():
        if stage==1:
            game = held_game(row,review)
            groups[game['key']+':'+game['form']].append(game)
    for group in groups.values():
        group.sort(key=lambda g:max(g['loss']), reverse=True)
    return groups


def entry(sample, pair):
    seed = sample['wave'][0]
    scope = 'all' if sample['demo'] else '1'
    return dict(deal(sample['wave']), **solution(sample['plan'],pair),
                url=f'{REPLAY}?best={scope}&seed={seed}', scope=scope, source=sample['demo'],
                delay=sample['delay'], revised=sample['revised'], robust=sample['robust'],
                complete=sample['complete'])


def collect():
    samples = drills.index(None, {'examples':True})
    demos, matches = drills.demonstrations(), drills.library()
    # Archived rows were validated against the original taps, independent of
    # the new training generator which now assigns other cells to those seeds.
    expected = defaultdict(list)
    for stage,row,_,_ in matches.values():
        if stage == 1:
            expected[tuple(row['wave'][3][-1][1:3])].append(data.tuples(row['wave']))
    stats = held_stats(samples,w.e.VARIANTS,expected)
    rows = []
    seen = set()
    for s in samples:
        if not (s['demo'] or s['best']):
            continue
        seed = s['wave'][0]
        if s['demo']:
            row,detail = demos[seed]['row'],demos[seed]['detail']
        else:
            _,row,detail,_ = matches[seed]
        pair = row['pair']['trained']
        item = entry(s,pair)
        variant = (item['key'],item['form'])
        seen.add((item['scope'],variant))
        held = stats[variant]
        item['held'] = held
        if held['worst']:
            losses = matches[held['worst']][1]['pair']['trained']
            seat = int(losses[1].loss > losses[0].loss)
            item['worstUrl'] = f"{REPLAY}?seed={held['worst']}&seat={seat}"
            item['worstLoss'] = losses[seat].loss
        if s['sensitive']:
            tick = item['delay']['first']
            seat = delay_seat(pair,detail['delays'])
            item['lateUrl'] = f"{item['url']}&method=late&delay={tick}&seat={seat}"
        item['wait'] = [r.loss for r in row['pair']['wait']]
        rows.append(item)
    expected = {(scope,v) for scope in ('all','1') for v in w.e.VARIANTS}
    if seen != expected or len(rows) != len(expected):
        raise ValueError('示范或验收精选有缺失或重复的形态')
    return rows


def export():
    rows = collect()
    groups = held_games()
    template = Path(__file__).with_suffix('.html').read_text(encoding='utf-8')
    def encode(value):
        return json.dumps(value,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    body = template.replace('<!--DATA-->',encode(rows)).replace('<!--GAMES-->',encode(groups))
    path = w.OUT/'速猪单卡防守总表.html'
    path.write_text(body,encoding='utf-8')
    print(path, len(rows), '条精选，', sum(map(len,groups.values())), '组留出起手')


if __name__ == '__main__':
    export()
