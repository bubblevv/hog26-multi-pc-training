"""Parallel offline policy search. Python coordinates independent native CPU workers."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
import hashlib
import json
import math
import os
from pathlib import Path
import random
import statistics
import subprocess
import threading
import time

from setup_arena import ROOT, COMMIT, EXE

ZERO = (0.0,) * 56
CARDS = ["野猪骑士", "火枪手", "戈仑冰人", "加农炮", "骷髅兵", "冰雪精灵", "火球", "复仇滚木"]
IDS = (15, 6, 40, 25, 24, 72, 7, 33)
COST = (4, 4, 2, 3, 1, 1, 4, 2)
NAMES = ["速猪镜像", "卫队猪变体", "巨人", "飞桶诱饵", "皇家巨人", "皮卡野猪"]
CARD_NAMES = dict(zip(IDS, CARDS))
CARD_NAMES.update({
    0: "骑士", 2: "巨人", 5: "迷你皮卡", 9: "炸弹兵", 10: "女武神",
    13: "皮卡超人", 18: "皇家巨人", 28: "地狱之塔", 29: "电击法术",
    30: "火箭", 41: "亡灵", 44: "飞龙宝宝", 61: "公主", 67: "飞行器",
    71: "女巫", 75: "雷电精灵", 76: "骷髅守卫", 77: "皇家卫队", 82: "皇家野猪",
    97: "哥布林牢笼", 101: "野蛮人滚桶", 109: "哥布林飞桶", 112: "哥布林团伙"
})
OUT = ROOT / "output" / "arena"
BLOCK = 32


def save(path, data):
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), "utf8")
    tmp.replace(path)


def serial(weights):
    if len(weights) != 56 or not all(map(math.isfinite, weights)):
        raise ValueError("Invalid policy")
    return " ".join(map(str, weights))


class Arena(AbstractContextManager):
    """One process per thread to isolate all mutable engine state."""
    def __init__(self, workers):
        if not EXE.exists():
            raise SystemExit("请先运行 python setup_arena.py 编译离线环境。")
        self.local = threading.local()
        self.procs = []
        self.workers = workers
        self.pool = ThreadPoolExecutor(workers, thread_name_prefix="arena")
        self.total = 0
        self.peak_mb = 0

    def worker(self):
        if not hasattr(self.local, "p"):
            flags = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
                     if os.name == "nt" else 0)
            p = subprocess.Popen([str(EXE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 text=True, encoding="ascii", creationflags=flags)
            self.procs.append(p)
            self.local.p = p
            p.stdin.write("-1\n")
            p.stdin.flush()
            rows = [p.stdout.readline().split() for _ in range(8)]
            if [(int(x[0]),int(x[1])) for x in rows] != list(zip(IDS, COST)):
                raise RuntimeError("Engine deck mismatch")
        return self.local.p

    def play(self, job):
        a, b, games, trace = job
        p = self.worker()
        p.stdin.write(f"{len(games)} {serial(a)} {serial(b)}\n" +
                      "".join(f"{s} {seat} {deck} {int(trace)}\n" for s, seat, deck in games))
        p.stdin.flush()
        result = []
        for task in games:
            log = []
            line = p.stdout.readline()
            while line.startswith("@ "):
                log.append(list(map(float, line.split()[1:])))
                line = p.stdout.readline()
            r = list(map(int, line.split()))
            if (len(r) != 22 or r[0] not in (-1,0,1) or not 0 < r[1] <= 3000
                    or sum(r[14:]) != r[3] or sum(n*c for n,c in zip(r[14:],COST)) != r[4]):
                raise RuntimeError(f"Invalid engine output at {task}: {line!r}")
            result.append((r,log) if trace else r)
        return result

    def run(self, jobs):
        groups = list(self.pool.map(self.play, jobs))
        self.total += sum(map(len, groups))
        if not self.peak_mb or self.total%1024==0:
            try:
                import psutil
                procs = [psutil.Process()] + [psutil.Process(p.pid) for p in self.procs]
                self.peak_mb = max(self.peak_mb, round(sum(p.memory_info().rss for p in procs)/2**20,1))
            except ImportError:
                pass
        return groups

    def __exit__(self, *args):
        self.pool.shutdown(wait=True, cancel_futures=True)
        for p in self.procs:
            p.stdin.close()
            try:
                p.wait(timeout=4)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            p.stdout.close()


def paired(seeds, deck):
    return [(s, seat, deck) for s in seeds for seat in (0,1)]


def stats(rows):
    n = len(rows)
    w = sum(r[0]>0 for r in rows)
    l = sum(r[0]<0 for r in rows)
    return dict(games=n, wins=w, draws=n-w-l, losses=l, score=(n+w-l)/(2*n),
                seconds=round(sum(r[1] for r in rows)/10/n,2),
                mean_plays=round(sum(r[3] for r in rows)/n,2),
                cards=dict(zip(CARDS,[round(sum(r[j] for r in rows)/n,2) for j in range(14,22)])))


def fitness(r):
    # Win first, with a small tower-damage term to rank otherwise equal trials.
    return r[0] + .10*(r[2]-r[8]) + .07*(sum(r[5:8])-sum(r[11:14]))/3584


def groups(arena, candidates, schedule):
    # Every candidate plays the exact same seeds, seats and frozen opponents.
    jobs = [(a,b,g[i:i+BLOCK],False) for a in candidates for b,g in schedule
            for i in range(0,len(g),BLOCK)]
    rows = arena.run(jobs)
    size = len(rows)//len(candidates)
    return [[r for batch in rows[k:k+size] for r in batch] for k in range(0,len(rows),size)]


def benchmark(arena, count):
    start = time.monotonic()
    tasks = [(s,seat,deck) for s in range(10,10+count) for deck in range(6) for seat in (0,1)]
    rows, again = groups(arena, [ZERO,ZERO], [(ZERO,tasks)])
    if rows != again:
        raise RuntimeError("Same-seed replay disagrees")
    if any(rows[i][0] != -rows[i+1][0] or rows[i][1] != rows[i+1][1]
           or rows[i][2:8] != rows[i+1][8:14] for i in range(0,len(rows),12)):
        raise RuntimeError("Mirror seat reversal failed")
    elapsed = time.monotonic()-start
    rate = round(len(tasks)*2/elapsed,1)
    info = dict(workers=len(arena.procs), games=len(tasks)*2, seconds=round(elapsed,2),
                games_per_second=rate, sampled_rss_mb=arena.peak_mb)
    print(json.dumps(info), flush=True)
    return info


def select_schedule(rng, current, history):
    # Sixteen starting deals, each played from both seats. Never access test seeds.
    def draw(n, deck):
        return paired(rng.sample(range(100_000, 999_999_999), n), deck)
    return [(current, draw(5,0)), (rng.choice(history), draw(4,0)), (ZERO,draw(1,0)),
            (ZERO,draw(4,1)), (ZERO,draw(2,2))]


def validation(arena, policy):
    result = []
    samples = []
    for deck in (0,1,2):
        fixed = paired(range(1_000_000_000+deck*1000,1_000_000_064+deck*1000),deck)
        rows = groups(arena,[policy],[(ZERO,fixed)])[0]
        samples.extend(rows)
        result.append(stats(rows)["score"])
    return result, samples


def coverage_gap(rows):
    """Penalise a policy abandoning a card across a batch, not any one game."""
    return sum(max(0, 1-sum(r[i] for r in rows)/len(rows)) for i in range(14,22))


def source_id():
    h = hashlib.sha256()
    h.update(COMMIT.encode())
    h.update((ROOT/"hog_cpu.cpp").read_bytes())
    return h.hexdigest()


def train(arena, folder, generations, pop, seed, resume, balanced=False):
    if pop < 4 or pop % 2 or generations<1:
        raise ValueError("种群必须是至少 4 的偶数，代数必须为正。")
    folder.mkdir(parents=True,exist_ok=True)
    latest = folder/"latest.json"
    if resume != latest.exists():
        raise SystemExit("续训需要已有 latest.json。新训练请使用不同的 --run 名称。")
    config = dict(seed=seed,population=pop,engine=COMMIT,source=source_id(),games_per_policy=32)
    if balanced:
        config["coverage_penalty"] = .16
    if resume:
        state = json.loads(latest.read_text("utf8"))
        if state["config"] != config:
            raise SystemExit("训练参数或程序版本与存档不一致。")
    else:
        state = dict(config=config, generation=0, weights=ZERO, history=[ZERO], momentum=ZERO,
                     train_games=0, validation_games=0, seconds=0, best=-1., best_generation=0, metrics=[])
    if generations <= state["generation"]:
        raise SystemExit("已经达到目标代数。--generations 表示累计目标。")
    start = time.monotonic()
    before = state["seconds"]
    start_n = state["train_games"]
    print(f"Run {folder.name} | workers={arena.workers} | {generations} generations x "
          f"{pop} policies x 32 games",flush=True)
    for generation in range(state["generation"]+1,generations+1):
        rng = random.Random(f"es:{seed}:{generation}")
        center = state["weights"]
        # Antithetic evolution strategies. All 56 coefficients are centred on
        # the initial rules, including lane choice, waiting and deployment.
        noise = [[rng.gauss(0,1) for _ in center] for _ in range(pop//2)]
        sigma = .19+.45*math.exp(-generation/53)
        candidates = [[m+sign*sigma*z for m,z in zip(center,d)] for d in noise for sign in (1,-1)]
        schedule = select_schedule(rng,center,state["history"])
        trials = groups(arena,candidates,schedule)
        values = [statistics.mean(map(fitness,rows)) for rows in trials]
        if balanced:
            values = [v-config["coverage_penalty"]*coverage_gap(r) for v,r in zip(values,trials)]
        sd = max(.001,statistics.pstdev(values))
        diffs = [(p-q)/sd for p,q in zip(values[::2],values[1::2])]
        gradient = [sum(v*d[j] for v,d in zip(diffs,noise))/pop for j in range(len(center))]
        velocity = [.57*old+.43*new for old,new in zip(state["momentum"],gradient)]
        scale = max(.05,math.sqrt(statistics.mean(x*x for x in velocity)))
        eta = .035+.105*math.exp(-generation/43)
        weights = [max(-3.2,min(3.2,.998*m+eta*v/scale)) for m,v in zip(center,velocity)]
        state.update(generation=generation,weights=weights,momentum=velocity)
        state["train_games"] += sum(map(len,trials))
        entry = dict(generation=generation, fitness=round(statistics.mean(values),6),
                     sigma=round(sigma,5), games=state["train_games"])
        if generation%6==0 or generation==1 or generation==generations:
            scores, samples = validation(arena,weights)
            state["validation_games"]+=384
            entry["validation"]=scores
            score=.5*scores[0]+.3*scores[1]+.2*scores[2]
            entry["cards"] = stats(samples)["cards"]
            if balanced:
                score -= config["coverage_penalty"]*coverage_gap(samples)
            checkpoint = dict(config=config,weights=weights,generation=generation,
                              validation=scores,selection_score=score,train_games=state["train_games"])
            save(folder/f"g{generation:04d}.json",checkpoint)
            if score>state["best"]:
                state.update(best=score,best_generation=generation)
                save(folder/"best.json",checkpoint)
            print(f"g{generation:03d}  train={entry['games']:,}  validation "
                  f"mirror={scores[0]:.1%}  recruits={scores[1]:.1%}  giant={scores[2]:.1%}"
                  f"  best=g{state['best_generation']}  time={time.monotonic()-start:.1f}s",flush=True)
        if generation%6==0:
            state["history"].append(weights)
        state["metrics"].append(entry)
        state["seconds"] = before+time.monotonic()-start
        state["sampled_rss_mb"] = arena.peak_mb
        state["workers"] = len(arena.procs)
        save(latest,state)
    print(f"Training complete. {(state['train_games']-start_n)/(time.monotonic()-start):.1f} "
          f"train games/s including validation, sampled RSS {arena.peak_mb} MiB",flush=True)
    return state


def load_policy(folder, name="best"):
    value = json.loads((folder/f"{name}.json").read_text("utf8"))
    if value["config"]["source"] != source_id():
        raise ValueError("该存档来自不同引擎或场景，不能与本次结果混用。")
    serial(value["weights"])
    return value


def comparison(base, learned):
    # Cluster by deal, since seat pairs are correlated. A normal interval on
    # paired mean changes quantifies deal variation only, not model uncertainty.
    if len(base) != len(learned) or len(base)<4 or len(base)%2:
        raise ValueError("须提供相同数量的对局，每个种子换边两次，至少两个种子。")
    delta = [(a[0]-b[0])/2 for a,b in zip(learned,base)]
    deals = [(x+y)/2 for x,y in zip(delta[::2],delta[1::2])]
    change = statistics.mean(deals)
    margin = 1.96*statistics.stdev(deals)/math.sqrt(len(deals))
    return dict(initial=stats(base), trained=stats(learned), change=change,
                paired_95=[max(-1,change-margin),min(1,change+margin)])


def test_schedule(deals, first_seed):
    if not 2<=deals<=10000 or not 2_000_000_000<=first_seed<=4_000_000_000:
        raise ValueError("测试起手数为 2 至 10000，起始种子限定在 20 亿至 40 亿。")
    return [paired(range(first_seed+d*10000,first_seed+d*10000+deals),d)
            for d in range(len(NAMES))]


def compare_results(schedule, base, learned):
    records = []
    size = len(schedule[0])
    if len(base) != len(NAMES)*size or len(schedule)!=len(NAMES) or any(len(g)!=size for g in schedule):
        raise ValueError("赛程和对局数量不一致。")
    for deck,name in enumerate(NAMES):
        section = slice(deck*size,(deck+1)*size)
        record = comparison(base[section],learned[section])
        record.update(opponent=name,held_out_deck=deck>=3,seed_start=schedule[deck][0][0])
        records.append(record)
    return dict(matchups=records, total=comparison(base,learned),
                held_out=comparison(base[3*size:],learned[3*size:]))


def evaluation_summary(folder, policy, state, schedule, base, learned):
    return dict(engine=COMMIT, run=folder.name, generation=policy["generation"],
                deals_per_deck=len(schedule[0])//2, first_seed=schedule[0][0][0],
                train_games=state["train_games"], validation_games=state["validation_games"],
                training_seconds=state["seconds"], workers=state["workers"],
                sampled_rss_mb=state["sampled_rss_mb"], **compare_results(schedule,base,learned))


def evaluate(arena, folder, deals, first_seed):
    schedule = test_schedule(deals,first_seed)
    policy = load_policy(folder)
    state = load_policy(folder,"latest")
    base, learned = groups(arena,[ZERO,policy["weights"]],[(ZERO,g) for g in schedule])
    summary = evaluation_summary(folder,policy,state,schedule,base,learned)
    for record in summary["matchups"]:
        print(f"{record['opponent']}  {record['initial']['score']:.1%} -> {record['trained']['score']:.1%}  "
              f"{record['trained']['wins']} 胜 {record['trained']['draws']} 平 "
              f"{record['trained']['losses']} 负",flush=True)
    save(folder/"evaluation.json",summary)
    return summary


def trace_record(task, generation, r, log):
    seed,seat,deck = task
    if len(log)!=r[3]+r[9] or sum(t==seat for _,t,*_ in log)!=r[3]:
        raise RuntimeError("动作数与整局结算不符。")
    events = []
    for tick,t,c,x,y,e,hp1,hp2 in log:
        events.append({"seconds":tick/10, "side":"我方" if seat==t else "对手",
                       "card":CARD_NAMES[int(c)],
                       "card_id":int(c),"x":round(x,2),"y":round(33-y if seat else y,2),
                       "elixir_before":round(e,2), "own_towers":[max(0,int(hp1)),max(0,int(hp2))]})
    return dict(seed=seed,seat=seat,deck=deck,opponent=NAMES[deck],generation=generation,
                result=r[0],seconds=r[1]/10,towers=[r[5:8],r[11:14]],events=events)


def trace_game(arena, folder, seed, deck, seat, checkpoint="best"):
    model = load_policy(folder,checkpoint)
    task = (seed,seat,deck)
    (r,log), = arena.run([(model["weights"],ZERO,[task],True)])[0]
    return trace_record(task,model["generation"],r,log)


def scenario_test():
    r = subprocess.run([str(EXE)],input="-2\n",capture_output=True,text=True,check=True)
    rows = [tuple(map(int,x.split())) for x in r.stdout.splitlines()]
    expected = [(seat,c,d,0) for seat in (0,1) for c,d in
                [(7,207),(33,54),(30,371),(29,58),(15,1902)]]
    if rows!=expected:
        raise RuntimeError(f"场景校验失败 {rows}")
    print("两侧独立校验通过。火球 207，滚木 54，火箭 371，小电 58，无防守野猪 1902。",flush=True)


def main():
    p = argparse.ArgumentParser(description="本地离线 2.6 速猪多进程策略训练")
    p.add_argument("command",choices=["check","train","eval","trace"])
    p.add_argument("--run",default="hog26_02")
    p.add_argument("--workers",type=int,default=6,choices=range(1,13))
    p.add_argument("--generations",type=int,default=120)
    p.add_argument("--population",type=int,default=36)
    p.add_argument("--seed",type=int,default=2602)
    p.add_argument("--resume",action="store_true")
    p.add_argument("--balanced",action="store_true",help="整批对局有卡牌场均使用不足一次时扣分")
    p.add_argument("--deals",type=int,default=256)
    p.add_argument("--first-seed",type=int,default=2_100_000_000)
    p.add_argument("--deck",type=int,choices=range(6),default=1)
    p.add_argument("--seat",type=int,choices=(0,1),default=0)
    args = p.parse_args()
    if not args.run or not all(c.isalnum() or c in "_-" for c in args.run):
        p.error("请只用字母、数字、下划线或减号命名训练。")
    if not EXE.exists():
        p.error("请先执行 python setup_arena.py")
    folder = OUT/args.run
    scenario_test()
    with Arena(args.workers) as arena:
        if args.command=="check":
            benchmark(arena,16)
        elif args.command=="train":
            train(arena,folder,args.generations,args.population,args.seed,args.resume,args.balanced)
        elif args.command=="eval":
            evaluate(arena,folder,args.deals,args.first_seed)
        else:
            if not 0<=args.seed<2**32:
                p.error("种子必须是 32 位无符号整数")
            data = trace_game(arena,folder,args.seed,args.deck,args.seat)
            target=folder/f"trace_{args.deck}_{args.seed}_{args.seat}.json"
            save(target,data)
            print(target, len(data["events"]), "次出牌")


if __name__=="__main__":
    main()
