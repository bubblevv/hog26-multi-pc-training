"""仅用标准库复算卫队猪变体的出牌指标，按最终胜平负描述事件分布。"""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
from itertools import pairwise
import json
from pathlib import Path
from statistics import median


OUR = {"野猪骑士": 4, "火枪手": 4, "戈仑冰人": 2, "加农炮": 3,
       "骷髅兵": 1, "冰雪精灵": 1, "火球": 4, "复仇滚木": 2}
THEIR = {"皇家卫队": 7, "皇家野猪": 5, "飞行器": 4, "哥布林牢笼": 4,
         "野蛮人滚桶": 2, "雷电精灵": 1, "火球": 4, "骷髅兵": 1}
GROUPS = ("全部", "胜", "负", "平")


def key(row):
    return row["策略"], row["种子"], row["席位"]


def read_game(game, actions):
    """按逐局表的行序和双方出牌数消费压缩表，一次只读一局。"""
    end = float(game["秒数"])
    own, royal = [], []
    spent, cards = Counter(), Counter()
    previous = 0
    for _ in range(int(game["我方出牌"]) + int(game["对手出牌"])):
        row = next(actions, None)
        if row is None or key(row) != key(game):
            raise ValueError(f"{key(game)} 出牌日志缺失或错位")
        side, card = row["出牌方"], row["卡牌"]
        cost = {"我方": OUR, "对手": THEIR}.get(side, {}).get(card)
        time, fee, x = float(row["秒数"]), float(row["出牌前费用"]), float(row["X"])
        if cost is None or not cost <= fee <= 10 or not previous <= time < end or not 0 <= x <= 17:
            raise ValueError(f"{key(game)} 无效动作 {time} {side} {card} {fee}")
        previous = time
        spent[side] += cost
        if side == "我方":
            cards[card] += 1
            own.append((time, card, x, round(fee * 100) - cost * 100))
        elif card == "皇家野猪":
            royal.append(time)
    if (len(own) != int(game["我方出牌"]) or any(cards[c] != int(game[c]) for c in OUR)
            or any(spent[s] != int(game[s + "耗费"]) for s in ("我方", "对手"))):
        raise ValueError(f"{key(game)} 出牌数、卡牌或耗费与逐局表不符")
    return own, royal, end


class Totals:
    def __init__(self):
        self.games = self.four = self.changes = self.royal = 0
        self.first, self.cents, self.delays = [], [], []
        self.openers, self.replies = Counter(), Counter()

    def add(self, own, royal, end):
        self.games += 1
        if own:
            self.openers[own[0][1]] += 1
        hogs = [i for i, play in enumerate(own) if play[1] == "野猪骑士"]
        if hogs:
            self.first.append(own[hogs[0]][0])
        self.cents.extend(own[i][3] for i in hogs)
        for i, j in pairwise(hogs):
            self.four += j - i == 5
            self.changes += (own[i][2] < 8.5) != (own[j][2] < 8.5)
        self.royal += len(royal)
        for t in royal:
            if end <= t + 5:
                continue
            # 同步决策不算后续出牌。以线性筛选独立复算 (t, t+5]。
            window = [(s, c) for s, c, _, _ in own if t < s <= t + 5]
            self.replies[window[0][1] if window else "未出牌"] += 1
            delay = next((s - t for s, c in window if c == "加农炮"), None)
            if delay is not None:
                self.delays.append(delay)

    def raw(self):
        return dict(games=self.games, openers=dict(self.openers), games_with_hog=len(self.first),
                    first_hog_seconds=median(self.first) if self.first else None,
                    hog_plays=len(self.cents), reserve_median=median(self.cents)/100 if self.cents else None,
                    reserve_ge3=sum(x >= 300 for x in self.cents),
                    adjacent_hogs=len(self.cents)-len(self.first), four_card_cycles=self.four,
                    lane_changes=self.changes, royal_hogs=self.royal, windows=self.replies.total(),
                    first_after_royal_hogs=dict(self.replies), windows_with_cannon=len(self.delays),
                    median_cannon_delay_seconds=median(self.delays) if self.delays else None)


