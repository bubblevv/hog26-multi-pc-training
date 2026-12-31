"""Training adapter for RoyaleSim's public, offline, level-aware Python API."""
from dataclasses import dataclass, field
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

from . import cards, levels, native_battle as native, learning
from .features import ORDER, INPUTS, encode

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.76"
TABLE = "17.456-20261207"
TILE = 18000
FLANKS = ("princess", "dagger-duchess", "royal-chef", "cannoneer")
# Zero-based cells in the acting side's 18 x 32 frame. Keep three per lane
# to transfer the original 49-action head. See map_audit for replay counts.
LEFT = {
    "hog-rider": [(1, 14), (3, 14), (8, 14)],
    "musketeer": [(0, 1), (8, 7), (8, 0)],
    "ice-golem": [(2, 14), (8, 14), (8, 0)],
    "cannon": [(8, 10), (8, 9), (8, 13)],
    "skeletons": [(8, 0), (8, 14), (3, 14)],
    "ice-spirit": [(3, 14), (8, 14), (8, 0)],
    "fireball": [(3, 25), (5, 22), (3, 11)],
    "the-log": [(3, 14), (3, 8), (4, 14)],
}
CELLS = {k: pts + [(17-x, y) for x, y in pts] for k, pts in LEFT.items()}
# Replace one slot on a lane only when the opposing flank has fallen.
# The forward cells follow observed placements in the train split.
LOSSES = ("intact", "left", "right", "both")
FORWARD = {
    "hog-rider": (2, (8, 20)), "musketeer": (1, (8, 20)),
    "ice-golem": (1, (8, 20)), "cannon": (2, (7, 18)),
    "skeletons": (1, (8, 20)), "ice-spirit": (1, (8, 20)),
    "fireball": (0, (8, 28)), "the-log": (2, (8, 20)),
}


def _placements(mode):
    cells = {key: points.copy() for key, points in CELLS.items()}
    for key, (slot, (x, y)) in FORWARD.items():
        if mode in ("left", "both"):
            cells[key][slot] = (x, y)
        if mode in ("right", "both"):
            cells[key][slot + 3] = (17-x, y)
    return cells


PLACEMENTS = {mode: _placements(mode) for mode in LOSSES}
# Own deck + both king and flank levels + tower types + seen enemy unit levels by lane.
OBS = INPUTS + 8 + 4 + 2*len(FLANKS) + 2


@lru_cache(maxsize=1)
def runtime():
    local = ROOT / ".lib/level_sim"
    sys.path.insert(0, str(local))
    try:
        import royalesim as sim
    except ImportError as exc:
        raise RuntimeError(f"请安装训练依赖 python -m pip install royalesim=={VERSION}") from exc
    finally:
        sys.path.pop(0)
    if sim.__version__ != VERSION or sim.SUBTILE != TILE:
        raise RuntimeError(f"训练引擎须为 royalesim=={VERSION}")
    sha = hashlib.sha256(sim.EMBEDDED_CARDS_172612006_20261207_JSON.encode()).hexdigest()
    if sha != reference()["sources"]["numerical"]["sha256"]:
        raise RuntimeError("训练引擎与图鉴的 12 月数值表不匹配")
    return sim


@lru_cache(maxsize=1)
def reference():
    return cards.load_catalog()


@dataclass
class Side:
    level: int = levels.DEFAULT
    tower: str = "princess"
    tower_level: int | None = None
    king_level: int | None = None
    overrides: dict = field(default_factory=dict)

    def __post_init__(self):
        levels.check_level(self.level)
        for k in ("tower_level", "king_level"):
            n = getattr(self, k)
            setattr(self, k, levels.check_level(self.level if n is None else n))
        if self.tower not in FLANKS:
            raise ValueError("未知塔兵")
        for name, n in self.overrides.items():
            if name not in reference()["cards"]:
                raise ValueError(f"未知卡牌 {name}")
            levels.check_level(n)

    def card(self, slug):
        return self.overrides.get(slug, self.level)


def slugs(name):
    by_id = {v["id"]: k for k, v in reference()["cards"].items()}
    return [by_id[c] for c in native.DECKS[name]]


