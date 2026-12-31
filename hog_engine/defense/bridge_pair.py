"""Train a small Hog-bridge response ranker for Ice Golem + Skeletons.

This is a separate drill model. It does not replace the general defence model.
The card taps may be one simulator tick apart (50 ms); RoyaleSim rejects two
same-player card deployments in one tick.
"""
from __future__ import annotations

import argparse
import hashlib
import time
from pathlib import Path

import numpy as np

from . import data, fit, rank, search, waves as w

ROOT = w.e.ROOT
DEFAULT_OUT = ROOT / "output/hog_engine/hog26_hog_bridge_pair_timing_1229"
BASE = ROOT / "output/hog_engine/hog26_defense_exact_1229"
BASE_MODEL = BASE / "single.npz"

# Card indices in the fixed 2.6 deck. Both routes start at the first visible
# response tick and place the second card one 50 ms simulator tick later.
ROUTES = {
    "left": ((4, 3, 10), (2, 3, 10)),
    "right": ((2, 16, 10), (4, 14, 11)),
}
DEALS = (
    (2, 4, 0, 1, 3, 5, 6, 7),
    (0, 2, 4, 1, 3, 5, 6, 7),
    (4, 0, 2, 1, 5, 3, 6, 7),
    (1, 4, 3, 2, 5, 0, 6, 7),
)


def route_plans(public):
    if len(public.seen) != 1:
        return ()
    tick, key, _, x, y = public.seen[0]
    if key != "hog-rider" or y != 17 or x not in (1, 16):
        return ()
    if not {2, 4} <= set(public.hand):
        return ()
    plans = []
    for name, (first, second) in ROUTES.items():
        # Keep the left response immediate. The searched right-lane body block
        # also works at the public post's 2.00 s timing, which leaves one tap
        # before it; use the first visible moment at or after tick 40.
        at = public.tick if name == "left" else max(public.tick, 40)
        plans.append(((at, first[0], first[1], first[2]),
                      (at + 1, second[0], second[1], second[2])))
    return tuple(plans)


def candidates(public):
    """Normal legal options plus the two hand-crafted 50 ms bridge routes."""
    plans = list(search.options(public))
    plans.extend(route_plans(public))
    return list(dict.fromkeys(plans))


def choose(public, net):
    """Return the highest-ranked candidate for an applicable bridge-Hog state."""
    if not route_plans(public):
        return None
    plans = candidates(public)
    scores = rank.predict(net, rank.features(public, plans))
    return plans[int(np.argmax(scores))]


def load(path=DEFAULT_OUT / "bridge-pair.npz"):
    net, meta = rank.load(path)
    if meta.get("base") != data.sha(BASE_MODEL):
        raise ValueError("专项权重对应的通用单牌模型已变化")
    return net, meta


def play(case, plan):
    """Roll out a candidate, permitting one-tick spacing for this special pair."""
    case.b.load(case.snapshot)
    t = case.now
    state = case.state()
    if state["game_over"]:
        return None
    clear = t if not w.threats(state, case.foe) else None
    for move in plan:
        at, card, x, y = move
        if at < t or at > t + 300:
            return None
        if at > t:
            case.b.step([], at - t)
            t = at
            state = case.state()
        if state["game_over"] or not w.threats(state, case.foe):
            return None
        player = state["players"][case.seat]
        card_id = w.e.keys()[w.ORDER[card]]
        if card_id not in player["hand"]:
            return None
        cmd = (case.seat, player["hand"].index(card_id), *w.e.S.L.centre(x, y, case.seat))
        receipt, = case.b.step([cmd], 1)
        if receipt[1] or receipt[0] != card_id or receipt[2] != w.START + t:
            return None
        t += 1
        state = case.state()
        if clear is None and not w.threats(state, case.foe):
            clear = t

    while not state["game_over"] and any(
        w.e.active(state, side) or w.pending_damage(state, side) for side in (0, 1)
    ):
        if t >= 6200:
            raise RuntimeError("桥头野猪专项推演超时")
        case.b.step([], min(100, 6200 - t))
        state = case.state()
        t = state["tick"] - w.START
        if clear is None and not w.threats(state, case.foe):
            clear = t

    tower_hp = state["players"][case.seat]["tower_hp"]
    foe_hp = state["players"][case.foe]["tower_hp"]
    loss = max(0, w.e.HP - sum(tower_hp))
    gain = max(0, w.e.HP - sum(foe_hp))
    cost = sum(w.COST[card] for _, card, _, _ in plan)
    clear = t if clear is None else clear
    return w.Outcome(loss, gain, cost, 0, 0, 0, 0, 0, clear, t, ())


def group(seed, deck, hog_x):
    wave = w.Wave(seed, deck, 10000, ((0, "hog-rider", "base", hog_x, 17),))
    cases = w.pair(wave, ())
    plans = candidates(cases[0].public)
    actions = []
    for plan in plans:
        pair = tuple(play(case, plan) for case in cases)
        if any(result is None for result in pair):
            continue
        actions.append((plan, [tuple(result[:10]) for result in pair]))
    if not actions or actions[0][0] != ():
        raise RuntimeError("桥头野猪候选表缺少留费对照")
    best = min(range(len(actions)), key=lambda i: w.score(
        tuple(w.Outcome(*raw, ()) for raw in actions[i][1])))
    return dict(wave=wave, public=tuple(cases[0].public), best=best, actions=actions)


