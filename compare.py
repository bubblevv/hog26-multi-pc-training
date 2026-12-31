"""Paired evaluation of archived policies. No training or network required."""
import argparse
import csv
import gzip
from itertools import combinations
import json
import math
from pathlib import Path
import shutil
import statistics
import tempfile

from arena import (Arena, BLOCK, CARDS, COMMIT, NAMES, OUT, ROOT, ZERO, compare_results,
                   evaluation_summary, groups, load_policy, paired, save, scenario_test,
                   stats, test_schedule, trace_record)
from audit_actions import audit
from audit_results import GAME_COLUMNS, check_main, check_confirmation
from tactics import summarize

RUNS = ("hog26_02", "hog26_03", "hog26_04", "hog26_05")
RESULT = {1: "胜", 0: "平", -1: "负"}


def load_runs(names):
    """Freeze validation-selected models before dealing a single test game."""
    if not names or len(names) % 2 or len(set(names)) != len(names):
        raise ValueError("按常规、均衡的顺序成对传入不同的训练目录。")
    runs = []
    for name in names:
        if not name or name == "初始" or not name[0].isalnum() or not all(c.isalnum() or c in "_-" for c in name):
            raise ValueError("无效的训练目录名")
        folder = OUT / name
        model = load_policy(folder)
        state = load_policy(folder, "latest")
        config = state["config"]
        if (model["config"] != config or model["generation"] != state["best_generation"]
                or model["selection_score"] != state["best"]
                or model != load_policy(folder, f"g{model['generation']:04d}")):
            raise ValueError(f"{name} 的最佳检查点与存档不一致，请确认训练已结束。")
        saved = [load_policy(folder, f"g{m['generation']:04d}") for m in state["metrics"]
                 if "validation" in m]
        if (not saved or model != max(saved, key=lambda x: x["selection_score"])
                or state["validation_games"] != 384 * len(saved)
                or state["train_games"] != state["generation"] * config["population"] * 32):
            raise ValueError(f"{name} 的训练局数或选代记录有误")
        if bool(config.get("coverage_penalty")) != bool(len(runs) % 2):
            raise ValueError("每对模型须先常规、后均衡。")
        if len(runs) % 2:
            previous = runs[-1][1]
            shared = {k:v for k,v in config.items() if k != "coverage_penalty"}
            if previous["config"] != shared or previous["generation"] != state["generation"]:
                raise ValueError("同组两个模型的训练配置或训练代数不同。")
        elif any(s["config"]["seed"] == config["seed"] for _,s,_ in runs):
            raise ValueError("不同配对请使用不同的训练种子。")
        runs.append((folder, state, model))
    return runs


def game_row(name, rival, task, r):
    return [name, rival, *task[:2], RESULT[r[0]], r[1]/10, *r[3:8], *r[9:]]


def logged_games(arena, tasks, weights, generation):
    # Bound memory independently of the number of test seeds.
    window = BLOCK * arena.workers
    for start in range(0, len(tasks), window):
        batch = tasks[start:start+window]
        jobs = [(weights, ZERO, batch[i:i+BLOCK], True) for i in range(0,len(batch),BLOCK)]
        chunks = arena.run(jobs)
        for task, (row, log) in zip(batch, (pair for chunk in chunks for pair in chunk), strict=True):
            yield row, trace_record(task, generation, row, log)


def test_policy(arena, schedule, name, model, results, actions):
    rows, samples = [], []
    weights, generation = model["weights"], model["generation"]
    for deck, tasks in enumerate(schedule):
        if deck == 1:
            def recruits():
                for row, game in logged_games(arena, tasks, weights, generation):
                    rows.append(row)
                    for event in game["events"]:
                        actions.writerow([name, game["seed"], game["seat"], event["seconds"],
                                          event["side"], event["card"], event["x"], event["y"],
                                          event["elixir_before"], *event["own_towers"]])
                    yield game
            tactics = summarize(recruits())
            if tactics["raw"]["games"] != len(tasks):
                raise RuntimeError("卫队猪出牌记录不完整。")
        else:
            rows.extend(groups(arena, [weights], [(ZERO,tasks)])[0])
        part = rows[-len(tasks):]
        results.writerows(game_row(name, NAMES[deck], task, row)
                          for task,row in zip(tasks, part, strict=True))
        print(f"  {name}  {NAMES[deck]}  {stats(part)['score']:.2%}", flush=True)
        # Always the first victory and first defeat in schedule order.
        if name != "初始":
            examples = []
            for result in (1, -1):
                for task,row in zip(tasks, part, strict=True):
                    if row[0] == result:
                        examples.append((task,row))
                        break
            if not examples:
                examples.append((tasks[0],part[0]))
            logged = logged_games(arena, [task for task,_ in examples], weights, generation)
            for (_, expected), (row, trace) in zip(examples, logged, strict=True):
                if row != expected:
                    raise RuntimeError(f"{name} 日志与评测结果不符")
                trace["case"] = RESULT[row[0]] + "局"
                samples.append(trace)
    return rows, tactics, samples


