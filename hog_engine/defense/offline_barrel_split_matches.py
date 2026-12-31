"""Reproduce the one-tick Log deadline and the lane split in the shared PC viewer."""
from . import data, offline_barrel_split_exam as exam, offline_guide_matches as guide
from . import offline_next_wave as nxt, waves as w
from .offline_options import E, L, S
from .offline_review import check

OUT = exam.OUT
CASES = {
    2015000001: ('11 · 第 76 刻正桶，滚木刚好赶上',
                 '和前两局同一起手、炮位、出猪时刻。第 97 刻骷髅兵转出滚木，直到第 152 刻才付得起。从塔心滚两席零损，从塔后滚各漏一刀。'),
    2017012803: ('12 · 骷髅兵接偏桶，冰灵前移冻猪',
                 '冰人带中路猪，同路补偏桶。第 102 刻骷髅兵接桶，第 123 刻把冰灵放到塔前。上一轮两张小牌都留在塔边，换边各吃一锤。'),
    2017001604: ('13 · 反路偏桶，只补骷髅兵',
                 '左路的猪由炮和塔处理。右路偏桶改用骷髅兵，和上轮冰灵同为一费，双席各少掉 200 点。'),
    2019010105: ('14 · 新时机，3.61 费转冰人',
                 '第 110 刻见桶，骷髅兵转出冰人。先以冰灵接塔前，等到第 190 刻才补冰人。上轮两席掉 400、200。'),
    2019000109: ('15 · 仍漏刀，换边看塔损',
                 '架炮后手里和预览都没有滚木。两费补防仅把第一席从 400 降到 200，第二席仍掉 400。按双席零损判失败。'),
}


def boundary(d, op, t):
    # Only the last enemy tap moves. Reuse the exact RNG seed and the deal.
    wave = d._replace(red=(*d.red[:2], (t, *d.red[-1][1:])))
    pair = w.pair(wave, op)
    v = nxt.public(pair)
    plan = ((t+21, S, 3, 4), (152, L, 3, 6))
    check(v.next_card == L and S in v.hand and v.seen == wave.red and v.played == op
          and exam.fit.timing(v, 3) == 152-t, '转牌或费用不符')
    pay = []
    for c in pair:
        c.b.load(c.snapshot)
        exam.fit.ice.lessons.deploy(c, plan[0])
        slots = []
        for tick in (t+22, t+41, 151, 152):
            s = exam.fit.ice.lessons.pc.advance(c, tick)['players'][c.seat]
            slots.append((tick, w.e.keys()[w.ORDER[L]] in s['hand'], s['elixir_milli']))
        check(all(a[1] for a in slots)
              and [a[2] for a in slots[-2:]] == [1996, 2014], '实际回手或费用临界点变动')
        pay.append(slots)
    routes = []
    for key, name, p, hp in (
            ('split', '第 152 刻塔心滚木', plan, 0 if t == 76 else 200),
            ('back', '同刻塔后滚木', (plan[0], (152, L, 3, 4)), 200),
            ('light', '两费小牌', (plan[0], (t+60, E, 0, 7)), 200)):
        result = nxt.resolve(pair, p)
        check([a['loss'] for a in result] == [hp]*2, '临界点对照不符')
        routes.append((key, name, op+p, result))
    if t == 76:
        title, note = CASES[d.seed]
        check(exam.fit.defend(v) == plan, '原题在线选招不符')
    else:
        title = f'{t-65:02} · 第 {t} 刻正桶，滚木晚了 {76-t} 刻'
        note = (f'固定牌序、种子和起手 3.3 费。第 {t+21} 刻下骷髅兵，第 {t+22} 刻已看到滚木，'
                '第 152 刻才够费。塔心滚木仍漏一刀。这里强制对照三条路线，不计入验收分。')
    # The two timing controls are distinct records even though their seed is fixed.
    tag = 'tower' if t == 76 else f'tower-t{t}'
    item = guide.publish((tag, wave, title, note, routes, 152, str(t)))
    return dict(item, payment=pay, measured=t == 76)


def run():
    report = data.read(OUT/'verified.json', exam.stamp())
    check(report['policy'] == exam.fit.stamp(), '策略版本已改变')
    examples = {}
    for i, block in enumerate(exam.BLOCKS):
        batch = data.read(OUT/'parts'/f'{i:04}.json.gz', report['id'])
        check(data.tuples(batch['task']) == block, '验收分块错位')
        for doc in batch['rows']:
            for r in doc['rows']:
                seed = r['wave'][0]
                if seed in CASES:
                    check(seed not in examples, '重复回执')
                    examples[seed] = r
    records = []
    for seed, (title, note) in CASES.items():
        r = examples[seed]
        wave = w.Wave(*data.tuples(r['wave']))
        v = w.Public(*data.tuples(r['view']))
        p, q = (data.tuples(r[k]) for k in ('move', 'old'))
        pair = w.pair(wave, v.played)
        check(nxt.public(pair) == v and exam.fit.defend(v) == p
              and exam.fit.prev.defend(v) == q and nxt.resolve(pair, p) == r['pair']
              and nxt.resolve(pair, q) == r['prev'], '换边重打与存档不符')
        if seed == 2015000001:
            records.extend(boundary(wave, v.played, t) for t in (74, 75, 76))
            continue
        routes = [('split', '分路补防', v.played+p, r['pair']),
                  ('old', '上一轮', v.played+q, r['prev']),
                  ('omit', '省掉末手', v.played+p[:-1], None)]
        records.append(guide.publish(('tower', wave, title, note, routes, p[-1][0], str(seed))))
    for r in records:
        print(r['id'], {k: [s[0] for s in a] for k, a in r['scores'].items()})
    data.write(OUT/'matches.json', records)


if __name__ == '__main__':
    run()