def audit(folder, summary=None):
    """返回 {策略名: {全部/胜/负/平: 原始指标}}。summary 可传 evaluate_all 的返回值。"""
    folder = Path(folder)
    totals = defaultdict(lambda: {group: Totals() for group in GROUPS})
    seen = set()
    with (open(folder / "games.csv", encoding="utf-8-sig", newline="") as g,
          gzip.open(folder / "actions.csv.gz", "rt", encoding="utf-8-sig", newline="") as a):
        actions = csv.DictReader(a)
        for game in csv.DictReader(g):
            if game["对手"] != "卫队猪变体":
                continue
            if key(game) in seen or game["结果"] not in GROUPS[1:] or game["席位"] not in ("0", "1"):
                raise ValueError(f"{key(game)} 逐局表重复或无效")
            seen.add(key(game))
            parsed = read_game(game, actions)
            for group in ("全部", game["结果"]):
                totals[game["策略"]][group].add(*parsed)
        if not seen or next(actions, None) is not None:
            raise ValueError("缺少卫队猪变体对局或存在多余的出牌记录")
    results = {name: {k: t.raw() for k, t in groups.items()} for name, groups in totals.items()}
    if summary is not None:
        expected = {"初始": summary["baseline_tactics"]["raw"]}
        expected.update({run["id"]: run["tactics"]["raw"] for run in summary["runs"]})
        if expected.keys() != results.keys():
            raise ValueError("策略名单与汇总不符")
        for name, target in expected.items():
            raw = results[name]["全部"]
            if raw != target:
                diff = sorted(k for k in raw.keys() | target.keys() if k not in raw or k not in target
                              or raw[k] != target[k])
                raise ValueError(f"{name} 与汇总不符 {diff}")
        for run in summary["runs"]:
            match = next(m for m in run["evaluation"]["matchups"] if m["opponent"] == "卫队猪变体")
            for name, stats in (("初始", match["initial"]), (run["id"], match["trained"])):
                for group, column in (("胜", "wins"), ("平", "draws"), ("负", "losses")):
                    if results[name][group]["games"] != stats[column]:
                        raise ValueError(f"{name} {group}局数与汇总不符")
                if "seed_start" in match:
                    start = match["seed_start"]
                    schedule = {(str(s), side) for s in range(start, start + summary["deals"])
                                for side in ("0", "1")}
                    if schedule != {(s, side) for policy, s, side in seen if policy == name}:
                        raise ValueError(f"{name} 换边赛程与汇总不符")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=Path(__file__).parent/"output"/"arena")
    parser.add_argument("--summary", type=Path, help="默认核对同目录下的 comparison.json（若存在）")
    parser.add_argument("--json", action="store_true", help="输出全部原始指标")
    args = parser.parse_args()
    path = args.summary or args.folder/"comparison.json"
    summary = json.loads(path.read_text("utf-8-sig")) if args.summary or path.exists() else None
    results = audit(args.folder, summary)
    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False))
        return
    print("已核对逐局表、出牌表和汇总。" if summary else "已核对逐局表和出牌表，未核对汇总。")
    print("按终局结果分组描述，长局可能贡献更多出牌，不能据此推断胜负原因。")
    print("策略  分组  局数  首猪中位秒  留费中位数  留≥3费/下猪  换路/相邻猪  出炮/完整5秒窗")
    for name, groups in results.items():
        for group, r in groups.items():
            if r["games"]:
                print(name, group, r["games"], r["first_hog_seconds"], r["reserve_median"],
                      f"{r['reserve_ge3']}/{r['hog_plays']}", f"{r['lane_changes']}/{r['adjacent_hogs']}",
                      f"{r['windows_with_cannon']}/{r['windows']}", sep="  ")


if __name__ == "__main__":
    main()
