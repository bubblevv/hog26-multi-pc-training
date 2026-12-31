"""Build the first automatic error-review loop for late Cannon timing.

The lesson is deliberately narrow. It uses only Giant single-card waves, keeps
the existing pilot frozen while making labels, and evaluates a separately saved
pilot on unused Giant hands. Every candidate is replayed in both seats before
it can enter the lesson or the report.
"""
import argparse
import copy
import time
from pathlib import Path

import numpy as np

from hog_engine import learning
from . import data, policy, rank, real_wave, search, waves as w


PILOT = data.ROOT / "output/hog_engine/hog26_defense_golden_1229/pilot-1-2.npz"
OUT = data.ROOT / "output/hog_engine/hog26_distill_timing_1229"
BUDGET = 8
CANNON = w.ORDER.index("cannon")
FORMS = ("base", "ev1", "hero")
TRAIN_RANGE = range(0, 24)
DEVELOPMENT_RANGE = range(24, 32)
HELD_OUT_RANGE = range(60, 70)
LATE_OFFSETS = (30, 70, 130, 190, 240, 270, 289)
REAL_WAVE = OUT / "real-wave.json"


def unique(items):
    return list(dict.fromkeys(items))


def wave_json(wave):
    return [wave.seed, list(wave.blue), wave.mana,
            [list(move) for move in wave.red]]


def from_json(value):
    return w.Wave(int(value[0]), tuple(value[1]), int(value[2]),
                  tuple(tuple(move) for move in value[3]))


def timing_offsets(source=None):
    """Combine replay-observed delays with a small late-timing diagnostic grid."""
    if source is None and REAL_WAVE.exists():
        source = data.read(REAL_WAVE)
    observed = ()
    if source is not None:
        histogram = source.get("delay_histogram", {})
        ranked = sorted(((int(delay), count) for delay, count in histogram.items()),
                        key=lambda item: (-item[1], item[0]))
        observed = tuple(delay for delay, _ in ranked[:7])
    return tuple(sorted(set(observed + LATE_OFFSETS)))


def late_cannon_plans(public, offsets=None):
    """Return timing hypotheses that fit the visible Giant state.

    The offsets are a search grid. They are not a rule for live play. The
    model and the simulator still choose among the grid and existing plans.
    """
    _, key, _, x, _ = search.focus(public)
    if key != "giant" or CANNON not in public.hand:
        return []
    cell_x = 8 if x < 9 else 9
    result = []
    for offset in timing_offsets() if offsets is None else offsets:
        tick = max(public.ready, public.tick + offset)
        if tick > public.tick + 300:
            continue
        result.append(((tick, CANNON, cell_x, 9),))
    return result


def load_pilot(path=PILOT):
    if not path.exists():
        raise FileNotFoundError(f"缺少冻结单牌试训模型 {path}")
    return rank.load(path)[0]


def replays(cases, plans):
    rows = []
    for plan in unique(plans):
        pair = search.try_pair(cases, plan)
        if pair is not None:
            rows.append((plan, pair))
    if not rows or rows[0][0] != ():
        raise RuntimeError("错题候选缺少留费对照")
    return rows


def lesson_group(wave, net, offsets=None):
    cases = w.pair(wave, ())
    public = cases[0].public
    baseline = policy.respond(cases, net, BUDGET).plan
    candidates = replays(cases, [(), baseline, *late_cannon_plans(public, offsets)])
    best = min(range(len(candidates)), key=lambda i: w.score(candidates[i][1]))
    if best == 0:
        raise RuntimeError(f"这组起手没有形成可教学的出牌差别 {wave.seed}")
    return dict(
        wave=wave_json(wave),
        public=public,
        best=best,
        actions=[(plan, [value[:10] for value in pair])
                 for plan, pair in candidates],
        baseline=list(baseline),
        hypotheses=[list(plan[0]) for plan, _ in candidates
                    if len(plan) == 1 and plan[0][1] == CANNON],
    )


def source_waves(split, indices):
    result = []
    for form in FORMS:
        waves = w.singles(("giant", form), split)
        selected = waves if split == "test" else [waves[i] for i in indices]
        result.extend(wave for wave in selected if CANNON in wave.blue[:4])
    return result


