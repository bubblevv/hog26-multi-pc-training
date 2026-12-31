"""Recompute both saved command streams in the offline game window, one tick at a time."""
import argparse
import json
import sys

from hog_engine import duel
from hog_engine.native_duel import cards
from hog_engine.rendered_duel import RenderedGame
from . import matches, mumu


def verify(record, connection):
    duel.validate(record)
    duel.check(record["engine"] == duel.NATIVE, "请指定原生整局")
    report = dict(profile=record["profile"], seed=record["seed"], bytes=len(matches.compact(record)),
                  checksum=record["checksum"], games=[])
    if "level" in record:
        report["level"] = record["level"]
    for seat in (0, 1):
        game = RenderedGame(record, seat, connection)
        first = {}
        pending, first_units = {}, {}
        for t, side, i, x, y in game.moves:
            key = game.names[side][i]
            if not side and key in ("hog-rider", "cannon", "ice-golem", "skeletons") and key not in first:
                first[key] = dict(tick=t, tap=[x, y])
            if record["opponent"] == "royal-giant" and key in ("hog-rider", "cannon", "royal-giant"):
                pending.setdefault(game.decks[side][i], (key, side ^ seat, t))
        samples = {}
        hits = []
        units = {}
        seen = {}
        defense = dict(towerHits=0)
        previous = None

        def visit(live, tick):
            nonlocal previous
            if not tick:
                order = [cards(p) for p in live.state["players"][::1-2*seat]]
                duel.check(report.setdefault("opening", order) == order, "两席实际起手或队列有差异")
            hp = live.hp()
            if pending:
                # A tap, a projectile and a deployed unit are different evidence.
                for item in live.state["objects"]:
                    cid = item["cardId"]
                    if cid not in pending or not item["maxHp"] or item["hp"] <= 0:
                        continue
                    key, owner, tap = pending.pop(cid)
                    duel.check(item["owner"] == owner and tick > tap,
                               f"第 {seat} 席 {key} 的所属方或首次出现时刻与指令不符")
                    first_units[key] = dict(tick=tick, owner=owner, maxHp=item["maxHp"])
            if live.bridge and tick <= live.bridge["until"]:
                hog_alive = False
                for item in live.state["objects"]:
                    cid = item["cardId"]
                    if cid in (26000021, 26000010, 26000038) and item["maxHp"] and item["hp"] > 0:
                        is_hog = cid == 26000021
                        duel.check(item["owner"] == (seat ^ int(is_hog)), "客户端桥头单位的归属不符")
                        hog_alive |= is_hog
                        duel.check(units.setdefault(str(cid), item["maxHp"]) == item["maxHp"],
                                   "客户端同种桥头单位的生命上限不一致")
                        seen.setdefault(str(cid), set()).add(item["nativeObjectId"])
                if hog_alive:
                    duel.check("hogGone" not in defense, "首波敌方野猪退场后再次出现")
                    defense.setdefault("hogFirst", tick)
                elif "hogFirst" in defense and "hogGone" not in defense:
                    defense.update(hogGone=tick, hpAtClear=hp[:3])
                if previous:
                    defense["towerHits"] += sum(a > b for a, b in zip(previous[:3], hp[:3]))
            if previous and len(hits) < 2 and sum(hp[:3]) < sum(previous[:3]):
                hits.append(dict(tick=tick, before=previous[:3], after=hp[:3]))
            previous = hp
            if tick in (0, live.bridge.get("until")) or any(
                    tick in (v["tick"], v["tick"] + 1) for v in first.values()):
                view = live.view()
                samples[tick] = dict(hp=hp, raw=view["raw"])

        result = game.verify_trace(visit)
        if record["opponent"] == "royal-giant":
            missing = ", ".join(key for key, _, _ in pending.values())
            duel.check(not pending, f"第 {seat} 席至终局仍未观察到已出牌的实体 {missing}")
            result["firstUnits"] = first_units
        if game.bridge:
            duel.check(units == {"26000021": 2711, "26000010": 130, "26000038": 2102},
                       "客户端桥头单位的实际生命值与 16 级存档不符")
            counts = {cid: len(ids) for cid, ids in seen.items()}
            duel.check(counts == {"26000021": 1, "26000010": 3, "26000038": 1},
                       "客户端未完整出现一只野猪、三只骷髅兵和一个冰人")
            duel.check("hogGone" in defense, "首波结束前未确认敌方野猪退场")
            result.update(wave=game.expected["wave"], unitHp=units, unitCounts=counts, defense=defense)
        report["games"].append(dict(result, first=first, samples=samples, hits=hits))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render-mumu", required=True, help="Hog26-Render-15 实例编号")
    parser.add_argument("--match", required=True, action="append", help="原生整局编号，可重复使用以共用一次启动")
    args = parser.parse_args()
    records = {name: matches.read(name) for name in args.match}
    for record in records.values():
        duel.check(record.get("format") == duel.FORMAT and record["engine"] == duel.NATIVE, "请指定原生整局")
    reports = {}
    with mumu.offline(args.render_mumu, rendered=True, background=True) as connection:
        for name, record in records.items():
            reports[name] = verify(record, connection)
            print(f"{name} 两席逐刻校验通过", file=sys.stderr, flush=True)
    output = next(iter(reports.values())) if len(reports) == 1 else reports
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
