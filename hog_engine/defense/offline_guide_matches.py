"""Publish the PC guide exam as portable instructions, with two-seat replay checks."""
from concurrent.futures import ProcessPoolExecutor

from tools.hog_lab import matches
from . import data, offline_air_cover as air, offline_guide_exam as exam, offline_lethal as lethal
from . import offline_lessons as lessons, waves as w
from .offline_options import H
from .offline_review import check

TITLES={
    'bypass':'中置炮前换路进攻','inferno':'地狱塔前换路进攻','snipe':'电塔前选择进攻路线',
    'log-push':'野猪遇骷髅军团后补法术','finish':'一千血残塔与另路骑士',
    'lava':'反路压天狗，过牌转炮','no-cannon':'无炮挡内侧猪','kite-loon':'气球残血才补防',
    'cycle':'四卡回猪后接骑士','rotate':'四卡抢回第二头猪','gang':'团伙过桥时选解牌',
    'prince':'拆开王子的冲锋','drill-back':'钻机上移一格','hog-kite':'骷髅兵与野猪拉小皮卡',
}
NOTES={
    'drill':'看首次掉血和哥布林出现的先后。钻机出土时的塔损也算失败。',
    'drill-back':'两席的出土点和损血不同，切换席位看首次掉血。单席零损不算通过。',
    'lava':'先反路下猪，接火枪手和冰灵。第 280 刻看实际手牌，炮还在下一张就先下骷髅兵，再于第 310 刻架炮。',
    'kite-loon':'原题锁定第 21 刻的火枪手，第 134 刻才准补牌，仍会吃到死亡伤害。提前补防在「护枪反打」另测。',
    'rotate':'先手猪引出加农炮。看四次过牌后，第二头野猪何时回手以及换路能打多少。',
    'cycle':'野猪回手时对面已亮出骑士。比较补防与不补牌，即使抢回野猪也要接住另一路。',
    'finish':'左塔还剩 1000 血，双法术只打 309。先用野猪拆塔，再用骷髅兵和冰灵接另一路骑士。',
    'no-cannon':'对照同样起手的旧策略，检查低费阻挡能不能拦下野猪的第一锤。',
    'yard':'骑士与墓园都已亮出。冰人和火枪手分担防守，滚木留到后面清骷髅。',
}
MODES={'guard':'防守要求零塔损。','trade':'要求零塔损，且两席打塔伤害都高于不补牌。',
       'attack':'要求零塔损，且两席打塔伤害都高于不补牌。',
       'push':'只算敌炮还在时野猪对指定同路塔的命中。拆炮后再敲或改走另一路都不算通过。',
       'activate':'要求国王塔被激活并存活，两座公主塔完好。','finish':'要求目标塔被拆且己方零损。'}


def guide_jobs():
    report=exam.verify()
    for i,side,j,c,r in exam.records():
        # Fixed example per topic. Include the behind-hand Cannon and the failed right Hog.
        if side!=(c.key=='no-cannon') or j!=(6 if c.key=='lava' else 0):
            continue
        wave=w.Wave(*data.tuples(r['wave']))
        prefix=data.tuples(r['prior'])
        passed=c.key not in report['misses']
        grade='通过' if passed else '未过'
        title=f'{i+1:02} · {grade} · '+TITLES.get(c.key,c.title)
        note=NOTES.get(c.key,'')+MODES[c.mode]+'每题另测 8 副牌序、左右路各换边。此处展示其中一组。'
        tag='king' if c.mode=='activate' else 'guide'
        routes=[(tag,'本轮',prefix+data.tuples(r['plan']),r['pair'])]
        if r['prev']!=r['plan']:
            routes.append(('old','上轮',prefix+data.tuples(r['prev']),r['old']))
        if c.mode=='push' and not passed:
            other=((21,H,16,14),)
            routes.append(('other','改走反路',other,None))
        routes.append(('hold','不补牌',prefix,r['control']))
        tick=routes[0][2][len(prefix)][0] if r['plan'] else r['public'][0]
        if c.key=='lava':
            tick=280
        yield ('guide' if passed else 'guide-miss'),wave,title,note,routes,tick,c.key