def metric(net, groups):
    total = correct = top3 = 0
    for group in groups:
        plans = [item[0] for item in group["actions"]]
        scores = rank.predict(net, rank.features(data.public(group), plans))
        order = np.argsort(-scores, kind="stable")
        total += 1
        correct += int(int(order[0]) == group["best"])
        top3 += int(group["best"] in order[:3])
    return dict(groups=total, top1=round(correct / total, 5) if total else None,
                top3=round(top3 / total, 5) if total else None)


def fit(train, development, initial, epochs=15, rate=0.0007):
    x, y, sizes = rank.batch(train)
    vx, vy, vsizes = rank.batch(development)
    net = {key: value.copy() for key, value in initial.items()}
    optimizer = learning.optimizer(net)
    history = []
    best_net = copy.deepcopy(net)
    best_key = (-1.0, -1.0)
    for epoch in range(1, epochs + 1):
        loss = rank.train_batch(net, optimizer, (x, y, sizes), epoch, rate)
        dev = metric(net, development)
        row = dict(epoch=epoch, train_nll=round(float(loss), 5), **dev)
        history.append(row)
        key = (dev["top1"], dev["top3"])
        if key > best_key:
            best_key = key
            best_net = copy.deepcopy(net)
    return best_net, dict(epochs=epochs, history=history,
                          selected=best_key, train_groups=len(train),
                          development_groups=len(development))


def shortlist(cases, net, extras=()):
    public = cases[0].public
    plans = unique([(), *extras, *search.options(public)[1:]])
    ordered = rank.sort(net, public, plans)
    rows = []
    for plan in ordered:
        pair = search.try_pair(cases, plan)
        if pair is None:
            continue
        rows.append((plan, pair))
        if len(rows) == BUDGET:
            break
    if not rows or rows[0][0] != ():
        raise RuntimeError("评测候选缺少留费对照")
    index = min(range(len(rows)), key=lambda i: w.score(rows[i][1]))
    plan, pair = rows[index]
    return dict(plan=plan, loss=[value.loss for value in pair],
                cost=max(value.cost for value in pair),
                counter=[value.counter for value in pair],
                healthy=[value.healthy for value in pair],
                considered=len(rows))


def evaluate(waves, warmup, distilled, offsets=None):
    records = []
    for wave in waves:
        cases = w.pair(wave, ())
        extras = late_cannon_plans(cases[0].public, offsets)
        records.append(dict(
            seed=wave.seed,
            form=wave.red[-1][2],
            point=list(wave.red[-1][3:]),
            warmup=shortlist(cases, warmup),
            expanded=shortlist(cases, warmup, extras),
            distilled=shortlist(cases, distilled, extras),
        ))
    return records


def score_records(records):
    result = {}
    for name in ("warmup", "expanded", "distilled"):
        items = [row[name] for row in records]
        result[name] = dict(
            groups=len(items),
            zero=sum(not any(item["loss"]) for item in items),
            total_loss=sum(sum(item["loss"]) for item in items),
            average_loss=round(sum(sum(item["loss"]) for item in items) /
                               max(1, 2 * len(items)), 3),
            cost=sum(item["cost"] for item in items),
        )
    baseline = result["warmup"]
    for name in ("expanded", "distilled"):
        result[name]["better_than_warmup"] = sum(
            max(row[name]["loss"]) < max(row["warmup"]["loss"])
            for row in records)
        result[name]["worse_than_warmup"] = sum(
            max(row[name]["loss"]) > max(row["warmup"]["loss"])
            for row in records)
        result[name]["same_as_warmup"] = len(records) - (
            result[name]["better_than_warmup"] + result[name]["worse_than_warmup"])
        result[name]["delta_total_loss"] = result[name]["total_loss"] - baseline["total_loss"]
    return result


def coach_queue(groups, records, offsets):
    cases = []
    for group in groups:
        actions = []
        for plan, raw in group["actions"]:
            pair = [w.Outcome(*row, ()) for row in raw]
            actions.append(dict(plan=[list(move) for move in plan],
                                loss=[value.loss for value in pair],
                                score=list(w.score(pair))))
        cases.append(dict(seed=group["wave"][0], split="development",
                          public=group["public"], baseline=group["baseline"],
                          hypotheses=group["hypotheses"], actions=actions,
                          selected=group["best"]))
    return dict(
        lesson="giant-cannon-timing",
        objective="沉底巨人已经出现且加农炮在手时，判断立即架炮、等待或过牌的时机",
        coach_decision=("先把观察到的晚架炮作为候选时间网格交给模拟器裁决，"
                        "不把某个秒数写成固定规则"),
        validation="每个候选都在同一起手的两个席位复算，训练区和留出区分开",
        timing_offsets=list(offsets),
        cases=cases,
        held_out=[dict(seed=row["seed"], form=row["form"], point=row["point"])
                  for row in records],
        artifacts={"queue": "coach-queue.json", "fit": "timing-pilot-fit.json",
                   "evaluation": "timing-evaluation.json"},
    )


