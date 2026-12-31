"""Command-line interface for the offline CPU training engine."""
import argparse
import os
from pathlib import Path
import sys

# Small inference batches run faster without starting a second thread pool.
for name in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[name] = "1"

from . import cards


def main():
    parser = argparse.ArgumentParser(prog="python -m hog_engine", description="2.6 速猪离线模仿学习和 PPO 自对弈")
    commands = parser.add_subparsers(dest="command", required=True)
    cards.add_arguments(commands.add_parser("cards", help="离线查询国际服卡牌、形态和单位属性"))
    # Reference lookups only need the standard library, even on machines without the engine.
    if sys.argv[1:2] == ["cards"]:
        args = parser.parse_args()
        try:
            return cards.run(args.query, args.form, args.as_json, args.level)
        except (ValueError, OSError) as error:
            parser.error(str(error))

    from . import android, android_train, build, checkpoint, env, native_review, native_train, report, train
    from . import ladder_train
    ladder_train.commands(commands)
    from . import specialist_train, specialist_review, specialist_placement, specialist_diff, specialist_defense
    from . import specialist_followup, specialist_reserve, specialist_tempo, specialist_tempo_review
    specialist_train.commands(commands)
    specialist_review.commands(commands)
    specialist_placement.commands(commands)
    specialist_diff.commands(commands)
    specialist_defense.commands(commands)
    specialist_followup.commands(commands)
    specialist_reserve.commands(commands)
    specialist_tempo.commands(commands)

    compile_engine = commands.add_parser("build", help="校验上游头文件，编译独立批量模拟器")
    compile_engine.add_argument("--december", action="store_true", help="构建修正版 12 月适配器")
    check = commands.add_parser("check", help="用原版 hog_cpu 核对完整对局")
    training = commands.add_parser("train", help="开始训练或从上次完整更新继续")
    cross = commands.add_parser("android-build", help="用 NDK 编译经典数值模拟器")
    verify = commands.add_parser("android-check", help="在同一 Android 设备上核对单局和批量入口")
    device = commands.add_parser("android-train", help="在 Android 上运行经典数值对局，主机执行 PPO")
    device.add_argument("--from-run", help="以同一根目录下经典版选模通过的网络为起点")
    native = commands.add_parser("native-train", help="Daybreak 离线训练、真人回放纠偏与原生换边晋级")
    duration = native.add_mutually_exclusive_group(required=True)
    duration.add_argument("--updates", type=int, help="累计训练轮数")
    duration.add_argument("--forever", action="store_true", help="持续训练，直到收到 STOP 或 Ctrl+C")
    native.add_argument("--resume", action="store_true")
    native.add_argument("--from-run", help="首次训练指定同一根目录下已选模的经典版或安卓经典版运行")
    native.add_argument("--samples", type=Path, help="prepare.py 的本地回放分片目录")
    native.add_argument("--seed", type=int, help="默认 2602")
    native.add_argument("--pairs", type=int, help="每轮训练起手数，每个起手换边两局，默认 3")
    native.add_argument("--gate-deals", type=int, help="每套对手的晋级起手数，默认 1")
    native_status = commands.add_parser("native-status", help="离线查看最近的原生对局、纠偏和存档")
    review = commands.add_parser("native-review", help="按对手亮牌比较真人胜局与上轮候选或指定独立评测")
    review.add_argument("--first-seed", type=int, help="指定已有独立评测的首个种子，省略时分析上轮晋级候选")
    review.add_argument("--checkpoint", choices=("best", "latest"), default="best", help="独立评测使用的策略")
    native_eval = commands.add_parser("native-eval", help="独立原生评测，对照迁入策略")
    native_eval.add_argument("--checkpoint", choices=("best", "latest"), default="best")
    native_eval.add_argument("--deals", type=int, default=4, help="每套对手的起手数，默认 4")
    native_eval.add_argument("--first-seed", type=int, required=True)
    for sub in (native, native_eval):
        sub.add_argument("--serial", required=True, help="已准备好离线服务的 MuMu 实例序列号")
    selection = commands.add_parser("select", help="只用独立验证起手复核规则、起点和冠军")
    evaluation = commands.add_parser("eval", help="独立种子换边评测")
    trace = commands.add_parser("trace", help="导出一局双方出牌记录")
    status = commands.add_parser("status", help="查看进度和冠军轮次")
    for sub in (cross, verify, device, selection, evaluation, trace):
        sub.add_argument("--serial", required=sub in (cross, verify, device), help="adb devices 中的设备序列号")
    for sub in (check, training, selection, evaluation, verify, device):
        sub.add_argument("--workers", type=int, default=2, choices=range(1, 65), metavar="N")
    for sub in (training, selection, evaluation, trace, status, device, native, native_status, native_eval, review):
        sub.add_argument("--run", required=True)
        sub.add_argument("--root", type=Path, default=checkpoint.OUT)
    for sub in (evaluation, trace):
        sub.add_argument("--checkpoint", choices=("best", "latest", "initial", "selected"), default="best")
    for sub in (training, device):
        sub.add_argument("--updates", type=int, required=True, help="PPO 累计更新次数，桌面训练可用 0 仅做模仿学习")
        sub.add_argument("--resume", action="store_true")
        sub.add_argument("--samples", type=Path, help="prepare.py 生成的分片目录")
        for key, default in train.DEFAULTS.items():
            if sub is device and key == "rules":
                continue
            kw = {"choices": ("classic", "december")} if key == "rules" else {"type": int}
            sub.add_argument("--"+key.replace("_", "-"), **kw, help=f"默认 {default}，续训自动沿用")
    training.add_argument("--guide", type=Path, help="可选的经典 56 权重 JSON")
    for sub, count in ((selection, 256), (evaluation, 16)):
        sub.add_argument("--deals", type=int, default=count,
                         help=f"每组的独立起手数，默认 {count}，每个起手交换席位")
    evaluation.add_argument("--first-seed", type=int, default=2_600_000_000)
    trace.add_argument("--seed", type=int, default=2_600_010_000)
    trace.add_argument("--seat", type=int, choices=(0, 1), default=0)
    trace.add_argument("--deck", type=int, choices=range(6), default=1)
    args = vars(parser.parse_args())
    command = args.pop("command")
    try:
        if command.startswith("specialist-"):
            fn = {"specialist-train": specialist_train.run, "specialist-status": specialist_train.status,
                  "specialist-eval": specialist_train.evaluate, "specialist-review": specialist_review.review,
                  "specialist-placement": specialist_placement.compare,
                  "specialist-diff": specialist_diff.diagnose,
                  "specialist-defense": specialist_defense.compare,
                  "specialist-followup": specialist_followup.review,
                  "specialist-reserve": specialist_reserve.compare,
                  "specialist-tempo": specialist_tempo_review.run,
                  "specialist-guard-eval": specialist_diff.guard_eval}[command]
            fn(**args)
            return
        if command in ("ladder-train", "ladder-eval"):
            return (ladder_train.run if command == "ladder-train" else ladder_train.evaluate)(**args)
        if "run" in args:
            args["folder"] = checkpoint.folder(args.pop("root"), args.pop("run"))
        if "checkpoint" in args:
            args["which"] = args.pop("checkpoint")
        fn = {"build": build.build, "check": env.check, "train": train.train, "select": report.select,
              "eval": report.evaluate, "status": report.status, "trace": report.trace,
              "android-build": android.compile_worker, "android-check": android.check,
              "android-train": android_train.run, "native-train": native_train.run,
              "native-eval": native_train.evaluate, "native-status": native_train.status,
              "native-review": native_review.review}[command]
        fn(**args)
    except (ValueError, RuntimeError, OSError, FloatingPointError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
