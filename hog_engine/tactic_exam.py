"""Read-only replay audit of the unified 2.6 specialist, without starting MuMu."""
from contextlib import redirect_stdout
import argparse
import io
import json
from pathlib import Path
from . import (bridge_defense, duel, skillbook, tactic_review as review, tactic_scout as scout,
               tactic_series as series, tactic_specialist as specialist, tactic_train as train,
               tactics as t)


def hand_at(order,history):
    """Reconstruct our four visible cards and elixir, ignoring enemy state."""
    deck=list(order)
    last,raw=0,76020
    for tick,side,card,x,y in history:
        duel.check(tick>=last,'行动先后顺序有误')
        raw=min(100000,raw+178*(tick-last))
        if not side:
            raw-=10000*t.COST[card]
            duel.check(card in deck[:4] and raw>=0,'前置指令未持有或费用不足')
            deck[deck.index(card)]=deck.pop(4)
            deck.append(card)
        last=tick
    return deck[:4],raw


def prediction(model,row,*,two=False,same_lane=False):
    history=row['observed']
    if two:
        first=specialist.respond(model,history[:1],*hand_at(row['order'][0],history[:1]))
        if first!=tuple(map(tuple,history[1:-1])):
            return False
    plan=specialist.respond(model,history,*hand_at(row['order'][0],history),same_lane=same_lane)
    return plan==tuple(map(tuple,row['plan']))


def audit(root,model,*,include_waves=False):
    summary={}
    def record(name,r,passed,**kwargs):
        section=summary.setdefault(name,dict(pairs=0,reproduced=0,passed=0,different=[],misses=[]))
        section['pairs']+=1
        if not prediction(model,r,**kwargs):
            section['different'].append(r['seed'])
            return
        section['reproduced']+=1
        if not passed:
            section['misses'].append(r['seed'])
        else:
            section['passed']+=1

    path=root/'v4/complete'
    validated=bridge_defense.audit(path,model['bridge'],complete=True)
    for entry in validated['entries']:
        seed=entry['seed']
        x,y=entry['observed'][3:5]
        r=json.loads((path/'test'/f'block-{min(x,17-x)}-{y}-{seed}.json').read_bytes())
        record('bridge',r,entry['passed'])
    groups=[('v4/advanced',skillbook.advanced(),40,3,'base'),
            ('v4/pressure',skillbook.pressure(),70,3,'attack'),
            ('v4/next',skillbook.rotation_and_push(),60,4,'cycle')]
    for key in ('king-barrel','drill-save','drill-deep-save'):
        groups.append(('v6/'+key,scout.shortlist(root/'v6/dev',only=[key]),10,4,'extra'))
    for folder,courses,start,n,table in groups:
        for c in courses:
            for right in (False,True):
                for i in range(start,start+n):
                    d=t.deal(c,right,'test',i)
                    r=json.loads((root/folder/'test'/f'{c.key}-{d.seed}.json').read_bytes())
                    train.validate_result(c,right,d,model[table],r)
                    passed=review.passed(c.mode,r['pair'],r['wait'],r['remaining'],r.get('bypass'))
                    if c.mode=='push':
                        passed=passed and review.assisted(r)
                    record('base-'+c.mode if table=='base' else c.key,r,passed,
                           same_lane=c.key=='push-tech' and table=='cycle')
    if include_waves:
        path=root/'v8/fresh'
        rows=series.run(path,model['base'],follow=model['follow'],start=16,
                        gaps=(91,97,103,108,110,114,119,120,126,128,133,134,140,141))
        for item in rows:
            r=json.loads((path/f"{item['seed']}-1.json").read_bytes())
            record('waves',r,item['reserve']['passed'],two=True)
    return dict(version=duel.digest(model),groups=summary)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=train.OUT)
    p.add_argument('--waves',action='store_true')
    p.add_argument('--report',type=Path)
    args=p.parse_args()
    with redirect_stdout(io.StringIO()):
        m=specialist.build(args.root)
        result=audit(args.root,m,include_waves=args.waves)
    for k,row in result['groups'].items():
        print(k,row['pairs'],row['reproduced'],row['passed'])
    if args.report:
        train.save(args.report,result)


if __name__=='__main__':
    main()
