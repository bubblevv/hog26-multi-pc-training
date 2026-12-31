"""Verify two offline games using the historical Daybreak prebuilt v1 probe."""
import argparse
from contextlib import ExitStack, closing, contextmanager
from functools import partial
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import time

import setup_daybreak


PACKAGE = "nullsroyale.rel.free"
LIBG = "110aa2b5cac391c498645e072b0d88729428c2c2845e7e2737ca8ee979059783"
PROBE = "04fa085250598e20096dde4eb4ce4eb7cebe2b8408925c0c05e691e50047c8fe"
LOCATION = 15000002
SEED = 41


@contextmanager
def offline_port(adb):
    """Only launch a stopped, known probe. Keep other apps and forwards intact."""
    shell = partial(adb, "shell")
    package = shell(f"pm list packages -U --user 0 {PACKAGE}")
    identity = re.fullmatch(rf"package:{re.escape(PACKAGE)} uid:(1[0-9]{{4}})", package)
    if not identity:
        raise RuntimeError(f"Could not verify {PACKAGE} under Android user 0")
    uid = identity[1]
    if shell(f"pm list packages -U --user 0 --uid {uid}") != package:
        raise RuntimeError(f"Cannot isolate a shared or unverified UID {uid}")
    pid = f"pidof {PACKAGE} || true"
    if shell(pid):
        raise RuntimeError(f"{PACKAGE} is already running")
    path = shell(f"pm path --user 0 {PACKAGE}").removeprefix("package:")
    lib = PurePosixPath(path).parent / "lib/arm64"
    hashes = shell(f"sha256sum {shlex.quote(str(lib / 'libg.so'))} {shlex.quote(str(lib / 'libcrprobe.so'))}")
    if [row.split()[0] for row in hashes.splitlines() if row.strip()] != [LIBG, PROBE]:
        raise RuntimeError("Expected the f92ccbe prebuilt probe and matching libg.so")

    # Android's local table has priority 0. MuMu lacks the iptables owner module.
    with ExitStack() as cleanup:
        for family, address in (("-4", "192.0.2.1"), ("-6", "2001:db8::1")):
            prefix = f"su -c 'ip {family} "
            show = prefix + "rule show pref 9827'"
            if shell(show):
                raise RuntimeError(f"Routing rule 9827 already in use ({family})")
            rule = f"uidrange {uid}-{uid} unreachable"
            shell(prefix + f"rule add pref 9827 {rule}'")
            cleanup.callback(shell, prefix + f"rule del pref 9827 {rule}'")
            route = shell(prefix + f"route get {address} uid {uid} 2>&1 || true'")
            if rule not in shell(show) or "Network is unreachable" not in route:
                raise RuntimeError(f"Offline routing check failed for UID {uid} ({family})")
        port = int(adb("forward", "tcp:0", "tcp:26789"))
        cleanup.callback(adb, "forward", "--remove", f"tcp:{port}")
        if shell(pid):
            raise RuntimeError("Another session started during preflight")
        cleanup.callback(shell, f"am force-stop --user 0 {PACKAGE}")
        started = shell(f"am start --user 0 -n {PACKAGE}/com.supercell.clashroyale.GameApp")
        if "Error" in started or "Exception" in started:
            raise RuntimeError(started)
        yield port


def wait_ready(engine):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            status = request(engine, "status")
        except OSError:
            # The forward may become available before the server is listening.
            engine.close()
        else:
            if status.get("mode") != "headless" or status.get("matchReady"):
                raise RuntimeError("Daybreak lane is busy or not in headless mode")
            if status.get("contentReady") is True:
                return
        time.sleep(0.3)
    raise RuntimeError("Daybreak did not report contentReady within 60 seconds")


def request(engine, command):
    reply = engine.request(command)
    if reply.get("ok") is not True:
        raise RuntimeError(f"{command.split()[0]} failed: {reply.get('error', reply)}")
    return reply


def transition(state, steps):
    # Leave the first move to seat 0, as in the single-step demonstration.
    fields, expected = [], []
    for player in state["players"]:
        owner = player["owner"]
        if state["tick"] == 90 and owner == 1:
            continue
        for slot, card, cost, _ in player["hand"]:
            if cost * 10000 <= player["elixir"]:
                y = 25500 if card in (28000000, 28000001) else 13000
                fields.extend((owner, slot, 3500 if owner == 0 else 14500, y if owner == 0 else 32000 - y))
                expected.append([state["tick"] + 1, owner, card, cost])
                break
    command = ["minimal-transition", state["generation"], state["next"], steps, len(expected), *fields]
    return " ".join(map(str, command)), expected


