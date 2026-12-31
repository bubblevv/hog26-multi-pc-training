"""Public-state decision diagnostics for paired 2.6 Hog matches."""

from collections import Counter
import hashlib
import json
from pathlib import Path

from .features import ORDER
from . import ladder as L, specialist_league as league, specialist_review as review, specialist_train as trainer
from .specialist import ABILITY
from .specialist_guard import GUARDED_SPARRING, guard_eval, guarded_pair, opening_wait_choice

LABELS = {k: review.LABELS[k] for k in (*league.FIXED, "unseen")}
CARD_LABELS = {"hog-rider": "野猪骑士", "musketeer": "火枪手", "ice-golem": "戈仑冰人",
               "cannon": "加农炮", "skeletons": "骷髅兵", "ice-spirit": "冰雪精灵",
               "fireball": "火球", "the-log": "复仇滚木"}


def public_state(match, state, owner):
    """Keep only the acting player's private state and public board information."""
    player = state["players"][owner]
    enemy = state["players"][1-owner]
    entities = []
    for entity in state.get("entities", ()):
        if len(entity) < 9 or entity[7] <= 0:
            continue
        entities.append({
            "side": "mine" if entity[1] == owner else "opponent",
            "card": match.names.get(entity[3], f"id:{entity[3]}"),
            "tower": entity[4] >= 0,
            "x": round(entity[5] / L.TILE, 3),
            "y": round(entity[6] / L.TILE, 3),
            "hp": entity[7],
            "max_hp": entity[8],
        })
    return {
        "tick": state["tick"],
        "elixir_milli": player["elixir_milli"],
        "hand": [match.names.get(cid, f"id:{cid}") for cid in player["hand"]],
        "hand_costs": list(player["hand_costs"]),
        "next_card": match.names.get(player["next_card"], f"id:{player['next_card']}"),
        "own_towers": list(player["tower_hp"]),
        "opponent_towers": list(enemy["tower_hp"]),
        "entities": entities,
    }