def tournament(arena, runs, games, writer):
    duels = []
    for (a,_,ma), (b,_,mb) in combinations(runs, 2):
        rows, = groups(arena, [ma["weights"]], [(mb["weights"],games)])
        # Reverse policy order and seat for a small independent consistency check.
        reverse = [(seed, 1-seat, deck) for seed, seat, deck in games[:16]]
        check, = groups(arena, [mb["weights"]], [(ma["weights"],reverse)])
        if any(x[0] != -y[0] or x[1] != y[1] or x[2:8]!=y[8:14] or x[8:14]!=y[2:8]
               for x,y in zip(rows[:16], check, strict=True)):
            raise RuntimeError("交换模型和席位后的结果不一致")
        writer.writerows(game_row(a.name,b.name,task,row)
                         for task,row in zip(games, rows, strict=True))
        duels.append(dict(a=a.name,b=b.name,stats=stats(rows)))
        print(f"  {a.name} vs {b.name}  {duels[-1]['stats']['score']:.2%}",flush=True)
    return duels


def evaluate_all(arena, runs, schedule, stage):
    first = schedule[0][0][0]
    deals = len(schedule[0]) // 2
    data = dict(deals=deals, first_seed=first, engine=COMMIT, cards=CARDS, opponents=NAMES,
                runs=[], pairs=[], duel_first_seed=first+len(schedule)*10000)
    with (open(stage/"games.csv","w",encoding="utf-8-sig",newline="") as g,
          gzip.open(stage/"actions.csv.gz","wt",encoding="utf-8-sig",compresslevel=3,newline="") as a,
          open(stage/"duels.csv","w",encoding="utf-8-sig",newline="") as d):
        results, actions, duels = map(csv.writer,(g,a,d))
        results.writerow(GAME_COLUMNS)
        duels.writerow(GAME_COLUMNS)
        actions.writerow(["策略","种子","席位","秒数","出牌方","卡牌","X","Y","出牌前费用",
                          "出牌方左塔","出牌方右塔"])
        initial = dict(weights=ZERO,generation=0)
        base, data["baseline_tactics"], _ = test_policy(arena,schedule,"初始",initial,results,actions)
        for folder,state,model in runs:
            learned,tactics,samples = test_policy(arena,schedule,folder.name,model,results,actions)
            summary = evaluation_summary(folder,model,state,schedule,base,learned)
            config = state["config"]
            run = dict(id=folder.name,seed=config["seed"],balanced=bool(config.get("coverage_penalty")),
                       generation=model["generation"],generations=state["generation"],
                       selection_score=model["selection_score"],config=config,
                       curve=[dict(generation=m["generation"],validation=m["validation"])
                              for m in state["metrics"] if "validation" in m],
                       evaluation=summary,tactics=tactics,traces=samples)
            for key in ("train_games","validation_games","workers","seconds","sampled_rss_mb"):
                run[key] = state[key]
            data["runs"].append(run)
            if run["balanced"]:
                data["pairs"].append(dict(seed=run["seed"],
                                          **compare_results(schedule,standard,learned)))
            else:
                standard = learned
        start = data["duel_first_seed"]
        data["duels"] = tournament(arena,runs,paired(range(start,start+deals),0),duels)
    return data


def duel_summary(rows):
    """Two games per deal. Sample the deals, not the two seats independently."""
    if len(rows) < 4 or len(rows) % 2:
        raise ValueError("直接交手需要至少两对换边对局。")
    values = [(2 + a[0] + b[0])/4 for a,b in zip(rows[::2],rows[1::2])]
    half = 1.96 * statistics.stdev(values) / math.sqrt(len(values))
    result = stats(rows)
    score = result["score"]
    result["paired_95"] = [max(0, score-half), min(1, score+half)]
    result["at_limit"] = sum(r[1] == 3000 for r in rows)
    return result


