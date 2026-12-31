"""Evaluation-only replay of a frozen Hog policy at three RG support tempos."""
import hashlib
import json
from pathlib import Path

from . import specialist_reserve as reserve, specialist_train as tr
from .specialist_assessment import Journal

RG = "royal-giant"
THRESHOLDS = (4000, 4800, 6000)


def invaders(entities, seat, names):
    return sorted(names[cid] for _, owner, kind, cid, _, _, y, hp, *_ in entities
                  if owner == 1-seat and kind == 0 and hp > 0 and (y-16*tr.L.TILE)*(1-2*seat) < 0)


class Match(reserve.FACTORIES["rotate"]):
    threshold = 4800
    wave = None

    def decide(self, state, owner, actor, rng, legacy=False):
        cmd, choice = super().decide(state, owner, actor, rng, legacy)
        if self.event and owner == self.seat:
            elapsed = state["tick"] - self.event["tick"]
            if elapsed == 0:
                self.event["invaders"] = invaders(state["entities"], owner, self.names)
            elif self.wave is None and elapsed < 600:
                live = {(e[1], self.names.get(e[3])) for e in state["entities"] if e[7] > 0}
                if (1-owner, RG) in live:
                    active = (owner, "cannon") in live
                    legal = any(choice[1][a] > -1e8 for a in reserve.defense.CANNON)
                    self.wave = dict(tick=elapsed, active=active, legal=legal,
                                     elixir=state["players"][owner]["elixir_milli"])
        return cmd, choice

    def scripted(self, state, owner):
        p = state["players"][owner]
        if self.by_slug[RG] in p["hand"]:
            return super().scripted(state, owner)
        if p["elixir_milli"] < self.threshold:
            return None
        if p["elixir_milli"] >= 4800:
            return super().scripted(state, owner)
        # Only the fast arm enters this gap below the usual 4.8 gate. In the
        # fixed RG deck all supports cost <=4 and only Fireball targets a tower.
        last = {cid: tick for tick, side, cid, _ in self.events if side == owner}
        left, right = state["players"][1-owner]["tower_hp"][1:]
        x = 3 if left and (not right or left <= right) else 14
        for cid in sorted(self.decks[owner], key=lambda c: last.get(self.api[c], -1)):
            if cid in p["hand"]:
                y = 25 if self.names[cid] == "fireball" else 14
                cmd = owner, p["hand"].index(cid), *tr.L.centre(x, y, owner)
                if not self.battle.check_deploy(*cmd):
                    return cmd
        return None


def deal(game):
    return [p["hand"] + list(game.battle.cycle_queue(i)) for i, p in enumerate(game.state["players"])]


def reset(game, order):
    """Deal the original player's eight cards to that player on either seat."""
    decks = order[::1-2*game.seat]
    # Do not change self.decks. That order still breaks ties in the script.
    players = game.state["players"]
    levels, forms = [], []
    for i, deck in enumerate(decks):
        indices = [game.decks[i].index(c) for c in deck]
        levels.append([game.levels[i][j] for j in indices])
        flags = dict(zip(players[i]["deck"], players[i]["forms"], strict=True))
        forms.append([flags[c] for c in deck])
    game.battle.reset(game.seed, decks, 0, 0, None, None, [], forms=forms, levels=levels,
                      tower_levels=[p.tower_level for p in game.sides],
                      king_levels=[p.king_level for p in game.sides],
                      tower_troops=[None if p.tower == "princess" else tr.L.reference()["towers"][p.tower]["key"]
                                    for p in game.sides])
    game.battle.step([], tr.L.native.START)
    if deal(game) != decks:
        raise ValueError("引擎实际起手或轮转队列不符")


def _duel(spec, cfg, actor, seat, order, threshold):
    def play(wait):
        game = Match(spec["seed"], seat, RG, tr.L.Side(**cfg["mine"]), tr.L.Side(**cfg["enemy"]),
                     forms=cfg["forms"])
        reset(game, order)
        game.intervene, game.threshold = wait, threshold
        result, _ = game.play(actor, None, stride=10)
        result.update(spec)
        enemy = [r for r in game.log if r["owner"] != seat and r["kind"] == "play_card"]
        result["support_gaps"] = [b["tick"]-a["tick"] for a, b in zip(enemy, enemy[1:]) if a["card"] == RG]
        return result, game

    a, old = play(False)
    b, new = play(True)
    event = a.pop("event", None)
    other = b.pop("event", None)
    if not a.pop("changed"):
        if b.pop("changed") or a != b or old.log != new.log:
            raise ValueError("未触发局无法复现")
    else:
        start = event["tick"]
        stop = min(start+600, a["tick"], b["tick"])
        windows = event.pop("windows")
        if not b.pop("changed") or other is None:
            raise ValueError("两条路径未遇到同一等待机会")
        delayed = other.pop("windows")
        if event != other or ([r for r in old.log if r["tick"] < start] !=
                              [r for r in new.log if r["tick"] < start]):
            raise ValueError("干预前的出牌或机会不一致")
        for key, game, spans in (("before", old, windows), ("after", new, delayed)):
            wave = game.wave if game.wave and game.wave["tick"] < stop-start else None
            event[key] = dict(reserve.receipts(game.log, seat, start, stop), windows=spans, wave=wave)
        if (event["before"]["first_tick"] != 0 or event["before"]["first_card"] != event["card"]
                or any(r["owner"] == seat and r["tick"] == start for r in new.log)):
            raise ValueError("等待与原牌回执不符")
    return dict(reference=a, candidate=b, event=event)