def _action_record(match, state, owner, action):
    if action == 0:
        return {"kind": "wait"}
    if action == ABILITY:
        return {"kind": "skill", "card": "musketeer"}
    card = ORDER[((action-1) % 48)//6]
    point = match.point(action, owner, state)
    return {"kind": "card", "card": card,
            "bank": "original" if action <= 48 else "extra",
            "point": [round(point[0]/L.TILE, 3), round(point[1]/L.TILE, 3)]}


def action_record(match, state, owner, choice):
    """Serialize one decision with legal actions and public pre-decision context."""
    bias = choice[1]
    legal = [_action_record(match, state, owner, action)
             for action, value in enumerate(bias) if float(value) > -1e8]
    return {"tick": state["tick"], "state": public_state(match, state, owner),
            "legal_actions": legal, "action": _action_record(match, state, owner, int(choice[2]))}


def classify_action_change(reference, candidate):
    """Classify the first meaningful difference between two action records."""
    left = reference.get("kind")
    right = candidate.get("kind")
    if left == right == "card" and reference.get("card") == candidate.get("card"):
        return "same_action" if reference.get("point") == candidate.get("point") else "placement"
    if left == right:
        return "same_kind" if left != "card" else "card"
    if "wait" in (left, right):
        return "wait_vs_play"
    if "skill" in (left, right):
        return "skill_vs_play"
    return "action_kind"


def first_divergence(reference, candidate):
    """Return the first action difference, or ``None`` when traces match."""
    for index in range(max(len(reference), len(candidate))):
        if index >= len(reference) or index >= len(candidate):
            return {"index": index, "kind": "trace_length",
                    "reference": reference[index] if index < len(reference) else None,
                    "candidate": candidate[index] if index < len(candidate) else None}
        left, right = reference[index], candidate[index]
        if left.get("tick") != right.get("tick") or left.get("state") != right.get("state"):
            raise ValueError("第一次动作分歧前的公开局面不一致")
        kind = classify_action_change(left["action"], right["action"])
        if kind not in ("same_action", "same_kind"):
            return {"index": index, "kind": kind,
                    "reference": left, "candidate": right}
    return None


def disagreement_cases(reference_games, candidate_games, opponent, limit=None):
    """Select paired assessment rows where the two policies had different results."""
    if len(reference_games) != len(candidate_games):
        raise ValueError("两种策略的逐局记录数量不一致")
    if limit is not None and limit < 1:
        raise ValueError("差异样本数须为正数")
    out = []
    for reference, candidate in zip(reference_games, candidate_games):
        if any(reference[k] != candidate[k] for k in ("opponent", "seed", "seat")):
            raise ValueError("两种策略的对手、种子或席位不一致")
        if reference["opponent"] == opponent and reference["outcome"] != candidate["outcome"]:
            out.append({"seed": reference["seed"], "seat": reference["seat"],
                        "opponent": opponent, "reference_outcome": reference["outcome"],
                        "candidate_outcome": candidate["outcome"]})
            if limit is not None and len(out) >= limit:
                break
    return out


def _action_text(action):
    kind = action.get("kind")
    if kind == "wait":
        return "等待"
    if kind == "skill":
        return "火枪手技能"
    if kind == "card":
        point = action.get("point")
        suffix = f"@({point[0]},{point[1]})" if point is not None else ""
        return f"{CARD_LABELS.get(action.get('card'), action.get('card', '未知牌'))}{suffix}"
    return str(kind or "未知动作")


def render_markdown(run, opponent, first_seed, cases, reference="warmup", candidate="ppo", total=None):
    """Show the denominator and both directions of each first divergence."""
    ref, cand = review.LABELS[reference], review.LABELS[candidate]
    kinds = {"card": "换牌", "wait_vs_play": "等待与出牌", "placement": "同牌换位",
             "skill_vs_play": "技能与出牌", "trace_length": "时长不同"}
    outcomes = {-1: "负", 0: "平", 1: "胜"}
    counts = Counter()
    rows = []
    for case in cases:
        div = case.get("divergence") or {}
        left, right = div.get("reference") or {}, div.get("candidate") or {}
        a, b = left.get("action", {}), right.get("action", {})
        i = div.get("index")
        kind = kinds.get(div.get("kind"), "待查")
        if i == 0 and a.get("kind") == "wait" and b.get("card") == "hog-rider":
            kind = "首步等待与野猪"
        r, c = case["reference_outcome"], case["candidate_outcome"]
        counts[kind, r > c] += 1
        state = (left or right).get("state", {})
        elixir = f"{state['elixir_milli']/1000:.3f}" if "elixir_milli" in state else "—"
        step = f"第 {i+1} 个决策" if i is not None else "未找到"
        rows.append(f"| 种子 {case['seed']}，席位 {case['seat']} | {outcomes[r]} | {outcomes[c]} | "
                    f"{step} | {elixir} | {_action_text(a)} → {_action_text(b)} | {kind} |")
    lines = [f"# 2.6 速猪对{LABELS[opponent]}的决策差异", "",
             f"运行 `{run}`，评测首种子 `{first_seed}`。结果不同的对局共 "
             f"{len(cases) if total is None else total} 局，本次重放 {len(cases)} 局。"
             "每行比较相同起手、牌序和席位。首次分歧只用于提出假设。", "",
             f"| 第一次分歧 | {ref}得分高 | {cand}得分高 | 合计 |", "| --- | ---: | ---: | ---: |"]
    for kind in dict.fromkeys(k for k, _ in counts):
        a, b = counts[kind, True], counts[kind, False]
        lines.append(f"| {kind} | {a} | {b} | {a+b} |")
    lines.extend(["", "## 逐局重放", "",
                  f"| 对局 | {ref} | {cand} | 时机 | 己方圣水 | {ref} → {cand}（全场坐标，格） | 类型 |",
                  "| --- | ---: | ---: | --- | ---: | --- | --- |", *rows, "",
                  "已用于诊断的起手不参与新方案的最终验收。", ""])
    return "\n".join(lines)


def _receipt(row, owner):
    return {"tick": row["tick"], "side": "mine" if row["owner"] == owner else "opponent",
            "kind": row["kind"], "card": row["card"], "xy": row["xy"],
            "tap": row["tap"] if row["owner"] == owner else None}


def trace_game(spec, config, actor, rival, legacy=False):
    """Observe the standard match loop so evaluation and replay cannot drift apart."""
    style = config.get("sparring", "fixed")
    trace = []

    class TracedMatch(league.SPARRING[style]):
        def decide(self, state, owner, actor, rng, legacy=False):
            command, choice = super().decide(state, owner, actor, rng, legacy)
            if owner == self.seat:
                trace.append(action_record(self, state, owner, choice))
            return command, choice

        def advance(self, state, commands, stride):
            before = len(self.log)
            after = super().advance(state, commands, stride)
            trace[-1]["receipts"] = [_receipt(r, self.seat) for r in self.log[before:]]
            trace[-1]["after"] = public_state(self, after, self.seat)
            return after

    key = spec["opponent"]
    match = TracedMatch(spec["seed"], spec.get("seat", 0), key if key in league.FIXED else "giant",
                        L.Side(**config["mine"]), L.Side(**config["enemy"]),
                        forms=config["forms"], deck=spec.get("deck"))
    result, _ = match.play(actor, rival, stride=config["stride"], legacy=legacy,
                           rival_legacy=spec["rival"] == "initial" and config["legacy"])
    return dict(result, **spec, sparring=style), trace


def _replay(game, cfg, actor, rival, legacy):
    spec = {k: game[k] for k in ("seed", "seat", "opponent", "bucket", "deck", "rival")}
    result, trace = trace_game(spec, cfg, actor, rival, legacy)
    if result != game:
        raise ValueError(f"重放结果与评测不一致，种子 {game['seed']} 席位 {game['seat']}")
    # The engine's opening hands and queues are used for verification only.
    return {k: result[k] for k in ("seed", "seat", "opponent", "outcome", "tick", "tower_hp")}, trace


def diagnose(run, first_seed, root=None, opponent="royal-giant", limit=16):
    """Replay outcome disagreements from a verified independent assessment."""
    if opponent not in LABELS:
        raise ValueError("未知专项对手")
    folder = trainer.ck.folder(root or trainer.ck.OUT, run)
    source = folder/f"assessment-{first_seed}.json"
    with trainer.native_train.exclusive(folder):
        meta, models = trainer.read(folder)
        report = json.loads(source.read_bytes())
        archive = hashlib.sha256((folder/trainer.ARCHIVE).read_bytes()).hexdigest()
        if report.get("archive_sha256") != archive or report.get("evaluation_version") != trainer.version():
            raise ValueError("独立评测与当前存档或评测程序不匹配")
        review.verify(meta, report, first_seed)
        pairs = list(zip(report["reference_games"], report["candidate_games"], strict=True))
        by_seat = {(r["seed"], r["seat"]): (r, c) for r, c in pairs}
        cases = disagreement_cases(report["reference_games"], report["candidate_games"], opponent, limit)
        total = sum(r["opponent"] == opponent and r["outcome"] != c["outcome"] for r, c in pairs)
        cfg = dict(meta["config"], sparring=report["sparring"])
        baseline = report["baseline"]
        reference = models["initial" if baseline == "legacy" else baseline]
        candidate = models["actor" if report["checkpoint"] == "latest" else "champion"]
        for case in cases:
            r, c = by_seat[case["seed"], case["seat"]]
            ref, left = _replay(r, cfg, reference, models["initial"], baseline == "legacy")
            cand, right = _replay(c, cfg, candidate, models["initial"], False)
            case.update(reference_result=ref, candidate_result=cand, reference_trace=left,
                        candidate_trace=right, divergence=first_divergence(left, right))
        payload = dict(run=run, first_seed=first_seed, opponent=opponent, archive_sha256=archive,
                       reference=baseline, candidate=report["stage"], update=report["update"],
                       total_disagreements=total, cases=cases)
        suffix = f"-first{limit}" if len(cases) < total else ""
        json_path = folder/f"decision-diff-{first_seed}-{opponent}{suffix}.json"
        md_path = json_path.with_suffix(".md")
        tmp = json_path.with_suffix(".partial")
        with tmp.open("w", encoding="utf8") as out:
            json.dump(payload, out, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        tmp.replace(json_path)
        md_path.write_text(render_markdown(run, opponent, first_seed, cases, baseline,
                                          report["stage"], total), "utf8")
    print(md_path)
    print(json_path)
    return payload


def commands(sub):
    command = sub.add_parser("specialist-diff", help="重放速猪与指定对手的结果相反对局并列出第一次决策分歧")
    command.add_argument("--root", type=Path, default=None)
    command.add_argument("--run", required=True)
    command.add_argument("--first-seed", type=int, required=True)
    command.add_argument("--opponent", choices=("mirror", "giant", "royal-giant", "graveyard", "unseen"),
                         default="royal-giant")
    command.add_argument("--limit", type=int, default=16, help="最多重放的结果相反局数")
    guard = sub.add_parser("specialist-guard-eval", help="在新起手上验证开局野猪等待的单变量对照")
    guard.add_argument("--root", type=Path, default=None)
    guard.add_argument("--run", required=True)
    guard.add_argument("--first-seed", type=int, required=True)
    guard.add_argument("--deals", type=int, default=8)
    guard.add_argument("--workers", type=int, default=1, choices=range(1, 17))
