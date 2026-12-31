"""Audit the December evaluation in schedule order, retaining one batch at a time."""
import argparse
from collections import Counter
import csv
import gzip
from itertools import islice
import json
import math
from pathlib import Path

import arena
from audit_results import settle
from dec_arena import BASE, FORMS, League, baseline, pool, read_archive
from dec_eval import HEADER, MODELS, REPORT, audit_trace, locked, pairs, sha
from dec_train import BEST


FAMILIES = ("balloon", "hog-rider", "royal-hogs", "lava-hound", "ronin", "mega-knight",
            "pekka", "golem", "x-bow", "goblin-barrel", "royal-giant", "goblin-drill")
FIELDS = ["tick", "team", "card", "x", "y", "elixir", "cost", "evolved", "skill_slot"]


def compare(actual, expected, key="report"):
    """Allow only floating-point roundoff in confidence intervals."""
    if isinstance(expected, dict) and isinstance(actual, dict) and actual.keys() == expected.keys():
        for k, v in expected.items():
            compare(actual[k], v, f"{key}.{k}")
    elif isinstance(expected, list) and isinstance(actual, list) and len(actual) == len(expected):
        for i, v in enumerate(expected):
            compare(actual[i], v, f"{key}[{i}]")
    elif isinstance(expected, float) and isinstance(actual, float):
        if not math.isclose(actual, expected, rel_tol=0, abs_tol=1e-12):
            raise ValueError(f"{key}: {actual} != {expected}")
    elif type(actual) is not type(expected) or actual != expected:
        raise ValueError(f"{key} mismatch")


def check_hash(file, expected):
    if sha(file) != expected:
        raise ValueError(f"{file.name} checksum mismatch")


def parse(line, mode, label, job, model):
    seed, seat, form, deck = job
    prefix = [mode, str(form), label, " ".join(map(str, deck)), str(seed), str(seat), model]
    if len(line) != len(HEADER) or line[:7] != prefix:
        raise ValueError(f"Missing or displaced simulation {prefix}")
    r = list(map(int, line[7:]))
    if (min(r[2:]) < 0 or settle(r[5:8], r[11:14], r[1]) != r[0]
            or r[2] != sum(h > 0 for h in r[5:8]) or r[8] != sum(h > 0 for h in r[11:14])
            or sum(r[14:22]) != r[3] or sum(n*c for n, c in zip(r[14:22], arena.COST)) + r[24] != r[4]
            or not r[9] <= r[10] - r[27] <= 10*r[9]
            or r[22] > r[24] or r[25] > r[27] or r[23] > r[3] or r[26] > r[9]
            or not form and any(r[22:25])):
        raise ValueError(f"Invalid settlement or ledger {prefix}")
    return r


def check_trace(trace, mode, model, label, job, row):
    events = trace["events"]
    compare({k: v for k, v in trace.items() if k != "events"},
            dict(mode=mode, model=model, deck=label, job=[*job[:3], list(job[3])], row=row), "trace")
    last = (-1, -1)
    for event in events:
        tick, team, card, x, y, before, cost, evo, skill = event
        deck = FORMS[job[2]] if team == job[1] else job[3]
        if (not all(map(math.isfinite, event)) or tick < 0 or (tick, team) <= last
                or not 0 <= x <= 17 or not 0 <= y <= 33 or not 0 <= before <= 10
                or evo not in (0, 1) or skill not in (-1, 1, 2)
                or (card not in deck if skill < 0 else card != -1 or evo)):
            raise ValueError(f"Invalid trace event {event}")
        last = (tick, team)
    audit_trace(row, events, job)


