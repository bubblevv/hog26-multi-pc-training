"""RoyaleSim adapter for paired full-match capture and policy-free replay."""
try:
    from pydantic_core import from_json as decode
except ImportError:
    from json import loads as decode

from . import specialist as S, specialist_league as league
from .duel import SKILL, check
from .specialist_tempo import deal, reset


class LocalGame:
    def __init__(self, seed, opponent, seat):
        self.seat, self.opponent = seat, opponent
        self.game = league.RotatingMatch(seed, seat, opponent, forms=True)
        self.decks = self.game.rosters[::1-2*seat]

    @staticmethod
    def actor():
        from . import specialist_train as tr
        return tr.read(tr.ck.OUT / "hog26_specialist_warmup_1228")[1]["champion"]

    def reset(self, order):
        g = self.game
        if order is None:
            order = [[deck.index(c) for c in hand] for deck, hand in zip(g.decks, deal(g), strict=True)]
        reset(g, [[g.by_slug[d[i]] for i in row] for d, row in zip(self.decks, order, strict=True)])
        self._read()
        check(all(p["elixir_milli"] == 7607 for p in self.state["players"]), "本地初始圣水不符")
        return order

    @property
    def tick(self):
        return self.state["tick"]

    @property
    def done(self):
        return self.state["game_over"]

    @property
    def winner(self):
        winner = self.state["winner"]
        return 2 if winner == 2 else winner ^ self.seat

    def hp(self):
        return [hp for p in self.state["players"][::1-2*self.seat] for hp in p["tower_hp"]]

    def _read(self):
        self.raw = self.game.battle.state_json(extra=True)
        self.state = decode(self.raw)

    def observation(self):
        return self.raw

    def choose(self, actor):
        out = []
        for side in (0, 1):
            owner = side ^ self.seat
            if not side or self.opponent == "mirror":
                cmd = self.game.decide(self.state, owner, actor, None)[0]
            else:
                cmd = self.game.scripted(self.state, owner)
            if not cmd:
                continue
            _, slot, x, y = cmd
            if slot == 4:
                out.append((side, SKILL, 0, 0))
            else:
                cid = self.state["players"][owner]["hand"][slot]
                index = self.decks[side].index(self.game.names[cid])
                tile = S.L.TILE
                check(x % tile == y % tile == tile//2, "本地出牌没有对齐格心")
                out.append((side, index, x//tile, (32*tile-y if self.seat else y)//tile))
        return out

    def step(self, commands):
        rows, inputs = [], []
        g = self.game
        for cmd in sorted(commands, key=lambda c: c[0] ^ self.seat):
            side, index, x, y = cmd
            owner = side ^ self.seat
            p = self.state["players"][owner]
            skill = index == SKILL
            key = "musketeer" if skill else self.decks[side][index]
            cid = g.by_slug[key]
            if skill:
                cost = S.CATALOG[key]["forms"]["hero"]["ability"]["cost"]
                inputs.append((owner, 4, 0, 0))
            else:
                check(cid in p["hand"], f"第 {self.tick - S.L.native.START} 刻卡牌不在手里")
                slot = p["hand"].index(cid)
                cost = p["hand_costs"][slot]
                inputs.append((owner, slot, *S.L.centre(x, y, self.seat)))
            rows.append((cmd, dict(key=key, side=side, cost=cost, skill=skill, tap=None if skill else [x, y])))
        for (cmd, event), (cid, err, at, px, py) in zip(rows, g.battle.step(inputs, 1), strict=True):
            check(not err and at == self.tick and cid == g.by_slug[event["key"]], "本地指令未通过引擎复核")
            if not event["skill"]:
                g.events.append((at, cmd[0] ^ self.seat, g.api[cid], px//18))
            event["at"] = [px/S.L.TILE, 32-py/S.L.TILE if self.seat else py/S.L.TILE]
        self._read()
        return rows

    def verify_end(self):
        check(self.done and self.state["winner"] in (0, 1, 2), "本地终局复核失败")
