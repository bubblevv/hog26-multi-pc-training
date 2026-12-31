"""Full battles through the existing offline Daybreak observation interface."""
from contextlib import closing, contextmanager
from functools import lru_cache, partial
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

import daybreak_check as d
import setup_daybreak
from . import native_battle as n
from .android import adb
from .duel import check
from .ladder import reference, slugs


# The full f92ccbe build exposes configure-native. The prebuilt training
# profile only supports headless play. Each accepts exactly one binary.
RENDER_PROBE = "929fb98b5f3c0cf0fd3caff4d4f7192911035d568d383320b9d46dd517e3f0ab"
FIRST_LEVEL = {"common": 1, "rare": 3, "epic": 6, "legendary": 9, "champion": 11}
TOWERS_16 = [7728, 4858, 4858]


@lru_cache(maxsize=1)
def card_offsets():
    """The client stores upgrades since unlock, not the number on the card."""
    # Drills can use other basic sparring cards without changing the frozen
    # training deck registry or the levels of any existing battle.
    return {card["id"]: 16 - FIRST_LEVEL[card["rarity"]]
            for card in reference()["cards"].values() if card["rarity"] in FIRST_LEVEL}


@lru_cache(maxsize=1)
def render_port():
    """Use the same isolation checks in a separate, fixed renderer profile.

    daybreak_check.py is part of the training checkpoint's byte signature.
    Keep that module and its globals intact, including during parallel use.
    """
    spec = spec_from_file_location("_hog26_render_check", d.__file__)
    profile = module_from_spec(spec)
    spec.loader.exec_module(profile)
    profile.PROBE = RENDER_PROBE
    return profile.offline_port


@contextmanager
def connect(serial, *, rendered=False):
    """Use only a prepared, locally installed engine. No downloads or installs."""
    folder = setup_daybreak.LIB / setup_daybreak.PACKAGE
    check(all((folder / f).is_file() for f in setup_daybreak.FILES), "缺少原生离线客户端")
    client = setup_daybreak.prepare()
    spec = json.loads((folder / "standard_match.json").read_bytes())
    offline = render_port() if rendered else d.offline_port
    with offline(partial(adb, serial)) as port, closing(
            client.Engine(port=port, timeout=30 if rendered else 10)) as engine:
        d.wait_ready(engine)
        yield engine, spec


def cards(player):
    return [c["cardId"] for c in player["hand"] + player["cycle"]]


