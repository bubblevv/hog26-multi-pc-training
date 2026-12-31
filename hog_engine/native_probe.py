"""Small CPU screens of native policies, never a source for native replay files."""
import argparse
from collections import Counter
import json
import statistics

import numpy as np

from . import checkpoint as ck, duel, features, learning, native_battle as battle
from . import specialist as S
from .specialist_tempo import deal, reset


class Probe(S.Match):
    capture = None
    loss30 = None

    def point(self, action, owner, state=None):
        if not 1 <= action <= 48:
            raise ValueError("原生策略仅接受 48 个出牌动作")
        x, y = battle.point(action, 0)
        return S.L.centre(x//1000, y//1000, owner)

    def decide(self, state, owner, actor, rng, legacy=False):
        command, choice = super().decide(state, owner, actor, rng, legacy=True)
        if self.capture is not None:
            x, bias = choice[:2]
            if np.any(bias[1:49] > -1e8):
                self.capture.append((x[:features.INPUTS].copy(), bias[:49].copy()))
        return command, choice

    def advance(self, state, commands, stride):
        after = super().advance(state, commands, stride)
        if self.loss30 is None and (after["tick"] >= battle.START+600 or after["game_over"]):
            owner = after["players"][self.seat]
            self.loss30 = sum(owner["tower_max_hp"]) - sum(owner["tower_hp"])
        return after


def pair(seed):
    """Both players keep the same four opening cards and four-card queue."""
    order = None
    for seat in (0, 1):
        game = Probe(seed, seat, 'royal-giant', forms=False)
        if order is None:
            order = deal(game)
        reset(game, order)
        yield game


def anchors(reference, first, deals):
    """Return eligible public observations in memory. Never write frames to disk."""
    samples = []
    actor = S.expand(reference)
    for seed in range(first, first+deals):
        for game in pair(seed):
            game.capture = samples
            game.play(actor, None, legacy=True)
    states, bias = map(np.stack, zip(*samples))
    target = np.exp(learning.log_probs(learning.forward(reference, states)[0]+bias))
    return states, bias, target


def commands(game):
    """Store accepted input taps, not snapped positions. Orient both players toward Hog."""
    moves = []
    for event in game.log:
        owner = event["owner"]
        x, y = (v // S.L.TILE for v in event["tap"])
        card = game.rosters[owner].index(event["card"])
        moves.append((event["tick"]-battle.START, owner ^ game.seat, card, x,
                      31-y if game.seat else y))
    return duel.encode(sorted(moves))


def timings(game):
    taps = [p for p in game.log if p["owner"] == game.seat]
    first = {k: next((p["tick"]-battle.START for p in taps if p["card"] == k), None)
             for k in ("cannon", "hog-rider", "musketeer")}
    cannon = first["cannon"]
    counter = next((p["tick"]-battle.START-cannon for p in taps if p["card"] == "hog-rider"
                    and cannon is not None and p["tick"] > battle.START+cannon), None)
    return dict(first=first, counts=dict(Counter(p["card"] for p in taps)), counter_ticks=counter)


def recheck(row):
    """Replay CPU taps under the CPU rules only. No actor or opponent script is needed."""
    seat = row["seat"]
    game = Probe(row["seed"], seat, "royal-giant", forms=False)
    duel.check_order(row["opening"])
    reset(game, [[game.decks[i ^ seat][k] for k in order] for i, order in enumerate(row["opening"])])
    state = game.state
    duel.check(state["players"][seat]["elixir_milli"] == row["initial_milli"], "初始费用不同")
    moves = iter(duel.decode(row["actions"], row["end"], duel.LOCAL, "royal-giant"))
    pending = next(moves)
    while not state["game_over"]:
        taps = []
        tick = state["tick"] - battle.START
        duel.check(tick < row["end"], "模拟终局超时")
        while pending and pending[0] == tick:
            _, side, card, x, y = pending
            owner = side ^ seat
            slot = state["players"][owner]["hand"].index(game.decks[owner][card])
            taps.append((owner, slot, *S.L.centre(x, y, seat)))
            pending = next(moves, None)
        state = game.advance(state, sorted(taps), battle.STRIDE)
    hp = sum([p["tower_hp"] for p in state["players"][::1-2*seat]], [])
    outcome = 0 if state["winner"] == 2 else (1 if state["winner"] == seat else -1)
    duel.check(not pending and state["tick"]-battle.START == row["end"] and hp == row["hp"]
               and game.loss30 == row["loss30"] and outcome == row["outcome"]
               and commands(game) == row["actions"] and all(row[k] == v for k,v in timings(game).items()),
               "模拟指令、塔血或终局不一致")


def paired_delta(rows):
    """Draws score half. The sampling unit for the interval is one two-seat deal."""
    groups = {}
    for row in rows:
        group = groups.setdefault(row["seed"], {})
        key = row["seat"], row["key"]
        duel.check(key not in group and row["outcome"] in (-1, 0, 1), "重复对局或无效结果")
        group[key] = row
    deltas = []
    for group in groups.values():
        duel.check(set(group) == {(s, k) for s in (0,1) for k in ("reference","candidate")},
                   "每组需要候选与对照各换边两席")
        start = group[0, "reference"]
        duel.check(all(g[k] == start[k] for g in group.values() for k in ("opening","initial_milli")),
                   "同一起手的队列或费用不一致")
        deltas.append(sum(group[s,"candidate"]["outcome"]-group[s,"reference"]["outcome"]
                          for s in (0,1))/4)
    duel.check(bool(deltas), "无评测对局")
    mean = statistics.mean(deltas)
    width = 1.96*statistics.stdev(deltas)/len(deltas)**.5 if len(deltas)>1 else None
    return dict(deals=len(deltas), delta=mean, better=sum(d>0 for d in deltas),
                worse=sum(d<0 for d in deltas), equal=deltas.count(0),
                lower95=None if width is None else mean-width, upper95=None if width is None else mean+width)


def screen(models, first, deals):
    agents = {name: S.expand(v) for name, v in models.items()}
    observations = []
    for i in range(deals):
        seed = first+i
        opening = None
        for key, actor in agents.items():
            for game in pair(seed):
                seat = game.seat
                cards = [[deck.index(c) for c in hand]
                         for deck, hand in zip(game.decks, deal(game), strict=True)][::1-2*seat]
                if opening is not None and opening != cards:
                    raise RuntimeError("对照与候选的起手或轮转不匹配")
                opening = cards
                initial = game.state["players"][seat]["elixir_milli"]
                result, _ = game.play(actor, None, legacy=True)
                observations.append(dict(key=key, seed=seed, seat=seat, opening=cards, outcome=result["outcome"],
                                         **timings(game),
                                         actions=commands(game), end=result["tick"]-battle.START,
                                         initial_milli=initial, loss30=game.loss30,
                                         hp=sum(result["tower_hp"][::1-2*seat], []),
                                         overflow=result["overflow_milli"]))
        if (i+1)%8 == 0 or i+1 == deals:
            print(i+1, {k: dict(Counter(g["outcome"] for g in observations if g["key"] == k))
                        for k in agents}, flush=True)
    return observations


def main():
    from .native_distill import read, fingerprint, ARCHIVE, check_evaluation_seeds
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--first", type=int, required=True)
    parser.add_argument("--deals", type=int, default=32)
    parser.add_argument("--verify", action="store_true", help="不加载模型，按保存的指令复算电脑模拟")
    args = parser.parse_args()
    folder = ck.folder(ck.OUT, args.run)
    path = folder/f"cpu-{args.first}.json"
    if args.verify:
        report = json.loads(path.read_bytes())
        duel.check((report.get("engine"),report.get("version"),report.get("table")) ==
                   ("RoyaleSim",S.L.VERSION,S.L.TABLE), "电脑模拟版本不匹配或旧存档缺少指令")
        rows = report["rows"]
        delta = paired_delta(rows)
        duel.check({r["seed"] for r in rows} == set(range(args.first, args.first+delta["deals"])),
                   "评测起手缺失或错位")
        for i, row in enumerate(rows, 1):
            recheck(row)
            if not i%32:
                print(f"复算 {i}/{len(rows)}", flush=True)
        print(json.dumps(dict(verified=len(rows), **delta)))
        return
    models = read(folder)
    anchor = ck.unpack(folder/ARCHIVE)[0].get("anchor")
    check_evaluation_seeds(anchor, args.first, args.deals)
    if path.exists():
        raise FileExistsError(path)
    report = dict(engine="RoyaleSim", version=S.L.VERSION, table=S.L.TABLE,
                  profile="level 16 base cards, native taps, fixed RG",
                  model={key: fingerprint(actor) for key, actor in models.items()},
                  rows=screen(models, args.first, args.deals))
    report["paired"] = paired_delta(report["rows"])
    with path.open("x", encoding="utf8") as f:
        json.dump(report, f, separators=(",", ":"), allow_nan=False)


if __name__ == "__main__":
    main()
