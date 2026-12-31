"""Publish reproducible Horde pulls using the shared CPU player and checked receipts."""
from . import data, offline_guide_matches as guide, offline_horde_exam as exam
from .offline_review import check

CASES = (
    ((3,17,False,0),'01 · 两费拉走三只亡灵','左路冰灵向中间带，骷髅兵接力。切换到单出一张，对照塔损。'),
    ((4,20,False,1),'02 · 骷髅兵正好回手','冰灵第 64 刻下，骷髅兵第 84 刻回手。对手落点后移三格，照旧时机出牌会漏防。'),
    ((2,23,True,5),'03 · 右路后排出兵，等到桥头','先看对手出兵，再比较冰灵在第 110 刻和第 42 刻出手。换边可看相同出牌的塔损差异。'),
    ((5,17,True,0),'04 · 右路把四只拉向左塔','用冰灵带走第一批，骷髅兵接住跟进的亡灵。点「首只越线」看第一次过中线。'),
    ((3,18,True,1),'05 · 仅一只越线也守得住','同样两费，换一个出兵格，过中线的数量变了。验收分别统计越线和塔损。'),
    ((1,18,False,4),'06 · 最外侧用冰人接伤害','两张小牌都在手，这一轮最外侧选了三费的冰人和冰灵。没有亡灵越过中线。'),
    ((4,21,True,2),'07 · 骷髅兵还在牌堆深处','第五张是滚木，骷髅兵无法直接转到。冰人承伤，冰灵补冻，保留火球。'),
    ((3,17,False,3),'08 · 冰人和骷髅兵都没到手','这副起手沿用火球。切换「不防守」看这波空军能造成多少伤害。'),
)
LABELS = dict(cycle='按手牌防守',first='只出第一张',second='只出第二张',
              early='照桥头时机',fire='直接火球',wait='不防守')


def examples():
    report = data.read(exam.OUT/'verified.json',exam.stamp())
    check(report['policy']==data.sha(exam.fit.OUT/'policy.json'),'策略与回执不符')
    for task,title,note in CASES:
        receipt = data.read(exam.OUT/'parts'/f'{exam.TASKS.index(task):04}.json.gz',report['id'])
        check(data.tuples(receipt['task'])==task,'题目错位')
        doc = receipt['rows']
        exam.inspect(task,doc)
        routes = []
        for key in LABELS:
            if key in doc['turns']:
                line = doc['turns'][key]
                p = data.tuples(line['plan'])
                if not any(p==r[2] for r in routes):
                    routes.append((key,LABELS[key],p,line['pair']))
        wave = exam.field(task)
        yield ('horde',wave,title,note,routes,routes[0][2][0][0],str(wave.seed)),doc['turns']['cycle']['trace']


def run():
    rows = []
    for job,trace in examples():
        row = guide.publish(job)
        row['crossed'] = [x[0] for x in trace]
        print(row['id'],row['crossed'],flush=True)
        rows.append(row)
    check(len(rows)==len({r['id'] for r in rows})==len(CASES),'示范局重复')
    data.write(exam.OUT/'matches.json',rows)


if __name__=='__main__':
    run()
