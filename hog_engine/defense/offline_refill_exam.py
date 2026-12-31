"""Independently reconstruct every preview and audit the old and new PC openings."""
from collections import Counter
from functools import lru_cache
from itertools import product
from pathlib import Path
import random

from . import data, offline_collect as pc, offline_exam as exam, offline_next_wave as nxt
from . import offline_options as op, offline_policy as policy, offline_refit as refit
from . import offline_refills as player, offline_review as review, waves as w
from .offline_review import check

OUT = player.OUT
FRESH = 1969000000
TASKS = tuple(product(op.TOPICS,range(70),pc.SIDES))


def stamp():
    return data.signature(Path(__file__),*(Path(m.__file__) for m in
        (pc,exam,nxt,op,policy,refit,player,review)),player.OLD,OUT/'policy.json')


@lru_cache(maxsize=1)
def models():
    return data.read(OUT/'policy.json',player.stamp())['model'],data.read(player.OLD)['model']


def deals(task):
    topic,i,side = task
    changed = models()[0].get(topic,({},{}))
    for d in exam.deals(topic,i,side):
        yield d
        if any(policy.opening_key(d.blue[:4],d.blue[4]) in lane for lane in changed):
            seed = d.seed-exam.BASE+FRESH
            head = list(d.blue[:4])
            random.Random(seed//100).shuffle(head)
            if tuple(head)==d.blue[:4]:
                head.reverse()
            yield d._replace(seed=seed,blue=tuple(head)+d.blue[4:])


def trial(task):
    model,old = models()
    rows = []
    for d in deals(task):
        seats = []
        for c in w.pair(d,()):
            base = policy.respond(old,c.public)
            active = player.respond(model,old,c.public)
            a = exam.execute(c,base)
            b = a if active==base else exam.execute(c,active)
            seats.append((a,b))
        results = []
        for u,v in zip(*seats,strict=True):
            check(all(u[k]==v[k] for k in ('views','plan','cost')),'换边动作或观察不一致')
            results.append(dict(u,loss=[u['loss'],v['loss']]))
        rows.append(dict(wave=d,results=results))
    return rows


def audit(d,r,model,old):
    v = w.Public(w.DELAY,w.DELAY,d.blue[:4],d.blue[4],policy.RESPONSE_MANA,d.red,(),(),())
    step = player.respond(model,old,v)
    moves = data.tuples(r['plan'])
    times = []
    spent = cursor = 0
    last = 20
    for obs in (*data.tuples(r['views']),None):
        check(step is not None and step.actions==moves[cursor:cursor+len(step.actions)],
              '观察不能重建动作')
        for t,k,x,y in step.actions:
            check(t>last and 0<=x<18 and 0<=y<32,'时间或落点无效')
            pos = d.blue.index(k)
            check(pos<4 or pos-4<len(times) and times[pos-4]<=t,'提前使用未回手卡')
            times.append(max(t+1, times[-1]+20 if times else 0))
            spent += w.COST[k]
            check(spent*1000<=d.mana+t*1000//56,'负费')
            last = t
            cursor += 1
        if obs is None:
            check(cursor==len(moves) and step.observe_at is None and spent==r['cost'],
                  '存在未记动作或观察')
            break
        tick,hand,draw,mana = obs
        n = sum(t<=tick for t in times)
        check(last<tick==step.observe_at and 1<=n<=3 and draw==d.blue[4+n]
              and sorted(hand)==sorted(set(d.blue[:4+n])-{m[1] for m in moves[:cursor]})
              and mana==d.mana+tick*1000//56-spent*1000,'手牌、预览或回费不一致')
        step = step.resume(*obs)
    check(len({m[1] for m in moves})==len(moves)<=5 and len(r['loss'])==2 and
          all(type(h)==int and 0<=h<=w.e.HP for h in r['loss']),'重复卡或缺席')
    eighth = d.blue[-1] in {m[1] for m in moves}
    if eighth:
        check(len(r['views'])==3 and r['views'][-1][2]==d.blue[-1],'末牌使用前未读到预览')
    return eighth


def run(jobs=8):
    token = stamp()
    model,old = models()
    ref = data.read(player.win.OUT/'verified.json')
    check(ref['models'][1]==data.sha(player.OLD),'第四轮模型不匹配')
    stats = {}
    examples = []
    ids = set()
    counts = {}
    for (topic,i,side),rows in nxt.blocks(OUT/'exam',TASKS,token,trial,jobs):
        for d,row in zip(deals((topic,i,side)),rows,strict=True):
            check(data.tuples(row['wave'])==d and d.seed not in ids,'题面不符或重复')
            ids.add(d.seed)
            split = 'fresh' if d.seed>=FRESH else 'paired'
            a,b = row['results']
            review.check_result(old,d,7,a)
            used = audit(d,b,model,old)
            check(policy.safe((b['plan'],b['loss']),(a['plan'],a['loss'])),'单席掉血增加或无益加费')
            stats.setdefault(topic,{}).setdefault(split,[]).append(row)
            counts.setdefault((topic,split),Counter()).update(
                last=int(used),last_passed=int(used and not max(b['loss'])),
                different=int(a['plan']!=b['plan']),five=int(len(b['plan'])==5))
            if split=='paired' and a['loss']!=b['loss']:
                examples.append(dict(topic=topic,last=used,**row))
    result = dict(id=token,models=[data.sha(player.OLD),data.sha(OUT/'policy.json')],topics={})
    for split in ('paired','fresh'):
        all_rows = []
        for topic in op.TOPICS:
            rows = stats[topic].get(split,[])
            s = refit.summary(rows)
            if split=='paired':
                check(s['pairs']==3360 and s['old']==ref['topics'][topic][split]['new'],
                      '第四轮结果未能复现')
            else:
                keys = set().union(*model.get(topic,[]))
                check(s['pairs']==len(keys)*12,'新牌序缺测')
            result['topics'].setdefault(topic,{})[split] = dict(s,**counts.get((topic,split),{}))
            all_rows.extend(rows)
        result[split] = refit.summary(all_rows)
        print(split,result[split],flush=True)
    check(len(ids)==16800+result['fresh']['pairs'],'验收总数不符')
    data.write(OUT/'improved.json.gz',dict(id=token,rows=examples))
    data.write(OUT/'verified.json',result)
    print(counts,flush=True)


if __name__=='__main__':
    run()
