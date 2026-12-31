"""Choose a demonstration per enemy form without changing held-out evaluation."""
import argparse
from collections import Counter
from pathlib import Path

from . import audit, data, evaluate, policy, transition, waves as w


def priority(pair, wait, seed):
    score = w.score(pair)
    return (*score[:2], not all(r.healthy and r.counter for r in pair),
            *score[2:], -min(r.loss for r in wait), seed)


def recipe(wave, plan, expected, source, options, net):
    cases = w.pair(wave, ())
    original = policy.respond(cases, net, 8)
    results = tuple(c.play(plan) for c in cases)
    wait = tuple(c.play(()) for c in cases)
    push = policy.reinforce(cases, plan, results)
    pair = tuple(audit.replay(wave, plan, s, push, isolated=True) for s in (0,1))
    for old,actual,branch in zip(expected,pair,results,strict=True):
        if (tuple(old[:9]) != actual[:9] or branch[:9] != actual[:9]
                or branch.defenders != actual.defenders):
            raise ValueError(('示范解法与训练或验收记录不一致',wave.seed))
    reply = transition.challenge(wave,plan,push) if push and push['accept'] else None
    p = cases[0].public
    row = dict(wave=wave, plans=dict(trained=plan,standard=original.plan,wait=()),
               pair=dict(trained=pair,standard=original.results,wait=wait), push=push,
               turns=[dict(tick=p.tick,hand=p.hand,mana=p.mana,plan=plan,options=options)])
    return dict(row=row,detail=dict(wider=None,reply=reply),source=source)


def candidates(training, test):
    for tag,path,items,_ in training:
        for g,wave in zip(data.read(path,tag)['groups'],items,strict=True):
            if data.tuples(g['wave']) != wave:
                raise ValueError('训练起手与脚本不匹配')
            actions = g['actions']
            wait = [w.Outcome(*r,()) for r in actions[0][1]]
            for plan, outcomes in actions:
                pair = [w.Outcome(*r,()) for r in outcomes]
                yield (priority(pair,wait,wave.seed),wave,data.tuples(plan),pair,'train',len(actions))
    for row in evaluate.results([test]):
        wave = w.Wave(*data.tuples(row['wave']))
        pair = row['pair']['trained']
        yield (priority(pair,row['pair']['wait'],wave.seed),wave,
               data.tuples(row['plans']['trained']),pair,'test',row['turns'][0]['options'])


def shard(job):
    tag,path,training,test,checkpoint = job
    if path.exists():
        example = data.read(path,tag)
    else:
        lines = list(candidates(training,test))
        if len({frozenset(v[1].blue[:4]) for v in lines}) != 70:
            raise ValueError('单牌示范需要覆盖全部 70 种起手')
        best = min(lines,key=lambda v:v[0])
        example = recipe(*best[1:],evaluate.model(checkpoint))
        data.write(path,dict(example,id=tag))
    pair = example['row']['pair']['trained']
    return Counter(forms=1,training=int(example['source']=='train'),zero=int(all(r[0]==0 for r in pair)),
                   complete=int(all(not r[0] and r[4] and r[5] for r in pair)))


def jobs(out):
    info = data.read(out/'single-source.json')
    source = data.read(out/'single-fit.json')
    train = list(data.jobs(out/'singles',info['budget']))
    test = list(audit.tasks(out,1,8))
    if (source['sha256']!=data.sha(out/'single.npz') or info['id']!=train[0][0]
            or data.read(out/'stage-1-audit.json')['id']!=test[0][0]):
        raise ValueError('单牌模型或验收来源不符')
    tag = data.signature(Path(__file__),Path(transition.__file__))+test[0][0]+source['source']
    for i,variant in enumerate(w.e.VARIANTS):
        path = out/'examples'/('-'.join(variant)+'.json.gz')
        yield tag,path,train[i::len(test)],test[i],out/'single.npz'


def load(out):
    if not (out/'examples.json').is_file():
        return {}
    results = {}
    work = list(jobs(out))
    manifest = data.read(out/'examples.json',work[0][0])
    for variant,(tag,path,*_) in zip(w.e.VARIANTS,work,strict=True):
        if manifest['files'][path.name]!=data.sha(path):
            raise ValueError('示范记录已变化')
        example = data.read(path,tag)
        row = example['row']
        row['pair'] = {k:tuple(w.Outcome(*data.tuples(o)) for o in pair)
                       for k,pair in row['pair'].items()}
        if tuple(row['wave'][3][-1][1:3])!=variant:
            raise ValueError('示范卡牌与索引不一致')
        results[row['wave'][0]] = example
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=w.OUT)
    parser.add_argument('--jobs',type=int,default=3)
    args = parser.parse_args()
    work = list(jobs(args.out))
    counts = data.produce(work,args.jobs,args.out/'examples-progress.json',shard)
    data.write(args.out/'examples.json',dict(id=work[0][0],counts=counts,
               files={path.name:data.sha(path) for _,path,*_ in work}))