def _pair(task):
    spec, cfg, actor = task
    order = deal(Match(spec["seed"], 0, RG, forms=cfg["forms"]))
    rows = []
    for seat in (0, 1):
        row = dict(spec, seat=seat, sparring=cfg["sparring"])
        for threshold in THRESHOLDS:
            row[str(threshold)] = _duel(spec, cfg, actor, seat, order, threshold)
        rows.append(row)
    return rows, []


class _Pool:
    def __init__(self, pool):
        self.pool = pool

    def map(self, fn, tasks):
        return self.pool.map(_pair, tasks)


def _collect(rows):
    """Compare only within tempo. Each player keeps its cards across all twelve games."""
    groups = {}
    for threshold in map(str, THRESHOLDS):
        games = [r[threshold] for r in rows]
        a, b = ([g[k] for g in games] for k in ("reference", "candidate"))
        for i, (row, game) in enumerate(zip(rows, games)):
            canonical = rows[i-i%2]["4800"]["reference"]
            if (a[i]["seed"] != row["seed"] or a[i]["seat"] != row["seat"]
                    or a[i]["opponent"] != RG or a[i]["deck"] is not None
                    or any(a[i][k] != canonical[k][::1-2*(i%2)] for k in ("opening", "queues"))
                    or (game["event"] is None and a[i] != b[i])):
                raise ValueError("换边、节奏或等待前后没有保持双方起手与队列")
        groups[threshold] = dict(reference=a, candidate=b, events=[g["event"] for g in games],
                                 paired=tr.league.compare(a, b))
    return groups


def _batch(target, plan, cfg, actor, pool):
    first = plan["first_seed"]
    path = target/f"tempo-{first}.json"

    def report(rows):
        if (len(rows) != 2*plan["deals"]
                or any(r["seed"] != first+i//2 or r["seat"] != i%2 for i, r in enumerate(rows))):
            raise ValueError("节奏对照起手数或席位不符")
        raw = json.dumps(rows, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
        stats = {k: v["paired"] for k, v in _collect(rows).items()}
        return dict(plan, paired=stats, games=rows, games_sha256=hashlib.sha256(raw).hexdigest())

    if path.exists():
        saved = json.loads(path.read_bytes())
        if saved != report(saved["games"]):
            raise ValueError("节奏对照的版本、参数、存档或逐局记录不符")
        return saved["games"]
    jobs = [(tr.league.job(seed, RG, "fixed"), cfg, actor) for seed in range(first, plan["last_seed"]+1)]
    with Journal(target, plan, _Pool(pool)) as journal:
        rows = [row for pair, _ in journal.map(tr.league.play_pair, jobs) for row in pair]
        journal.finish(path, report(rows))
    return rows


def compare(run, first_seed, root=tr.ck.OUT, workers=1, deals=256):
    seeds = sorted([first_seed] if isinstance(first_seed, int) else first_seed)
    if (not seeds or not 1 <= deals <= 256 or not 1_500_000_000 <= seeds[0] <= seeds[-1] <= 2_099_998_720
            or any(b-a < deals for a, b in zip(seeds, seeds[1:]))):
        raise ValueError("请指定 1～256 个起手及互不重叠的独立评测种子")
    folder = tr.ck.folder(root, run)
    target = folder/"tempo"
    with tr.native_train.exclusive(folder), tr.workers_context(workers) as pool:
        meta, models = tr.read(folder)
        if "warmup" not in models or meta["config"]["stride"] != 10:
            raise ValueError("节奏对照需要真人预训练和 10 刻步长")
        cfg = dict(meta["config"], sparring="rotate")
        plan = dict(run=run, deals=deals, thresholds=list(THRESHOLDS), baseline="warmup",
                    archive_sha256=hashlib.sha256((folder/tr.ARCHIVE).read_bytes()).hexdigest(),
                    evaluation_version=tr.version(), tempo_version=tr.build.digest(
                        Path(__file__), Path(reserve.__file__), Path(reserve.defense.__file__)))
        # Check all requested panels before simulating the first one.
        for path in [*folder.glob("assessment-*.json"), *folder.glob("assessment-*.progress"),
                     *target.glob("tempo-*.json"), *target.glob("assessment-*.progress")]:
            with path.open("rb") as f:
                old = json.loads(f.readline() if path.suffix == ".progress" else f.read())
            for first in seeds:
                if path.parent == target and old["first_seed"] == first:
                    if any(old.get(k) != v for k, v in plan.items()) or old["last_seed"] != first+deals-1:
                        raise ValueError("已有节奏对照的版本、存档或范围不符")
                elif old["first_seed"] < first+deals and first <= old["last_seed"]:
                    raise ValueError("与已有评测种子重叠")
        target.mkdir(exist_ok=True)
        rows = []
        for first in seeds:
            batch = dict(plan, first_seed=first, last_seed=first+deals-1)
            rows.extend(_batch(target, batch, cfg, models["warmup"], pool))
        groups = _collect(rows)
    for k, g in groups.items():
        p = g["paired"]
        print(f"支援门槛 {int(k)/1000:g} 费 | {p['pairs']} 组换边 | "
              f"{p['reference']['score']:.2%} → {p['candidate']['score']:.2%} | {p['delta']:+.2%}")
    return groups


def commands(sub):
    cmd = sub.add_parser("specialist-tempo", help="固定双方牌序换边，检验不同皇家巨人支援节奏下的半秒等待")
    cmd.add_argument("--run", required=True)
    cmd.add_argument("--root", type=Path, default=tr.ck.OUT)
    cmd.add_argument("--first-seed", type=int, nargs="+", required=True)
    cmd.add_argument("--deals", type=int, default=256)
    cmd.add_argument("--workers", type=int, default=1)
