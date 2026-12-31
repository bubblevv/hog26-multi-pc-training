"""Reconcile training provenance, held-out pairs and post-evaluation counterfactuals."""
import argparse
import hashlib
from pathlib import Path
import random

from . import audit, combos, data, evaluate, fit, positions, rank, review, waves as w


def label_check(item, stage):
    """Independently replay the best label of one training decision, in both seats."""
    wave = w.Wave(*data.tuples(item['wave']))
    public = data.public(item)
    if public.seen != wave.red or (stage==1 and public.played):
        raise ValueError('训练记录中的出牌与当前波次不一致')
    if w.Battle(wave, public.played, 0).public != public:
        raise ValueError('重新发牌后可见的手牌、费用或场面不同')
    moves, pair = item['actions'][item['best']]
    w.validate(public, moves)
    if len(pair)!=2:
        raise ValueError('训练标签需要换边验证')
    plan = public.played + data.tuples(moves)
    for seat, stored in enumerate(pair):
        actual = audit.replay(wave, plan, seat, isolated=stage==1)
        if actual[:9]!=tuple(stored[:9]) or (moves and moves[-1][0]>=actual.clear):
            raise ValueError(('逐刻重放与训练标签不符',wave.seed,seat,plan,actual,stored))
    return len(pair)


def verify_shard(task):
    from collections import Counter
    tag, dest, source_id, src, stage = task
    digest = data.sha(src)
    if dest.exists():
        result = data.read(dest, tag)
        if result['source'] != digest:
            raise ValueError('复核完成后训练分片发生变动')
    else:
        groups = data.read(src, source_id)['groups']
        seats = sum(label_check(item, stage) for item in groups)
        result = dict(id=tag, source=digest, decisions=len(groups), seats=seats)
        data.write(dest, result)
    return Counter(decisions=result['decisions'], seats=result['seats'])


def label_jobs(out, stage):
    version = data.sha(Path(__file__))+data.sha(Path(audit.__file__))
    for path, tag in fit.sources(out, stage, 6):
        yield tag+'-'+version, out/f'labels-{stage}'/path.name, tag, path, stage


def objectives(rows, name):
    pairs = [r[name] for r in rows]
    flags = [(not any(r.loss for r in pair), all(r.healthy for r in pair),
              all(r.counter for r in pair)) for pair in pairs]
    return dict(n=len(pairs),zero=sum(a for a,b,c in flags),healthy=sum(b for a,b,c in flags),
                counter=sum(c for a,b,c in flags),all_three=sum(map(all, flags)))


def intercepts(rows):
    replies = [r['reply'] for r in rows if r['reply']]
    both = leak = miss = 0
    for reply in replies:
        delta = [(b[0]-a[0],b[1]-a[1]) for a,b in zip(reply['hold'],reply['hog'],strict=True)]
        safe = all(a<=0 and b>0 for a,b in delta)
        if len(delta)!=2 or safe!=reply['safe']:
            raise ValueError('拦截后两席塔损或伤害增量不符')
        both += safe
        leak += any(a>0 for a,b in delta)
        miss += any(b<=0 for a,b in delta)
    return dict(supported=sum(r['supported'] for r in rows),matched=len(replies),
                both_gain_safely=both,less_or_equal_output=miss,leak=leak)


def check_commitments(row, stage):
    times = [a[0]+w.DELAY for a in row['wave'][3]]
    if stage==1:
        times = times[-1:]
    moves = []
    for turn, t, end in zip(row['turns'],times,times[1:]+[6201],strict=True):
        if turn['tick']!=t or any(m[0]<t for m in turn['plan']):
            raise ValueError('在敌牌亮出前做了新决策')
        moves.extend(m for m in turn['plan'] if m[0]<end)
    if data.tuples(moves)!=data.tuples(row['plans']['trained']):
        raise ValueError('复盘改动了亮牌前已执行的步骤')


def digest(sources, seed):
    paths = list(sources)
    random.Random(seed).shuffle(paths)
    result = hashlib.sha256()
    for path, _ in paths:
        result.update(bytes.fromhex(data.sha(path)))
    return result.hexdigest()


