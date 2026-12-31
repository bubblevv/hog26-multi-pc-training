"""Portable full battles. Only the recorder has a policy. Playback is driven by taps."""
from base64 import b64decode, b64encode
from hashlib import sha256
import json

from . import ladder as L
from .native_battle import DECKS, START, STRIDE

FORMAT = "hog26.match/2"
NATIVE = "native"
LOCAL = "royalesim"
PROFILES = {LOCAL: f"{L.VERSION}/{L.TABLE}/16-forms", NATIVE: "15.535.13/15.535.3/f92ccbe"}
MAX_TICK = 7200
SKILL = 8
BRIDGE_END = 600  # 30 s with only the three opening taps, then both policies play.


def check(ok, message):
    if not ok:
        raise ValueError(message)


def integer(n, maximum):
    return type(n) is int and 0 <= n <= maximum


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def encode(moves):
    """Three bytes per tap. Time is a decision number, coordinates face Hog."""
    raw = bytearray()
    for tick, side, card, x, y in moves:
        check(integer(tick, MAX_TICK - START - 1) and tick % STRIDE == 0, "出牌不在决策刻")
        # Reject out-of-bounds fields before packing. An overflow in one
        # field would silently increment the next field of the same tap.
        check(integer(side, 1) and integer(card, SKILL) and integer(x, 17) and integer(y, 31),
              "指令的席位、卡号或落点越界")
        word = (((tick // STRIDE * 2 + side) * 9 + card) * 18 + x) * 32 + y
        raw.extend(word.to_bytes(3, "big"))
    return b64encode(raw).decode("ascii")


def decode(actions, end, engine, opponent):
    check(isinstance(actions, str) and 0 < len(actions) <= 6000, "整局指令长度异常")
    try:
        raw = b64decode(actions, validate=True)
    except ValueError:
        raise ValueError("整局指令编码错误") from None
    check(len(raw) % 3 == 0 and b64encode(raw).decode("ascii") == actions, "整局指令不完整")
    moves = []
    for i in range(0, len(raw), 3):
        word, y = divmod(int.from_bytes(raw[i:i+3], "big"), 32)
        word, x = divmod(word, 18)
        word, card = divmod(word, 9)
        step, side = divmod(word, 2)
        tick = step * STRIDE
        check(tick < end and (not moves or moves[-1][:2] < (tick, side)), "指令重复、倒序或晚于终局")
        if card == SKILL:
            check(engine == LOCAL and (not side or opponent == "mirror") and (x, y) == (0, 0),
                  "该引擎或卡组不能释放此技能")
        moves.append((tick, side, card, x, y))
    check({m[1] for m in moves} == {0, 1}, "缺少双方出牌")
    return moves


def validate_options(engine, opponent, seed):
    check(isinstance(engine, str) and engine in PROFILES, "未知整局引擎")
    check(isinstance(opponent, str) and opponent in DECKS, "未知陪练")
    check(integer(seed, 2**31-1), "种子须为 0 到 2147483647 的整数")


def check_order(order):
    check(isinstance(order, list) and len(order) == 2 and all(
        isinstance(row, list) and len(row) == 8 and all(integer(i, 7) for i in row)
        and len(set(row)) == 8 for row in order), "起手或轮转队列不完整")


def check_bridge(moves, order):
    """The tiny shared opening uses exact engine ticks, independent of policy stride."""
    check_order(order)
    check(isinstance(moves, list) and len(moves) == 3 and all(
        isinstance(m, list) and len(m) == 5 and all(type(i) is int for i in m) for m in moves),
        "桥头指令不完整")
    attack, first, second = moves
    check(attack in ([0, 1, 0, 1, 17], [0, 1, 0, 16, 17]) and 0 in order[1][:4]
          and {2, 4} <= set(order[0][:4]) and {first[2], second[2]} == {2, 4}
          and 0 < first[0] < second[0] < BRIDGE_END
          and all(m[1] == 0 and integer(m[3], 17) and integer(m[4], 14) for m in (first, second)),
          "桥头野猪和冰人、骷髅兵的起手或指令有误")


def validate(record):
    if isinstance(record, dict) and 'lesson' in record:
        from .native_lesson import validate as validate_lesson
        return validate_lesson(record)
    keys = {"format", "engine", "profile", "seed", "opponent", "order", "games", "checksum"}
    check(isinstance(record, dict) and keys <= record.keys() <= keys | {"level", "bridge"}
          and record["format"] == FORMAT, "整局文件字段或版本不正确")
    engine, opponent = record["engine"], record["opponent"]
    validate_options(engine, opponent, record["seed"])
    check(record["profile"] == PROFILES[engine], "整局引擎或数值版本不一致")
    if "level" in record:
        check(engine == NATIVE and type(record["level"]) is int and record["level"] == 16,
              "原生新局固定为 16 级")
    check_order(record["order"])
    game_keys = {"actions", "end", "winner", "hp", "trace"}
    if "bridge" in record:
        bridge = record["bridge"]
        check(record.get("level") == 16 and opponent == "mirror" and isinstance(bridge, dict)
              and bridge.keys() == {"moves", "permutation", "until"} and type(bridge["until"]) is int
              and bridge["until"] == BRIDGE_END, "桥头开局设置有误")
        check_order(bridge["permutation"])
        check_bridge(bridge["moves"], record["order"])
        game_keys.add("wave")
    check(isinstance(record["games"], list) and len(record["games"]) == 2, "需要原席和换边两局")
    for game in record["games"]:
        check(isinstance(game, dict) and game.keys() == game_keys
              and integer(game["end"], MAX_TICK - START) and integer(game["winner"], 2)
              and isinstance(game["hp"], list) and len(game["hp"]) == 6
              and all(integer(n, 100000) for n in game["hp"]) and isinstance(game["trace"], str)
              and len(game["trace"]) == 64 and all(c in "0123456789abcdef" for c in game["trace"]),
              "整局结果字段不完整")
        moves = decode(game["actions"], game["end"], engine, opponent)
        if "bridge" in record:
            check(moves[0][0] >= BRIDGE_END and isinstance(game["wave"], list) and len(game["wave"]) == 2
                  and all(integer(loss, 17444) for loss in game["wave"]), "桥头阶段塔损或后续出牌时刻有误")
    check(record["checksum"] == checksum(record), "对局内容或卡组发生变化，请重新导入原文件")
    return record


def checksum(record):
    if 'lesson' in record:
        return digest([DECKS["mirror"], START, {k: v for k, v in record.items() if k != "checksum"}])
    return digest([DECKS["mirror"], DECKS[record["opponent"]], START, STRIDE,
                   {k: v for k, v in record.items() if k != "checksum"}])


def _game(engine, seed, opponent, seat, connection, level):
    if engine == NATIVE:
        from .native_duel import NativeGame
        check(connection is not None, "原生局须用「速猪原生对战.cmd」启动匹配的离线引擎")
        return NativeGame(seed, opponent, seat, connection, level=level)
    from .local_duel import LocalGame
    return LocalGame(seed, opponent, seat)


def _run(game, actor=None, moves=None, visit=None, opening=()):
    """Check every engine observation, including the last partial decision interval."""
    recording = moves is None
    log, events = [], []
    queue = iter(moves or ())
    pending = next(queue, None)
    trace = sha256()
    extra = {}
    scripted = {t: tuple(command) for t, *command in opening}
    while True:
        tick = game.tick - START
        check(0 <= tick <= MAX_TICK - START, "整局时钟越界")
        trace.update(game.observation())
        if visit:
            visit(game, tick)
        if opening and tick == 0:
            initial = game.hp()
        if opening and tick == BRIDGE_END:
            extra["wave"] = [sum(initial[i:i+3]) - sum(game.hp()[i:i+3]) for i in (0, 3)]
        if game.done:
            break
        check(game.tick < MAX_TICK, "引擎未结算")
        commands = []
        in_wave = opening and tick < BRIDGE_END
        if in_wave:
            if tick in scripted:
                commands.append(scripted[tick])
        elif tick % STRIDE == 0:
            if recording:
                commands = game.choose(actor)
            else:
                while pending is not None and pending[0] == tick:
                    commands.append(pending[1:])
                    pending = next(queue, None)
        accepted = game.step(commands)
        check(game.tick == START + tick + 1, "引擎时钟不同步")
        if in_wave or not recording:
            check(len(accepted) == len(commands), f"第 {tick} 刻原指令未能执行")
        for command, event in sorted(accepted):
            if not in_wave:
                log.append((tick, *command))
            events.append(dict(t=tick, **event))
    check(pending is None and (recording or moves == log), "对局提前结束或出牌回执不同")
    game.verify_end()
    return dict(actions=encode(log), end=tick, winner=game.winner, hp=game.hp(),
                trace=trace.hexdigest(), **extra), events


def simulate(engine, opponent, seed, connection=None, visit=None, *, opening=None, order=None,
             native_actor=None, reserve_rg=False):
    """Play two real games. Both players keep their own hand and queue across seats."""
    validate_options(engine, opponent, seed)
    check(native_actor is None or engine == NATIVE, "原生策略不能直接用于电脑模拟")
    check(not reserve_rg or (engine == NATIVE and opponent == "royal-giant"),
          "留费陪练只用于原生皇家巨人对照")
    games = []
    options = {"level": 16} if engine == NATIVE else {}
    if opening is not None or order is not None:
        check(engine == NATIVE and opponent == "mirror", "桥头只用于原生速猪镜像")
        check_bridge(opening, order)
    for seat in (0, 1):
        game = _game(engine, seed, opponent, seat, connection, options.get("level"))
        if reserve_rg:
            game.reserve_rg = True
        actual = game.reset(order)
        check(order is None or actual == order, "换边后牌序改变")
        order = actual
        if seat == 0:
            actor = game.actor() if native_actor is None else native_actor
            if opening:
                options["bridge"] = dict(permutation=game.permutation, moves=opening, until=BRIDGE_END)
        if opening:
            check(game.permutation == options["bridge"]["permutation"], "换边洗牌发生变化")
        result, _ = _run(game, actor=actor, visit=visit, opening=opening or ())
        games.append(result)
    record = dict(format=FORMAT, engine=engine, profile=PROFILES[engine], seed=seed,
                  opponent=opponent, order=order, games=games, **options)
    return validate(dict(record, checksum=checksum(record)))


def replay(record, seat, connection=None, visit=None):
    """Never invoke either decision policy, even when only verifying the outcome."""
    validate(record)
    if 'lesson' in record:
        from .native_lesson import replay as replay_lesson
        check(visit is None, '专项单波通过客户端回放')
        return replay_lesson(record,seat,connection)
    check(integer(seat, 1), "请选择原席或换边")
    engine, opponent = record["engine"], record["opponent"]
    expected = record["games"][seat]
    game = _game(engine, record["seed"], opponent, seat, connection, record.get("level"))
    game.reset(record["order"])
    bridge = record.get("bridge", {})
    if bridge:
        check(game.permutation == bridge["permutation"], "原生洗牌与桥头存档不同")
    moves = decode(expected["actions"], expected["end"], engine, opponent)
    actual, events = _run(game, moves=moves, visit=visit, opening=bridge.get("moves", ()))
    check(actual == expected, "逐刻状态、终局或指令与原局不符，已停止回放")
    return events