def centre(x, y, seat):
    return int((x+.5)*TILE), int((31.5-y if seat else y+.5)*TILE)


class Match:
    def __init__(self, seed, seat, opponent, mine=None, enemy=None, shuffle=True):
        sim = runtime()
        self.battle = sim.Battle(None, [[0, 1, 2]]*2, calibration_overrides=sim.client_arms(TABLE),
                                 level=16, tower_level=16)
        cat = {row[0]: i for i, row in enumerate(json.loads(self.battle.catalogue_json()))}
        db = reference()
        self.by_slug = {s: cat[c["source_key"]] for s, c in db["cards"].items()}
        self.api = {self.by_slug[s]: c["id"] for s, c in db["cards"].items()}
        self.names = {v: k for k, v in self.by_slug.items()}
        self.seat, self.opponent, self.seed = seat, opponent, seed
        self.sides = [mine or Side(), enemy or Side()][::1-2*seat]
        self.rosters = [slugs("mirror"), slugs(opponent)][::1-2*seat]
        self.decks = [[self.by_slug[k] for k in deck] for deck in self.rosters]
        self.levels = [[side.card(k) for k in deck] for side, deck in zip(self.sides, self.rosters)]
        self.battle.reset(seed, self.decks, int(shuffle), 0, None, None, [],
                          levels=self.levels, tower_levels=[s.tower_level for s in self.sides],
                          king_levels=[s.king_level for s in self.sides],
                          tower_troops=[None if s.tower == "princess" else db["towers"][s.tower]["key"]
                                        for s in self.sides])
        self.battle.step([], native.START)
        self.events = []

    @property
    def state(self):
        return json.loads(self.battle.state_json())

    def point(self, action, owner, state=None):
        if state is None:
            state = self.state
        _, left, right = state["players"][1-owner]["tower_hp"]
        mode = LOSSES[int(left == 0) + 2 * int(right == 0)]
        card, i = divmod(action-1, 6)
        return centre(*PLACEMENTS[mode][ORDER[card]][i], owner)

    def observe(self, state, owner):
        # The native policy uses only public units, towers and one's own hand.
        p = state["players"][owner]
        hand = [dict(cardId=self.api[c], cost=cost) for c, cost in zip(p["hand"], p["hand_costs"])]
        players = [None, None]
        players[owner] = dict(hand=hand, nextCard=dict(cardId=self.api[p["next_card"]]),
                              elixirRaw=p["elixir_milli"] * 10)
        objects, seen, buildings = [], [0, 0], [0., 0.]
        for e in state["entities"]:
            team, card, x, y, hp = e[1], e[3], e[5], e[6], e[7]
            if e[4] == -1 and team != owner and hp > 0:
                lane = int(x >= 9*TILE)
                seen[lane] = max(seen[lane], e[21])
            if card >= 0 and card not in self.api:
                continue
            api_id = self.api.get(card, -1)
            # The native frame masks its own (different) cannon points at
            # nearby buildings. Preserve their public HP feature separately
            # and let check_deploy resolve taps on this board.
            if team == owner and 27000000 <= api_id < 28000000:
                buildings[int(x >= 9*TILE)] += min(1.5, max(hp, 0) / 600)
                continue
            objects.append(dict(cardId=api_id, x=x//18, y=y//18,
                                owner=team, hp=hp, maxHp=e[8]))
        frame = native.frame(dict(tick=state["tick"], players=players, objects=objects), owner, self.events)
        frame["lanes"][:, 0] = buildings
        for slot, item in enumerate(hand):
            first = 1 + 6 * native.HOG.index(item["cardId"])
            for action in range(first, first + 6):
                if frame["mask"][action] and self.battle.check_deploy(owner, slot, *self.point(action, owner, state)):
                    frame["mask"][action] = 0
        x, bias = encode(frame.reshape(1))
        extra = [self.sides[owner].card(k) / 16 for k in ORDER]
        for side in (self.sides[owner], self.sides[1-owner]):
            extra.extend([side.king_level/16, side.tower_level/16])
            extra.extend(float(side.tower == k) for k in FLANKS)
        extra.extend(n/16 for n in seen)
        return np.concatenate([x[0], np.asarray(extra, dtype="f4")]), bias[0]


    def decide(self, state, owner, actor, rng):
        x, bias = self.observe(state, owner)
        logits = learning.forward(actor, x[None])[0] + bias
        lp = learning.log_probs(logits)
        a = int(logits.argmax() if rng is None else learning.sample(lp, rng)[0])
        command = None
        if a:
            cid = self.by_slug[ORDER[(a-1)//6]]
            slot = state["players"][owner]["hand"].index(cid)
            command = owner, slot, *self.point(a, owner, state)
        return command, (x, bias, a, lp[0, a])

    def scripted(self, state, owner):
        p = state["players"][owner]
        if p["elixir_milli"] < 4800:
            return None
        left, right = state["players"][1-owner]["tower_hp"][1:]
        x = 3 if left and (not right or left <= right) else 14
        for cid in self.decks[owner]:
            if cid not in p["hand"]:
                continue
            slot = p["hand"].index(cid)
            kind = reference()["cards"][self.names[cid]]["type"]
            if kind == "building":
                cell = (6 if x == 3 else 11, 10)
            elif kind == "spell" and self.names[cid] not in ("the-log", "barbarian-barrel"):
                cell = (x, 25)
            else:
                cell = (x, 14)
            cmd = (owner, slot, *centre(*cell, owner))
            if self.battle.check_deploy(*cmd) == 0:
                return cmd
        return None

    def play(self, actor, rival, rng=None):
        seat = self.seat
        self.log = []
        s = self.state
        opening = [p["hand"] for p in s["players"]]
        path = []
        # Reward damage as a fraction of the actual tower maximum, separately
        # for each side, so missing HP is never inferred from the level gap.
        def health(state):
            return [sum(h/m for h, m in zip(p["tower_hp"], p["tower_max_hp"])) for p in state["players"]]

        previous = health(s)
        while not s["game_over"]:
            if s["tick"] > 6500:
                raise RuntimeError("对局未正常结算")
            mine, choice = self.decide(s, seat, actor, rng)
            other = (self.decide(s, 1-seat, rival, None)[0] if self.opponent == "mirror"
                     else self.scripted(s, 1-seat))
            commands = sorted(c for c in (mine, other) if c)
            receipts = self.battle.step(commands, native.STRIDE)
            for cmd, (cid, reason, tick, x, y) in zip(commands, receipts, strict=True):
                owner, slot, tx, ty = cmd
                if reason or s["players"][owner]["hand"][slot] != cid:
                    raise RuntimeError(f"第 {tick} 刻出牌回执异常 {runtime().DEPLOY_REASONS[reason]}")
                name = self.names[cid]
                self.events.append((tick, owner, self.api[cid], x//18))
                self.log.append(dict(tick=tick, owner=owner, card=name, level=self.sides[owner].card(name),
                                     tap=[tx/TILE, ty/TILE], xy=[x/TILE, y/TILE]))
            after = self.state
            if after["tick"] <= s["tick"]:
                raise RuntimeError("对局时钟未前进")
            current = health(after)
            reward = .15*((current[seat]-previous[seat]) - (current[1-seat]-previous[1-seat]))
            if not mine and s["players"][seat]["elixir_milli"] >= 9999:
                reward -= .005
            if after["game_over"]:
                winner = after["winner"]
                if winner not in (0, 1, 2):
                    raise RuntimeError(f"未知结算结果 {winner}")
                outcome = 0 if winner == 2 else (1 if winner == seat else -1)
                reward += outcome
            if rng is not None:
                path.append((*choice, reward))
            previous, s = current, after
        plays = sum(row["owner"] == seat for row in self.log)
        result = dict(seed=self.seed, seat=seat, opponent=self.opponent, opening=opening,
                      outcome=outcome, plays=plays, other_plays=len(self.log)-plays, tick=s["tick"],
                      tower_hp=[p["tower_hp"] for p in s["players"]],
                      tower_max_hp=[p["tower_max_hp"] for p in s["players"]])
        return result, path
