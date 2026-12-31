"""Offline, train-only observations of plays following an enemy deployment.

This is a retrospective description, not success labels. Windows can overlap.
Use priors(slug[, zone]) to seed possible actions, never to claim a hand, a
remaining tower health, or an optimal move. The replay cannot tell us those.
"""
from bisect import bisect_right
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import groupby
import json
from statistics import median

from dec_arena import CARDS
from playbook import HZ, Tracker, cell, oriented
from prepare import DECK, ROOT, base
import teacher


OUT = ROOT / "output" / "defense" / "expert_sequences.json"
WINDOW = 5 * HZ
FOCUS = {
    "golem": "cannon", "balloon": "musketeer", "hog-rider": "cannon",
    "miner": "skeletons", "goblin-barrel": "the-log", "electro-giant": "cannon",
    "royal-hogs": "cannon", "x-bow": "ice-golem", "lava-hound": "musketeer",
    "giant": "cannon", "royal-giant": "cannon", "ram-rider": "cannon",
    "graveyard": "the-log", "goblin-drill": "skeletons", "battle-ram": "cannon",
    "skeleton-barrel": "the-log", "pekka": "ice-golem", "mega-knight": "ice-golem",
}


def zone(card, pt):
    """18 x 32, home at the bottom. Describes initial placement only."""
    if pt is None:
        return "unknown"
    x, y = pt
    if card in {"miner", "goblin-barrel", "goblin-drill", "graveyard"}:
        dx = min(x, 17-x)-3
        if abs(dx) > 3 or abs(y-6) > 4:
            return "other"
        if y <= 4:
            return "deep"
        if y >= (8 if card == "miner" else 7):
            return "front"
        if dx != 0:
            return "inner" if dx > 0 else "outer"
        return "rear" if y == 5 else "center"
    if y >= 27:
        return "back"
    if y >= 21:
        return "middle"
    if y >= 17:
        return "split" if card == "royal-hogs" and 7 <= x <= 10 else "bridge"
    return "pocket"


def mana_band(meter, t, unknown):
    """Only use information strictly before the triggering enemy play."""
    if unknown or meter.errors:
        return "unknown"
    lo, hi = meter.bounds(t)
    def index(value):
        return bisect_right((3, 4, 7), value+1e-8)
    if index(lo) != index(hi):
        return "unknown"
    return ("lt3", "3to4", "4to7", "7plus")[index(lo)]


class Summary:
    def __init__(self):
        self.windows = self.none = self.tied = 0
        self.times = defaultdict(list)
        self.points = defaultdict(list)

    def add(self, at, origin, reply, tied):
        self.windows += 1
        if tied:
            self.tied += 1
        elif reply is None:
            self.none += 1
        else:
            tick, card, pt = reply
            self.times[card].append(tick-at)
            if pt is not None and origin is not None:
                x, y = pt
                self.points[card].append((17-x if origin[0] >= 9 else x, y))

    def export(self):
        first = []
        for c in sorted(self.times, key=lambda k: (-len(self.times[k]), k)):
            locs = self.points[c]
            point = [median(axis) for axis in zip(*locs)] if locs else None
            # Mode is a real observed cell. A marginal median may be fractional
            # or fall in the river/inside a tower and must not be played as is.
            freq = Counter(locs)
            common = list(min(freq, key=lambda k: (-freq[k], k))) if locs else None
            first.append(dict(card=c, n=len(self.times[c]), seconds=median(self.times[c])/HZ,
                              located=len(locs), cell=point, common=common,
                              common_n=max(freq.values(), default=0)))
        return dict(windows=self.windows, none=self.none, tied=self.tied, first=first)


class Sequences:
    """Partition clean first replies by the next own play in the original window."""
    def __init__(self):
        self.single = self.conflict = 0
        self.times = defaultdict(list)

    def add(self, at, ours, j, next_foe, next_skill):
        if j+1 >= len(ours) or ours[j+1][0] > at+WINDOW:
            self.single += 1
            return
        first_t, first, _ = ours[j]
        second_t, second, _ = ours[j+1]
        # The first reply is already clean. Never skip an ambiguous second
        # tick to claim a later card, or let later events invalidate a pair.
        if ((j+2 < len(ours) and ours[j+2][0] == second_t)
                or (next_foe is not None and next_foe <= second_t)
                or (next_skill is not None and next_skill <= second_t)):
            self.conflict += 1
            return
        self.times[first, second].append((first_t-at, second_t-at))

    def export(self):
        pairs = []
        for (first, second), times in sorted(self.times.items(), key=lambda x: (-len(x[1]), x[0])):
            pairs.append(dict(first=first, second=second, n=len(times),
                              first_seconds=median(a for a, b in times)/HZ,
                              second_seconds=median(b for a, b in times)/HZ,
                              gap=median(b-a for a, b in times)/HZ))
        return dict(single=self.single, conflict=self.conflict, pairs=pairs)