class NativeGame:
    def __init__(self, seed, opponent, seat, connection, *, level=16):
        check(level is None or type(level) is int and level == 16, "原生新局固定为 16 级")
        self.level = level
        self.seed, self.opponent, self.seat = seed, opponent, seat
        self.engine, self.spec = connection
        self.decks = (n.HOG, n.DECKS[opponent])
        self.names = (slugs("mirror"), slugs(opponent))
        self.history = []
        self.reserve_rg = False

    @staticmethod
    def actor():
        from . import native_train as tr
        return tr.read(tr.ck.OUT / "mumu_native_20261226")[1]["champion"]

    def specification(self, decks):
        battle = dict(self.spec["battle"], location=d.LOCATION)
        # Unversioned level settings belong to older saved games. Preserve the
        # original template exactly, including its rarity-dependent card levels.
        if self.level:
            battle.update(lvlcap=self.level, cardlvlmin=self.level,
                          hbd=[dict(value, kt=self.level) for value in battle["hbd"]])
        for i, deck in enumerate(decks):
            key = f"deck{i}"
            battle[key] = dict(battle[key], sp=[dict(d=c) for c in deck])
            if self.level:
                avatar = f"avatar{i}"
                battle[avatar] = dict(battle[avatar], expLevel=self.level)
                for card in battle[key]["sp"]:
                    card["l"] = card_offsets()[card["d"]]
                tower, = battle[key]["sc"]
                check(tower["d"] == 159000000, "原生整局需要公主塔")
                battle[key]["sc"] = [dict(tower, l=self.level - 1)]
        return dict(self.spec, battle=battle, rndSeed=self.seed)

    def check_level(self):
        if self.level:
            check(self.hp() == TOWERS_16 * 2, "原生开局塔血与双方 16 级不符")

    def _start(self, decks):
        spec = self.specification(decks)
        config = d.request(self.engine, "configure " + json.dumps(spec, separators=(",", ":")))
        check(config["configured"] and config["tick"] == 0, "原生初始化失败")
        self.generation = config["generation"]
        self.state = n.advance(self.engine, self.generation, 0, n.START)
        self.check_level()
        for p, deck in zip(self.state["players"], decks, strict=True):
            check(len(p["hand"]) == 4 and sorted(cards(p)) == sorted(deck)
                  and p["elixirRaw"] == 76020, "原生起手或初始圣水不符")

    def arranged_decks(self, order, permutation):
        decks = []
        for owner, slots in enumerate(permutation):
            side = owner ^ self.seat
            decks.append([self.decks[side][order[side][slots.index(i)]] for i in range(8)])
        return decks

    def check_order(self, order):
        for side, sequence in enumerate(order):
            player = self.state["players"][side ^ self.seat]
            check(len(player["hand"]) == 4 and cards(player) == [self.decks[side][i] for i in sequence],
                  "原生换边后实际手牌或轮转队列不同")

    def reset(self, order):
        # The seed shuffles physical deck slots, not player identities. Invert the
        # actual shuffle, then verify the real four cards AND queue after reset.
        self._start(self.decks)
        permutation = [[deck.index(cid) for cid in cards(p)]
                       for deck, p in zip(self.decks, self.state["players"], strict=True)]
        self.permutation = permutation
        if order is None:
            order = permutation
        if self.seat or order != permutation:
            self._start(self.arranged_decks(order, permutation))
        self.check_order(order)
        return order

    @property
    def tick(self):
        return self.state["tick"]

    @property
    def done(self):
        return self.state["finalized"]

    @property
    def winner(self):
        winner = self.state["winner"]
        return 2 if winner is None else winner ^ self.seat

    def hp(self):
        values = [0] * 6
        for unit in self.state["objects"]:
            i = unit["nativeObjectId"] - 5000000
            if 0 <= i < 6 and unit["cardId"] == -1:
                values[3 * (unit["owner"] ^ self.seat) + i % 3] = max(0, unit["hp"])
        return values

    def observation(self):
        # Exclude only session / transport metadata. Preserve raw fixed-point
        # balances, entity IDs, positions, HP, card slots, queues and results.
        s = self.state
        return json.dumps([self.tick, self.done, s["winner"], s["crownsRaw"], s["players"], s["objects"]],
                          sort_keys=True, separators=(",", ":")).encode()

    def sparring_move(self, owner):
        # The standard script spends at 4.8 elixir and rarely cycles back to a 6-cost RG.
        if self.reserve_rg:
            player = self.state["players"][owner]
            for card in player["hand"]:
                if (card["cardId"] == n.DECKS["royal-giant"][0] and
                        player["elixirRaw"] < card["cost"] * 10000):
                    return None
        return n.scripted(self.state, owner, self.opponent)

    def choose(self, actor):
        if self.tick >= n.TIEBREAK:
            return []
        out = []
        for side in (0, 1):
            owner = side ^ self.seat
            if not side or self.opponent == "mirror":
                move = n.decide(self.state, owner, self.history, actor, None)[0]
            else:
                move = self.sparring_move(owner)
            if move:
                card, x, y = move
                check(x % 1000 == y % 1000 == 500, "原生出牌没有对齐格心")
                out.append((side, self.decks[side].index(card), x // 1000, (32000-y if self.seat else y) // 1000))
        return out

    def step(self, commands):
        before = self.state
        submitted = []
        for cmd in sorted(commands, key=lambda c: c[0] ^ self.seat):
            side, index, x, y = cmd
            owner = side ^ self.seat
            card = self.decks[side][index]
            hand = before["players"][owner]["hand"]
            cost = next((c["cost"] for c in hand if c["cardId"] == card), None)
            check(cost is not None, f"第 {self.tick - n.START} 刻原生手牌不符")
            px, py = x*1000 + 500, y*1000 + 500
            n.queue(self.engine, before, owner, (card, px, 32000-py if self.seat else py))
            submitted.append((cmd, owner, card, cost, px))
        self.state = n.advance(self.engine, self.generation, self.tick, 1)
        accepted = []
        for cmd, owner, card, cost, px in submitted:
            side, index, x, y = cmd
            if n.confirmed(before["players"][owner], self.state["players"][owner], card):
                self.history.append((before["tick"], owner, card, px))
                accepted.append((cmd, dict(key=self.names[side][index], side=side, cost=cost, skill=False,
                                           tap=[x, y], at=[x+.5, y+.5])))
        return accepted

    def verify_end(self):
        status = d.request(self.engine, "status")
        check(status["finalized"] and status.get("generation", self.generation) == self.generation
              and self.state["winner"] in (0, 1, None)
              and all(status[k] == self.state[k] for k in ("tick", "winner", "crownsRaw")),
              "原生终局复核失败")
