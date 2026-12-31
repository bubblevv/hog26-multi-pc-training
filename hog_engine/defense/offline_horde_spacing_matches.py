"""Rebuild the hardest public-hand lines for the shared offline player."""
from . import data, offline_guide_matches as guide, offline_horde_spacing_exam as exam
from . import offline_next_wave as nxt, waves as w
from .offline_review import check

CASES = (
    (296, 2010010758, '09 · 冰灵先行，等骷髅兵回手',
     '第 127 刻先下冰灵。第 147 刻骷髅兵回手，再等 9 刻把亡灵往中间带。'),
    (513, 2010018285, '10 · 冰人带走一批，骷髅兵再拉',
     '对方从右后场出兵。两次拉扯间隔 42 刻，切到只出冰人看塔损。'),
    (716, 2010025310, '11 · 无对空牌，炮转第五张冰灵',
     '炮只吸引亡灵，不能打空军。第 110 刻架炮，第 131 刻冰灵回手后补冻。'),
    (792, 2011031712, '12 · 五费起手，等到第 55 刻补枪',
     '起手 5.02 费。冰人过牌后，第 41 刻火枪手回手，第 55 刻才付得起。'),
    (792, 2011031715, '13 · 同一副四卡，第五张换火球',
     '与上一局的前四张卡相同。火球回手后等费，不能在第 41 刻直接打出。'),
    (191, 2011007670, '14 · 最后排出兵，炮和两张小牌',
     '对方在第 30 排放亡灵大军。先架炮转到冰灵，再用骷髅兵把还在追击的亡灵引开。'),
)


def run():
    report = data.read(exam.OUT/'verified.json',exam.stamp())
    records = []
    for idx,seed,title,note in CASES:
        part = data.read(exam.OUT/'parts'/f'{idx:04}.json.gz',report['id'])
        check(data.tuples(part['task']) == exam.TASKS[idx], '题目错位')
        row, = (r for group in part['rows'].values() for r in group if r['wave'][0]==seed)
        d = w.Wave(*data.tuples(row['wave']))
        check(exam.inspect(d,row)['zero'], '成绩不同')
        p = data.tuples(row['plan'])
        turns = [('space','按落点拉扯',p,row['pair']),('omit','省掉末手',p[:-1],None)]
        if len(p)>2:
            turns.append(('single','只下第一张',p[:1],None))
        turns.append(('wait','不防守',(),None))
        trace = [exam.fit.prior.h.cross(c,p) for c in w.pair(d,())]
        check(not any(loss for count,loss in trace), '逐刻复算塔损不同')
        result = guide.publish(('horde',d,title,note,turns,p[0][0],str(seed)))
        result['crossed'] = [v[0] for v in trace]
        records.append(result)
        print(seed, result['crossed'], [v[0] for v in result['scores']['omit']],flush=True)
    data.write(exam.OUT/'matches.json',records)


if __name__ == '__main__':
    run()