def write_markdown(out, fit_meta, summary, queue):
    lines = [
        "# 2.6 速猪自动错题闭环第一课",
        "",
        "本课只处理沉底巨人已经出现、加农炮在四张手牌里的防守时机。",
        "候选时间来自一个有限网格，每条路线都用相同起手换边后由 RoyaleSim 复算。",
        "模拟器发现的局部收益会写入旁路小模型，正式推荐模型保持冻结。",
        "",
        "## 训练与复盘",
        "",
        f"训练样本 {fit_meta['train_groups']} 组，开发样本 {fit_meta['development_groups']} 组。",
        f"小模型按开发集首选命中率选取轮次，选中指标为 {fit_meta['selected']}。",
        "",
        "## 未参与拟合的巨人起手",
        "",
        "| 策略 | 组数 | 两席零塔损 | 合计塔损 | 相对冻结模型改善 | 相对冻结模型退步 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, label in (("warmup", "冻结模型"), ("expanded", "冻结模型加晚架炮候选"),
                        ("distilled", "吸收时机样本的小模型")):
        row = summary[name]
        lines.append(f"| {label} | {row['groups']} | {row['zero']} | {row['total_loss']} | "
                     f"{row.get('better_than_warmup', 0)} | {row.get('worse_than_warmup', 0)} |")
    lines += [
        "",
        "这里的改善只代表本批固定脚本和起手。它还不能证明整局胜率提高。",
        "如果扩展候选后在新起手退步，流程会把这类错题留在队列里，不会自动替换冠军。",
        "",
        "## 产物",
        "",
        "- `coach-queue.json` 保存局面、候选、两席结果和留出起手",
        "- `timing-pilot.npz` 保存旁路小模型",
        "- `timing-pilot-fit.json` 保存训练轮次和开发集指标",
        "- `timing-evaluation.json` 保存未参与拟合的配对评测",
    ]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf8")


def run(out=OUT, epochs=15):
    started = time.monotonic()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    real = real_wave.run(out)
    offsets = timing_offsets(real)
    warmup = load_pilot()
    train_waves = source_waves("train", TRAIN_RANGE)
    dev_waves = source_waves("train", DEVELOPMENT_RANGE)
    held_out_waves = source_waves("test", HELD_OUT_RANGE)
    if not train_waves or not dev_waves or not held_out_waves:
        raise RuntimeError("沉底巨人时机流程缺少训练、开发或留出起手")
    train = [lesson_group(wave, warmup, offsets) for wave in train_waves]
    development = [lesson_group(wave, warmup, offsets) for wave in dev_waves]
    fit_net, fit_meta = fit(train, development, warmup, epochs=epochs)
    rank.save(out / "timing-pilot.npz", fit_net, dict(
        lesson="giant-cannon-timing", parent=data.sha(PILOT),
        train_source="giant train indices 0-23", development_source="giant train indices 24-31",
        held_out_source="giant test indices 60-69", **fit_meta))
    records = evaluate(held_out_waves, warmup, fit_net, offsets)
    summary = score_records(records)
    queue = coach_queue(development, records, offsets)
    data.write(out / "coach-queue.json", queue)
    data.write(out / "timing-evaluation.json", dict(
        parent=data.sha(out / "timing-pilot.npz"), summary=summary, rows=records,
        seconds=round(time.monotonic() - started, 1)))
    fit_meta = dict(fit_meta, parent=data.sha(PILOT), model_sha=data.sha(out / "timing-pilot.npz"))
    data.write(out / "timing-pilot-fit.json", fit_meta)
    write_markdown(out, fit_meta, summary, queue)
    print(dict(out=str(out), train=len(train), development=len(development),
               held_out=len(held_out_waves), summary=summary,
               seconds=round(time.monotonic() - started, 1)), flush=True)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--epochs", type=int, default=15)
    args = parser.parse_args()
    run(args.out, args.epochs)
