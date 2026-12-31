"""从卫队猪变体的出牌日志汇总速猪策略。仅统计事件顺序，不推断因果。"""
from bisect import bisect_right
from collections import Counter
from statistics import median

from arena import CARDS, COST, IDS


HOG, CANNON, ROYAL_HOGS = 15, 25, 82
CARD_NAMES = dict(zip(IDS, CARDS))
HOG_COST = COST[IDS.index(HOG)]
CENTER_X = 8.5  # ArenaLayout::CENTER_X，换边时仅翻转 y 轴。
WINDOW = 5


def _rate(n, total):
    return f"{n / total:.1%}" if total else "无样本"


def _number(value, unit):
    if value is None:
        return "无样本"
    return f"{value:.3f}".rstrip("0").rstrip(".") + " " + unit


def _mode(counts):
    if not counts:
        return "无样本", 0
    n = max(counts.values())
    names = sorted(name for name, count in counts.items() if count == n)
    return "、".join(names), n


def summarize(games):
    """单次读取 trace_game 的结果。每局单独计算相邻出牌与观察窗。"""
    n_games = n_pigs = n_pairs = n_switch = n_four = 0
    first_hog, reserves, cannon_delays = [], [], []
    openers, replies = Counter(), Counter()

    for game in games:
        if game["deck"] != 1:
            continue
        n_games += 1
        own, pigs = [], []
        for event in game["events"]:
            if event["side"] == "我方":
                own.append(event)
            elif event["side"] == "对手" and event["card_id"] == ROYAL_HOGS:
                pigs.append(event["seconds"])

        if own:
            openers[CARD_NAMES[own[0]["card_id"]]] += 1
        previous = None
        for i, event in enumerate(own):
            if event["card_id"] != HOG:
                continue
            reserves.append(round(event["elixir_before"] - HOG_COST, 2))
            if previous is None:
                first_hog.append(event["seconds"])
            else:
                n_pairs += 1
                n_four += i - previous - 1 == 4
                n_switch += (event["x"] >= CENTER_X) != (own[previous]["x"] >= CENTER_X)
            previous = i

        n_pigs += len(pigs)
        times = [event["seconds"] for event in own]
        for t in pigs:
            # 比赛在终局时刻前的最后一个 tick 完成，该时刻已没有决策。
            if t + WINDOW >= game["seconds"]:
                continue
            # 同 tick 的动作来自同一局面，严格排除。计入第 5 秒的动作。
            window = own[bisect_right(times, t):bisect_right(times, t + WINDOW)]
            replies[CARD_NAMES[window[0]["card_id"]] if window else "未出牌"] += 1
            for action in window:
                if action["card_id"] == CANNON:
                    cannon_delays.append(action["seconds"] - t)
                    break

    n_hogs, n_windows, n_cannon = len(reserves), replies.total(), len(cannon_delays)
    n_saved = sum(cost >= 3 for cost in reserves)
    first = median(first_hog) if first_hog else None
    reserve = round(median(reserves), 3) if reserves else None
    delay = median(cannon_delays) if cannon_delays else None
    reply, reply_count = _mode(replies)
    reply_share = "各占" if "、" in reply else "占"
    opening, opening_count = _mode(openers)

    def metric(label, value, note):
        return dict(label=label, value=value, note=note)

    metrics = [
        metric("首次下野猪", _number(first, "秒"),
               f"{len(first_hog):,}／{n_games:,} 局出过野猪，取开局至首次下猪的中位数。"),
        metric("下猪后留费", _number(reserve, "费"),
               f"共 {n_hogs:,} 次，按出牌前费用减 {HOG_COST} 取中位数。"),
        metric("下猪后至少留 3 费", _rate(n_saved, n_hogs),
               f"{n_saved:,}／{n_hogs:,} 次。按日志费用计算，未检查加农炮是否在手。"),
        metric("隔四张再下猪", _rate(n_four, n_pairs),
               f"相邻两次下猪之间恰好打出四张己方牌，共 {n_four:,}／{n_pairs:,} 对。"),
        metric("连续两猪换路", _rate(n_switch, n_pairs),
               f"同局相邻两次野猪落点分处左右路，共 {n_switch:,}／{n_pairs:,} 对。"),
        metric("皇家野猪后常见首张", reply,
               f"5 秒内首张牌{reply_share} {reply_count:,}／{n_windows:,} 次（{_rate(reply_count, n_windows)}），未出牌单列。"),
        metric("皇家野猪后 5 秒内出炮", _rate(n_cannon, n_windows),
               f"{n_cannon:,}／{n_windows:,} 次。首张或后续打出加农炮都计入。"),
        metric("首次出炮间隔", _number(delay, "秒"),
               f"只看这 {n_cannon:,} 次，取对手下皇家野猪到我方首次出炮的中位数。"),
    ]
    notes = []
    if openers:
        opening_share = "各占" if "、" in opening else "占"
        notes.append(f"我方最常见的首张牌为{opening}，在 {openers.total():,} 局有出牌的对局中{opening_share} "
                     f"{_rate(opening_count, openers.total())}。")
    notes.append(f"对手共下皇家野猪 {n_pigs:,} 次，剔除距终局不超过 5 秒的 {n_pigs - n_windows:,} 次。"
                 "双方同时出牌互不可见，只统计其后 5 秒内的动作，含第 5 秒。")
    notes.append("这些频率描述模拟中的出牌顺序，无法单凭先后判断防守意图或胜负原因。")
    raw = dict(games=n_games, openers=dict(openers), games_with_hog=len(first_hog),
               first_hog_seconds=first, hog_plays=n_hogs, reserve_median=reserve,
               reserve_ge3=n_saved, adjacent_hogs=n_pairs, four_card_cycles=n_four,
               lane_changes=n_switch, royal_hogs=n_pigs, windows=n_windows,
               first_after_royal_hogs=dict(replies), windows_with_cannon=n_cannon,
               median_cannon_delay_seconds=delay)
    return dict(metrics=metrics, notes=notes, raw=raw)
