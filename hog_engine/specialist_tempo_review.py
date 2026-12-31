"""Paired, by-deal statistics for the three Royal Giant support thresholds."""
from collections import Counter
import hashlib
import json
from math import isclose, sqrt
from statistics import mean, stdev


def estimate(values):
    n = len(values)
    delta = mean(values)
    margin = 1.96*stdev(values)/sqrt(n) if n > 1 else None
    return dict(pairs=n, delta=delta, interval=[delta-margin, delta+margin] if n > 1 else None)


def contrasts(deltas):
    """The three opponents use the same deals. Subtract before computing uncertainty."""
    paired = list(zip(deltas["4000"], deltas["4800"], deltas["6000"], strict=True))
    return {"variants": estimate([(a+c)/2 for a, _, c in paired]),
            "4000-4800": estimate([a-b for a, b, _ in paired]),
            "6000-4800": estimate([c-b for _, b, c in paired])}


def readiness(events):
    pairs = [(e["before"]["wave"], e["after"]["wave"]) for e in events]

    def ready(w):
        return w["active"] or w["legal"]

    same = [(ready(a), ready(b)) for a, b in pairs if a and b and a["tick"] == b["tick"]]
    return dict(matched=len(same), before=sum(a for a, _ in same), after=sum(b for _, b in same),
                gained=same.count((False, True)), lost=same.count((True, False)),
                different=sum(1 for a, b in pairs if a and b and a["tick"] != b["tick"]),
                one=sum(bool(a) != bool(b) for a, b in pairs), neither=pairs.count((None, None)))


def _effects(hits):
    events = [e for e, _ in hits]
    windows = []
    for t in (0, 1):
        windows.append({side: {key: mean(e[side]["windows"][t][key] for e in events) if events else None
                                for key in ("taken", "dealt", "spent", "hogs")}
                        for side in ("before", "after")})
    return dict(hits=len(hits), points=sum(d for _, d in hits),
                up=sum(d > 0 for _, d in hits), down=sum(d < 0 for _, d in hits),
                ready=readiness(events), windows=windows)


def summarize(groups):
    def wdl(rows):
        counts = Counter(r["outcome"] for r in rows)
        return [counts[i] for i in (1, 0, -1)]

    results, deltas = {}, {}
    for k, group in groups.items():
        before, after, events = group["reference"], group["candidate"], group["events"]
        hits = []
        scores = []
        changes = []
        for a, b, e in zip(before, after, events, strict=True):
            d = (b["outcome"]-a["outcome"])/2
            scores.append(d)
            if e:
                hits.append((e, d))
                if d:
                    changes.append(dict(seed=a["seed"], seat=a["seat"], tick=e["tick"], card=e["card"],
                                        invaders=e["invaders"], points=d, last_four=e["last_four"]))
        deltas[k] = [(a+b)/2 for a, b in zip(scores[::2], scores[1::2], strict=True)]
        change = estimate(deltas[k])
        if not isclose(change["delta"], group["paired"]["delta"], abs_tol=1e-12):
            raise ValueError("逐局复算分差与评测不符")
        gaps = [gap/20 for g in before for gap in g["support_gaps"]]
        by_card = {c: _effects([(e, d) for e, d in hits if e["card"] == c])
                   for c in sorted({e["card"] for e, _ in hits})}
        results[k] = dict(**change, reference=wdl(before), candidate=wdl(after),
                          gap_seconds=mean(gaps) if gaps else None, gaps=len(gaps),
                          overall=_effects(hits), by_card=by_card, changes=changes,
                          crossed=_effects([(e, d) for e, d in hits if e["invaders"]]),
                          clear=_effects([(e, d) for e, d in hits if not e["invaders"]]))
    return dict(tempos=results, contrasts=contrasts(deltas))


def _difference(s):
    ci = s["interval"]
    interval = "～".join(f"{x*100:+.2f}" for x in ci) if ci else "起手不足"
    return f"{s['delta']*100:+.2f}（{interval}）"


