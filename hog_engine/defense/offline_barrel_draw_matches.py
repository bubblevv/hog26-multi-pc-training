"""Certify the actual elixir, draw and tower damage for the shared PC player."""
from . import data, offline_barrel_draw_exam as exam, offline_guide_matches as guide
from . import offline_next_wave as nxt, waves as w
from .offline_options import L, S
from .offline_review import check

CASES = {
    2007032401: ('01 · 差 0.004 费，等一刻从塔心滚',
                 '起手 3.3 费。炮后滚木还在下一张。第 100 刻先出骷髅兵，第 151 刻只有 1.996 费，第 152 刻才有 2.014 费。同一刻改从塔后滚，两席各掉 200。'),
    2007032402: ('02 · 外侧猪后反路正桶',
                 '同样先架炮，看到桶在反路才把骷髅兵放到右塔后。第 152 刻从右塔中心滚。切到上轮，换边看只漏一席的情况。'),
    2007032701: ('03 · 多 0.9 费，可以从塔后滚',
                 '和第 1 局牌序、敌方动作相同。起手提高到 4.2 费，滚木可在第 132 刻从塔后出手。'),
    1988000001: ('04 · 没有滚木，两费仍漏一刀',
                 '起手 3.3 费。架炮后预览是火球。骷髅兵接塔后，冰灵靠外下。两席仍各掉 200，判为漏防。'),
    1988000301: ('05 · 同一副牌，等冰人补塔侧',
                 '和第 4 局牌序、敌方动作相同，起手 4.2 费。第 158 刻补冰人时剩 2.021 费。省掉冰人可检查最后一手的作用。'),
    2017000005: ('06 · 新时机，过牌后等滚木',
                 '对手在野猪后第 69 刻出桶。炮后下一张是滚木，先出骷髅兵，再等到第 154 刻。'),
    2017000313: ('07 · 晚到正桶，等火球回费',
                 '起手 3.3 费，架炮转到火球。看到正桶后还要等费，直到第 211 刻用火球清场。'),
    2017000609: ('08 · 新牌序，骷髅兵转出冰人',
                 '起手 3.78 费。第 132 刻出骷髅兵转冰人，第 154 刻先补冰灵，最后用冰人接外侧。'),
}


def certify(wave, view, p):
    """Inspect actual seats one tick before each payment and at the tap."""
    results = []
    pair = w.pair(wave, view.played)
    check(nxt.public(pair) == view and exam.fit.defend(view) == p, '实时选招与验收不同')
    for c in pair:
        c.b.load(c.snapshot)
        steps = []
        for m in p:
            tick, k, _, _ = m
            before = exam.fit.ice.lessons.pc.advance(c, max(view.tick, tick-1))
            state = exam.fit.ice.lessons.pc.advance(c, tick)
            steps.append((tick, k, before['players'][c.seat]['elixir_milli'],
                          state['players'][c.seat]['elixir_milli']))
            exam.fit.ice.lessons.deploy(c, m)
        results.append(steps)
    check(results[0] == results[1], '分席费用不一致')
    return results[0]


def run():
    report = data.read(exam.OUT/'verified.json', exam.stamp())
    check(report['policy'] == exam.fit.stamp(), '接桶策略变化')
    found = {}
    for idx, block in enumerate(exam.BLOCKS):
        part = data.read(exam.OUT/'parts'/f'{idx:04}.json.gz', report['id'])
        check(data.tuples(part['task']) == block, '分块错位')
        for doc in part['rows']:
            for r in doc['rows']:
                seed = r['wave'][0]
                if seed in CASES:
                    check(seed not in found, '重复示范')
                    found[seed] = r
    check(set(found) == set(CASES), '缺少示范')
    records = []
    for seed, (title, note) in CASES.items():
        r = found[seed]
        wave = w.Wave(*data.tuples(r['wave']))
        v = w.Public(*data.tuples(r['view']))
        p, q = data.tuples(r['move']), data.tuples(r['old'])
        steps = certify(wave, v, p)
        routes = [('draw', '按回手与费用', v.played+p, r['pair']),
                  ('old', '上轮接法', v.played+q, r['prev'])]
        if seed in (2007032401, 2007032402):
            check(steps[-1] == (152, L, 1996, 2014) and v.next_card == L and p[0][1] == S,
                  '等费或过牌记录不同')
            back = (*p[:-1], (*p[-1][:3], 4))
            routes.append(('back', '同刻从塔后滚', v.played+back, None))
        routes.append(('omit', '省掉末手' if len(p) > 1 else '只架炮', v.played+p[:-1], None))
        job = ('tower', wave, title, note, routes, p[-1][0], str(seed))
        item = guide.publish(job)
        item['payments'] = steps
        scores = item['scores']
        check([s[0] for s in scores['draw']] == ([200, 200] if seed == 1988000001 else [0, 0]),
              '展示成绩与说明不同')
        if 'back' in scores:
            check([s[0] for s in scores['back']] == [200, 200], '滚木起点对照不符')
        print(seed, {k: [a[0] for a in row] for k, row in scores.items()}, flush=True)
        records.append(item)
    data.write(exam.OUT/'matches.json', records)


if __name__ == '__main__':
    run()
