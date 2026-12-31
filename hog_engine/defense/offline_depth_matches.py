"""Replay the late defense, the missed first strike and its cost in the shared player."""
from concurrent.futures import ProcessPoolExecutor

from . import data, offline_depth_exam as exam, offline_depth_trials as trials
from . import offline_guide_matches as guide
from .offline_review import check

CASES = (
    (2,0,True,7,10,'迟下骷髅海 · 偏桶前补火球'),
    (2,0,True,7,12,'迟下骷髅海 · 正桶少掉 400'),
    (2,1,False,7,0,'八费半 · 把零锤变成一锤'),
    (2,2,True,7,2,'手里没小牌 · 换边补回首锤'),
    (3,1,True,9,1,'骷髅海后移一格 · 留滚木接反路'),
    (3,0,False,6,0,'早到正桶 · 双法术后留两张小牌'),
    (0,1,False,1,0,'慢出桥的代价 · 同费少敲一锤'),
)


def examples():
    report = data.read(exam.OUT/'verified.json',exam.stamp())
    check(report['policy']==data.sha(exam.depth.OUT/'policy.json') and
          report['trials']==trials.stamp(), '需先复核新策略')
    for k,i,side,n,z,title in CASES:
        task = (k,(i,0,side,n))
        d = trials.deal(task)
        r = exam.receipt(exam.OUT,trials.TASKS.index(task),trials.stamp(),task)
        wave = tuple(trials.waves(task,d))[z]
        new = r['rows'][0]
        old = exam.baseline(task,d,r)
        _,now = exam.inspect(task,d,new,exam.depth)
        _,before = exam.inspect(task,d,old,exam.prior.aim)
        lag = exam.prior.lag(d)
        routes = [('depth','补火球' if lag else '后置出猪',*now[z]),
                  ('angle','不补火球' if lag else '旧起步点',*before[z]),
                  ('skip','不接桶',data.tuples(new['plan']),None)]
        t = d.red[0][0]
        note = (f'第 {t} 刻对手出骷髅军团，第 {wave.red[-1][0]} 刻出飞桶。')
        if lag:
            note += '第 26 刻已交滚木。切换两条路线看见到骷髅军团后再花 4 费的得失。两条路线接桶手法相同。'
            check(new['answers'][z]['defense']==old['answers'][z]['defense'],'接桶手法变了')
        else:
            note += '出猪前保留滚木。双方看到守军后再决定火球落点。对照同一起手的野猪命中和塔损。'
        yield 'escort',wave,title,note,routes,t+21,'depth-'+str(wave.seed)


def publish():
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(guide.publish,examples()))
    check(len({r['id'] for r in rows})==len(CASES),'选局重复')
    data.write(exam.OUT/'matches.json',rows)
    for row in rows:
        print(row['id'],row['scores']['depth'][1],row['scores']['angle'][1])


if __name__ == '__main__':
    publish()
