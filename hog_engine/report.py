"""Independent validation and paired tests, including the original rule guide."""
import arena
from . import checkpoint as ck
from . import rollout
from .env import BattleBatch


def environment(meta, workers, serial):
    cfg = meta["config"]
    if cfg["rules"] == "android":
        if not serial:
            raise ValueError("Android 存档需要明确指定 --serial 设备序列号。")
        from .android import AndroidBatch
        return AndroidBatch(serial, workers, cfg["worker"])
    if serial is not None:
        raise ValueError("--serial 仅用于 Android 存档。")
    if cfg["rules"] == "december":
        from coach import League
        return League(workers)
    return BattleBatch(workers)


def validation_games(rules, deals):
    # Even one million periodic gates end before seed 1,512,000,000.
    if not 2 <= deals <= 10000 or rules not in ("classic", "december", "android"):
        raise ValueError("复核每组起手数限定在 2 至 10000。")
    # December mirrors are for self-play. Confirm only on the validation day's
    # base decks and synthetic variants, with no access to the test mix.
    groups = (1, 2) if rules == "december" else (0, 1, 2)
    return [g for deck in groups for i in range(deals)
            for g in rollout.pair(1_800_000_000 + deck*10000 + i, rollout.RULES[deck])]


def ranking(guide, initial, best):
    """Keep the simpler baseline when the two-seat comparisons are inconclusive."""
    warm = arena.comparison(guide, initial)
    base = arena.comparison(guide, best)
    improvement = arena.comparison(initial, best)
    selected = "initial" if warm["paired_95"][0] > 0 else "guide"
    if base["paired_95"][0] > 0 and improvement["paired_95"][0] > 0:
        selected = "best"
    return dict(selected=selected, initial_vs_guide=warm, best_vs_guide=base,
                best_vs_initial=improvement)


def select(folder, workers, deals, serial=None):
    hashes, candidates = ck.candidates(folder)
    meta, best = candidates["best"]
    rules = meta["config"]["rules"]
    games = validation_games(rules, deals)
    with environment(meta, workers, serial) as env:
        guide, initial, champion = (rollout.evaluate(env, actor, meta["guide"], games)
                                    for actor in (None, candidates["initial"][1], best))
    result = ranking(guide, initial, champion)
    result.update(split="validation", rules=rules, hashes=hashes, best_update=meta["update"],
                  deals_per_group=deals, groups=[dict(opponent=g.opponent, first_seed=g.seed)
                                                 for g in games[::2*deals]])
    target = folder / "selection.json"
    arena.save(target, result)
    print(f"Validation: {len(games)} games per policy, selected={result['selected']}")
    for key in ("initial_vs_guide", "best_vs_guide", "best_vs_initial"):
        comparison = result[key]
        lo, hi = comparison["paired_95"]
        print(f"{key}  delta={comparison['change']:+.2%}  95%=[{lo:+.2%}, {hi:+.2%}]")
    print(target)
    return result


def status(folder):
    meta, _ = ck.read(folder / "latest.npz")
    cfg = meta["config"]
    print(f"{folder.name} | {cfg['rules']} | seed={cfg['seed']} | "
          f"IL {meta['il_epochs_done']}/{cfg['il_epochs']} | PPO {meta['update']}")
    if cfg["rules"] == "android":
        print(f"Android classic {cfg['worker']} | transfer={cfg.get('transfer')}")
    print(f"Training games={meta['games']}  gate games={meta['gate_games']}  "
          f"champion={meta['best']}  rollbacks={meta['rollbacks']}")
    if meta["last"]:
        row = meta["last"]
        print(f"Last batch score={row['train']['score']:.2%}  decisions={row['decisions']}  "
              f"KL={row['kl_initial']:.4f}  mean plays={row['train']['mean_plays']}")
    if (folder / "selection.json").exists():
        try:
            selected, _ = ck.policy(folder, "selected")
            print(f"Validation choice={selected['source']}  update={selected['update']}")
        except (ValueError, OSError) as exc:
            print(f"Validation unavailable: {exc}")


