"""Distil winning Hog histories offline. Only explicit native runs use headless settlement."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path

import numpy as np

from prepare import base, DECK, SAMPLES
from teacher import checked
from . import checkpoint as ck, duel, features, learning, native_battle as battle
from . import native_train, replays, specialist, specialist_replays as human, specialist_train
from .features import ORDER

CELLS = {card: {tuple(p//1000 for p in battle.point(1+6*i+j, 0)): j for j in range(6)}
         for i, card in enumerate(ORDER)}
ARCHIVE = "distilled.npz"
DELAY = 21


def extract(source, part, reserved):
    """Reuse the teacher's causal histories. Align labels by time, card and actual cell."""
    if part not in ("train", "validation"):
        raise ValueError("测试区不参与蒸馏")
    stats = Counter()
    labels = []
    tags = set()

    def eligible():
        for row in checked(source, part):
            stats["available"] += 1
            if part == "train" and row["result"] != 1:
                continue
            enemy = {base(key) for _, own, kind, key, _, _ in row["actions"]
                     if not own and kind == "play_card"}
            if part == "train" and tuple(sorted(enemy)) in reserved:
                stats["reserved"] += 1
                continue
            own = [(t, base(key), x, y) for t, us, kind, key, x, y in row["actions"]
                   if us and kind == "play_card"]
            orientation = sum(1 if y >= 16000 else -1 for _, k, _, y in own
                              if k not in ("fireball", "the-log"))
            if not orientation:
                continue
            before = len(labels)
            for window, batch in groupby(own, lambda e: e[0]//battle.STRIDE):
                plays = list(batch)
                if len(plays) != 1:
                    continue
                _, card, x, y = plays[0]
                cell = x//1000, 31-y//1000 if orientation > 0 else y//1000
                labels.append((window*battle.STRIDE//2, ORDER.index(card), CELLS[card].get(cell, -1)))
            if len(labels) > before:
                tags.add(row["tag"])
                stats["views"] += 1
                stats["royal_giant_views"] += int("royal-giant" in enemy)
            yield row

    rows, _ = human.extract(eligible(), part, battle.STRIDE, DELAY)
    if not len(rows):
        raise ValueError("缺少可用的速猪出牌")
    native = np.asarray(labels, dtype=int)
    if not np.array_equal(native[:, :2], rows[:, [0, 15]]):
        raise ValueError("教师历史与原生落点的时间或卡牌不匹配")
    tiles = native[:, 2]
    stats.update(games=len(tags), plays=len(rows), exact=int((tiles >= 0).sum()))
    return rows, tiles, dict(stats)


def distribution(actor, rows):
    x = np.zeros((len(rows), features.INPUTS), dtype='f4')
    x[:, :features.HISTORY] = features.history_features(rows[:, :10])
    logits, h = learning.forward(actor, x)
    return x, h, np.exp(learning.log_probs(logits[:, 1:])).reshape(-1, 8, 6)


def gradients(actor, rows, tiles, soft):
    """Equal weight on expert plays and teacher card probabilities. No fabricated waits."""
    x, h, p = distribution(actor, rows)
    target = np.arange(len(rows)), rows[:, 15].astype(int)
    conditional = p / np.maximum(p.sum(axis=2, keepdims=True), 1e-30)
    grad = p - .5*soft[:, :, None]*conditional
    grad[target] -= .5*conditional[target]
    valid = tiles >= 0
    exact = valid, target[1][valid]
    grad[exact] += .25*conditional[exact]
    grad[(*exact, tiles[valid])] -= .25
    dz = np.zeros((len(rows), 49), dtype='f4')
    dz[:, 1:] = grad.reshape(len(rows), -1)/len(rows)
    return learning.backward(actor, x, h, dz)


def anchor_gradients(actor, states, bias, target):
    """Cross-entropy on legal actions including wait, given a full public observation."""
    logits, h = learning.forward(actor, states)
    delta = np.exp(learning.log_probs(logits + bias)) - target
    return learning.backward(actor, states, h, delta / len(states))


def check_evaluation_seeds(anchor, first, deals):
    if deals <= 0 or first < 0 or first+deals > 2**31:
        raise ValueError("无效的起手范围")
    if anchor and first < anchor["first"]+anchor["deals"] and anchor["first"] < first+deals:
        raise ValueError("评测种子与训练起手重叠")


def fit(reference, teacher, rows, tiles, epochs, seed, *, anchors=None, weight=0.):
    if not np.isfinite(weight) or weight < 0 or (anchors is None) != (weight == 0):
        raise ValueError("实战样本和正权重需要一起指定")
    actor = ck.clone(reference)
    opt = learning.optimizer(actor)
    rng = np.random.default_rng(seed)
    draws = np.random.default_rng([seed, 1])
    soft = np.concatenate([human.distribution(teacher, rows[i:i+1024])[-1].sum(axis=2)
                           for i in range(0, len(rows), 1024)])
    step = 0
    for _ in range(epochs):
        order = rng.permutation(len(rows))
        for start in range(0, len(rows), 512):
            batch = order[start:start+512]
            grad = gradients(actor, rows[batch], tiles[batch], soft[batch])
            if anchors is not None:
                idx = draws.integers(len(anchors[0]), size=len(batch))
                live = anchor_gradients(actor, *(v[idx] for v in anchors))
                for key in grad:
                    grad[key] += weight * live[key]
            step += 1
            learning.adam(actor, opt, grad, step, .001)
    return actor


def audit(actor, rows, tiles):
    p = np.concatenate([distribution(actor, rows[i:i+1024])[-1] for i in range(0, len(rows), 1024)])
    cards = rows[:, 15].astype(int)
    marginal = p.sum(axis=2)
    predicted = marginal.argmax(axis=1)
    target = np.arange(len(rows)), cards
    exact = tiles >= 0
    placed = p[target].argmax(axis=1)
    metrics = {}
    for i, key in enumerate(ORDER):
        mask = cards == i
        metrics[key] = dict(plays=int(mask.sum()), correct=int(((predicted == i) & mask).sum()),
                            exact=int((mask & exact).sum()), placed=int(((placed == tiles) & mask).sum()))
    return dict(plays=len(rows), accuracy=float(np.mean(predicted == cards)),
                nll=float(-np.log(np.maximum(marginal[target], 1e-30)).mean(dtype='f8')),
                exact=int(exact.sum()), tile_accuracy=float((placed == tiles).sum()/max(1, exact.sum())),
                cards=metrics)


def fingerprint(actor):
    return sha256(b"".join(actor[k].tobytes() for k in sorted(actor))).hexdigest()


def native_anchors(reference, first, deals, connection):
    """Observe the frozen actor before any decisions. Keep only verified commands on disk."""
    from tools.hog_lab import duels, matches

    samples, records = [], []
    for seed in range(first, first + deals):
        counts = [0, 0]

        def observe(game, tick):
            if game.done or tick % battle.STRIDE or game.tick >= battle.TIEBREAK:
                return
            view = battle.frame(game.state, game.seat, game.history)
            if np.any(view["mask"][1:]):
                x, bias = features.encode(view.reshape(1))
                samples.append((x[0], bias[0]))
                counts[game.seat] += 1

        print("原生训练起手", seed, flush=True)
        record = duel.simulate(duel.NATIVE, "royal-giant", seed, connection, visit=observe,
                               native_actor=reference)
        duel.check(all(counts), "原生训练缺少可出牌的决策")
        for seat in (0, 1):
            print(seed, "训练局复算", seat, counts[seat], flush=True)
            duel.replay(record, seat, connection)
        name = duels.library_id(record)
        matches.save(name, record)
        records.append(dict(id=name, checksum=record["checksum"], states=counts))
    states, bias = map(np.stack, zip(*samples))
    target = np.exp(learning.log_probs(learning.forward(reference, states)[0] + bias))
    return (states, bias, target), records


def train(folder, teacher_dir, native_dir, samples, epochs, seed, *,
          anchor_first=83102500, anchor_deals=0, anchor_weight=8., native_session=None):
    if not 1 <= epochs <= 100 or not 0 <= seed < 2**32:
        raise ValueError("训练轮数或种子超出范围")
    if folder.exists():
        raise FileExistsError(folder)
    if native_session is not None and not anchor_deals:
        raise ValueError("原生训练需要指定非零的起手组数")
    if (not 0 <= anchor_deals <= 128 or not 0 <= anchor_first < 10**9
            or anchor_first+anchor_deals > 10**9 or not 0 < anchor_weight < float("inf")):
        raise ValueError("实战训练用 0 到 128 组，种子须低于十亿，权重须为有限正数")
    tm, teachers = specialist_train.read(teacher_dir)
    nm, native = native_train.read(native_dir)
    reference = native["champion"]
    teacher = teachers["champion"]
    paths, digest = replays.sources(samples)
    cfg = tm["config"]
    if (digest != tm["data"]["sha256"] or digest != nm["data_id"] or
            cfg["stride"] != battle.STRIDE or cfg["reveal_delay"] != DELAY or
            tm["best_stage"] != "warmup" or
            cfg["source"]["sha256"] != fingerprint(specialist.expand(reference))):
        raise ValueError("样本、时钟、教师或原生起点不匹配")
    reserved = {tuple(deck) for deck in tm["reserved"]}
    rows, tiles, info = extract(replays.rows(paths, "train"), "train", reserved)
    if len(rows) != tm["data"]["train_plays"]:
        raise ValueError("训练分区不匹配")
    print("训练区", info, flush=True)
    anchors = anchor = None
    if anchor_deals:
        anchor = dict(first=anchor_first, deals=anchor_deals, weight=anchor_weight,
                      opponent="royal-giant", level=16, forms=False)
        if native_session is not None:
            with native_session as connection:
                anchors, records = native_anchors(reference, anchor_first, anchor_deals, connection)
            anchor.update(engine=duel.NATIVE, version=duel.PROFILES[duel.NATIVE], records=records)
        else:
            from . import native_probe
            anchors = native_probe.anchors(reference, anchor_first, anchor_deals)
            anchor.update(engine="RoyaleSim", version=specialist.L.VERSION)
        anchor["states"] = len(anchors[0])
        print("保留实战决策", anchor, flush=True)
    actor = fit(reference, teacher, rows, tiles, epochs, seed, anchors=anchors,
                weight=anchor_weight if anchor else 0.)
    val, cells, validation = extract(replays.rows(paths, "validation"), "validation", set())
    if len(val) != tm["data"]["validation_plays"]:
        raise ValueError("验证分区不匹配")
    report = dict(profile=duel.PROFILES[duel.NATIVE], version=native_train.version(),
                  teacher=teacher_dir.name, teacher_sha256=fingerprint(teacher),
                  reference=native_dir.name, reference_sha256=fingerprint(reference),
                  candidate_sha256=fingerprint(actor), data_id=digest, shards=len(paths),
                  epochs=epochs, seed=seed, reveal_delay=DELAY, reserved_decks=len(reserved), anchor=anchor,
                  train=info, validation=validation, before=audit(reference, val, cells),
                  after=audit(actor, val, cells), teacher_accuracy=human.score(teacher, val)["accuracy"])
    folder.mkdir(parents=True)
    ck.write(folder/ARCHIVE, report, dict(reference=reference, candidate=actor))
    (folder/"metrics.json").write_text(json.dumps(report, indent=2, ensure_ascii=False,
                                                   allow_nan=False)+"\n", encoding="utf8")
    return report


def read(folder):
    meta, models = ck.unpack(folder/ARCHIVE)
    if (meta.get("profile") != duel.PROFILES[duel.NATIVE] or
            meta.get("version") != native_train.version() or
            models.keys() != {"reference", "candidate"} or
            any(meta.get(key+"_sha256") != fingerprint(actor) for key, actor in models.items())):
        raise ValueError("蒸馏存档与原生策略或运行版本不匹配")
    return models


def verify_seat(record, seat, connection):
    """Full replay equality plus a few decision readings for the experiment report."""
    expected = record["games"][seat]
    moves = duel.decode(expected["actions"], expected["end"], record["engine"], record["opponent"])
    report = {"commands": len(moves)}
    samples = {0: [(report, "start")], expected["end"]: [(report, "end")]}
    if expected["end"] > 600:
        samples[600] = [(report, "at30")]
    for t, side, i, x, y in moves:
        if not side and ORDER[i] in ("cannon", "hog-rider") and ORDER[i] not in report:
            hit = report[ORDER[i]] = dict(tick=t, tap=[x, y])
            for offset, label in enumerate(("before", "after")):
                samples.setdefault(t+offset, []).append((hit, label))

    def observe(game, tick):
        if tick in samples:
            players = game.state["players"][::1-2*seat]
            reading = dict(tick=tick, hp=game.hp(), raw=[p["elixirRaw"] for p in players])
            for group, field in samples[tick]:
                group[field] = reading

    duel.replay(record, seat, connection, visit=observe)
    return report


def pair_id(record, reference, candidate_sha, reserve_rg):
    from tools.hog_lab import duels
    name = duels.library_id(record) + ("-reserve" if reserve_rg else "")
    if record != reference:
        name += "-distill-" + candidate_sha[:12]
    return name


def record_pair(models, seed, connection, *, reserve_rg=False):
    """Compare in the non-rendering lane. Publish only after both seats replay exactly."""
    from tools.hog_lab import matches

    records, verified = {}, {}
    for role in ("reference", "candidate"):
        print(role, seed, "离线推演", flush=True)
        record = duel.simulate(duel.NATIVE, "royal-giant", seed, connection,
                               native_actor=models[role], reserve_rg=reserve_rg)
        if records and records["reference"]["order"] != record["order"]:
            raise ValueError("候选策略和原策略的起手或队列不同")
        verified[role] = []
        for seat in (0, 1):
            print(role, seed, "复算", seat, flush=True)
            verified[role].append(verify_seat(record, seat, connection))
        records[role] = record
    saved = {}
    for role, record in records.items():
        name = pair_id(record, records["reference"], fingerprint(models["candidate"]), reserve_rg)
        matches.save(name, record)
        saved[role] = dict(id=name, checksum=record["checksum"], bytes=len(matches.compact(record)),
                           winners=[g["winner"] for g in record["games"]], verified=verified[role])
    return saved


def offline_session():
    from tools.hog_lab import mumu
    return mumu.offline("0", rendered=False, background=True)


def report_path(folder, seed, reserve_rg):
    return folder / (f"native-reserve-{seed}.json" if reserve_rg else f"native-{seed}.json")


def record(folder, seeds, *, session=None, reserve_rg=False):
    models = read(folder)
    anchor = ck.unpack(folder/ARCHIVE)[0].get("anchor")
    for seed in seeds:
        duel.validate_options(duel.NATIVE, "royal-giant", seed)
        check_evaluation_seeds(anchor, seed, 1)
    if not seeds or len(set(seeds)) != len(seeds):
        raise ValueError("需要一组不重复的种子")
    with (offline_session() if session is None else session) as connection:
        for seed in seeds:
            saved = record_pair(models, seed, connection, reserve_rg=reserve_rg)
            path = report_path(folder, seed, reserve_rg)
            tmp = path.with_suffix(".partial")
            tmp.write_text(json.dumps(saved, indent=2)+"\n", encoding="utf8")
            tmp.replace(path)
            print(json.dumps(saved), flush=True)


def first_change(reference, candidate):
    """Compare accepted Hog taps at the same tick. A missing tap means no play."""
    for tick in sorted(reference.keys() | candidate.keys()):
        if reference.get(tick) != candidate.get(tick):
            return dict(tick=tick, reference=reference.get(tick), candidate=candidate.get(tick))
    return None


def review_pair(saved, seed, candidate_sha, *, reserve_rg=False):
    """Cross-check two saved reports against the library without opening a client."""
    from tools.hog_lab import matches

    rows = [dict(seed=seed, seat=s) for s in (0, 1)]
    decisions = [dict(), dict()]
    original = None
    for role in ("reference", "candidate"):
        report = saved[role]
        rec = matches.read(report["id"])
        if original is None:
            original = rec
        name = pair_id(rec, original, candidate_sha, reserve_rg)
        duel.check(rec["engine"] == duel.NATIVE and rec.get("level") == 16 and
                   rec["opponent"] == "royal-giant" and rec["seed"] == seed and
                   rec["order"] == original["order"] and report["id"] == name and
                   rec["checksum"] == report["checksum"] and
                   len(matches.compact(rec)) == report["bytes"], "模型、起手或存档不一致")
        duel.check(report["winners"] == [g["winner"] for g in rec["games"]] and
                   len(report["verified"]) == 2, "缺少两席复算结果或胜负不一致")
        for seat, game in enumerate(rec["games"]):
            checks = report["verified"][seat]
            moves = duel.decode(game["actions"], game["end"], rec["engine"], rec["opponent"])
            own = decisions[seat][role] = {t:[ORDER[i], x, y] for t, side, i, x, y in moves if not side}
            duel.check(checks["commands"] == len(moves) and checks["end"]["tick"] == game["end"]
                       and checks["end"]["hp"] == game["hp"] and checks["start"]["tick"] == 0
                       and checks["start"]["raw"] == [76020, 76020], "复算指令、开局或终局不一致")
            entry = rows[seat][role] = dict(winner=game["winner"], end=game["end"],
                                            commands=len(moves), hp=game["hp"], raw=checks["end"]["raw"])
            entry["royal-giant"] = [t for t, side, i, x, y in moves if side and i == 0]
            for card in ("cannon", "hog-rider"):
                taps = entry[card] = [t for t, move in own.items() if move[0] == card]
                duel.check(bool(taps) == (card in checks), "首次出牌记录缺失或多余")
                if taps:
                    t, hit = taps[0], checks[card]
                    before, after = hit["before"], hit["after"]
                    cost = DECK["cards"][card][1] * 10000
                    duel.check(hit["tick"] == before["tick"] == t and after["tick"] == t+1
                               and hit["tap"] == own[t][1:] and
                               cost-6000 <= before["raw"][0]-after["raw"][0] <= cost,
                               "首次出牌时刻、落点或扣费不一致")
    for row, taps in zip(rows, decisions):
        row["change"] = first_change(**taps)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--teacher", default="hog26_specialist_warmup_1228")
    parser.add_argument("--native", default="mumu_native_20261226")
    parser.add_argument("--samples", type=Path, default=SAMPLES)
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--seed", type=int, default=6319)
    parser.add_argument("--anchor-deals", type=int, default=0,
                        help="冻结策略换边采集的训练组数，0 表示仅学习真人出牌")
    parser.add_argument("--native-anchors", action="store_true",
                        help="从 0 号无画面原生结算实例采集训练局面，省略时使用电脑模拟")
    parser.add_argument("--anchor-first", type=int, default=83102500)
    parser.add_argument("--anchor-weight", type=float, default=8.)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record", nargs="+", type=int, metavar="SEED",
                      help="只用 0 号离线结算实例对已蒸馏的策略换边核验并保存对局，不开启画面")
    mode.add_argument("--review", nargs="+", type=int, metavar="SEED",
                      help="只读对照已有原生指令和复算报告，列出首处分歧，无需启动设备")
    parser.add_argument("--reserve-rg", action="store_true",
                        help="配合 --record 或 --review，分开保存皇家巨人在手时会等到够费的对照")
    args = parser.parse_args()
    if args.record or args.review:
        if args.native_anchors or args.anchor_deals:
            parser.error("训练采样和已存模型复核须分开运行")
        folder = ck.folder(ck.OUT, args.run)
        if args.record:
            return record(folder, args.record, reserve_rg=args.reserve_rg)
        sha = fingerprint(read(folder)["candidate"])
        if len(set(args.review)) != len(args.review):
            parser.error("复核种子不能重复")
        for seed in args.review:
            saved = json.loads(report_path(folder, seed, args.reserve_rg).read_bytes())
            for row in review_pair(saved, seed, sha, reserve_rg=args.reserve_rg):
                print(json.dumps(row, ensure_ascii=False))
        return
    if args.reserve_rg:
        parser.error("--reserve-rg 只用于已蒸馏策略的对照与报告")
    report = train(ck.folder(ck.OUT, args.run), ck.folder(ck.OUT, args.teacher),
                   ck.folder(ck.OUT, args.native), args.samples, args.epochs, args.seed,
                   anchor_first=args.anchor_first, anchor_deals=args.anchor_deals,
                   anchor_weight=args.anchor_weight, native_session=offline_session() if args.native_anchors else None)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
