"""Replay CPU examples through the shared lab. Store instructions and scores only."""
from concurrent.futures import ProcessPoolExecutor

from tools.hog_lab import matches
from . import data, offline_activation as king, offline_collect as pc, offline_king as k
from . import offline_king_exam as exam, offline_options as op, offline_refit as refit, waves as w
from .offline_review import check

LABELS = {'idle':'不出牌','last':'只下最后一手','first':'只下首炮','omit':'少最后一手',
          'late':'末炮晚 1.6 秒','plain':'同侧高炮','no_first':'少第一手','no_middle':'少第二手'}
NOTES = {
    'dash':'用骷髅兵引走第一次冲刺，再用冰灵把刺客拉到国王塔前。第二手时机很窄。',
    'spirit':'冰人、骷髅兵和冰灵接力，让雷电精灵连锁到国王塔。此处不出牌也能保塔，只有想开王才花这 4 费。',
    'double':'首炮跨中线把气球拉高，过四张牌后在国王塔前补炮。普通防守只需 3 费，开王需 12 费。对照末炮晚下、少下和单炮的结果。',
}
DETAILS = {'air':'桥头气球','royal':'皇家巨人','barrel':'正桶','hog':'桥头野猪'}


def certify(stem,wave,title,plans,note,hp=None):
    record=matches.certify(matches.from_wave(wave,title,plans,note))
    if hp is not None:
        for route in record['routes']:
            for seat in (0,1):
                run=matches.expand(record,route,seat)
                check(run['frames'][-1]['hp'][:3]==hp[route['id']][seat], '逐塔复算不符')
    matches.save(stem,record)
    check(matches.read(stem)==record,'独立回读不同')
    return record


def publish_king(task):
    topic,right,model=task
    plan=data.tuples(model[topic][right])
    # Use the same held cards on both lanes. All ablations must be playable.
    wave=next(wave for i in range(70) for wave in exam.deals(topic,right,i)
              if set(wave.blue[:4])=={op.C,op.S,op.I,op.E} and exam.expected(wave,plan))
    cases=w.pair(wave,())
    check(all(k.activation(model,c.public)==plan for c in cases),'展示局未从策略选招')
    row=k.evaluate(cases,topic,plan)
    check(row['passed'],'展示局未通过')
    plans={'king':('开王',plan)}
    expected=dict(king=row['hp'],**row['controls'])
    if topic=='double':
        normal=((32,op.C,8 if right else 9,11),)
        plans['normal']=('三费保塔',normal)
        expected['normal']=[king.outcome(c,normal) for c in cases]
        check(all(sum(h)==w.e.HP for h in expected['normal']),'单炮对照未保住塔')
    plans.update({key:(LABELS[key],p) for key,p in k.controls(topic,plan).items()})
    title='离线开王 · '+king.TOPICS[topic][3]
    note=NOTES[topic]+' 需两座公主塔完好、国王塔受伤且存活，并清空敌军。'
    stem=f'pc-king-{topic}-{wave.seed}'
    certify(stem,wave,title,plans,note,expected)
    return stem


def publish_timing(topic):
    rows=[]
    for file in sorted((pc.OUT/'timing/exam').glob(f'{topic}-*.json.gz')):
        for r in data.read(file)['rows']:
            old,new=r['results']
            if min(old['loss'])>0 and not any(new['loss']) and r['wave'][0]>=1934000000:
                rows.append(r)
    item=min(rows,key=lambda r:(r['results'][1]['cost'],r['wave'][0]))
    wave=w.Wave(*data.tuples(item['wave']))
    old,new=item['results']
    plans={'timing':('第二轮',new['plan']),'old':('第一轮',old['plan']),'idle':('不出牌',())}
    note='两版在相同牌序、来牌和圣水下选招。只允许看手牌和当前亮出的下一张。第二轮另测了出牌时机和落点。'
    stem=f'pc-timing-{topic}-{wave.seed}'
    record=certify(stem,wave,'离线补防 · '+DETAILS[topic],plans,note)
    for route,r in zip(record['routes'][:2],(new,old),strict=True):
        check([u[0] for u in route['pair']]==r['loss'] and all(u[2]==r['cost'] for u in route['pair']),
              '新旧补防复算不同')
    return stem


def main():
    check(data.read(k.OUT/'verified.json')['policy']==data.sha(k.OUT/'policy.json'),'开王模型不符')
    check(data.read(pc.OUT/'timing/verified.json')['policy']==data.sha(pc.OUT/'timing/policy.json'),'补防模型不符')
    model=data.read(k.OUT/'policy.json')['model']
    tasks=[(t,s,model) for t in k.NEW for s in pc.SIDES]
    with ProcessPoolExecutor(4) as pool:
        ids=list(pool.map(publish_king,tasks))
        timing=list(pool.map(publish_timing,DETAILS))
    print(ids,timing,flush=True)
    data.write(k.OUT/'matches.json',dict(king=ids,timing=timing))


if __name__=='__main__':
    main()
