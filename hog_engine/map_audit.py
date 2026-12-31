"""Measure the training API at tile centres and aggregate anonymised train-only placements."""
from collections import Counter
import argparse
import hashlib
import json

from prepare import base, SAMPLES
from . import ladder, replays


def _sample(battle, slot, saved, seat):
    result, shifts = [], {}
    for y in range(32):
        line = ""
        for x in range(18):
            pt = ladder.centre(x, y, seat)
            cmd = (seat, slot, *pt)
            code = battle.check_deploy(*cmd)
            if code:
                reason = ladder.runtime().DEPLOY_REASONS[code]
                line += {"WATER": "~", "OUT_OF_TERRITORY": "-", "NO_DEPLOY": "#",
                         "OCCUPIED": "#"}[reason]
                continue
            _, status, _, rx, ry = battle.step([cmd], 1)[0]
            battle.load(saved)
            if status:
                raise RuntimeError(f"下牌预检与执行不符 {cmd}")
            if seat:
                ry = 32 * ladder.TILE - ry
            target = rx // ladder.TILE, ry // ladder.TILE
            if (x, y) != target:
                shifts[f"{x},{y}"] = list(target)
                line += "r"
            else:
                line += "."
        result.append(line)
    return result, shifts


def geometry():
    m = ladder.Match(2602, 0, "mirror", shuffle=False)
    b = m.battle
    scale = ladder.TILE
    centres = [[[x/scale, y/scale] for x, y in team] for team in b.tower_positions()]
    footprints = [[v/scale for v in row[14]] for row in m.state["entities"] if row[4] != -1]
    meta = json.loads(ladder.runtime().EMBEDDED_ARENA_JSON)
    layout = dict(tiles=meta["tiles"], river=meta["river_tile_rows"], centres=centres,
                  footprints=footprints, bridges=[[b["x_min"], b["x_max"]] for b in meta["bridges"]],
                  cells=ladder.CELLS, cells_by_state=ladder.PLACEMENTS, engine=ladder.VERSION,
                  table=ladder.TABLE, masks={}, shifts={}, upper=dict(masks={}, shifts={}))
    deck = m.decks[0]
    hp = m.state["players"][0]["tower_max_hp"]
    for name in ladder.LOSSES:
        other = list(hp)
        if name in ("left", "both"):
            other[1] = 0
        if name in ("right", "both"):
            other[2] = 0
        for seat, view in enumerate((layout, layout["upper"])):
            view["masks"][name], view["shifts"][name] = {}, {}
            for hand in (deck, deck[4:]+deck[:4]):
                towers = [other, hp] if seat else [hp, other]
                b.reset(2602, [hand]*2, 0, 100, [10000]*2, towers, [])
                saved = b.save()
                for slot, cid in enumerate(hand[:4]):
                    key = m.names[cid]
                    mask, shifts = _sample(b, slot, saved, seat)
                    for x, y in ladder.PLACEMENTS[name][key]:
                        if mask[y][x] != ".":
                            raise ValueError(f"训练点无法原地部署 {seat} {name} {key} {x},{y}")
                    view["masks"][name][key] = mask
                    view["shifts"][name][key] = shifts
    return layout


