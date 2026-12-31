"""Read-only matchup diagnostics from confirmed games and human training wins."""
from collections import Counter
import json
from pathlib import Path

from prepare import DECK, base
from teacher import checked
from . import native_battle as battle, native_eval, native_train, replays
from .features import ORDER


def cohorts(rows):
    """Group by cards actually revealed. An opponent may reveal several of them."""
    groups = {name: dict(views=0, wins=0, plays=Counter()) for name in battle.DECKS if name != "mirror"}
    for row in checked(rows, "train"):
        names = {base(c) for _, own, kind, c, _, _ in row["actions"]
                 if not own and kind == "play_card" and c}.intersection(groups)
        if not names:
            continue
        for name in names:
            groups[name]["views"] += 1
        if row["result"] != 1:
            continue
        counts = Counter(ORDER[int(label-1)//6] for *_, label, weight in replays.examples(row) if label)
        for name in names:
            groups[name]["wins"] += 1
            groups[name]["plays"].update(counts)
    return groups


def differences(group, native):
    total = sum(group["plays"].values())
    if not total:
        return []
    rows = []
    for i, name in enumerate(ORDER):
        count = group["plays"][name]
        used = native["cards"][i]
        diff = count/total - used/native["plays"]
        rows.append(dict(card=name, human=count, human_plays=total, model=used, model_plays=native["plays"],
                         available=native["available"][i], gap=diff))
    return sorted(rows, key=lambda v: -v["gap"])


def review(folder, first_seed=None, which="best"):
    meta, _ = native_train.read(folder)
    paths, fingerprint = replays.sources(Path(meta["samples"]))
    if fingerprint != meta["data_id"]:
        raise ValueError("回放分片与训练存档不一致。")
    if first_seed is None:
        if not meta["last"]:
            raise ValueError("请先完成一轮原生训练。")
        report = meta["last"]["gate"]
        print(f"最近一轮晋级候选 | 第 {meta['update']} 轮")
    else:
        path = folder / f"evaluation-{which}-{first_seed}.json"
        report = json.loads(path.read_text("utf8"))
        if (report["version"] != meta["version"] or report["transfer"] != meta["config"]["transfer"]
                or report["first_seed"] != first_seed or report["split"] != "independent"
                or report["checkpoint"] != which or report["cards"] != list(ORDER)):
            raise ValueError("评测文件与指定模型或牌组不匹配。")
        print(f"独立评测 | {which} | 训练至第 {report['run_update']} 轮 | 晋级至第 {report['best']} 轮")
    print("以下按训练集中对手亮出的牌分组，比较真人胜局与原生模型的出牌占比。")
    findings = {}
    for name, group in cohorts(replays.rows(paths, "train")).items():
        pairs = [[r for r in report[k] if r["opponent"] == name] for k in ("reference_games", "candidate_games")]
        result = native_eval.paired(*pairs)
        candidate = result["candidate"]
        gaps = differences(group, candidate)
        findings[name] = dict(comparison=result, human=group, gaps=gaps)
        print(f"{name} | 真人胜局 {group['wins']}/{group['views']} 个视角 | "
              f"原生 {candidate['wins']} 胜 {candidate['draws']} 平 {candidate['losses']} 负")
        for row in gaps[:2]:
            if row["gap"] > 0:
                label = DECK["cards"][row["card"]][0]
                print(f"  {label} | 真人 {row['human']}/{row['human_plays']}，"
                      f"模型 {row['model']}/{row['model_plays']}，少 {100*row['gap']:.2f} 个百分点，"
                      f"可选 {row['available']} 步")
    print("同一张牌可连续多步可选。占比差异只用来定位值得复盘的牌，无法证明失利原因。")
    return findings