def last_hits():
    report=data.read(lethal.OUT/'verified.json',lethal.stamp())
    check(report['policy']==data.sha(lethal.OUT/'policy.json'),'斩杀策略不符')
    labels=dict(log='只交滚木',ball='只交火球',both='双法术',hog='野猪收尾',skip='省掉防守',hold='不补牌')
    for n in range(4):
        r=data.read(lethal.OUT/'exam'/f'{n}-0-2.json.gz',report['id'])
        wave=w.Wave(*data.tuples(r['wave']))
        prefix=data.tuples(r['prior'])
        hp=r['towers'][4]
        choice=r['choice']
        title=f'收尾 · 左塔 {hp} 血 · {labels[choice]}'
        note=f'前 14 手实际打出 {hp} 血残塔。换路线对照滚木 56、火球 253、双法术 309 和野猪。再选「省掉防守」看右塔被骑士打了几下。费用包含前 14 手。'
        routes=[]
        for key in dict.fromkeys((choice,*labels)):
            a=r['routes'][key]
            routes.append((key,labels[key],prefix+data.tuples(a['plan']),a['pair']))
        yield 'lethal',wave,title,note,routes,r['visible'][0],str(hp)


def air_jobs():
    info=data.read(air.OUT/'verified.json',air.stamp())
    check(info['policy']==data.sha(air.OUT/'policy.json'),'防空策略不符')
    seen=set()
    for j in range(120):
        r=data.read(air.OUT/'exam'/f'{j:03}-0-113.json.gz',info['id'])
        wave=w.Wave(*data.tuples(r['wave']))
        prior=data.tuples(r['prior'])
        plan=data.tuples(r['plan'])
        k=prior[-1][1]
        cycle=len(prior)==3
        if (k,cycle) in seen:
            continue
        seen.add((k,cycle))
        title='护枪反打 · '+('骷髅兵转' if cycle else '直接补')+{air.C:'加农炮',air.E:'冰灵',air.F:'火球'}[k]
        note='第 21 刻火枪手，第 42 刻看实手和下一张，第 46 刻补防。对手第 113 刻才下冰灵。对照相同反打时间的「不补防」和相同防守的「省冰人」。'
        routes=[('early','提前补防',prior+plan,r['pair']),('late','不补防',prior[:1]+plan,r['late']),
                ('noice','省冰人',prior+plan[-1:],r['without_ice']),('hold','不反打',prior,r['control'])]
        yield 'cover',wave,title,note,routes,42,f'{k}-{int(cycle)}'
    check(len(seen)==6,'缺少护枪反打分支')


def publish(job):
    tag,wave,title,note,routes,tick,key=job
    stem=f'pc-{tag}-{wave.seed}'
    raw=matches.from_wave(wave,title,{name:(label,p) for name,label,p,_ in routes},note)
    record=matches.certify(raw)
    for row,(name,_,plan,values) in zip(record['routes'],routes,strict=True):
        check(row['id']==name,'回放路线错位')
        for seat,score in enumerate(row['pair']):
            if values is not None:
                value=values[seat]
                check(score[:3]==[value['loss'],value['gain'],sum(w.COST[m[1]] for m in plan)],
                      f'{stem} 第 {seat} 席 {name} 结算不同')
    matches.save(stem,record)
    check(matches.read(stem)==record,'回读失败')
    return dict(id=stem,tag=tag,key=key,title=title,tick=tick,route=routes[0][0],
                scores={r['id']:r['pair'] for r in record['routes']})


def build(jobs=4):
    batch=[*guide_jobs(),*last_hits(),*air_jobs()]
    check(len(batch)==78,'缺少验收对局')
    print('PC replay certification',len(batch),flush=True)
    with ProcessPoolExecutor(jobs) as pool:
        rows=list(pool.map(publish,batch))
    data.write(lessons.OUT/'matches.json',rows)
    print(len(rows),sum(len(r['scores'])*2 for r in rows),'seat replays',flush=True)


if __name__=='__main__':
    build()