def confirm(arena, pair, stage, first=2_300_000_000, deals=2048, duel_deals=8192):
    """Replicate a frozen pair with disjoint seeds. Never used for training or selection."""
    if len(pair) != 2 or not 2 <= duel_deals <= 10_000:
        raise ValueError("复测需要一对存档，直接交手起手数须为 2 至 10000。")
    (standard,_,model_a), (balanced,_,model_b) = pair
    schedule = test_schedule(deals, first)
    start = first + len(schedule) * 10_000
    outcomes = []
    seed = model_a["config"]["seed"]
    with open(stage/f"confirmation_{seed}.csv","w",encoding="utf-8-sig",newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(GAME_COLUMNS)
        for folder,model in ((standard,model_a),(balanced,model_b)):
            rows = []
            for deck,games in enumerate(schedule):
                part, = groups(arena,[model["weights"]],[(ZERO,games)])
                writer.writerows(game_row(folder.name,NAMES[deck],task,r)
                                 for task,r in zip(games,part,strict=True))
                rows.extend(part)
            print(f"  复测 {folder.name}  {stats(rows)['score']:.2%}",flush=True)
            outcomes.append(rows)
        games = paired(range(start,start+duel_deals),0)
        direct, = groups(arena,[model_b["weights"]],[(model_a["weights"],games)])
        writer.writerows(game_row(balanced.name,standard.name,task,r)
                         for task,r in zip(games,direct,strict=True))
    return dict(standard=standard.name,balanced=balanced.name,
                checkpoints=[model_a["generation"], model_b["generation"]],
                seed=model_a["config"]["seed"], first_seed=first, deals=deals,
                duel_first_seed=start, duel_deals=duel_deals, duel=duel_summary(direct),
                **compare_results(schedule,*outcomes))


def render(data):
    template = (ROOT / "report.html").read_text("utf8")
    if template.count("__REPORT_JSON__") != 1:
        raise ValueError("报告模板缺少唯一的数据占位符。")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return template.replace("__REPORT_JSON__", payload.replace("<", r"\u003c"))


def check_runs(data, runs):
    if (data["engine"] != COMMIT or data["cards"] != CARDS or data["opponents"] != NAMES
            or [p["seed"] for p in data["pairs"]] != [m["config"]["seed"] for _,_,m in runs[::2]]):
        raise ValueError("评测环境或模型配对不符")
    for record, (folder, state, model) in zip(data["runs"], runs, strict=True):
        curve = [dict(generation=m["generation"], validation=m["validation"])
                 for m in state["metrics"] if "validation" in m]
        if (record["id"] != folder.name or record["config"] != state["config"]
                or record["seed"] != state["config"]["seed"]
                or record["balanced"] != bool(state["config"].get("coverage_penalty"))
                or record["generation"] != model["generation"] or record["curve"] != curve
                or record["generations"] != state["generation"]
                or any(record[k] != state[k] for k in ("train_games", "validation_games", "workers"))):
            raise ValueError(f"{folder.name} 的评测与训练存档不符")


def publish(source, runs):
    """Validate the inputs before publishing. The HTML is replaced last."""
    data = json.loads((source/"comparison.json").read_text("utf8"))
    check_runs(data, runs)
    check_main(source, data)
    files = ["games.csv", "actions.csv.gz", "duels.csv"]
    data["confirmations"] = []
    for a, b in zip(data["runs"][::2], data["runs"][1::2], strict=True):
        prefix = f"confirmation_{a['seed']}"
        c = json.loads((source / (prefix + ".json")).read_text("utf8"))
        if (c["standard"] != a["id"] or c["balanced"] != b["id"] or c["seed"] != a["seed"]
                or c["checkpoints"] != [a["generation"], b["generation"]]):
            raise ValueError(f"{prefix} 复测模型或代数不符")
        direct = check_confirmation(source / (prefix + ".csv"), c, data["first_seed"], data["deals"])
        if duel_summary(direct) != c["duel"]:
            raise ValueError(f"{prefix} 直接交手的汇总不符")
        files.extend([prefix + ".csv", prefix + ".json"])
        # Keep the official score and a separate sensitivity check for time-limit games.
        c["before_limit"] = dict(wins=sum(r[0] == 1 and r[1] < 3000 for r in direct),
                                 losses=sum(r[0] == -1 and r[1] < 3000 for r in direct))
        data["confirmations"].append(c)
        print(f"{a['seed']} 复测校验通过。均衡组对常规组得分率 {c['duel']['score']:.2%}", flush=True)
    data["tactics_by_result"] = audit(source, data)
    html = render(data)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        stage = Path(tmp)
        if source.resolve() != OUT.resolve():
            for name in files:
                shutil.copyfile(source/name, stage/name)
        else:
            files = []
        save(stage/"comparison.json", data)
        (stage/"report.html").write_text(html, encoding="utf8")
        for name in files + ["comparison.json", "report.html"]:
            (stage/name).replace(OUT/name)
    print(f"逐局结果及出牌记录校验通过。报告已保存到 {OUT / 'report.html'}")


def main():
    parser = argparse.ArgumentParser(description="核验并生成 2.6 速猪离线训练报告")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--refresh", action="store_true", help="核验已发布的数据，重新生成 HTML")
    action.add_argument("--publish-from", type=Path, help="从已完成的评测目录核验并发布")
    action.add_argument("--rerun", action="store_true", help="重新运行初测、循环赛和两组复测")
    parser.add_argument("--workers", type=int, choices=range(1, 13), default=6)
    args = parser.parse_args()
    runs = load_runs(RUNS)
    if not args.rerun:
        publish(args.publish_from or OUT, runs)
        return
    scenario_test()
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        stage = Path(tmp)
        with Arena(args.workers) as arena:
            data = evaluate_all(arena, runs, test_schedule(1024, 2_200_000_000), stage)
            save(stage/"comparison.json", data)
            for i in range(0, len(runs), 2):
                c = confirm(arena, runs[i:i+2], stage)
                save(stage/f"confirmation_{c['seed']}.json", c)
        publish(stage, runs)


if __name__ == "__main__":
    main()
