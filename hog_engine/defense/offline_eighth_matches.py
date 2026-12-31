"""Publish CPU-only last-card examples and check the old and new scripts."""
from concurrent.futures import ProcessPoolExecutor

from . import data, offline_full_cycle as cycle, offline_guide_matches as guide, waves as w
from .offline_options import C,S
from .offline_review import check


def examples():
    tag = cycle.stamp()
    rep = data.read(cycle.OUT/'verified.json',tag)
    check(not rep['misses'] and rep['models'][1]==data.sha(cycle.OUT/'policy.json'),'开局策略需要复核')
    seen = set()
    for row in data.read(cycle.OUT/'improved.json.gz',tag)['rows']:
        wave = w.Wave(*data.tuples(row['wave']))
        if not row['last']:
            continue
        k = wave.blue[-1]
        side = wave.red[0][3]>8
        key = (row['topic'],k,side)
        if key in seen:
            continue
        old,new = row['results']
        plan = data.tuples(new['plan'])
        if plan[-1][1]!=k or len(plan)!=5:
            continue
        check(cycle.prev.audit(wave,new,*cycle.models()),'末牌可见性有误')
        check(all(cycle.exam.execute(c,cycle.respond(c.public))==dict(new,loss=new['loss'][c.seat],
                  plan=list(plan),views=list(data.tuples(new['views'])))
                  for c in w.pair(wave,())),'末牌动作或结算不同')
        seen.add(key)
        card = {C:'加农炮',S:'骷髅兵'}[k]
        name = {'royal':'皇家巨人','air':'气球'}[row['topic']]
        title = ('右路' if side else '左路')+name+' · 第八张是'+card
        at = new['views'][-1][0]
        note = (f'起手 7.602 费。第 {at} 刻才看见末位{card}，第 {plan[-1][0]} 刻打出。'
                f'对照第四轮的 {old["cost"]} 费防守，再试省掉最后一手。两路和两席分别结算，掉血包括延迟伤害。')
        routes = [('last','转到'+card,plan,None),('old','第四轮',data.tuples(old['plan']),None),
                  ('skip','省掉末手',plan[:-1],None)]
        yield ('eighth',wave,title,note,routes,at,f'{row["topic"]}-{k}-{int(side)}'),old,new
    check(len(seen)==6,'缺少左右路或末位解牌')


def publish():
    jobs = list(examples())
    with ProcessPoolExecutor(3) as pool:
        rows = list(pool.map(guide.publish,[r[0] for r in jobs]))
    for r,(_,old,new) in zip(rows,jobs,strict=True):
        for name,expected in (('old',old),('last',new)):
            check(all(v[0]==loss and v[2]==expected['cost'] for v,loss in
                      zip(r['scores'][name],expected['loss'],strict=True)),'回放塔损或用费不符')
    data.write(cycle.OUT/'matches.json',rows)
    for r in rows:
        print(r['id'],r['key'],r['scores'],flush=True)


if __name__=='__main__':
    publish()
