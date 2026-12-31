"""PC-only examples from the combined Balloon, Ice Spirit and pursuit exam."""
from concurrent.futures import ProcessPoolExecutor

from . import data, offline_air_recheck as test, offline_air_relay as relay
from . import offline_guide_matches as guide, waves as w
from .offline_review import check

BRANCHES = (0,30,60,90,92,94)
FOLLOW = ('同路猪','反路猪','同路正桶','反路正桶','同路偏桶','反路偏桶')
CHOICE = dict(both='冰人带猪',ice='冰人先行',wait='先留两张')
SHIELD = {'3':'炮','5':'冰灵','6':'火球'}


def line(r):
    return data.tuples(r['view'][6]+r['reply']+r['late'])


def make_examples():
    rep = data.read(test.OUT/'verified.json',test.stamp())
    check(data.sha(test.OUT/'policy.json')==rep['policy'],'护枪策略不匹配')
    paths = {k:i for i,k in enumerate(test.tasks())}
    found = set()
    for j in (*BRANCHES,43):
        side,phase = False,0
        task = (j,side,phase)
        d,at = test.scenario(*task)
        if task in paths:
            r = data.read(test.OUT/'exam'/f'{paths[task]:04}.json.gz',rep['id'])['rows']
        else:
            r = data.read(test.exam.OUT/f'{6*j:04}.json.gz',test.exam.stamp())['rows']
        v = relay.audit_start(d,side,r)
        key = relay.branch(v)
        found.add(key)
        pick = CHOICE[test.policy()[key]]
        label = ('骷髅兵转' if key[1]=='1' else '直补')+SHIELD[key[0]]
        title = label+' · '+pick+' · '
        note = (f'先出火枪手，{label}防气球。对手第 {d.red[1][0]} 刻下冰灵，第 {v.tick} 刻决定是否反打。'
                '同起手六种追击共用这次决定。打塔统计包括火枪手和支援兵。')
        for n,q in enumerate(r['rows']):
            if j==43 and n!=0:
                continue
            wave = relay.incoming(d,at,n)
            cur = q['current']
            view = w.Public(*data.tuples(cur['view']))
            check(wave==data.tuples(q['wave']) and view.seen==wave.red and
                  view.played==v.played+relay.attack(v,test.policy()) and
                  test.answer(view)==(data.tuples(cur['reply']),data.tuples(cur['late'])),
                  '追击计划与策略不符')
            routes = [('relay',pick,line(cur),cur['pair'])]
            for route,name,other in (('old','上轮',q.get('previous',cur)),('fast','立即抢攻',q['base'])):
                if all(line(other)!=row[2] for row in routes):
                    routes.append((route,name,line(other),other['pair']))
            routes.append(('skip','省掉补防',view.played+data.tuples(cur['late']),None))
            msg = note+f'第 {at} 刻才看到{FOLLOW[n]}。省掉补防时仍保留原先的出猪时刻。'
            if n==0 and j in (30,43):
                msg += '上轮把冰人留在手里，骷髅兵还在下一张。先下冰人把它转到手，再接追猪。'
            yield ('relay',wave,title+FOLLOW[n]+(' · 换边漏刀' if j==43 else ''),msg,
                   routes,v.tick,f'{j}-{n}')
        if j!=43:
            q = r['quiet']
            now = data.tuples(r['now']+q['extra'])
            fast = data.tuples(r['fast'])
            if now==fast:
                continue
            routes = [('relay',pick,now,q['pair']),('fast','立即抢攻',fast,q['base'])]
            yield ('relay',d,title+'没有追击',note+'等到第 420 刻没有追击，核实手牌与费用后出猪。',
                   routes,420,f'{j}-quiet')
    check(found==set(test.policy()),'未覆盖六个决策分支')


def publish(jobs=4):
    batch = list(make_examples())
    check(len({job[1].seed for job in batch})==len(batch),'重复回放')
    with ProcessPoolExecutor(jobs) as pool:
        rows = list(pool.map(guide.publish,batch))
    data.write(test.OUT/'matches.json',rows)
    print(len(rows),'matches',sum(2*len(r['scores']) for r in rows),'seat replays',flush=True)


if __name__=='__main__':
    publish()
