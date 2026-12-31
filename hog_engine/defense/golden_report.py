"""Offline atlas and a matched, explicitly non-promotional pilot check."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
import json
from pathlib import Path

from . import audit, data, fit, policy, rank, waves as w

CHECK = ('hog-rider','royal-hogs','giant','royal-giant','balloon','goblin-barrel',
         'goblin-drill','x-bow')


def row(wave, public, plan, results, overflow):
    return dict(seed=wave[0], enemy=wave[3][-1][1], point=list(wave[3][-1][3:]), hand=public.hand,
                next=public.next_card, mana=public.mana, tick=public.tick,
                setup=wave[3][:-1], plan=plan, cost=results[0][2], overflow=list(overflow),
                loss=[v[0] for v in results], clear=[v[8] for v in results],
                counter=[v[5] for v in results], hp=[v[3] for v in results])


def training_row(group):
    def at(idx):
        plan, results = group['actions'][idx]
        return row(group['wave'],data.public(group),plan,results,group['overflow_milli'][idx])

    best = at(group['best'])
    # Show what can be saved on this very deal, keeping both towers' losses
    # bounded independently. This diagnostic does not alter the training label.
    alternatives = [(r[0][2], -min(v[5] for v in r), i)
                    for i, (_,r) in enumerate(group['actions'])
                    if r[0][2]<best['cost'] and all(v[0]<=limit for v,limit in zip(r,best['loss'],strict=True))]
    if alternatives:
        best['cheaper'] = at(min(alternatives)[-1])
    return best


def probes(blocks):
    start = blocks*10
    if not 1<=blocks<=4:
        raise ValueError('试训抽查需留出至少 12 种未拟合的训练起手')
    return [wave for key in CHECK
            for wave in w.singles((key,'base'),'train')[start:start+12]]


@lru_cache(1)
def weights(path):
    return rank.load(path)[0]


def trial(task):
    wave, path = task
    cases = w.pair(wave,())
    result = {}
    for name, model in [('pilot',weights(path)), ('control',None)]:
        choice = policy.respond(cases,model,8)
        overflow = []
        for c, outcome in zip(cases,choice.results,strict=True):
            if c.play(choice.plan)!=outcome or audit.replay(wave,choice.plan,c.seat,isolated=True)[:9]!=outcome[:9]:
                raise ValueError(('逐刻复算结果不同',wave.seed,c.seat))
            overflow.append(c.overflow_milli)
        result[name] = row(wave,cases[0].public,choice.plan,choice.results,overflow)
    return result


def summary(items):
    n = len(items)
    return dict(pairs=n, zero=sum(not any(v['loss']) for v in items),
                mean_loss=sum(sum(v['loss']) for v in items)/(2*n),
                mean_cost=sum(v['cost'] for v in items)/n,
                mean_overflow=[sum(sum(pair[i] for pair in v['overflow']) for v in items)/(2000*n)
                               for i in range(2)])


def check(out,blocks,workers):
    path = out/f'pilot-1-{blocks}.npz'
    digest = data.sha(path)
    meta = data.read(out/f'pilot-1-{blocks}-fit.json')
    if meta['blocks']!=blocks or meta['sha256']!=digest or meta['stage']!=1:
        raise ValueError('试训模型与拟合记录不匹配')
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(trial, [(s,path) for s in probes(blocks)]))
    if data.sha(path)!=digest:
        raise ValueError('抽查期间权重已变化')
    totals = {key:summary([r[key] for r in rows]) for key in ('pilot','control')}
    def damage(r):
        return max(r['loss']),sum(r['loss'])
    diffs = [(damage(r['pilot']),damage(r['control'])) for r in rows]
    totals.update(safer=sum(a<b for a,b in diffs), leakier=sum(a>b for a,b in diffs))
    data.write(out/'pilot-check.json',dict(sha256=digest, budget=8, totals=totals, rows=rows))
    print(totals,flush=True)


def export(out, blocks):
    source = data.read(out/'single-source.json')
    manifest = data.read(out/'placement-manifest.json',source['id'])
    if manifest['cards']!=w.placement_manifest():
        raise ValueError('黄金落点清单不同')
    cards = {}
    for k,f in w.e.VARIANTS:
        card = cards.setdefault(k,dict(manifest['cards'][k],name=w.CAT[k]['name_zh'], forms={}))
        card['forms'][f] = []
    collected = []
    for path, tag in fit.sources(out,1,blocks):
        for group in data.read(path,tag)['groups']:
            k,f = group['wave'][3][-1][1:3]
            item = training_row(group)
            collected.append(item)
            cards[k]['forms'][f].append(item)
    for k,f in w.e.VARIANTS:
        rows = cards[k]['forms'][f]
        expected = w.singles((k,f),'train')[:blocks*10]
        if [(v['seed'],tuple(v['hand']),tuple(v['point'])) for v in rows] != [
                (s.seed,s.blue[:4],s.red[-1][3:]) for s in expected]:
            raise ValueError(('卡牌、起手或落点不符',k,f))
    results = out/'pilot-check.json'
    probe = data.read(results) if results.exists() else None
    if probe and probe['sha256']!=data.sha(out/f'pilot-1-{blocks}.npz'):
        raise ValueError('试训抽查与当前权重不同')
    doc = dict(cards=cards, deck=[cards[k]['name'] for k in w.ORDER], fees=w.COST,
               stats=summary(collected),source=manifest['source'],budget=source['budget'],probe=probe)
    template = Path(__file__).with_name('golden_report.html').read_text(encoding='utf8')
    payload = json.dumps(doc,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<',r'\u003c')
    dest = out/'黄金落点与解牌.html'
    dest.write_text(template.replace('__DATA__',payload),encoding='utf8')
    print(dest, doc['stats'])


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=w.OUT.parent/'hog26_defense_golden_1229')
    parser.add_argument('--blocks', type=int, choices=range(1,7), default=2)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--jobs', type=int, default=6)
    args = parser.parse_args()
    if args.check:
        check(args.out,args.blocks,args.jobs)
    export(args.out,args.blocks)