def _plays(row):
    if row["split"] != "train":
        raise ValueError("落点统计仅使用训练分区")
    plays = [(base(k), x//1000, y//1000) for _, own, kind, k, x, y in row["actions"]
             if own and kind == "play_card"]
    if any(k not in ladder.ORDER or not (0 <= x < 18 and 0 <= y < 32) for k, x, y in plays):
        raise ValueError("回放卡组不匹配或落点越界")
    # After a tower falls, a string of forward plays can outnumber all home
    # plays in a short match. Determine the seat independently of the masks
    # we are evaluating. Spells and the other player's actions do not vote.
    opening = [y for k, _, y in plays if k not in ("fireball", "the-log")][:3]
    orientation = sum(1 if y >= 16 else -1 for y in opening)
    return orientation, [(k, x, 31-y if orientation > 0 else y) for k, x, y in plays]


def replay_counts(rows):
    counts = {key: Counter() for key in ladder.ORDER}
    tags = set()
    views = skipped = 0
    for number, row in enumerate(rows):
        orientation, plays = _plays(row)
        if not orientation:
            skipped += 1
            continue
        # In a mirror match prepare.perspectives emits two player views.
        # Count the match once, retaining each player's own actual plays.
        tags.add(row.get("tag", number))
        views += 1
        for key, x, y in plays:
            counts[key][x, y] += 1
    return dict(matches=len(tags), views=views, skipped=skipped,
                counts={k: [[x, y, n] for (x, y), n in c.most_common()] for k, c in counts.items()})


def compare_placements(layout, rows):
    """Count explainable taps. Tower-loss times were not recorded in this dataset."""
    totals = Counter(total=0, opening=0, requires_tower_loss=0, unmatched=0, candidate=0)
    missed, missed_cells = Counter(), Counter()
    candidates = {key: {tuple(pt) for group in layout["cells_by_state"].values() for pt in group[key]}
                  for key in ladder.ORDER}
    for row in rows:
        orientation, plays = _plays(row)
        if not orientation:
            continue
        seat = "upper" if orientation > 0 else "lower"
        masks = (layout["upper"] if seat == "upper" else layout)["masks"]
        for key, x, y in plays:
            totals["total"] += 1
            totals["candidate"] += int((x, y) in candidates[key])
            if masks["intact"][key][y][x] in ".r":
                totals["opening"] += 1
            elif any(masks[mode][key][y][x] in ".r" for mode in ladder.LOSSES[1:]):
                totals["requires_tower_loss"] += 1
            else:
                totals["unmatched"] += 1
                missed[key] += 1
                codes = "".join(masks[mode][key][y][x] for mode in ladder.LOSSES)
                missed_cells[key, seat, x, y, codes] += 1
    cells = [dict(card=k, seat=s, x=x, y=y, count=n, masks=codes)
             for (k, s, x, y, codes), n in sorted(missed_cells.items())]
    return dict(totals, unmatched_by_card=dict(missed), unmatched_cells=cells)


def bridge_spans(water):
    """Find the two wide non-water bands flanked by water on an 18-tile strip."""
    import numpy as np
    edges = np.flatnonzero(np.diff(np.r_[True, water, True]))
    scale = len(water) / 18
    spans = [(int(a), int(b)) for a, b in edges.reshape(-1, 2)
             if a > 0 and b < len(water) and b - a > .7 * scale]
    if len(spans) == 2 and spans[0][1] < len(water)/2 < spans[1][0]:
        return spans


def measure_bridges(folder):
    """Use the existing bar fit for camera scale, colour only for bridge edges."""
    import cv2
    import numpy as np
    from field_board import Vision
    from field_common import load

    vision = Vision(detector=False)
    strips = []
    images = sorted(folder.glob("*.jpg"))
    for path in images:
        im = load(path)
        board = vision.find(im)
        if board is None:
            continue
        y = round(board.river)
        x = np.rint(board.center + (np.arange(576) + .5 - 288) * board.span / 352).astype(int)
        if x[0] < 0 or x[-1] >= im.shape[1]:
            continue
        hsv = cv2.cvtColor(im[y-5:y+12], cv2.COLOR_BGR2HSV)[:, x]
        strips.append((hsv[:, :, 0] > 60) & (hsv[:, :, 0] < 120) & (hsv[:, :, 1] > 28))
    if not strips:
        raise ValueError(f"缺少可定位的本地画面 {folder.name}")
    spans = bridge_spans(np.mean(strips, axis=(0, 1)) > .5)
    if not spans:
        raise ValueError(f"无法辨认两个桥面 {folder.name}")
    return dict(frames=len(images), located=len(strips),
                centre_x=[round((a+b)/64, 3) for a, b in spans],
                visible_width=[round((b-a)/32, 3) for a, b in spans])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="用本地回放和实机截图核对已导出的地图")
    args = parser.parse_args()
    paths, digest = replays.sources(SAMPLES)
    path = ladder.ROOT / "data/arena_1v1.json"
    if args.verify:
        from field_common import FIELD
        layout = json.loads(path.read_text("utf8"))
        if layout["replays"]["sha256"] != digest:
            raise ValueError("回放分片已改变，请重新生成地图")
        scenes = ["tv1", "live_1226/series/game_0001", "live_1226/series/game_0002"]
        result = dict(map_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                      placements=compare_placements(layout, replays.rows(paths, "train")),
                      visuals={scene: measure_bridges(FIELD/scene) for scene in scenes})
        dest = ladder.ROOT / "output/cards/arena-validation.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(result, indent=2, allow_nan=False)+"\n", "utf8")
        print(result)
        return
    layout = geometry()
    layout["replays"] = replay_counts(replays.rows(paths, "train"))
    layout["replays"]["sha256"] = digest
    path.write_text(json.dumps(layout, separators=(",", ":"), allow_nan=False)+"\n", "utf8")
    print(path, layout["replays"]["matches"], "场", layout["replays"]["views"], "个视角")


if __name__ == "__main__":
    main()
