"""Drive the installed client's own battle scene from a hog26.match/2 pair."""
from hashlib import sha256
import json
import time

import daybreak_check as d
from . import duel, native_battle as n
from .duel import check
from .native_duel import NativeGame

RATES = (.25, .5, 1, 2, 4)


class RenderedGame(NativeGame):
    """One visible battle. The client advances the game and draws every frame."""

    def __init__(self, record, seat, connection):
        duel.validate(record)
        check(record["engine"] == duel.NATIVE and duel.integer(seat, 1), "请选择原生整局和席位")
        self.lesson = record.get("lesson")
        super().__init__(record["seed"], "mirror" if self.lesson else record["opponent"],
                         seat, connection, level=record.get("level"))
        if self.lesson:
            from .native_duel import reference
            catalog = reference()["cards"]
            self.names = (self.names[0],tuple(self.lesson["enemy"]))
            self.decks = (n.HOG,tuple(catalog[k]["id"] for k in self.names[1]))
        self.order = record["order"]
        self.bridge = record.get("bridge", {})
        self.expected = record["games"][seat]
        self.end = self.expected["end"]
        self.moves = [tuple(m) for m in (self.lesson or self.bridge).get("moves", ())]
        if not self.lesson:
            self.moves.extend(duel.decode(self.expected["actions"], self.end, duel.NATIVE, self.opponent))
        self.verified = False

    @property
    def elapsed(self):
        return self.tick - n.START

    def request(self, command):
        return d.request(self.engine, command)

    def load(self):
        # A forced hand can differ from the shuffle of the physical deck slots.
        permutation = (self.lesson or self.bridge).get("permutation", self.order)
        spec = self.specification(self.arranged_decks(self.order, permutation))
        names = ("Hog 2.6", "Practice" if self.lesson else {"royal-giant": "Royal Giant", "giant": "Giant",
                            "graveyard": "Graveyard", "mirror": "Hog Mirror"}[self.opponent])
        for owner in (0, 1):
            key = f"avatar{owner}"
            spec["battle"][key] = dict(spec["battle"][key], name=names[owner ^ self.seat])
        ack = self.request("configure-native " + json.dumps(spec, separators=(",", ":")))
        check(ack.get("accepted") and ack["mode"] == "native-render", "客户端未接受画面回放")
        deadline = time.monotonic() + 45
        while True:
            status = self.request("status")
            if status.get("nativeRenderReady") and status["nativeRenderLoaded"] == ack["sequence"]:
                break
            check(time.monotonic() < deadline, "等待客户端创建战场超时")
            time.sleep(.05)
        check(status["mode"] == "native-render" and not status["renderSuppressed"], "客户端没有显示战场")
        self.generation = status["generation"]
        self.verified = False
        now = self.request("pause")["tick"]
        check(0 <= now <= n.START, "错过开局，请重新播放")
        if now < n.START:
            # The first 90 ticks are the non-interactive countdown. Advance
            # every one of them at the client's normal fast-forward speed.
            self.speed(4)
            self.request(f"advance-native {n.START-now}")
            self.speed(1)
        self.observe(0)
        self.check_level()
        self.initial_hp = self.hp()
        self.check_order(self.order)
        check(all(p["elixirRaw"] == 76020 for p in self.state["players"]), "客户端起始圣水不符")
        # Same-tick taps must be registered in physical owner order, as in NativeGame.step.
        for t, side, index, x, y in sorted(self.moves, key=lambda m: (m[0], m[1] ^ self.seat)):
            owner = side ^ self.seat
            card = self.decks[side][index]
            px, py = x * 1000 + 500, y * 1000 + 500
            if self.seat:
                py = 32000 - py
            when = n.START + t + 1
            ack = self.request(f"replay-schedule-card {owner} {card} {px} {py} {when}")
            check(ack["generation"] == self.generation and ack["mode"] == "native-render"
                  and ack["registeredAtTick"] == n.START and ack["executeTick"] == when,
                  f"客户端未确认第 {t} 刻的指令")

    def speed(self, rate):
        check(type(rate) in (int, float) and rate in RATES, "不支持这个播放速度")
        check(self.request(f"speed {rate:g}")["speed"] == rate, "客户端未切换速度")

    def observe(self, target=None):
        state = self.request("observe")
        n.validate(state, self.generation, n.START + target if target is not None else state["tick"])
        self.state = state
        if self.lesson:
            check(0 <= self.elapsed <= self.end and not self.done, "专项对局提前结束或越过截止时刻")
            if self.elapsed == self.end:
                raw = [p["elixirRaw"] for p in self.state["players"][::1-2*self.seat]]
                check(self.hp() == self.expected["hp"] and raw == self.expected["raw"]
                      and duel.digest(self.observation().decode()) == self.expected["trace"],
                      "专项截止时刻的战场、塔血或圣水不一致")
                self.verified = True
            return
        check(0 <= self.elapsed <= self.end and self.done == (self.elapsed == self.end),
              "客户端终局时刻与存档不一致")
        if self.bridge and self.elapsed == self.bridge["until"]:
            loss = [sum(self.initial_hp[i:i+3]) - sum(self.hp()[i:i+3]) for i in (0, 3)]
            check(loss == self.expected["wave"], "桥头阶段塔损与存档不符")
        if self.done:
            self.verify_end()
            check(self.hp() == self.expected["hp"] and self.winner == self.expected["winner"],
                  "客户端终局塔血或胜负与原局不一致")
            self.verified = True

    def advance(self, target):
        """Exact seek while paused. Bound each request to keep cancellation responsive."""
        check(duel.integer(target, self.end) and target > self.elapsed, "需要向前推进到有效时刻")
        ack = self.request(f"advance-native {target-self.elapsed}")
        check(ack["paused"] and ack["tick"] == n.START + target, "客户端没有停在指定时刻")
        self.observe(target)

    def view(self):
        players = self.state["players"][::1-2*self.seat]
        hand = [self.decks[0].index(c["cardId"]) for c in players[0]["hand"]]
        return dict(tick=self.elapsed, hp=self.hp(), startHp=sum(self.initial_hp[:3]),
                    raw=[p["elixirRaw"] for p in players],
                    hand=hand, draw=self.decks[0].index(players[0]["nextCard"]["cardId"]),
                    verified=self.verified,
                    winner=self.winner if self.verified and not self.lesson else None,
                    crowns=self.state["crownsRaw"][::1-2*self.seat])

    def verify_trace(self, visit=None):
        """Offline acceptance, separate from continuous playback. Keep only a running hash."""
        self.load()
        self.speed(4)
        trace = sha256()
        before = {}
        count = 0
        for tick in range(self.end + 1):
            if tick:
                self.advance(tick)
            trace.update(self.observation())
            if visit:
                visit(self, tick)
            for owner, (player, card) in before.items():
                check(n.confirmed(player, self.state["players"][owner], card),
                      f"客户端第 {tick-1} 刻的出牌未生效")
                count += 1
            before = {}
            while count + len(before) < len(self.moves):
                t, side, index, _, _ = self.moves[count + len(before)]
                if t != tick:
                    break
                owner = self.seat ^ side
                before[owner] = self.state["players"][owner], self.decks[side][index]
        check(self.verified and count == len(self.moves) and
              (self.lesson or trace.hexdigest() == self.expected["trace"]),
              "游戏客户端逐刻状态或出牌与原局不符")
        return dict(seat=self.seat, plays=count, observations=self.end+1, trace=trace.hexdigest(), **self.view())
