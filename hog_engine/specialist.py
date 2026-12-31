"""Offline specialist on the existing RoyaleSim adapter. Never read the rival's private state."""
from collections import Counter
from functools import lru_cache

import numpy as np

from . import ladder as L, learning
from .features import ORDER
from . import elixir
from .elixir import fee_overflow

# Train-only, horizontally paired additions, checked against both seats in all four
# tower states. Actions 1..48 retain ladder's dynamic slots, 49..96 are fixed.
_LEFT = (
    ((2, 14), (7, 14), (8, 0)),
    ((8, 8), (0, 8), (0, 7)),
    ((3, 14), (4, 14), (1, 14)),
    ((8, 11), (7, 9), (7, 13)),
    ((4, 14), (1, 14), (2, 14)),
    ((1, 14), (7, 14), (2, 14)),
    ((3, 22), (2, 22), (4, 22)),
    ((2, 14), (3, 7), (5, 14)),
)
EXTRA = {k: pts + tuple((17-x, y) for x, y in pts) for k, pts in zip(ORDER, _LEFT, strict=True)}
ABILITY = 97
MOVES = ABILITY + 1
FORMS = [0, 2, 0, 1, 1, 0, 0, 0]
CATALOG = L.reference()["cards"]
PUBLIC = {cid: i for i, cid in enumerate(sorted(c["id"] for c in CATALOG.values()))}
# Last card, recent cycle, paired form enabled, Cannon/Skeletons progress, skill ready.
# Plus twelve public fireball target features, indexed by the actual action points.
OBS = L.OBS + 2 * len(PUBLIC) + 12 + 4
INVALID = -1e9


@lru_cache(maxsize=6)
def _fireball(level):
    card = L.levels.at_level(L.reference(), level)["cards"]["fireball"]
    return card["forms"]["base"]["spell"]


def opponent_features(ids):
    """Only the last four confirmed plays. Linear decay is a rotation hint, not a hand oracle."""
    out = np.zeros(2*len(PUBLIC), dtype="f4")
    for age, cid in enumerate(reversed(ids[-4:])):
        idx = PUBLIC.get(cid)
        if idx is not None:
            if not age:
                out[idx] = 1
            col = len(PUBLIC)+idx
            out[col] = max(out[col], 1-age/4)
    return out


def expand(source):
    """Copy the old actor exactly on its original support; seed extra positions from siblings."""
    w = source["w"]
    if w.shape not in ((L.INPUTS, learning.WIDTH), (L.OBS, learning.WIDTH)):
        raise ValueError("速猪源模型输入不兼容")
    if source["u"].shape != (learning.WIDTH, 49) or source["c"].shape != (49,):
        raise ValueError("速猪源模型必须有 49 个动作")
    return dict(w=np.pad(w, ((0, OBS-len(w)), (0, 0))), b=source["b"].copy(),
                u=np.column_stack([source["u"], source["u"][:, 1:], np.zeros(learning.WIDTH, "f4")]),
                c=np.concatenate([source["c"], source["c"][1:], np.zeros(1, "f4")]))