def markdown(report):
    lines = ["# 2.6 速猪对皇家巨人 · 支援节奏与等待半秒", "",
             "双方各自保留起手和队列换边。每个种子用两种策略、两席、三种节奏，共 12 局。"
             "每档以同一真人预训练策略为对照。分差以百分点计，按种子的双席均值计算近似 95% 区间。", "",
             "| 支援门槛 | 原策略胜/平/负 | 等半秒胜/平/负 | 触发 | 转好/转差 | 得分差及区间 | 支援间隔（秒） |",
             "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for k, s in report["tempos"].items():
        a, b = ("/".join(map(str, s[side])) for side in ("reference", "candidate"))
        m = s["overall"]
        gap = f"{s['gap_seconds']:.2f}" if s["gaps"] else "—"
        lines.append(f"| {int(k)/1000:g} | {a} | {b} | {m['hits']} | {m['up']}/{m['down']} | "
                     f"{_difference(s)} | {gap} |")
    lines += ["", "支援间隔取原策略路径中，对手每次打出皇家巨人后到下一张普通牌的平均时间。未出下张牌的波次不计。",
              "", "## 同一起手下，换节奏后收益的变化", ""]
    for key, label in (("variants", "4 费和 6 费两档等权平均的等待收益"),
                       ("4000-4800", "4 费减 4.8 费的等待收益"), ("6000-4800", "6 费减 4.8 费的等待收益")):
        lines.append(f"- {label}为 {_difference(report['contrasts'][key])} 个百分点。")
    lines += ["", "## 何时等待", "",
              "按触发前的牌和敌兵位置分别分组。过河指当时有存活敌方兵种在己方半场。"
              "各分组可能重叠，只用于复盘。下一波只比较两条路径在共同 30 秒观察期内同刻看到皇家巨人的局。"
              "场上已有加农炮或有合法炮位都算可用。", "",
              "| 门槛 | 条件 | 触发 | 转好/转差 | 净得分 | 同刻进场 | 炮可用（原 → 等） |",
              "| ---: | --- | ---: | ---: | ---: | ---: | ---: |"]
    cards = {"ice-golem": "冰人", "the-log": "滚木", "skeletons": "骷髅兵", "ice-spirit": "冰雪精灵"}
    for k, s in report["tempos"].items():
        for name, m in [("全部", s["overall"]), ("有敌兵过河", s["crossed"]), ("无敌兵过河", s["clear"]),
                        *s["by_card"].items()]:
            r = m["ready"]
            lines.append(f"| {int(k)/1000:g} | {cards.get(name, name)} | {m['hits']} | {m['up']}/{m['down']} | "
                         f"{m['points']:+g} | {r['matched']} | {r['before']} → {r['after']} |")
    lines += ["", "## 触发后两段攻防", "",
              "只算触发局。左为原策略，右为等半秒。提前终局后沿用终局塔血，不再累计费用或出牌。", "",
              "| 门槛 | 时段 | 己方塔损 | 对方塔损 | 用费 | 下猪次数 |", "| ---: | --- | ---: | ---: | ---: | ---: |"]
    for k, s in report["tempos"].items():
        if s["overall"]["hits"]:
            for i, w in enumerate(s["overall"]["windows"]):
                cells = [f"{w['before'][n]:.2f} → {w['after'][n]:.2f}" for n in ("taken", "dealt", "spent", "hogs")]
                lines.append(f"| {int(k)/1000:g} | {15*i}～{15*(i+1)} 秒 | " + " | ".join(cells) + " |")
    lines += ["", "## 逐局记录", ""]
    lines.extend(f"- [{name}]({name})" for name in report["sources"])
    return "\n".join(lines)+"\n"


def run(run, first_seed, root, workers, deals):
    from . import specialist_tempo as tempo
    groups = tempo.compare(run, first_seed, root=root, workers=workers, deals=deals)
    target = tempo.tr.ck.folder(root, run)/"tempo"
    seeds = sorted(first_seed)
    paths = [target/f"tempo-{first}.json" for first in seeds]
    report = summarize(groups)
    report["sources"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    output = target/("summary-"+"-".join(map(str, seeds)))
    for ext, data in ((".json", json.dumps(report, indent=2, allow_nan=False)+"\n"), (".md", markdown(report))):
        tmp = output.with_suffix(ext+".partial")
        tmp.write_text(data, "utf8")
        tmp.replace(output.with_suffix(ext))
    print(output.with_suffix(".md"))