class Totals:
    def __init__(self):
        self.values = [0] * 28
        self.results = Counter()
        self.large = 0

    def add(self, pair):
        for row in pair:
            self.results[row[0]] += 1
            self.large += row[0] == -1 and row[8] - row[2] >= 2
            for i in (1, 3, *range(14, 24)):
                self.values[i] += row[i]

    def finish(self):
        wins, draws, losses = (self.results[v] for v in (1, 0, -1))
        n = wins + draws + losses
        x = self.values
        metrics = dict(games=n, wins=wins, draws=draws, losses=losses,
                       score=(wins + draws/2)/n, seconds=round(x[1]/10/n, 2),
                       mean_plays=round(x[3]/n, 2), mean_abilities=round(x[22]/n, 3),
                       mean_evolved=round(x[23]/n, 3),
                       cards={card: round(x[i]/n, 2) for i, card in enumerate(arena.CARDS, 14)})
        risk = dict(games=n, wins=wins, draws=draws, losses=losses, win_rate=wins/n,
                    score=metrics["score"], large_losses=self.large, large_loss_rate=self.large/n)
        return metrics, risk


def delta(n, total, squares):
    mean = total/n
    radius = 1.96*math.sqrt(max(0, n*squares - total*total)/(n-1))/n
    return dict(change=mean, ci95=[max(-1., mean-radius), min(1., mean+radius)])


class Group:
    """Sufficient statistics for paired deals, including deck-cluster intervals."""
    def __init__(self):
        self.models = {}
        self.counts, self.sums = Counter(), Counter()
        self.squares = self.teacher_sum = self.teacher_squares = 0.
        self.gained = self.lost = 0

    def add(self, label, old, new, ablated=None):
        for name, pair in zip(MODELS, (old, new, ablated)):
            if pair is not None:
                if name not in self.models:
                    self.models[name] = Totals()
                self.models[name].add(pair)
        for a, b in zip(old, new, strict=True):
            self.gained += a[0] == -1 and b[0] == 1
            self.lost += a[0] == 1 and b[0] == -1
        d = sum(b[0]-a[0] for a, b in zip(old, new))/4
        self.counts[label] += 1
        self.sums[label] += d
        self.squares += d*d
        if ablated is not None:
            t = sum(b[0]-a[0] for a, b in zip(ablated, new))/4
            self.teacher_sum += t
            self.teacher_squares += t*t

    def finish(self):
        n, k = sum(self.counts.values()), len(self.counts)
        if n < 2:
            return None, None
        result = delta(n, sum(self.sums.values()), self.squares)
        center = result["change"]
        result.update(decks=k, by_deck_ci95=None)
        if k > 1:
            residuals = sum((self.sums[l]-c*center)**2 for l, c in self.counts.items())
            r = 1.96*math.sqrt(k/(k-1)*residuals)/n
            result["by_deck_ci95"] = [max(-1., center-r), min(1., center+r)]
        if "no_teacher" in self.models:
            result["teacher_effect"] = delta(n, self.teacher_sum, self.teacher_squares)
        risk = dict(loss_to_win=self.gained, win_to_loss=self.lost)
        for name, totals in self.models.items():
            result[name], risk[name] = totals.finish()
        return result, risk


def mode_results(mode, repeats, start, entries, train, reader, traces):
    forms, form_risks = [], []
    total, unseen = Group(), Group()
    families = {k: Group() for k in FAMILIES} if mode == "base" else {}
    models = MODELS if mode == "base" else MODELS[:2]
    for form in range(3):
        sub, fresh = Group(), Group()
        first = start + 1_000_000*form
        decks = [(FORMS[form], 1, "self")] if mode == "duel" else entries
        schedule = pairs(decks, form, mode == "stress", first, repeats)
        while batch := list(islice(schedule, 256)):
            groups = []
            for model in models:
                pairs_read = []
                for label, jobs in batch:
                    pair = [parse(next(reader, []), mode, label, job, model) for job in jobs]
                    if jobs[0][0] == first and model != "no_teacher":
                        for job, row in zip(jobs, pair):
                            check_trace(next(traces, {}), mode, model, label, job, row)
                    pairs_read.append(pair)
                groups.append(pairs_read)
            for (label, jobs), rows in zip(batch, zip(*groups), strict=True):
                sub.add(label, *rows)
                total.add(label, *rows)
                if mode != "duel" and label not in train:
                    fresh.add(label, *rows[:2])
                    unseen.add(label, *rows[:2])
                for card in label.split(","):
                    if card in families:
                        families[card].add(label, *rows[:2])
        result, risk = sub.finish()
        if mode != "duel":
            result["unseen"] = fresh.finish()[0]
        forms.append(result)
        form_risks.append(risk)
    result, risk = total.finish()
    if mode != "duel":
        result["unseen"] = unseen.finish()[0]
    if families:
        result["families"] = {k: g.finish()[0] for k, g in families.items()}
    return dict(forms=forms, total=result), dict(forms=form_risks, total=risk)


