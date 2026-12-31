"""Publish paired Hog escort demonstrations on the shared offline player."""
from concurrent.futures import ProcessPoolExecutor

from . import data, offline_angle_exam as exam, offline_escort_recheck as prev
from . import offline_escort_guard as guard, offline_guide_matches as guide, waves as w
from .offline_review import check

CASES = (
    (0,0,0,False,3,0,'骷髅海 · 提前滚木再接正桶'),
    (0,0,0,True,3,2,'骷髅海 · 提前滚木再接偏桶'),
    (0,1,0,False,3,0,'骷髅海 · 改猪位补回第一锤'),
    (0,1,0,True,3,1,'骷髅海 · 反路接桶'),
    (0,2,0,False,2,2,'同路偏桶 · 骷髅过桥'),
    (0,2,1,False,9,2,'同路偏桶 · 野蛮人过桥'),
    (0,2,0,True,9,2,'同路偏桶 · 哥布林换目标'),
    (0,2,1,False,9,0,'晚到正桶 · 冰人转骷髅兵'),
    (0,2,1,True,9,1,'晚到正桶 · 反路转骷髅兵'),
    (1,1,0,False,6,0,'八费半 · 提前滚木来不及接桶'),
    (1,2,1,True,6,0,'手里缺小牌 · 早到正桶'),
    (1,0,0,False,12,0,'对手放行 · 滚木没挡到兵'),
)


def examples():
    rep = data.read(exam.OUT/'verified.json',exam.stamp())
    check(rep['policy']==data.sha(exam.aim.OUT/'policy.json'),'需要重新验收野猪落点')
    for split,i,j,side,n,z,title in CASES:
        task = (split,(i,j,side,n))
        index = prev.TASKS.index(task)
        d = exam.deal(task)
        r = data.read(exam.OUT/'parts'/f'{index:04}.json.gz',rep['id'])['rows']
        pre = data.read(prev.OUT/'parts'/f'{index:04}.json.gz',exam.previous_tag())['rows']
        (hits,now),(_,base) = exam.evaluate(task,r)
        wave = tuple(exam.waves(task,d))[z]
        pick = exam.lag(d)
        plan,pair = now[z]
        routes = []
        def add(name,label,p,values):
            if all(other[2]!=p for other in routes):
                routes.append((name,label,p,values))
        add('escort','提前滚木' if pick else '留滚木',plan,pair)
        add('prior','原猪位',*base[z])
        for lag,choice,name,label in ((0,0,'legacy','原猪位与旧接法'),(0,1,'wait','等拦截'),
                                      (1,1,'early','强打滚木'),(1,0,'spent','强打后用旧接法')):
            row = pre['rows'][lag]
            a = row['answers'][z]
            v = w.Public(*data.tuples(a['view']))
            check(v.seen==wave.red and data.tuples(a['wave'])==wave,'对照来牌不符')
            p,values = prev.resolve(v,a)[choice]
            add(name,label,v.played+p,values)
        add('skip','不接桶',data.tuples(r['rows'][0]['plan']),None)
        note = ('起手满费，骷髅兵和冰灵都已可见，先出猪，第 26 刻滚木。' if pick else
                '起手保留滚木，在看到拦猪部队后才补火球。')
        note += f'第 {wave.red[-1][0]} 刻看到飞桶。野猪命中只数同路塔的 507 点锤击，打塔还包括法术和其他兵。'
        if '冰人转' in title or '反路转' in title:
            note += '选强打滚木，两张法术都交掉后，冰人把下一张骷髅兵转进手。再看强打后用旧接法。'
        if '同路偏桶' in title:
            note += '切原猪位与旧接法，再切原猪位。两条路线的野猪和火球完全相同，只改变接偏桶的牌。'
        if '早到' in title or '八费半' in title:
            note += '比较强打滚木，下一波还有足够费用吗？'
        tick = 26 if n<6 or n==12 else wave.red[-1][0]+21
        yield 'escort',wave,title,note,routes,tick,str(index)+'-'+str(z)


def publish():
    jobs = list(examples())
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(guide.publish,jobs))
    check(len({r['id'] for r in rows})==len(CASES),'对局重复')
    data.write(exam.OUT/'matches.json',rows)
    print(len(rows),'matches',sum(2*len(r['scores']) for r in rows),'seat replays',flush=True)
    for r in rows:
        print(r['id'],list(r['scores']),flush=True)


if __name__=='__main__':
    publish()