def provenance(out, stage):
    stem = 'single' if stage==1 else 'combo'
    checkpoint = out/(stem+'.npz')
    _, model = rank.load(checkpoint)
    summary = data.read(out/(stem+'-fit.json'))
    if (model['stage']!=stage or model['blocks']!=6 or data.sha(checkpoint)!=summary['sha256']
            or any(model[k]!=summary[k] for k in model.keys()-{'version','deck'})
            or model['train_version']!=data.sha(Path(fit.__file__))):
        raise ValueError('存档、拟合摘要或训练源码不符')
    sources = fit.sources(out, stage, 6)
    source = digest(sources, model['seed'])
    if stage==2:
        old = fit.sources(out, 1, 6)
        random.Random(model['seed']).shuffle(old)
        oldtag = digest(old[:max(1,model['counts']['learn']//27)], model['seed'])
        source = hashlib.sha256((source+oldtag).encode()).hexdigest()
        if model['base']!=data.sha(out/'single.npz'):
            raise ValueError('组合与单牌权重不配套')
    if source != model['source']:
        raise ValueError('拟合时与复核时训练分片不一致')
    groups = options = 0
    training = set()
    for path, tag in sources:
        for item in data.read(path,tag)['groups']:
            training.add(item['wave'][0])
            if item['wave'][0]%100 >= 60:
                raise ValueError('训练集混入留出样本')
            groups += 1
            options += len(item['actions'])
    if (groups != model['counts']['learn']+model['counts']['dev']
            or options!=model['counts']['options']):
        raise ValueError('样本和标签计数不一致')
    return training, summary


def stage_report(out, stage, budget):
    training, fit_summary = provenance(out, stage)
    jobs = list(audit.tasks(out, stage, budget))
    summary = data.read(out/f'stage-{stage}-audit.json',jobs[0][0])
    rows = list(evaluate.results(jobs))
    seeds = [r['wave'][0] for r in rows]
    expected = [s.seed for job in jobs for s in job[-1]]
    if seeds!=expected or training.intersection(seeds) or len(set(seeds))!=len(seeds):
        raise ValueError('测试种子缺失、重复或参与拟合')
    for row in rows:
        check_commitments(row,stage)
    pairs = [r['pair'] for r in rows]
    if (summary['overall']!=evaluate.summary(rows) or len(rows)!=summary['checks']['pairs']
            or summary['policy']!=fit_summary['sha256']):
        raise ValueError('复核摘要与逐场记录不符')
    groups = dict(overall=pairs,attacks=[p for p in pairs if any(r.loss for r in p['wait'])])
    if stage==2:
        limit = len(combos.PROGRAMS)*10
        groups.update(known=pairs[:limit],novel=pairs[limit:])
    scores = {label:{key:objectives(group,key) for key in pairs[0]} for label,group in groups.items()}
    diffs = []
    for seed,pair in zip(seeds,pairs):
        a,b = (w.score(pair[k])[:2] for k in ('trained','control'))
        if a!=b:
            diffs.append(dict(seed=seed,trained=a,control=b,safer=a<b))
    result = dict(id=summary['id'],scenarios=len(training),scores=scores,differences=diffs,
                  changes=dict(safer=sum(d['safer'] for d in diffs),leakier=sum(not d['safer'] for d in diffs)))
    details = out/f'stage-{stage}-review.json'
    if details.is_file():
        extra = []
        for tag,path,_,src,_ in review.tasks(out,stage,budget):
            doc = data.read(path,tag)
            if doc['source']!=data.sha(src):
                raise ValueError('扩搜与原始评测不匹配')
            extra.extend(doc['rows'])
        if [r['seed'] for r in extra]!=seeds:
            raise ValueError('扩搜有起手遗漏')
        result['intercepts'] = intercepts(extra)
        result['rescued'] = [r['seed'] for r in extra if r['wider'] and not any(r['wider']['loss'])]
        result['regressions_rescued'] = [d['seed'] for d in diffs if not d['safer'] and
                                         d['seed'] in result['rescued']]
    if stage==1 and (out/'positions.json').is_file():
        same_deal = positions.report(list(positions.tasks(out,budget)))
        if data.read(out/'positions.json')!=same_deal:
            raise ValueError('同起手变位摘要不符')
        result['positions'] = same_deal
    data.write(out/f'stage-{stage}-verified.json',result)
    return result


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=w.OUT)
    parser.add_argument('--stage',type=int,choices=(1,2),required=True)
    parser.add_argument('--budget',type=int,default=8)
    parser.add_argument('--labels',action='store_true', help='逐刻复核每个已生成分片的最优标签')
    parser.add_argument('--jobs',type=int,default=3)
    args = parser.parse_args()
    if args.labels:
        work = list(label_jobs(args.out,args.stage))
        ready = [job for job in work if job[3].is_file()]
        if not ready:
            parser.error('尚无可复核的训练分片')
        totals = data.produce(ready,args.jobs,args.out/f'labels-{args.stage}-progress.json',verify_shard)
        print('Label checks',totals,'shards',len(ready),'of',len(work))
    else:
        info = stage_report(args.out,args.stage,args.budget)
        print('Verified',info['scenarios'],info['scores']['overall'],info['changes'],info.get('intercepts'))
