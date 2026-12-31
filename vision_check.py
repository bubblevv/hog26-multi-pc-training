"""Offline replay diagnostics. No game images are exported."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from time import perf_counter

import cv2
import numpy as np

from field_common import FIELD, load
from field_board import Vision
from field_units import MODEL_HASH, Unit, UnitHistory
from arena import ROOT

# Visible card bars of the local TV recording. Never used by the recognizer.
POSSIBLE_UNITS = [
    {'ice_wizard', 'knight', 'skeleton', 'ice_spirit', 'x_bow', 'tesla'},
    {'golem', 'golemite', 'mega_knight', 'wizard', 'electro_wizard', 'zappy', 'tesla'},
]
# Selected visible landmarks in the same replay. These spot checks cover
# easy and partially obscured examples, not an exhaustive labelled dataset.
SPOTS = [(35, 1, 'golem'), (40, 1, 'golem'), (40, 0, 'ice_wizard'),
         (44, 0, 'knight'), (55, 0, 'tesla'), (57, 0, 'knight'),
         (200, 1, 'golem'), (200, 0, 'x_bow'), (240, 0, 'x_bow'),
         (300, 0, 'knight'), (300, 0, 'tesla'), (300, 0, 'x_bow')]


def compare_history(rows):
    history = UnitHistory()
    counts = {key:Counter() for key in ("raw","filtered")}
    found = {key:set() for key in counts}
    frames = set()
    for row in rows:
        frame = int(row["frame"].split(".")[0])
        frames.add(frame)
        units = [Unit(**fields) for fields in row["units"]]
        filtered = history.update(frame,row["board"],units)
        for key,items in (("raw",units),("filtered",filtered)):
            for u in items:
                if u.kind is not None:
                    counts[key]["accepted"] += 1
                    counts[key]["outside" if u.name not in POSSIBLE_UNITS[u.team] else "compatible"] += 1
                    counts[key][u.layer] += 1
                    found[key].add((frame,u.team,u.name))
    spots = [s for s in SPOTS if s[0] in frames]
    report = dict(frames=len(frames), spot_checks=len(spots),
                  note="Single calibration replay. Deck compatibility does not establish accuracy.")
    for key,values in counts.items():
        report[key] = {k:values[k] for k in ("accepted","compatible","outside","ground","building","air")}
        report[key].update(hits=sum(s in found[key] for s in spots),
                           misses=[s for s in spots if s not in found[key]])
    return report


def check_history():
    folder = ROOT/"output"/"dec25"
    with (folder/"vision_frames.jsonl").open(encoding="utf8") as stream:
        report = compare_history(json.loads(line) for line in stream)
    text = json.dumps(report,indent=2)
    (folder/"vision_history.json").write_text(text+"\n",encoding="utf8")
    print(text)


def main():
    cv2.setNumThreads(1)
    v = Vision()
    if v.detector.error:
        raise SystemExit(v.detector.error)
    paths = sorted((FIELD/'tv1').glob('*.jpg'))
    if not paths:
        raise SystemExit('Missing local TV recording')
    output = ROOT/'output'/'dec25'
    output.mkdir(exist_ok=True, parents=True)
    counts = Counter()
    mismatches = Counter()
    found = set()
    times = []
    frames_with_markers = 0
    with (output/'vision_frames.jsonl').open('w',encoding='utf8') as out:
        for path in paths:
            im = load(path)
            board = v.find(im)
            hp = v.observe_hp(im)
            ts = perf_counter()
            markers = v.markers(im)
            frames_with_markers += bool(markers)
            if board:
                times.append((perf_counter()-ts)*1000)
            for u in v.last_units:
                counts[u.layer] += 1
                if u.kind is not None:
                    found.add((int(path.stem), u.team, u.name))
                    if u.name not in POSSIBLE_UNITS[u.team]:
                        mismatches[u.name] += 1
            print(json.dumps(dict(frame=path.name, board=bool(board), hp=hp,
                                  units=[asdict(u) for u in v.last_units], markers=markers)),file=out)
    stats = dict(model_sha256=MODEL_HASH, frames=len(paths), board_frames=len(times),
                 frames_with_markers=frames_with_markers,
                 accepted_markers=counts["air"]+counts["ground"]+counts["building"],
                 outside_deck_count=sum(mismatches.values()),
                 layer_counts=counts, candidate_labels_outside_observed_decks=mismatches,
                 spot_checks=len(SPOTS), hits=sum(s in found for s in SPOTS),
                 missed_spots=[s for s in SPOTS if s not in found],
                 median_ms=round(float(np.median(times)),1),
                 p95_ms=round(float(np.percentile(times,95)),1),
                 notes=['Single local TV replay. No positive air targets.',
                        'Deck membership is a consistency check, not classification accuracy.',
                        'Latency excludes input decoding, board localization, HP and hand reading.'])
    txt = json.dumps(stats,indent=2)
    (output/'vision_summary.json').write_text(txt+'\n', encoding='utf8')
    print(txt)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history",action="store_true",help="Check saved detections with no image I/O")
    if parser.parse_args().history:
        check_history()
    else:
        main()
