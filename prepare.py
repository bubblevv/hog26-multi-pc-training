"""Explicitly prepare classic 2.6 observations. Default mode is an offline check."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

from fetch import DATA, ROOT, download, parts

DECK = json.loads((ROOT / "deck.json").read_text("utf8"))
SAMPLES = ROOT / "samples" / "hog26-v2"
SIDES = ("team", "opponent")


def base(key):
    return re.sub(r"-(ev[0-9]+|hero)$", "", key)


def same_setup(deck, tower):
    """Report an exact match only when both deck forms and tower are known."""
    setup = DECK.get("setup", {})
    forms = setup.get("cards")
    tower_key = setup.get("tower")
    if forms and sorted(forms) != sorted(deck):
        return False
    if tower_key and tower and tower_key != tower:
        return False
    if not forms or not tower_key or not tower:
        return None
    return True


def split(tag):
    # Both sides and every decision in a replay always stay together.
    bucket = int.from_bytes(hashlib.blake2b(tag.encode(), digest_size=4).digest(), "big") % 10
    return "test" if bucket == 0 else "validation" if bucket == 1 else "train"


def perspectives(payload):
    tag = payload["source"]["replay_tag"]
    battle = payload["battle"]
    for side in SIDES:
        player = battle[side]["players"][0]
        deck = [c["card_key"] for c in player["deck"]]
        if len(deck) != 8 or set(map(base, deck)) != set(DECK["cards"]):
            continue
        tower = (player.get("tower_card") or {}).get("card_key")
        outcome = {"victory": 1, "defeat": -1, "draw": 0}[battle["result"]]
        actions = []
        for a in sorted(payload["events"], key=lambda e: (e["replay_tick_20hz"], e["source_index"])):
            if a["side"] not in SIDES:
                raise ValueError("Unexpected perspective")
            xy = (a.get("coordinates") or {}).get("raw_royaleapi_units") or {}
            actions.append([a["replay_tick_20hz"], int(a["side"] == side), a["kind"],
                            a.get("card_key"), xy.get("x"), xy.get("y")])
        yield {"tag": tag, "split": split(tag), "side": side, "deck": deck,
               "tower": tower, "same_setup": same_setup(deck, tower),
               "result": outcome if side == "team" else -outcome, "actions": actions}


def collect(conn, part):
    name = part["path"]
    out = SAMPLES / (Path(name).stem + ".jsonl.gz")
    if out.exists():
        print(f"已有 {out.name}，跳过")
        return
    previous = (DATA / name).exists()
    path = download(name, part["sha256"])
    count = 0
    tmp = out.with_suffix(".partial")
    cursor = conn.execute("""
        SELECT payload_json FROM read_parquet(?)
        WHERE ranked_league = ? AND contains(payload_json, 'hog-rider')
    """, [str(path), DECK["league"]])
    with gzip.open(tmp, "wt", encoding="utf8", compresslevel=3) as fp:
        while rows := cursor.fetchmany(16):
            for (raw,) in rows:
                for sample in perspectives(json.loads(raw)):
                    fp.write(json.dumps(sample, separators=(",", ":")) + "\n")
                    count += 1
    tmp.replace(out)
    if not previous and path.resolve().parent == (DATA / "replays").resolve():
        path.unlink()
    print(f"{out.name} 保存了 {count} 个玩家视角")


def main():
    parser = argparse.ArgumentParser(description="默认只检查配置和清单，无网络请求。")
    parser.add_argument("--fetch", type=int, choices=range(1, 33), metavar="N",
                        help="读取前 N 份高分局记录（1 到 32），逐份筛选，自动续跑")
    args = parser.parse_args()
    shards = parts()
    costs = [item[1] for item in DECK["cards"].values()]
    print(DECK["name"], " / ".join(item[0] for item in DECK["cards"].values()))
    print(f"共 {len(costs)} 张，平均 {sum(costs)/len(costs):.3f} 费，{len(shards)} 个可用分片。")
    if args.fetch is None:
        print("只完成了本地检查。未联网，未处理回放，未训练。")
        return
    sys.path.insert(0, str(ROOT / ".lib"))
    import duckdb
    SAMPLES.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(config={"threads": 1, "memory_limit": "192MB"}) as conn:
        for part in shards[:args.fetch]:
            collect(conn, part)


if __name__ == "__main__":
    main()