def _games(row):
    # Orientation is an after-the-fact coordinate normalization only. Skills
    # affect spend and attribution but are not counted as played cards.
    events, flipped = oriented(row)
    actions = row["actions"]
    last = -1
    for t, own, what, card, x, y in actions:
        if type(t) is not int or t < last or own not in (0, 1):
            raise ValueError("Invalid action chronology or team")
        last = t
        if what not in {"activate_ability", "play_card"}:
            raise ValueError("Invalid event type")
        if what == "play_card" and (not card or base(card) not in (DECK["cards"] if own else CARDS)):
            raise ValueError("Invalid or absent card key")
    return events, flipped


def _reason(t, batch, reply, tied, prior_own, prior_foe, next_foe, next_skill):
    # Assign exactly one reason to each excluded window. Interference is checked
    # only through the first response (or the deadline for a non-response).
    until = reply[0] if reply else t+WINDOW
    if len(batch) > 1:
        return "same_tick"
    if tied:
        return "tie"
    if next_foe is not None and next_foe <= until:
        return "follow"
    if next_skill is not None and next_skill <= until:
        return "ability"
    if reply and reply[0]-t < HZ//4:
        return "early"
    if prior_foe is not None and t-prior_foe <= 2*HZ:
        return "enemy_chain"
    if prior_own is not None and t-prior_own <= 3*HZ//4:
        return "own_chain"
    return None


def _export(groups, min_n=1):
    return {k: v.export() for k, v in sorted(groups.items()) if v.windows >= min_n}


