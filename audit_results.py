"""Validate the published schedules and independently settle games from final tower HP."""
from contextlib import contextmanager
import csv
from itertools import combinations

from arena import CARDS, COST, NAMES, compare_results, paired, stats, test_schedule


GAME_COLUMNS = ["策略", "对手", "种子", "席位", "结果", "秒数", "我方出牌", "我方耗费",
                "我方国王塔", "我方左塔", "我方右塔", "对手出牌", "对手耗费",
                "对手国王塔", "对手左塔", "对手右塔", *CARDS]


def settle(own, enemy, ticks):
    """Only the last tick can use the weakest surviving tower as a tiebreaker."""
    def rank(towers):
        if any(not 0 <= hp <= limit for hp, limit in zip(towers, (6144, 3584, 3584), strict=True)):
            raise ValueError("塔血超出范围")
        return (sum(h > 0 for h in towers), min(h for h in towers if h)) if towers[0] else (0, 0)

    a, b = rank(own), rank(enemy)
    if not 0 < ticks <= 3000 or (a[0] and b[0] and (ticks < 1800 or (ticks < 3000 and a[0] == b[0]))):
        raise ValueError("终局时间与塔数不符")
    return (a > b) - (a < b)


def parse(row, name, rival, task):
    if len(row) != len(GAME_COLUMNS) or row[:4] != [name, rival, str(task[0]), str(task[1])]:
        raise ValueError(f"赛程缺失或错位，预期 {name} 对 {rival}，种子 {task[0]}，席位 {task[1]}")
    ticks = round(float(row[5]) * 10)
    plays, spent, *own = map(int, row[6:11])
    other_plays, other_spent, *enemy = map(int, row[11:16])
    cards = list(map(int, row[16:]))
    result = settle(own, enemy, ticks)
    if (ticks / 10 != float(row[5]) or row[4] != ["平", "胜", "负"][result]
            or min(cards) < 0 or sum(cards) != plays
            or sum(n*c for n, c in zip(cards, COST, strict=True)) != spent
            or not 0 <= other_plays <= other_spent <= other_plays * 9):
        raise ValueError(f"{row[:4]} 的结算、出牌数或费用有误")
    return [result, ticks, sum(h > 0 for h in own), plays, spent, *own,
            sum(h > 0 for h in enemy), other_plays, other_spent, *enemy, *cards]


@contextmanager
def ledger(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream)
        if next(rows, None) != GAME_COLUMNS:
            raise ValueError(f"{path.name} 表头不符")

        def read(name, rival, games):
            return [parse(next(rows, []), name, rival, game) for game in games]

        yield read
        if next(rows, None) is not None:
            raise ValueError(f"{path.name} 有多余的对局")


def fixed(read, name, schedule):
    return [row for deck, tasks in enumerate(schedule) for row in read(name, NAMES[deck], tasks)]


def verify_comparison(record, schedule, left, right):
    for key, value in compare_results(schedule, left, right).items():
        if record[key] != value:
            raise ValueError(f"逐局复算与 {key} 汇总不一致")


def check_main(folder, data):
    schedule = test_schedule(data["deals"], data["first_seed"])
    runs = data["runs"]
    with ledger(folder / "games.csv") as read:
        base = fixed(read, "初始", schedule)
        for i, run in enumerate(runs):
            rows = fixed(read, run["id"], schedule)
            verify_comparison(run["evaluation"], schedule, base, rows)
            if i % 2:
                verify_comparison(data["pairs"][i // 2], schedule, standard, rows)
            else:
                standard = rows
    start = data["first_seed"] + len(schedule)*10_000
    if start != data["duel_first_seed"]:
        raise ValueError("循环赛种子不符")
    tasks = paired(range(start, start + data["deals"]), 0)
    with ledger(folder / "duels.csv") as read:
        for (a, b), duel in zip(combinations(runs, 2), data["duels"], strict=True):
            rows = read(a["id"], b["id"], tasks)
            if duel != dict(a=a["id"], b=b["id"], stats=stats(rows)):
                raise ValueError("循环赛复算与汇总不一致")


def check_confirmation(path, c, first_seed, deals):
    schedule = test_schedule(c["deals"], c["first_seed"])
    start = c["first_seed"] + len(schedule)*10_000
    if (c["duel_first_seed"] != start or not 2 <= c["duel_deals"] <= 10_000
            or not (start + c["duel_deals"] <= first_seed
                    or first_seed + len(schedule)*10_000 + deals <= c["first_seed"])):
        raise ValueError("复测种子有误或与初测重叠")
    with ledger(path) as read:
        a = fixed(read, c["standard"], schedule)
        b = fixed(read, c["balanced"], schedule)
        verify_comparison(c, schedule, a, b)
        tasks = paired(range(start, start + c["duel_deals"]), 0)
        return read(c["balanced"], c["standard"], tasks)
