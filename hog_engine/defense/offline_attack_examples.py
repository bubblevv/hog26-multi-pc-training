"""Certify bypass and counterpush replays in the shared RoyaleSim match library."""
from tools.hog_lab import matches
from . import data, offline_collect as pc, offline_counter as counter, offline_options as op
from . import offline_pressure as pressure, offline_push as push, offline_push_exam as bypass
from . import offline_push_fit as fit, offline_transition as change, waves as w
from .offline_review import check


def publish(tag, wave, title, note, routes):
    stem = f'pc-{tag}-{wave.seed}'
    routes = list(routes)
    plans = {key:(label,plan) for key,label,plan,_ in routes}
    record = matches.certify(matches.from_wave(wave,title,plans,note))
    for r, (key,_,plan,answer) in zip(record['routes'],routes,strict=True):
        check(r['id'] == key, '对照顺序变化')
        for seat, pair in enumerate(r['pair']):
            check(pair[:3]==[answer['loss'][seat],answer['gain'][seat],sum(w.COST[t[1]] for t in plan)],
                  f'{stem} 第{seat}席的塔损、伤害或费用不符')
    matches.save(stem,record)
    check(matches.read(stem)==record,'回放回读失败')
    print(stem, [(r['id'],r['pair'][0][:3]) for r in record['routes']],flush=True)
    return stem


def attack_examples():
    report = data.read(push.OUT/'verified.json')
    check(report['policy']==data.sha(push.OUT/'policy.json'), '绕炮策略版本不符')
    rows = data.read(push.OUT/'paired/05-0-30.json.gz',report['id'])['rows']
    example = next(r for r in rows if 'cycle' in r)
    wave = w.Wave(*data.tuples(example['wave']))
    good = data.tuples(example['plan'])
    _, far = bypass.control(good,wave,False)
    def observed(key,label,p,values):
        return key,label,p,dict(loss=[s['loss'] for s in values],gain=[s['gain'] for s in values])
    yield publish('push-cycle',wave,'绕炮 · 冰人带第五张野猪',
                  '两条路线都花 6 费。冰人贴近野猪时，观察敌炮还在场的五次敲塔。把冰人放到远处过牌，比较野猪的目标。',[
                      observed('near','冰人贴身',good,example['pair']),
                      observed('far','冰人远置',far,example['cycle'])])
    seed = 1947000000
    wave = w.Wave(seed,w.deal(seed,push.FRONT),op.MANA,(push.cue((8,23),False),))
    cases = w.pair(wave,())
    def compare(key,label,plan):
        return observed(key,label,plan,[fit.probe(c,plan,False) for c in cases])
    best = bypass.choices(data.read(push.OUT/'policy.json')['model'],cases[0].public,False)[0]
    same = ((30,op.H,0,12),)
    yield publish('push-helper',wave,'绕炮 · 谁打到了塔',
                  '冰人配猪在第 162、194 刻打到左塔。同格裸猪会被炮吸走。骷髅兵路线的猪另向内移一格，390 伤害全由骷髅兵打出。最后换一个裸猪格，看能否省下 2 费。',[
                      compare('helper','冰人配猪',((24,op.I,2,13),)+same),
                      compare('bare','同格裸猪',same),
                      compare('bones','骷髅兵配猪',((24,op.S,2,12),(30,op.H,1,12))),
                      compare('simple','换格裸猪',best)])


def take(key,label,r):
    plan = r.get('plan')
    if not plan:
        check(r['plans'][0] == r['plans'][1],'席位动作不同，不能共用脚本')
        plan = r['plans'][0]
    return key,label,plan,r


def pressure_examples():
    report = data.read(counter.OUT/'verified.json')
    check(report['models'][-1] == data.sha(counter.OUT/'policy.json'),'反打策略不符')
    def read(n,j):
        return data.read(counter.OUT/'checked'/f'{n:03}.json.gz',report['id'])['rows'][j]
    r = read(110,9)
    yield publish('counter-bridge',w.Wave(*data.tuples(r['wave'])),'抢桥 · 避开同路野猪',
                  '在对手第 58 刻出猪之前就要选好落点。对比第 30 刻的两种放法，观察过桥时两头野猪的路线。',[
                      take('bridge','外侧下猪',r['new']),take('old','原落点',r['old'])])
    r = read(0,0)
    a = data.read(pressure.OUT/'exam/000.json.gz',data.read(pressure.OUT/'verified.json')['id'])['rows'][0]
    check(a['wave']==r['wave'],'抢攻对照不是同一起手')
    yield publish('pressure-first',w.Wave(*data.tuples(r['wave'])),'留费 · 五费先守再反打',
                  '起始 5 费。先架炮，等到第 224 刻才有 6 费。此时下猪还能留 2 费滚木。比较抢攻和只防守。',[
                      take('counter','先防后攻',r['new']),take('eager','有猪就下',a['results'][1]),
                      take('hold','只防守',r['old'])])


def air_examples():
    doc = data.read(change.OUT/'verified.json')
    check(doc['policy']==data.sha(change.OUT/'policy.json'),'防空策略版本不符')
    for n,j,tag,title,note in (
            (0,2,'bomb','先防后攻 · 等死亡炸弹结算','旧策略在第 320 刻结束观察。新版等到炸弹结算，再检查手牌和余费，确认留有滚木才下猪。'),
            (148,26,'timing','过桥防空 · 晚半秒架炮','对手第 36 刻下气球。切到换边席看旧打法的 384 点死亡伤害，再比较第 78 刻补炮的结果。')):
        a = data.read(change.OUT/'exam'/f'{n:03}.json.gz',doc['id'])['rows'][j]
        b = data.read(counter.OUT/'checked'/f'{n:03}.json.gz',data.read(counter.OUT/'verified.json')['id'])['rows'][j]
        check(a['wave']==b['wave'],'防空对照不一致')
        yield publish('counter-'+tag,w.Wave(*data.tuples(a['wave'])),title,note,
                      [take('air','新时机',a['new']),take('old','原时机',b['new'])])


def followups():
    from . import offline_followup as test
    doc = data.read(test.OUT/'verified.json')
    check(doc['policy']==data.sha(change.OUT/'policy.json'),'追击与反击策略不同')
    for n,j,title in ((0,0,'野猪后接正桶'), (2,9,'气球后接偏桶'), (4,3,'正桶后接野猪'), (6,6,'偏桶后接气球')):
        block = data.read(test.OUT/'exam'/f'{n:03}.json.gz',doc['id'])
        row = block['rows'][j]
        wave = w.Wave(*data.tuples(row['wave']))
        prior = block['info']['plans'][0]
        def measure(key):
            return dict(loss=[a for a,_ in row[key]],gain=[b for _,b in row[key]])
        check(not max(measure('reply')['loss']) and min(measure('idle')['loss']), '追击对照不成立')
        note = ('先守后攻。第 '+str(prior[1][0])+' 刻下野猪，再过 '+str(wave.red[2][0]-prior[1][0])+
                ' 刻对手亮出第三张。两条路线的前两手完全一致，对比留下的解牌能否保住两塔。')
        yield publish('pressure-relay',wave,'反打后再守 · '+title,note,[
            ('relay','留牌再守',prior+row['move'],measure('reply')),
            ('ignore','省掉末手',prior,measure('idle'))])


if __name__ == '__main__':
    data.write(pressure.OUT/'matches.json',dict(push=list(attack_examples()),
               pressure=list(pressure_examples()),air=list(air_examples()),relay=list(followups())))