def analyze(rows):
    """Aggregate train views. With real data, wrap rows with teacher.checked."""
    seen = Counter()
    broad, clean = defaultdict(Summary), defaultdict(Summary)
    sequences = defaultdict(Sequences)
    excluded = defaultdict(Counter)
    zones, mana, recent, pairs = (defaultdict(lambda: defaultdict(Summary)) for _ in range(4))
    tags = set()
    views = ambiguous = flipped_n = 0
    for row in rows:
        events, flipped = _games(row)
        views += 1
        if "tag" in row:
            tags.add(row["tag"])
        if flipped is None:
            ambiguous += 1
            continue
        flipped_n += int(flipped)
        actions = row["actions"]
        end = actions[-1][0]
        ours = [(t, c, cell(x, y, flipped)) for t, own, c, x, y in events if own]
        mine = [t for t, _, _ in ours]
        foe = [t for t, own, c, x, y in events if not own]
        skills = [t for t, _, kind, *_ in actions if kind == "activate_ability"]
        meter = Tracker()
        hidden_bonus = False
        prior = None
        for t, group in groupby(actions, key=lambda a: a[0]):
            batch = list(group)
            incoming = [(base(c), cell(x, y, flipped)) for _, own, kind, c, x, y in batch
                        if not own and kind == "play_card"]
            for c, pt in incoming:
                seen[c] += 1
                if end-t < WINDOW:
                    continue
                j, k, l = (bisect_right(v, t) for v in (mine, foe, skills))
                reply = ours[j] if j < len(ours) and mine[j] <= t+WINDOW else None
                tied = bool(reply and j+1 < len(mine) and mine[j+1] == mine[j])
                broad[c].add(t, pt, reply, tied)
                next_foe = foe[k] if k < len(foe) else None
                next_skill = skills[l] if l < len(skills) else None
                reason = _reason(t, batch, reply, tied, mine[j-1] if j else None,
                                 foe[k-2] if k > 1 else None, next_foe, next_skill)
                if reason:
                    excluded[c][reason] += 1
                else:
                    clean[c].add(t, pt, reply, False)
                    if reply is not None:
                        sequences[c].add(t, ours, j, next_foe, next_skill)
                    zones[c][zone(c, pt)].add(t, pt, reply, False)
                    if c in FOCUS:
                        mana[c][mana_band(meter, t, hidden_bonus)].add(t, pt, reply, False)
                        state = ("unknown" if meter.errors else
                                 "spent" if meter.until(FOCUS[c]) else "other")
                        recent[c][state].add(t, pt, reply, False)
                if (c in FOCUS and prior and pt and prior[2] and t-prior[0] <= 8*HZ
                        and (pt[0] >= 9) == (prior[2][0] >= 9)
                        and reason in (None, "enemy_chain")
                        and not (j and t-mine[j-1] <= 3*HZ//4)):
                    pairs[c][prior[1]].add(t, pt, reply, False)

            # Reading all features for a tick before posting any costs keeps
            # concurrent plays from leaking into the pre-deployment balance.
            if incoming:
                prior = (t, *incoming[0]) if len(incoming) == 1 else None
                if any(c == "elixir-golem" for c, _ in incoming):
                    hidden_bonus = True
            for _, own, what, card, *_ in batch:
                if own:
                    if what == "play_card":
                        meter.play(t, card)
                    else:
                        meter.ability(t)

    cards = {}
    for c in sorted(CARDS):
        cards[c] = dict(observed=seen[c], truncated=seen[c]-broad[c].windows,
                        all=broad[c].export(), clean=clean[c].export(),
                        sequences=sequences[c].export(),
                        excluded=dict(sorted(excluded[c].items())), zones=_export(zones[c]))
        if c in FOCUS:
            cards[c].update(key_card=FOCUS[c], mana=_export(mana[c]),
                            recent4=_export(recent[c]), prior_pairs=_export(pairs[c]))
    return dict(source="A1A2CV3/IL_Replay_1115", revision=teacher.REV,
                split="train", hz=HZ, views=views, games=len(tags),
                flipped=flipped_n, ambiguous=ambiguous, cards=cards,
                notes=[
                    "仅取 11 月终极冠军联赛的 2.6 速猪训练视角，以整局编号切分。朝向不明的视角全部跳过。",
                    "all 统计对方出牌后至第 5 秒内我方首张牌，不含同时刻，末条动作距起点不足 5 秒则舍弃。首张并列单列，技能不算牌。",
                    "clean 依次剔除起点同时动作、首张并列、回应前或同时的敌方跟牌和任一方技能、间隔小于 0.25 秒、此前 2 秒内敌方出牌及此前 0.75 秒内我方出牌。没回应时检查至第 5 秒。",
                    "sequences 只统计 clean 中有首张回应的窗口。原 5 秒内无第二张记 single；第二张并列、两张间或第二张同刻有敌方出牌或任一方技能记 conflict。pairs 按顺序分组，分别取两张距起点的秒数及逐次间隔的中位数。",
                    "落点按 playbook.oriented 旋转为我方在下，再按对方出牌所在半边左右镜像为左路。18 列 32 行从 0 编号，纵坐标向上。cell 是逐轴中位数，common 是最常见实测格。两者都不保证当前可放。",
                    "zones 按敌方出牌点拆分 clean。后排从第 27 行开始，桥头为 17 到 20 行。飞桶和矿工等另按与近侧公主塔格的相对位置分组。",
                    "mana 仅按触发时刻之前我方已出牌估计，假设起手 6 费，上限 10 费，2.8 秒回 1 费，120 和 240 秒起翻至 2 和 3 倍。费用区间跨组、历史矛盾或出现过敌方圣水戈仑时记为未知。",
                    "recent4 的 spent 仅指关键牌在此前四张里。other 不保证在手。prior_pairs 允许敌方前一张在 8 秒内同半边，仍剔除我方连牌和其他干扰，不表示两张牌形成了配合。",
                    "统计单位是可能重叠的观察窗口，筛选会改变样本构成。没有即时手牌、连续单位状态和实际塔伤。先后关系不证明防守意图、因果、胜负或无伤。",
                ])


@lru_cache(maxsize=1)
def load():
    path = OUT if OUT.is_file() else OUT.with_name("expert.json")
    return json.loads(path.read_text("utf8"))


def priors(slug, zone=None, data=None):
    """Observed first plays in filtered windows. No fallbacks for unseen zones."""
    row = (data if data is not None else load())["cards"].get(slug, {})
    group = row.get("clean", {}) if zone is None else row.get("zones", {}).get(zone, {})
    return group.get("first", [])


def sentence(slug, data=None):
    """Short, descriptive Chinese summary, with the actual window denominator."""
    row = (data if data is not None else load())["cards"].get(slug)
    if not row or not row["clean"]["windows"]:
        return "11 月高分回放中没有符合筛选条件的观察窗口。"
    summary = row["clean"]
    n = summary["windows"]
    if not summary["first"]:
        return f"11 月高分回放筛选出的 {n} 个窗口里，速猪在 5 秒内都未出下一张牌。"
    top = summary["first"][0]
    name = DECK["cards"][top["card"]][0]
    suffix = "样本较少。" if n < 30 else "仅反映出牌顺序。"
    return (f"11 月高分回放筛选出的 {n} 个窗口中，速猪有 {top['n']} 次在 5 秒内先下{name}，"
            f"这些出牌的间隔中位数为 {top['seconds']:g} 秒。{suffix}")


def main():
    data = analyze(teacher.checked(teacher.samples("train"), "train"))
    OUT.parent.mkdir(exist_ok=True, parents=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                   encoding="utf8")
    load.cache_clear()
    print({k: v for k, v in data.items() if k not in {"notes", "cards"}})
    for c in FOCUS:
        print(c, sentence(c, data))


if __name__ == "__main__":
    main()
