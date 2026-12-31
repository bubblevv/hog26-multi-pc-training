"""Audit each PC receipt, then publish only independently replayed examples."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path

from . import data, offline_collect as pc, offline_exam as exam, offline_policy as policy, waves as w
from . import offline_options as op
from tools.hog_lab import matches


def check(test, message):
    if not test:
        raise ValueError(message)


def check_result(model, wave, depth, entry):
    """Derive all visible previews and refill times independently from the deal."""
    hand = list(wave.blue[:4])
    public = w.Public(w.DELAY, w.DELAY, tuple(hand), wave.blue[4], policy.RESPONSE_MANA,
                      wave.red, (), (), ())
    action = policy.respond(model, public, depth)
    plans = data.tuples(entry['plan'])
    previous = 20
    mana = wave.mana
    fills = []
    for index, (at, card, x, y) in enumerate(plans):
        check(at > previous and 0 <= x < 18 and 0 <= y < 32 and card in wave.blue[:depth],
              '出牌顺序、落点或可用卡牌错误')
        position = wave.blue.index(card)
        if position >= 4:
            check(position-4 < index and fills[position-4] <= at, '提前使用轮转牌')
        mana -= w.COST[card]*1000
        check(mana+at*1000//56 >= 0, '费用不足')
        fills.append(max(at+1, fills[-1]+20 if fills else 0))
        previous = at
    check(len(plans) <= 4 and len({m[1] for m in plans}) == len(plans), '重复用牌')
    check(entry['cost']*1000 == wave.mana-mana and len(entry['loss']) == 2 and
          all(type(hp) is int and 0 <= hp <= w.e.HP for hp in entry['loss']), '两席结算错误')
    cursor = 0
    for i, (tick, live, draw, balance) in enumerate(entry['views']):
        check(action is not None and action.observe_at == tick and
              action.actions == plans[cursor:cursor+len(action.actions)], '选招时间不符')
        cursor += len(action.actions)
        dealt = sum(t <= tick for t in fills[:cursor])
        spent = {m[1] for m in plans[:cursor]}
        check(dealt == i+1 and dealt+5 <= depth and draw == wave.blue[4+dealt]
              and sorted(live) == sorted(set(wave.blue[:4+dealt])-spent)
              and balance == wave.mana + tick*1000//56 - sum(w.COST[k]*1000 for k in spent),
              '预览、手牌或回费不符')
        action = action.resume(tick, live, draw, balance)
    check(action is not None and action.observe_at is None and action.actions == plans[cursor:],
          '缺少预览或最后的出牌不同')


def audit(out, topic, model):
    signature = data.signature(Path(exam.__file__), Path(pc.__file__), Path(op.__file__),
                               Path(policy.__file__), out/'policy.json')
    rows = []
    paths = {}
    groups = defaultdict(list)
    for index in range(70):
        for right in pc.SIDES:
            doc = data.read(exam.filename(out, topic, index, right), signature)
            check((doc['topic'], doc['index'], doc['right']) == (topic, index, right), '分区错误')
            for wave, row in zip(exam.deals(topic, index, right), doc['rows'], strict=True):
                check(wave == data.tuples(row['wave']), '未固定牌序或对手')
                seed = wave.seed
                groups[(right, wave.blue[:6])].append(row)
                for depth, entry in zip(exam.DEPTHS, row['results'], strict=True):
                    check_result(model, wave, depth, entry)
                    for known, end in ((5, 1), (6, 3), (depth, 4)):
                        key = (right, depth, wave.blue[:known], end)
                        prefix = entry['plan'][:end]
                        check(paths.setdefault(key, prefix) == prefix, '使用了尚未亮出的手牌')
                rows.append(row)
    check(len(groups) == 1680 and all(len(g) == 2 and
          g[0]['wave'][1][6:] == g[1]['wave'][1][6:][::-1] for g in groups.values()),
          '第七、八张牌没有完整互换')
    check(len(rows) == len({r['wave'][0] for r in rows}) == 3360, '起手不完整')
    return rows, groups


def stats(rows):
    result = dict(pairs=len(rows))
    for i, depth in enumerate(exam.DEPTHS):
        runs = [r['results'][i] for r in rows]
        used = [entry for entry, row in zip(runs, rows, strict=True)
                if any(m[1] == row['wave'][1][depth-1] for m in entry['plan'])]
        result[str(depth)] = dict(passed=sum(max(r['loss']) == 0 for r in runs),
            loss=sum(sum(r['loss']) for r in runs), cost=sum(r['cost'] for r in runs),
            used=len(used), passed_used=sum(not max(r['loss']) for r in used),
            worst=dict(Counter(max(r['loss']) for r in runs)))
    for before, after in ((0, 1), (1, 2), (0, 2)):
        pairs = [(row['results'][before], row['results'][after]) for row in rows]
        result[f'{before+5}-{after+5}'] = dict(
            better=sum(sum(a['loss']) > sum(b['loss']) for a, b in pairs),
            worse_seats=sum(v > u for a, b in pairs for u, v in zip(a['loss'], b['loss'], strict=True)),
            regressed=[row['wave'][0] for row in rows if max(row['results'][before]['loss']) == 0
                       and max(row['results'][after]['loss']) > 0])
    return result


def publish(row, stem, title, note):
    wave = w.Wave(*data.tuples(row['wave']))
    labels = ('仅到第五张', '可转第六张', '可转第七张')
    plans = {f'draw{5+i}':(labels[i], row['results'][i]['plan']) for i in (2, 1, 0)}
    plans['wait'] = ('不出牌', ())
    doc = matches.certify(matches.from_wave(wave, title, plans, note))
    for i, route in zip((2, 1, 0), doc['routes'][:3], strict=True):
        check([s[0] for s in route['pair']] == row['results'][i]['loss'] and
              all(s[2] == row['results'][i]['cost'] for s in route['pair']), '独立逐刻复算不同')
    matches.save(stem, doc)
    check(matches.read(stem) == doc, '存档回读不同')
    print(stem, [r['pair'][0][:3] for r in doc['routes']], flush=True)
    return stem


def examples(topic, rows, groups):
    enemy = w.CAT[op.TOPICS[topic][0]]['name_zh']
    def priority(r):
        a, b, c = r['results']
        return (not max(c['loss']), sum(b['loss'])-sum(c['loss']),
                sum(a['loss'])-sum(c['loss']), -c['cost'], -r['wave'][0])
    def uses(r):
        return any(m[1] == r['wave'][1][6] for m in r['results'][2]['plan'])
    chosen = [g for g in groups.values() if all(uses(r) for r in g)]
    if chosen:
        group = max(chosen, key=lambda g: (sum(not max(r['results'][2]['loss']) for r in g),
                                          max(map(priority, g))))
        stem = f"pc-cycle-{topic}-{group[0]['wave'][0]}"
        result = []
        for suffix, r in zip(('a', 'b'), sorted(group, key=priority, reverse=True), strict=True):
            key = w.ORDER[r['wave'][1][6]]
            name = w.CAT[key]['name_zh']
            plan = r['results'][2]['plan']
            at = plan[-1][0]
            reveal = r['results'][2]['views'][-1][0]
            note = (f'两局前六张、敌方落点和起始圣水一致。第 {reveal} 刻看到{name}，'
                    f'第 {at} 刻打出。点「换第七张」可比较另一种顺序。'
                    '可切换下方路线，比较限制用牌深度后的塔损。')
            result.append(publish(r, stem+'-'+suffix, f'过牌防{enemy} · 第七张{name}', note))
        return result
    r = max(rows, key=priority)
    detail = '正桶' if topic == 'barrel' else '偏桶' if topic == 'offset' else enemy
    return [publish(r, f"pc-draw-{topic}-{r['wave'][0]}", f'离线解牌 · {detail}',
                    '上限指本波可使用的最深牌位。出牌前只看当前手牌和可见下一张。相同路线表示本局多过牌没有改变选招。')]


def review(out, publish_matches=False):
    model = data.read(out/'policy.json')['model']
    result = dict(model=data.sha(out/'policy.json'), topics={})
    ids = {}
    all_rows = []
    for topic in op.TOPICS:
        rows, groups = audit(out, topic, model)
        report = stats(rows)
        print(topic, report, flush=True)
        result['topics'][topic] = report
        all_rows.extend(rows)
        if publish_matches:
            ids[topic] = examples(topic, rows, groups)
    check(len(all_rows) == len({r['wave'][0] for r in all_rows}), '种子重复')
    result['total'] = stats(all_rows)
    print('total', result['total'], flush=True)
    data.write(out/'verified.json', result)
    if publish_matches:
        data.write(out/'matches.json', ids)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=pc.OUT)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    review(args.out, args.publish)
