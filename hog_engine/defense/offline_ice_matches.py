"""PC-only demonstrations for Ice Golem / Hog Rider. Replay both seats on publish."""
from concurrent.futures import ProcessPoolExecutor

from . import data, offline_guide_matches as guide, offline_ice_exam as exam
from . import offline_ice_relay as relay
from .offline_review import check

CASES = (
    ((0,1,18,False,10000),'01 · 外侧猪用一门炮省一费'),
    ((1,3,22,True,6020),'02 · 野猪晚四刻，旧炮位漏四锤'),
    ((2,1,14,False,6020),'03 · 无炮接外侧猪，低位火枪手'),
    ((2,3,22,True,6020),'04 · 无炮接中路猪，火枪手前移'),
)


def receipt(module,task):
    report = data.read(module.OUT/'verified.json',module.stamp())
    check(report['policy']==data.sha(exam.fit.OUT/'policy.json'),'转炮策略改变')
    doc = data.read(module.OUT/'parts'/f'{module.TASKS.index(task):04}.json.gz',report['id'])
    check(data.tuples(doc['task'])==task,'回执错位')
    return doc['rows']


def first():
    for task,title in CASES:
        r = receipt(exam,task)[0]
        wave,p,q = exam.validate(task,0,r)
        cannon = task[0]!=2
        moves = [('cannon' if cannon else 'support','只架炮' if cannon else '三张补防',p,r['pair']),
                 ('old','骷髅兵加炮' if cannon else '省掉冰灵',q,r['old']),
                 ('wait','不防守',(),None)]
        note = f'对方先下冰人，第 {task[2]} 刻再下野猪。'
        note += ('野猪出现后等 25 刻，单炮拉两只。与骷髅兵加炮对照塔损和费用。' if cannon else
                 '手里没有炮。先下火枪手，骷髅兵围堵，冰灵冻住追兵。对照省掉冰灵后能否守住。')
        yield 'icehog',wave,title,note,moves,p[0][0],str(wave.seed)


def followups():
    for z,title in ((0,'05 · 早到正桶打断了第一波防守'),(3,'06 · 反路偏桶，原路冰人波及塔')):
        task = (1,False,14,3300,0)
        r = receipt(relay,task)
        now,old = relay.inspect(task,r)
        d = relay.deal(task)
        wave = list(relay.attacks(task,d))[z]
        p,score = now[z]
        q,base = old[z]
        routes = [('basic','单炮后照旧接桶',p,score),('old','先骷髅兵加炮',q,base),
                  ('skip','只下炮',p[:1],None)]
        note = '单炮不受追击能零损。第 79 刻又来飞桶。'
        note += ('看塔和守军在野猪、冰人、哥布林之间如何选目标。' if z==0 else
                 '换到原席，第 275 刻左路冰人只剩 83 血，第 278 刻冰人死亡，左塔掉 134 点。')
        yield 'icehog',wave,title,note,routes,100 if not z else 275,str(wave.seed)


def publish():
    jobs = [*first(),*followups()]
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(guide.publish,jobs))
    check(len({r['id'] for r in rows})==len(jobs),'重复对局')
    data.write(exam.OUT/'matches.json',rows)
    for r in rows:
        print(r['id'],r['scores'][r['route']][1],r['scores']['old'][1])


if __name__=='__main__':
    publish()
