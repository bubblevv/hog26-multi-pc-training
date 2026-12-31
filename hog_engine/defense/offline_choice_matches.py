"""Portable two-seat acceptance exercises for follow-ups and lane selection."""
from concurrent.futures import ProcessPoolExecutor
from itertools import product

from tools.hog_lab import matches
from . import data, offline_cannon_choice as lanes, offline_drill_timing as timing
from . import offline_guide_matches as guide, offline_lessons as lessons, waves as w
from .offline_review import check


def buckets():
    info = data.read(timing.OUT/'verified.json',timing.stamp())
    check(info['policy']==data.sha(timing.OUT/'policy.json'),'钻机时机策略不符')
    for i in range(18):
        side = i==16
        block = i*2+side
        path = f'{block:04}.json.gz'
        previous = data.read(timing.relay.OUT/'exam'/path,timing.relay.stamp())['rows']
        rows = data.read(timing.OUT/'exam'/path,info['id'])['rows']
        for n in ((0,2,3) if i==16 else (0,)):
            r = rows[n]
            wave = w.Wave(*data.tuples(r['wave']))
            prior = data.tuples(r['view'][6])
            old = previous[n]['routes']
            check(wave==data.tuples(previous[n]['wave']), '两轮钻机题面变化')
            routes = [('keep','留滚木',prior+data.tuples(r['reply']),r['pair'])]
            if r['old']!=r['reply']:
                routes.append(('later','晚半秒',prior+data.tuples(r['old']),r['base']))
            for key,title in (('spend','首波用滚木'),('skip','不接桶')):
                a = old[key]
                routes.append((key,title,data.tuples(a['plan']+a['reply']),a['pair']))
            title = f'{i+1:02} · 钻机 ({wave.red[0][3]},{wave.red[0][4]}) 接'+('正桶','同路偏桶','反路偏桶')[max(0,n-1)]
            note = '先点「首次掉血」，再看接桶。出土伤害也计入总塔损。首波用滚木后若有可用的替代解牌，仍会尝试补防。'
            if n==0:
                note += '两种接正桶时机分别在飞桶亮出后 39、49 刻。'
            if i==16 and n==0:
                note += '换边席晚半秒会额外挨一刀，原席没有这个差异。'
            yield 'drill',wave,title,note,routes,r['reply'][0][0],str(i)+'-'+str(n)


def cannon():
    info = data.read(lanes.OUT/'verified.json',lanes.stamp())
    check(info['policy']==data.sha(lanes.OUT/'policy.json'),'选路策略不符')
    for i,stage in product(range(3),(1,2,3)):
        r = data.read(lanes.OUT/'exam'/f'{6*i+stage-1:04}.json.gz',info['id'])['rows'][0]
        wave = w.Wave(*data.tuples(r['wave']))
        prefix = data.tuples(r['prefix'])
        hp = r['view'][8][4]
        names = dict(press='拆炮进塔',switch='换路裸猪',bare='同格裸猪')
        title = f'炮位 {lanes.CELLS[i]} · 左塔 {hp} 血'
        note = ('左塔血量由前五手打出。点「同格裸猪」看省下辅助牌能否拆塔。' if prefix else
                '双塔满血，优先选择能打出更多塔伤的路线。')
        note += '选路按新一波目标塔血量比较，全程费用包含前置出牌。拆炮后进塔和换路均不计为同路绕过活炮。'
        choices = []
        for key in dict.fromkeys((r['pick'],*names)):
            a = r['routes'][key]
            label = ('选中 · ' if key==r['pick'] else '')+names[key]
            choices.append((key,label,prefix+data.tuples(a['plan']),a['pair']))
        yield 'lanes',wave,title,note,choices,r['view'][0],f'{i}-{hp}'


def certify(job):
    tag,wave,title,note,routes,tick,key = job
    if tag=='drill':
        x,y = wave.red[0][-2:]
        index = timing.drill.CELLS.index((min(x,17-x),y))
        ref = data.read(timing.drill.OUT/'exam'/f'{index:02}-{int(x>=9)}.json.gz',
                        timing.drill.stamp())['rows'][0]
        raw = matches.from_wave(wave,title,{k:(label,p) for k,label,p,_ in routes},note)
        for route,seat in product(raw['routes'],(0,1)):
            hits = matches.expand(raw,route,seat)['hits']
            before = [h for h in hits if h[0]<wave.red[1][0] and h[1]<3]
            check(before==ref['control'][seat]['impact'], '钻机出土与追击前塔损不一致')
    return guide.publish(job)


def run(jobs=4):
    batch = [*buckets(),*cannon()]
    check(len(batch)==29,'缺少换路或钻机实例')
    with ProcessPoolExecutor(jobs) as pool:
        rows = list(pool.map(certify,batch))
    data.write(lessons.OUT/'choices.json',rows)
    print(len(rows),'matches',sum(len(r['scores'])*2 for r in rows),'seat replays',flush=True)


if __name__=='__main__':
    run()
