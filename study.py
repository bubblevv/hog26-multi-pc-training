"""Small CPU baseline for next-card imitation. Does nothing without --train."""
import argparse
from collections import Counter, defaultdict
from itertools import groupby
import gzip
import json

from prepare import ROOT, DECK, SAMPLES, base, same_setup


def examples(match):
    """Predict the type of the next own card immediately before each observed play.

    Observations are strictly before that clock tick. There is no hand oracle.
    """
    mine, theirs, seen_at, cycle = [], "-", None, -1
    for tick, batch in groupby(match["actions"], key=lambda a: a[0]):
        plays = [(own, base(card)) for _, own, kind, card, *_ in batch
                 if kind == "play_card" and card]
        last = mine[-1] if mine else "-"
        previous = mine[-2] if len(mine) > 1 else "-"
        enemy = theirs if seen_at is not None and tick - seen_at <= 100 else "-"
        keys = ["all", f"last:{last}", f"context:{last}/{enemy}",
                f"cycle:{previous}/{last}/{enemy}/{cycle}"]
        for own, card in plays:
            if own and card in DECK["cards"]:
                yield keys, card
        for own, card in plays:
            if own:
                if card == "hog-rider":
                    cycle = 0
                elif cycle >= 0:
                    cycle = min(4, cycle + 1)
                mine.append(card)
            else:
                theirs, seen_at = card, tick


def matches(paths, split, exact=False):
    for path in paths:
        with gzip.open(path, "rt", encoding="utf8") as stream:
            for line in stream:
                row = json.loads(line)
                if row["split"] != split:
                    continue
                if exact and same_setup(row["deck"], row.get("tower")) is not True:
                    continue
                yield row


def predict(counts, keys):
    probs = {card: 1 / len(DECK["cards"]) for card in DECK["cards"]}
    for key in keys:
        count = counts.get(key, Counter())
        total = count.total()
        probs = {c: (count[c] + 12 * p) / (total + 12) for c, p in probs.items()}
    return sorted(probs, key=probs.get, reverse=True)


def train(exact=False):
    if exact and not (DECK.get("setup", {}).get("cards") and DECK["setup"].get("tower")):
        raise SystemExit("尚未核对卡牌形态或塔兵，不能按完整配置筛选。")
    paths = sorted(SAMPLES.glob("part-*.jsonl.gz"))
    counts = defaultdict(Counter)
    train_tags = set()
    for row in matches(paths, "train", exact):
        train_tags.add(row["tag"])
        for keys, label in examples(row):
            for key in keys:
                counts[key][label] += 1
    if not counts:
        raise SystemExit("缺少训练样本，请先用 prepare.py 筛选对局。")
    common = counts["all"].most_common(1)[0][0]
    valid_tags = set()
    n = first = three = baseline = 0
    for row in matches(paths, "validation", exact):
        tag = row["tag"]
        if tag in train_tags:
            raise ValueError("Found a training game in the validation set")
        valid_tags.add(tag)
        for keys, label in examples(row):
            ranking = predict(counts, keys)
            n += 1
            first += ranking[0] == label
            three += label in ranking[:3]
            baseline += label == common
    if not n:
        raise SystemExit("验证样本不足，需增加回放分片。")
    metrics = {"train_games": len(train_tags), "validation_games": len(valid_tags),
               "validation_plays": n, "top1": first/n, "top3": three/n, "most_common": baseline/n}
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    target = out / ("imitation_exact.json" if exact else "imitation.json")
    target.write_text(json.dumps({"metrics": metrics, "counts": counts,
                                  "setup": DECK["setup"] if exact else None}), "utf8")
    print(f"训练 {len(train_tags)} 局，验证 {len(valid_tags)} 局，共验证 {n} 次出牌。")
    print(f"首选命中 {first/n:.1%}，前三命中 {three/n:.1%}，总猜最常用牌 {baseline/n:.1%}。")
    print("指标仅反映与记录中出牌的吻合程度。测试集仍保留。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", action="store_true", help="开始训练出牌预测基线")
    parser.add_argument("--exact", action="store_true", help="只保留与已核实的形态和塔兵一致的对局")
    args = parser.parse_args()
    if args.train:
        train(args.exact)
    else:
        print("训练未启动。需明确传入 --train 参数。")