class Match(L.Match):
    def __init__(self, seed, seat, opponent, mine=None, enemy=None, shuffle=True, forms=False, deck=None):
        super().__init__(seed, seat, opponent, mine, enemy, shuffle)
        self.log = []
        self.custom = deck is not None
        if self.custom:
            if len(deck) != 8 or len(set(deck)) != 8 or set(deck)-self.by_slug.keys() or opponent == "mirror":
                raise ValueError("陪练卡组必须为八张已知牌，不能用于镜像对战")
            self.decks[1-seat] = [self.by_slug[k] for k in deck]
            self.levels[1-seat] = [self.sides[1-seat].card(k) for k in deck]
        if forms or self.custom:
            flags = [FORMS if forms and (i == seat or opponent == "mirror") else [0]*8 for i in range(2)]
            self.battle.reset(seed, self.decks, int(shuffle), 0, None, None, [], forms=flags,
                              levels=self.levels, tower_levels=[p.tower_level for p in self.sides],
                              king_levels=[p.king_level for p in self.sides],
                              tower_troops=[None if p.tower == "princess" else
                                            L.reference()["towers"][p.tower]["key"] for p in self.sides])
            self.battle.step([], L.native.START)

    def point(self, action, owner, state=None):
        if not 1 <= action < ABILITY:
            raise ValueError("只有出牌动作有落点")
        if action <= 48:
            return super().point(action, owner, state)
        k, i = divmod(action-49, 6)
        return L.centre(*EXTRA[ORDER[k]][i], owner)

    def observe(self, state, owner):
        base, old_bias = super().observe(state, owner)
        x = np.zeros(OBS, dtype="f4")
        x[:L.OBS] = base
        recent = []
        last = -1000
        for tick, side, cid, _ in reversed(self.events):
            if side != owner and len(recent) < 4:
                recent.append(cid)
            elif side == owner and last < 0:
                last = tick
            if len(recent) == 4 and last >= 0:
                break
        x[L.OBS:-16] = opponent_features(recent[::-1])
        p = state["players"][owner]
        bias = np.full(MOVES, INVALID, dtype="f4")
        bias[:49] = old_bias
        # Leave cheap responses legal, but avoid cycling them indefinitely while a
        # ranged defender is stranded in hand. Use the actual current hand cost.
        musketeer = self.by_slug["musketeer"]
        if musketeer in p["hand"] and p["elixir_milli"] < 1000*p["hand_costs"][p["hand"].index(musketeer)]:
            bias[0] += 4.
        if state["tick"] - last >= 20 and state["tick"] < L.native.TIEBREAK:
            for slot, cid in enumerate(p["hand"]):
                if p["hand_costs"][slot] * 1000 > p["elixir_milli"]:
                    continue
                first = 49 + 6 * ORDER.index(self.names[cid])
                for a in range(first, first+6):
                    if not self.battle.check_deploy(owner, slot, *self.point(a, owner, state)):
                        bias[a] = -1.
        if p["abilities"]:
            x[-4] = 1.
            for cid, count, ready, cycle in p["evo"]:
                col = -3 if self.names[cid] == "cannon" else -2
                x[col] = max(float(ready), count/max(1, cycle))
            if state["tick"] < L.native.TIEBREAK and not self.battle.check_deploy(owner, 4, 0, 0):
                x[-1] = 1.
                # The old actor has a strong learned wait logit and never had a skill output.
                # A soft prior gives the new output exploration without bypassing the engine.
                bias[ABILITY] = 2.5
        if self.by_slug["fireball"] in p["hand"]:
            self._targets(state, owner, x[-16:-4], bias)
        return x, bias

    def _targets(self, state, owner, features, bias):
        """Visible HP in the blast at tap time. Do not label this estimate as actual damage."""
        spell = _fireball(self.sides[owner].card("fireball"))
        damage = spell["damage"]
        radius2 = (spell["radius_tiles"]*L.TILE)**2
        enemies = [(e[5], e[6], e[7], e[4]) for e in state["entities"]
                   if e[1] == 1-owner and e[7] > 0]
        for i, action in enumerate((*range(37, 43), *range(85, 91))):
            x, y = self.point(action, owner, state)
            total = 0
            lethal = False
            for cx, cy, hp, tower in enemies:
                if (x-cx)**2+(y-cy)**2 > radius2:
                    continue
                if tower >= 0:
                    lethal |= hp <= spell["tower_damage"]
                else:
                    total += min(damage, hp)
            features[i] = min(2., total/damage)
            if bias[action] > -1e8:
                bias[action] += 14. if lethal else 3.*features[i]

    def decide(self, state, owner, actor, rng, legacy=False):
        if legacy:
            base, prior = super().observe(state, owner)
            x = np.pad(base, (0, OBS-L.OBS))
            bias = np.pad(prior, (0, MOVES-49), constant_values=INVALID)
        else:
            x, bias = self.observe(state, owner)
        logits = learning.forward(actor, x[None])[0] + bias
        lp = learning.log_probs(logits)
        a = int(logits.argmax() if rng is None else learning.sample(lp, rng)[0])
        command = None
        if a == ABILITY:
            command = owner, 4, 0, 0
        elif a:
            cid = self.by_slug[ORDER[((a-1) % 48)//6]]
            slot = state["players"][owner]["hand"].index(cid)
            command = owner, slot, *self.point(a, owner, state)
        return command, (x, bias, a, lp[0, a])

    def advance(self, state, commands, stride):
        receipts = self.battle.step(commands, stride)
        for cmd, (cid, reason, tick, x, y) in zip(commands, receipts, strict=True):
            owner, slot, tx, ty = cmd
            ability = slot == 4
            expected = self.by_slug["musketeer"] if ability else state["players"][owner]["hand"][slot]
            if reason or cid != expected or tick != state["tick"]:
                raise RuntimeError(f"出牌或技能回执不匹配 {tick} {cid} {reason}")
            if not ability:
                self.events.append((tick, owner, self.api[cid], x//18))
            self.log.append(dict(tick=tick, owner=owner, kind="ability" if ability else "play_card",
                                 card=self.names[cid], tap=None if ability else [tx, ty], xy=[x, y]))
        after = self.state
        if after["tick"] <= state["tick"] or (not after["game_over"] and after["tick"] != state["tick"]+stride):
            raise RuntimeError("战斗步长不一致")
        return after

    def play(self, actor, rival, rng=None, stride=10, legacy=False, rival_legacy=False):
        if stride not in (5, 10):
            raise ValueError("决策间隔必须为 5 或 10 刻")
        s, seat = self.state, self.seat
        opening = [p["hand"] for p in s["players"]]
        queues = [list(self.battle.cycle_queue(i)) for i in (0, 1)]
        path, extra, decisions = [], 0, 0
        skill_ready = fireball_ready = 0
        # Post-step diagnostics only. Never expose rival balances to decide().
        wasted = [0., 0.]
        full_ticks = [0., 0.]
        capped = [0, 0]
        waits = [0, 0]
        peaks = [0, 0]

        def health(state):
            return [sum(h/m for h, m in zip(p["tower_hp"], p["tower_max_hp"])) for p in state["players"]]

        previous = health(s)
        while not s["game_over"]:
            if s["tick"] > 6500:
                raise RuntimeError("专项对战超时")
            mine, choice = self.decide(s, seat, actor, rng, legacy)
            skill_ready += int(choice[1][ABILITY] > -1e8)
            fireball_ready += int(choice[1][37] > -1e8)
            other = (self.decide(s, 1-seat, rival, None, rival_legacy)[0] if self.opponent == "mirror"
                     else self.scripted(s, 1-seat))
            commands = sorted(cmd for cmd in (mine, other) if cmd)
            after = self.advance(s, commands, stride)
            if s["tick"] < L.native.TIEBREAK:
                for side, lost in enumerate(elixir.losses(s, after, commands)):
                    balance = s["players"][side]["elixir_milli"]
                    peaks[side] = max(peaks[side], balance, after["players"][side]["elixir_milli"])
                    if balance == elixir.CAP:
                        capped[side] += 1
                        waits[side] += (mine if side == seat else other) is None
                    wasted[side] += lost
                    full_ticks[side] += lost / (s["elixir_rate"] * elixir.SINGLE)
            extra += int(49 <= choice[2] < ABILITY)
            decisions += 1
            current = health(after)
            reward = .15*((current[seat]-previous[seat]) - (current[1-seat]-previous[1-seat]))
            if not mine and s["players"][seat]["elixir_milli"] >= 9999:
                reward -= .005 * stride/10
            if after["game_over"]:
                winner = after["winner"]
                if winner not in (0, 1, 2):
                    raise RuntimeError("未知战斗结果")
                outcome = 0 if winner == 2 else (1 if winner == seat else -1)
                reward += outcome
            if rng is not None:
                path.append((*choice, reward))
            previous, s = current, after

        own = Counter(r["card"] for r in self.log if r["owner"] == seat and r["kind"] == "play_card")
        other = Counter(r["card"] for r in self.log if r["owner"] != seat and r["kind"] == "play_card")
        abilities = sum(r["owner"] == seat and r["kind"] == "ability" for r in self.log)
        fees = {}
        for prefix, side in (("", seat), ("opponent_", 1-seat)):
            fees.update({prefix+"overflow_milli": round(wasted[side]),
                         prefix+"overflow_ticks": round(full_ticks[side], 2),
                         prefix+"overflow_seconds": round(full_ticks[side] / 20, 3),
                         prefix+"capped_decisions": capped[side], prefix+"capped_waits": waits[side],
                         prefix+"max_elixir": peaks[side]})
        return dict(seed=self.seed, seat=seat, opponent=self.opponent, opening=opening, queues=queues,
                    outcome=outcome, tick=s["tick"], decisions=decisions, extra=extra, abilities=abilities,
                    skill_ready=skill_ready, fireball_ready=fireball_ready,
                    cards=[own[k] for k in ORDER], plays=own.total(), other_plays=other.total(),
                    opponent_cards=dict(other),
                    tower_hp=[p["tower_hp"] for p in s["players"]],
                    **fees), path


def batch(paths):
    if not paths or not all(paths):
        raise ValueError("训练轨迹为空")
    dims = max(map(len, paths)), len(paths)
    x = np.zeros((*dims, OBS), "f4")
    bias = np.zeros((*dims, MOVES), "f4")
    actions = np.zeros(dims, "i4")
    old, rewards = np.zeros(dims, "f4"), np.zeros(dims, "f4")
    valid, done = np.zeros(dims, bool), np.zeros(dims, bool)
    for i, path in enumerate(paths):
        end = len(path)
        for t, row in enumerate(path):
            x[t, i], bias[t, i], actions[t, i], old[t, i], rewards[t, i] = row
        done[end-1, i] = True
        valid[:end, i] = True
    return x, bias, actions, old, rewards, done, valid