def play(engine, template):
    """Play one match and return the game-relative observations."""
    # The 15.535.3 content catalog ends at 15000198. Use its 1v1 Goblin arena.
    match = dict(template, battle=dict(template["battle"], location=LOCATION), rndSeed=SEED)
    config = request(engine, "configure " + json.dumps(match, separators=(",", ":")))
    generation = config["generation"]
    if not config["configured"] or config["tick"] != 0:
        raise RuntimeError("Expected a new game at tick 0")
    warmup = request(engine, "step 90")
    if warmup["generation"] != generation or warmup["tick"] != 90:
        raise RuntimeError("Missed the first playable tick")

    # The bundled .so emits v1. Keep all seven entity fields without inventing
    # targeting or cooldown values expected by the later v3 State.decode().
    state = request(engine, f"minimal {generation} 0")
    origin = cursor = state["next"]
    trace = []
    expected = []
    tick = 90
    while True:
        if (state.get("schema") != "cr-minimal.v1" or state["generation"] != generation
                or any(len(e) != 7 for e in state["entities"])
                or [p["owner"] for p in state["players"]] != [0, 1]):
            raise RuntimeError("Unexpected Daybreak frame or generation")
        early_end = trace and state["finalized"] and trace[-1]["tick"] < state["tick"] < tick
        if state["tick"] != tick and not early_end:
            raise RuntimeError(f"Expected tick {tick}, got {state['tick']}")
        plays = state["plays"]
        if (state["next"] != cursor + len(plays)
                or [event[0] for event in plays] != list(range(cursor, cursor + len(plays)))
                or sorted(event[1:] for event in plays) != sorted(expected)):
            raise RuntimeError(f"Unconfirmed play at tick {state['tick']}: {expected} / {plays}")
        cursor = state["next"]
        # The event counter continues across games. Retain relative sequence numbers.
        frame = dict(state, next=cursor - origin, plays=[[seq - origin, *rest] for seq, *rest in plays])
        del frame["generation"]
        trace.append(frame)
        if state["finalized"]:
            break
        steps = min(20, match["endTick"] - tick)
        if steps <= 0:
            raise RuntimeError("Reached endTick without a result")
        command, expected = transition(state, steps)
        state = request(engine, command)
        tick += steps

    status = request(engine, "status")
    if (not status["ended"] or not status["terminalReadable"] or not status["finalized"]
            or (status["tick"], status["winner"], status["crownsRaw"])
            != (state["tick"], state["result"], state["crowns"])):
        raise RuntimeError("Terminal status disagrees with the last frame")
    return trace


def verify(engine, template, trace_path=None):
    trace = play(engine, template)
    replay = play(engine, template)
    if trace != replay:
        mismatch = next((i for i, pair in enumerate(zip(trace, replay)) if pair[0] != pair[1]),
                        min(len(trace), len(replay)))
        raise RuntimeError(f"Replay diverged at frame {mismatch}")
    events = [event for state in trace for event in state["plays"]]
    counts = [sum(e[2] == seat for e in events) for seat in (0, 1)]
    if not all(counts) or events[0][1] != 91:
        raise RuntimeError("Missing opening play or two-sided action receipts")
    last = trace[-1]
    encoded = json.dumps(trace, sort_keys=True, separators=(",", ":")).encode()
    if trace_path is not None:
        with trace_path.open("xb") as stream:
            stream.write(encoded)
    return dict(schema=last["schema"], location=LOCATION, seed=SEED, games=2, frames=len(trace),
                plays_per_seat=counts, first_play_tick=events[0][1], final_tick=last["tick"],
                crowns=last["crowns"], winner=last["result"], trace_sha256=hashlib.sha256(encoded).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True, help="ADB serial of the prepared MuMu instance")
    parser.add_argument("--trace", type=Path, help="Save the verified observations to a new JSON file")
    args = parser.parse_args()
    if args.trace is not None and (args.trace.exists() or not args.trace.parent.is_dir()):
        parser.error("--trace needs a new file in an existing directory")
    from hog_engine.android import adb
    try:
        client = setup_daybreak.prepare()
        template = json.loads(Path(client.__file__).with_name("standard_match.json").read_text("utf8"))
        with offline_port(partial(adb, args.serial)) as port, closing(client.Engine(port=port, timeout=6)) as engine:
            wait_ready(engine)
            report = verify(engine, template, args.trace)
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        parser.exit(1, f"Daybreak check failed: {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