def replay(records, weights):
    with League(1) as league:
        for name, w in (("g84", baseline()), ("learned", weights)):
            selected = [r for r in records if r["model"] == name]
            jobs = [(*r["job"][:3], tuple(r["job"][3])) for r in selected]
            results, = league.evaluate([w], jobs, baseline(), trace=True)
            for trace, (row, events) in zip(selected, results, strict=True):
                compare(row, trace["row"], "replayed row")
                compare(events, trace["events"], "replayed events")


def audit(folder=REPORT.parent, selected=BEST, rerun=False):
    report = folder / "evaluation.json"
    data = json.loads(report.read_text("utf8"))
    games, trace_file = folder / "games.csv.gz", folder / "traces.json"
    for path, key in ((selected, "selected"), (games, "games_sha256"), (trace_file, "traces_sha256")):
        check_hash(path, data[key])
    model = locked(selected)
    archive, played = read_archive(), pool("test")
    test = archive["test"]
    trace = json.loads(trace_file.read_text("utf8"))
    compare(trace["fields"], FIELDS)
    records = trace["rows"]
    traces = iter(records)
    simulations = 0
    risks = {}
    with gzip.open(games, "rt", encoding="utf8", newline="") as f:
        reader = csv.reader(f)
        compare(next(reader, None), HEADER, "header")
        for i, (mode, n) in enumerate((("base", 4), ("stress", 2), ("duel", 1024))):
            result, risks[mode] = mode_results(mode, n, 2_400_000_000 + i*10_000_000,
                                               played["entries"], archive["train"]["opponents"],
                                               reader, traces)
            compare(data[mode], result, mode)
            simulations += sum(result["total"][m]["games"] for m in MODELS if m in result["total"])
        if next(reader, None) is not None or next(traces, None) is not None:
            raise ValueError("Extra games or traces")
    meta = dict(generation=model["generation"], run=model["selected"], dates=test["dates"],
                views=test["hog_views"], excluded=played["excluded"], slots_rejected=played["slots"],
                supported=len(played["entries"]), cards_skipped=sorted(set(test["cards"])-set(BASE)),
                simulations=simulations, audit_games=len(records))
    compare({k: data[k] for k in meta}, meta)
    if rerun:
        replay(records, model["weights"])
    return dict(**meta, evaluation_sha256=sha(report), selected_sha256=data["selected"],
                games_sha256=data["games_sha256"], traces_sha256=data["traces_sha256"],
                events=sum(len(r["events"]) for r in records), replayed=len(records) if rerun else 0,
                large_loss_definition="Loss with opponent alive towers minus own alive towers >= 2",
                **risks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=REPORT.parent)
    parser.add_argument("--selected", type=Path, default=BEST)
    parser.add_argument("--replay", action="store_true", help="also re-simulate the traced games")
    args = parser.parse_args()
    result = audit(args.folder, args.selected, args.replay)
    arena.save(args.folder / "audit.json", result)
    print(result["simulations"], "simulations,", result["events"], "actions,",
          result["replayed"], "games replayed")
    for mode in ("base", "stress", "duel"):
        print(mode, result[mode]["total"])