def make_groups(first_seed, n_per_lane):
    rows = []
    for lane_index, hog_x in enumerate((1, 16)):
        for i in range(n_per_lane):
            deck = DEALS[i % len(DEALS)]
            seed = first_seed + lane_index * 1000 + i
            row = group(seed, deck, hog_x)
            rows.append(row)
            if (i + 1) % 4 == 0 or i + 1 == n_per_lane:
                print(f"seed block {first_seed} lane={hog_x} {i + 1}/{n_per_lane}", flush=True)
    return rows


def blocks(groups):
    return fit.chunks(groups)


def metrics(net, groups):
    total = zero = chosen_route = exact = 0
    worst = total_loss = total_cost = 0
    for row in groups:
        public = data.public(row)
        plans = [action[0] for action in row["actions"]]
        scores = rank.predict(net, rank.features(public, plans))
        index = int(np.argmax(scores))
        chosen = row["actions"][index]
        pair = tuple(w.Outcome(*raw, ()) for raw in chosen[1])
        losses = [result.loss for result in pair]
        total += 1
        zero += int(not any(losses))
        chosen_route += int(chosen[0] in route_plans(public))
        exact += int(w.score(pair) == w.score(tuple(
            w.Outcome(*raw, ()) for raw in row["actions"][row["best"]][1])))
        worst += max(losses)
        total_loss += sum(losses)
        total_cost += pair[0].cost
    return dict(groups=total, zero_loss=zero, selected_route=chosen_route,
                teacher_score_matches=exact, mean_worst_tower_loss=round(worst / total, 2),
                mean_two_seat_tower_loss=round(total_loss / total, 2),
                mean_elixir_cost=round(total_cost / total, 3))


def baseline_metrics(net, groups):
    """Score the same candidate menus with the frozen general single-card net."""
    return metrics(net, groups)


def train(out, epochs=80):
    out.mkdir(parents=True, exist_ok=True)
    if (out / "bridge-pair.npz").exists():
        raise FileExistsError(f"已有专项权重：{out / 'bridge-pair.npz'}")
    start = time.monotonic()
    train_rows = make_groups(2026131000, 16)
    dev_rows = make_groups(2026133000, 4)
    test_rows = make_groups(2026134000, 8)
    source = hashlib.sha256((
        data.signature(Path(__file__), Path(search.__file__), Path(rank.__file__))
        + data.sha(BASE_MODEL)
        + str(ROUTES)
    ).encode()).hexdigest()

    data.write(out / "bridge-pair-data.json.gz", dict(
        id=source, train=train_rows, development=dev_rows, test=test_rows))

    baseline, _ = __import__("hog_engine.defense.practice", fromlist=["load"]).load(BASE, False)
    print("General model, same candidate menu:", baseline_metrics(baseline, test_rows), flush=True)

    seed = 20261229
    initial = rank.new(seed)
    history = []
    _, chosen_epoch = fit.learn(initial, blocks(train_rows), blocks(dev_rows),
                                epochs, 0.002, seed, history=history)
    final, _ = fit.learn(initial, blocks(train_rows + dev_rows), [],
                         chosen_epoch, 0.002, seed, verbose=False)
    path = out / "bridge-pair.npz"
    meta = dict(stage=1, seed=seed, epochs=chosen_epoch, blocks=1,
                source=source, base=data.sha(BASE_MODEL),
                problem="single bridge Hog; Ice Golem + Skeletons; 50 ms card gap",
                train_groups=len(train_rows), development_groups=len(dev_rows),
                test_groups=len(test_rows), routes={k: v for k, v in ROUTES.items()},
                history=history)
    rank.save(path, final, meta)
    restored, _ = rank.load(path)
    if any(not np.array_equal(final[k], restored[k]) for k in final):
        raise RuntimeError("桥头野猪权重复读不一致")

    report = dict(meta, sha256=data.sha(path),
                  general_model=baseline_metrics(baseline, test_rows),
                  bridge_pair_model=metrics(restored, test_rows),
                  seconds=round(time.monotonic() - start, 1))
    data.write(out / "bridge-pair-fit.json", report)
    (out / "README.md").write_text(
        "# 桥头野猪小骷髅 + 冰人专项\n\n"
        "该旁路排序模型只在单张基础野猪从精确桥头格出现、且小骷髅与冰人都在起手时使用。"
        "按 2.6 速猪固定八张牌、16 级、公主塔、10 费、RoyaleSim 0.1.76 训练。"
        "两张牌在模拟器中相隔一刻（50 ms），无法在同一模拟刻提交两张牌。\n\n"
        "训练、开发、留出起手和两席换边的塔损及用费见 `bridge-pair-fit.json`。"
        "这份模型不替换整局冠军或通用单牌模型。\n",
        encoding="utf8")
    print(report, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--epochs", type=int, default=80)
    args = parser.parse_args()
    train(args.out, args.epochs)
