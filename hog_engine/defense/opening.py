"""Train a small first-card defence pilot from observed opening taps.

Only count a tap when the opponent actually opens before Hog. Each frequent
cell is tested on both lanes with disjoint training and review hands.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import random

from prepare import base
from teacher import checked
from hog_engine import learning, replays

from . import data, rank, waves as w

OUT = w.OUT.parent / 'hog26_opening_first_1229'
OPENING_SEED = 1844000000
OPENING_CARDS = 8
POINT_PAIRS = 3
MIN_COUNT = 4
MANA = (7607, 8100, 9300, 10000)
TRAIN_HANDS = 2 * len(MANA)
HANDS_PER_POINT = TRAIN_HANDS + 4
BUDGET = 16


def opening_event(row):
    plays = [a for a in row['actions'] if a[2] == 'play_card']
    if not plays:
        return None
    tick, own, _, card, x, y = plays[0]
    if (own or not card or x is None or y is None or not (0 <= x < 18000 and 0 <= y < 32000)
            or any(a[0] == tick for a in plays[1:])):
        return None
    # Only use our later troop taps to orient the map, never as policy inputs.
    orientation = sum(1 if v >= 16000 else -1 for _, mine, _, k, _, v in plays
                      if mine and k and v is not None and base(k) not in ('fireball', 'the-log'))
    if not orientation:
        return None
    x, y = x // 1000, y // 1000
    return base(card), min(x, 17 - x), 31 - y if orientation > 0 else y


def census(folder):
    files, digest = replays.sources(folder)
    counts = Counter()
    points = Counter()
    total = 0
    for row in checked(replays.rows(files, 'train'), 'train'):
        total += 1
        event = opening_event(row)
        if event is None:
            continue
        card, x, y = event
        counts[card] += 1
        points[(card, x, y)] += 1
    return counts, points, dict(split='train', views=sum(counts.values()), total=total,
                                first='opponent', min_count=MIN_COUNT, files=len(files), sha256=digest)


def build_manifest(folder, limit=OPENING_CARDS):
    counts, points, source = census(folder)
    cards = {}
    for card, total in counts.most_common(limit):
        ranked = sorted(
            ((x, y, n) for (key, x, y), n in points.items() if key == card),
            key=lambda v: (-v[2], v[0], v[1]),
        )
        pairs = [p for p in ranked[:POINT_PAIRS] if p[2] >= MIN_COUNT]
        if not pairs:
            continue
        cells = [(u, y) for x, y, _ in pairs for u in (x, 17 - x)]
        cards[card] = dict(
            samples=total,
            pairs=[dict(x=x, y=y, count=n) for x, y, n in pairs],
            train=cells,
        )
    return dict(source=source, cards=cards)


def tasks(manifest):
    # Partition the 70 possible hands as 35 complementary pairs. Even after
    # shuffling the hand and queue, no review four-card set occurs in fitting.
    pairs = [(hand, tuple(sorted(set(range(8)) - set(hand)))) for hand in w.HANDS if 3 in hand]
    random.Random(OPENING_SEED).shuffle(pairs)
    train, held = pairs[:25], pairs[25:]
    offset = 0
    for card_index, (card, info) in enumerate(manifest['cards'].items()):
        for point_index, (x, y) in enumerate(info['train']):
            for hand_index in range(HANDS_PER_POINT):
                seed = OPENING_SEED + card_index * 10000 + point_index * 100 + hand_index
                pool = train if hand_index < TRAIN_HANDS else held
                n = hand_index // 2
                hand = pool[(offset + n) % len(pool)][hand_index % 2]
                mana = MANA[(offset + n) % len(MANA)]
                yield seed, card, x, y, hand, mana
            offset += 1


def sample_task(task):
    seed, card, x, y, hand, mana = task
    wave = w.Wave(seed, w.deal(seed, hand), mana, ((0, card, 'base', x, y),))
    group = data.sample(wave, (), BUDGET)
    # Against a single opener, a scripted opponent never stops our return push.
    # Break tower-damage ties on elixir before crediting surviving defenders.
    def priority(i):
        pair = [w.Outcome(*v, ()) for v in group['actions'][i][1]]
        score = w.score(pair)
        return (*score[:2], pair[0].cost, *score[2:])
    group['reference'] = min(range(len(group['actions'])), key=priority)
    group['held'] = seed % 100 >= TRAIN_HANDS
    return group


def fit_pilot(groups, out, epochs=50):
    train = [g for g in groups if not g['held']]
    held = [(i, g) for i, g in enumerate(groups) if g['held']]
    hands = {frozenset(g['wave'][1][:4]) for g in train}
    if not train or not held or any(frozenset(g['wave'][1][:4]) in hands for _, g in held):
        raise ValueError('开局拟合和抽查必须各有独立的四张起手')
    net = rank.new(12293001)
    x, y, sizes = rank.batch(train)
    # Retain the usual auxiliary targets, changing only the ranking label.
    y[:, 0] = 0
    offset = 0
    for group in train:
        y[offset + group['reference'], 0] = 1
        offset += len(group['actions'])
    optimizer = learning.optimizer(net)
    history = []
    for epoch in range(1, epochs + 1):
        loss = rank.train_batch(net, optimizer, (x, y, sizes), epoch, .002)
        history.append(dict(epoch=epoch, train_nll=round(loss, 5)))
    model_rows = []
    for group_index, group in held:
        public = data.public(group)
        plans = [item[0] for item in group['actions']]
        scores = rank.predict(net, rank.features(public, plans))
        model_index = int(scores.argmax())
        selected = group['actions'][model_index]
        best_index = int(group['reference'])
        best = group['actions'][best_index]
        model_rows.append(dict(
            seed=group['wave'][0], enemy=group['wave'][3][-1][1],
            point=list(group['wave'][3][-1][3:]), hand=list(group['wave'][1][:4]),
            mana=group['wave'][2], group_index=group_index, next=public.next_card,
            candidates=len(plans), wait_loss=[v[0] for v in group['actions'][0][1]],
            model_overflow=group['overflow_milli'][model_index],
            best_overflow=group['overflow_milli'][best_index],
            model_index=model_index, best_index=best_index,
            model_plan=[list(v) for v in selected[0]],
            model_loss=[v[0] for v in selected[1]], model_cost=selected[1][0][2],
            best_plan=[list(v) for v in best[0]], best_loss=[v[0] for v in best[1]],
            best_cost=best[1][0][2],
        ))
    meta = dict(
        source='opponent moved first in fixed-deck training views', budget=BUDGET,
        priority='max_loss,total_loss,cost,transition', seed=12293001,
        groups=len(groups), train=len(train), held_out=len(held), epochs=epochs,
        model_inputs=rank.inputs(), history=history,
        code=data.sha(Path(__file__)), engine=w.e.S.L.VERSION,
    )
    rank.save(out / 'opening-pilot.npz', net, meta)
    meta['model_sha'] = data.sha(out / 'opening-pilot.npz')
    return meta, model_rows


def export(out, manifest, groups, fit_meta, rows):
    cards = {}
    for key, info in manifest['cards'].items():
        cards[key] = dict(info, name=w.CAT[key]['name_zh'])
    doc = dict(cards=cards, deck=[w.CAT[k]['name_zh'] for k in w.ORDER],
               groups=len(groups), fit=fit_meta, rows=rows,
               source=manifest['source'])
    template = Path(__file__).with_name('opening_report.html').read_text(encoding='utf8')
    payload = json.dumps(doc, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<', r'\u003c')
    (out / '开局点位与解牌.html').write_text(template.replace('__DATA__', payload), encoding='utf8')
    data.write(out / 'opening-data.json', doc)
    return doc


def run(out, jobs=6, cards=OPENING_CARDS):
    manifest = build_manifest(w.e.ROOT / 'samples/hog26-v2', cards)
    work = list(tasks(manifest))
    if not work:
        raise ValueError('没有满足频次要求的对手先手点位')
    print(dict(source=manifest['source'], cases=len(work), out=str(out)), flush=True)
    data.write(out / 'opening-manifest.json', manifest)
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        groups = []
        for group in pool.map(sample_task, work):
            groups.append(group)
            if len(groups) % 60 == 0:
                print(f'{len(groups)}/{len(work)}', flush=True)
    data.write(out / 'opening-groups.json.gz', groups)
    fit_meta, rows = fit_pilot(groups, out)
    doc = export(out, manifest, groups, fit_meta, rows)
    print(dict(cards=len(manifest['cards']), groups=len(groups), held_out=len(rows),
               views=manifest['source']['views'], out=str(out), model=fit_meta['model_sha']), flush=True)
    return doc


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=OUT)
    parser.add_argument('--cards', type=int, default=OPENING_CARDS)
    parser.add_argument('--jobs', type=int, default=6)
    args = parser.parse_args()
    run(args.out, args.jobs, args.cards)