def evaluate(folder, which, workers, deals, first_seed, serial=None):
    schedule = arena.test_schedule(deals, first_seed)
    games = [rollout.Game(s, seat, rollout.RULES[deck])
             for group in schedule for s, seat, deck in group]
    if which == "selected":
        decision, models = ck.confirmed(folder)
        source = decision["selected"]
        meta = models[source][0]
        initial, actor = models["initial"][1], models["best"][1]
    else:
        source = which
        meta, actor = ck.policy(folder, which)
        initial_meta, initial = ck.policy(folder, "initial")
        if initial_meta["guide"] != meta["guide"] or initial_meta["config"] != meta["config"]:
            raise ValueError("Initial policy does not match the run")
    compare, labels = arena.compare_results, ("total", "held_out")
    if meta["config"]["rules"] == "december":
        import coach
        compare, labels = coach.compare, ("total", "base", "stress")
    with environment(meta, workers, serial) as env:
        baseline = rollout.evaluate(env, None, meta["guide"], games)
        before = rollout.evaluate(env, initial, meta["guide"], games)
        # Report the champion on these same deals even when validation kept
        # a baseline. Test outcomes never feed back into the frozen choice.
        candidate = before if which == "initial" else rollout.evaluate(env, actor, meta["guide"], games)
        after = {"guide": baseline, "initial": before}.get(source, candidate)
    report = dict(checkpoint=which, source=source, update=meta["update"], version=meta["version"],
                  config=meta["config"], il=meta["il"],
                  first_seed=first_seed, deals_per_deck=deals,
                  rules=meta["config"]["rules"], vs_initial=compare(schedule, before, after),
                  vs_guide=compare(schedule, baseline, after))
    if which == "selected":
        report.update(hashes=decision["hashes"], best_update=decision["best_update"],
                      best_vs_initial=compare(schedule, before, candidate),
                      best_vs_guide=compare(schedule, baseline, candidate))
    target = folder / f"evaluation-{which}.json"
    arena.save(target, report)
    print(f"Evaluation {which} source={source} update={meta['update']}  {len(games)} games per policy")
    for label in labels:
        paired = report["vs_initial"][label]
        guide = report["vs_guide"][label]["initial"]
        lo, hi = paired["paired_95"]
        champion = (f"best={report['best_vs_initial'][label]['trained']['score']:.2%}  "
                    if which == "selected" else "")
        print(f"{label}  guide={guide['score']:.2%}  initial={paired['initial']['score']:.2%}  "
              f"{champion}selected={paired['trained']['score']:.2%}  delta={paired['change']:+.2%}  "
              f"95%=[{lo:+.2%}, {hi:+.2%}]")
    print(target)
    return report


def trace(folder, which, seed, seat, deck, serial=None):
    meta, actor = ck.policy(folder, which)
    target = folder / f"trace-{which}-{seed}-{deck}-{seat}.json"
    if meta["config"]["rules"] == "december":
        import coach
        job = coach.scenario(seed, seat, deck, 0)
        with environment(meta, 1, serial) as league:
            record = league.trace_actor(actor, job)
        record.update(checkpoint=which, source=meta.get("source", which),
                      update=meta["update"], job=vars(job))
        arena.save(target, record)
        print(f"Outcome {record['row'][0]:+d}, {len(record['events'])} events. {target}")
        return record
    game = rollout.Game(seed, seat, rollout.RULES[deck])
    events = []
    with environment(meta, 1, serial) as env:
        rows, _ = rollout.play(env, actor, meta["guide"], [game], events=events)
    row = rows[0]
    record = dict(seed=seed, seat=seat, deck=deck, opponent=arena.NAMES[deck],
                  checkpoint=which, source=meta.get("source", which),
                  update=meta["update"], result=row[0], seconds=row[1]/10,
                  towers=[row[5:8], row[11:14]], events=events)
    if meta["config"]["rules"] == "android":
        record.update(rules="android", worker=meta["config"]["worker"])
    arena.save(target, record)
    print(f"Outcome {row[0]:+d}, {len(events)} plays. {target}")
    return record
