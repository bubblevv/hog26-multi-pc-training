"""Run the existing classic C++ batch on an Android device over a raw ADB stream."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import secrets
import shutil
import socket
import struct
import subprocess
import tempfile
import time

import numpy as np

import setup_arena
from . import build
from .env import BattleBatch, FRAME, MOVES, result_rows

SOURCE = build.HERE / "android_worker.cpp"
TARGETS = {"x86_64": "x86_64", "arm64-v8a": "aarch64"}
HELLO = struct.pack("<4s4I", b"HOGB", 1, FRAME.itemsize, 4, MOVES)


def sdk():
    location = os.getenv("ANDROID_SDK_ROOT") or os.getenv("ANDROID_HOME")
    if location:
        return Path(location)
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk"
    return Path.home() / ("Library/Android/sdk" if os.sys.platform == "darwin" else "Android/Sdk")


def compiler():
    root = os.getenv("ANDROID_NDK_HOME") or os.getenv("ANDROID_NDK_ROOT")
    ndks = [Path(root)] if root else sorted(
        (p for p in (sdk() / "ndk").glob("*") if p.name.replace(".", "").isdigit()),
        key=lambda p: tuple(map(int, p.name.split("."))), reverse=True)
    name = "clang++.exe" if os.name == "nt" else "clang++"
    for ndk in ndks:
        for program in ndk.glob("toolchains/llvm/prebuilt/*/bin/" + name):
            return program
    raise RuntimeError("未找到 Android NDK 的 clang++，请设置 ANDROID_NDK_HOME。")


def _adb_program():
    program = sdk() / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
    if not program.is_file():
        program = shutil.which("adb")
    if not program:
        raise RuntimeError("未找到 adb，请设置 ANDROID_SDK_ROOT 或将 adb 加入 PATH。")
    return str(program)


def start_local_adb():
    # With -H even a loopback daemon is treated as remote and cannot be started.
    try:
        subprocess.run([_adb_program(), "-P", "5037", "start-server"], timeout=30, check=True,
                       capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("无法启动本机 ADB 服务，请检查 5037 端口") from exc


def adb(serial, *args):
    # Use the same local server for the CLI and the binary exec stream.
    command = [_adb_program(), "-H", "127.0.0.1", "-P", "5037", "-s", serial, *args]
    try:
        result = subprocess.run(command, capture_output=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ADB 超时，请检查设备 {serial}") from exc
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).decode(errors="replace").strip())
    return result.stdout.decode(errors="replace").strip()


def device_abi(serial):
    abi = adb(serial, "shell", "getprop", "ro.product.cpu.abi")
    if abi not in TARGETS:
        raise RuntimeError(f"不支持的 Android ABI {abi!r}，需要 x86_64 或 arm64-v8a。")
    return abi


def binary(abi):
    if abi not in TARGETS:
        raise ValueError("Unsupported ABI")
    return setup_arena.LIB / ("hog-android-" + abi)


def signature(path):
    return build.digest(SOURCE, build.HERE / "batch.cpp", build.HERE / "batch_api.h",
                        build.HERE / "observation.h", setup_arena.ROOT / "hog_cpu.cpp",
                        *sorted((setup_arena.LIB / "include").rglob("*.h")), path)


def compile_worker(serial):
    abi = device_abi(serial)
    setup_arena.headers()
    path = binary(abi)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        out = Path(tmp) / path.name
        args = [compiler(), f"--target={TARGETS[abi]}-linux-android24", "-std=c++17",
                "-O3", "-DNDEBUG", "-fopenmp", "-static-openmp", "-static-libstdc++",
                "-Iinclude/core", "-Iinclude/entities", "-Wl,--strip-all", SOURCE, "-o", out]
        if subprocess.run(args, cwd=path.parent).returncode:
            raise RuntimeError("Android worker 编译失败。")
        out.replace(path)
    path.with_suffix(".sha256").write_text(signature(path), "ascii")
    print(f"Built {path} ({abi})")


def verified_worker(abi):
    path = binary(abi)
    stamp = path.with_suffix(".sha256")
    if not (path.is_file() and stamp.is_file() and stamp.read_text("ascii") == signature(path)):
        raise RuntimeError("请先运行 python -m hog_engine android-build --serial 设备序列号。")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def receive(sock, count):
    data = bytearray(count)
    view = memoryview(data)
    while view:
        n = sock.recv_into(view)
        if not n:
            raise ConnectionError(f"Android worker 连接中断，缺少 {len(view)}/{count} 字节。")
        view = view[n:]
    return data


def service(sock, command):
    request = command.encode("utf8")
    sock.sendall(b"%04x" % len(request) + request)
    status = receive(sock, 4)
    if status == b"FAIL":
        message = receive(sock, int(receive(sock, 4), 16))
        raise ConnectionError(message.decode(errors="replace"))
    if status != b"OKAY":
        raise ConnectionError("Invalid ADB response")


@contextmanager
def connect(serial, path, sha256):
    # ADB's exec service preserves every byte, including Windows Ctrl-Z and LF.
    # No forwarded ports, app installation, persistent daemon or root access.
    target = "/data/local/tmp/hog-batch-" + secrets.token_hex(12)
    with socket.create_connection(("127.0.0.1", 5037), timeout=30) as sock:
        try:
            adb(serial, "push", str(path), target)
            if adb(serial, "shell", "sha256sum", target).split()[:1] != [sha256]:
                raise RuntimeError("Android worker 上传后摘要不同。")
            adb(serial, "shell", "chmod", "700", target)
            service(sock, "host:transport:" + serial)
            service(sock, "exec:" + target)
            if receive(sock, len(HELLO)) != HELLO:
                raise ConnectionError("Android worker 协议版本或观测结构不匹配。")
        finally:
            # Android keeps the executing inode alive until the stream closes.
            adb(serial, "shell", "rm", "-f", target)
        yield sock
        sock.sendall(b"Q")


class Stream:
    """Implement the three calls used by BattleBatch, retaining its input checks."""

    def __init__(self, sock):
        self.sock = sock

    def exchange(self, message, output):
        try:
            self.sock.sendall(message)
            data = receive(self.sock, output.nbytes)
            output[:] = np.frombuffer(data, dtype=FRAME).reshape(output.shape)
        except OSError:
            self.sock.close()  # The last step may have executed. Never retry it.
            raise

    def create_batch(self, n, threads, tasks, weights, tiles, output):
        header = struct.pack("<cII", b"R", n, threads)
        self.exchange(header + tasks.tobytes() + weights.tobytes() + tiles.tobytes(), output)
        return True

    def step_batch(self, handle, actions, output):
        self.exchange(b"S" + actions.tobytes(), output)
        return 0

    def destroy_batch(self, handle):
        # The worker owns exactly one batch; reset replaces it, EOF releases it.
        pass

    def reference(self, tasks):
        self.sock.sendall(struct.pack("<cII", b"C", len(tasks), 1) + np.asarray(tasks, "<u4").tobytes())
        with self.sock.makefile("rb") as reader:
            rows = [list(map(int, reader.readline(1024).split())) for _ in tasks]
        if any(len(row) != 22 for row in rows):
            raise ConnectionError("Invalid reference result")
        return rows


class AndroidBatch(BattleBatch):
    def __init__(self, serial, workers=1, expected=None):
        if not 1 <= workers <= 64:
            raise ValueError("workers must be between 1 and 64")
        abi = device_abi(serial)
        path, sha256 = verified_worker(abi)
        self.identity = dict(abi=abi, sha256=sha256)
        if expected is not None and self.identity != expected:
            raise ValueError("Android ABI 或程序摘要与存档不一致。")
        self.workers = workers
        self.handle = None
        self.connection = connect(serial, path, sha256)

    def __enter__(self):
        self.api = Stream(self.connection.__enter__())
        return self

    def __exit__(self, *args):
        self.close()
        self.connection.__exit__(*args)


def check(serial, workers):
    tasks = [(s, seat, deck, 0) for s in (31, 2602) for deck in range(6) for seat in (0, 1)]
    with AndroidBatch(serial, workers) as env:
        expected = env.api.reference(tasks)
        start = time.monotonic()
        initial = frames = env.reset(tasks)
        steps = 0
        while not frames["done"].all():
            if steps >= 600:
                raise RuntimeError("Android worker 未在 3000 刻内终局。")
            actions = np.full(frames.shape, -1, dtype="i4")
            actions[:, 0] = frames["guide"][:, 0]
            after = env.step(actions)
            ended = frames["done"][:, 0] > 0
            if not np.array_equal(after[ended], frames[ended]):
                raise RuntimeError("已结束的对局仍在变化。")
            frames = after
            steps += 1
        elapsed = time.monotonic() - start
        rows = result_rows(frames)
        if rows != expected or not np.array_equal(env.reset(tasks), initial):
            raise RuntimeError("Android 批量对局与单局结果不一致，或重置未复现。")
        print(f"Android classic {env.identity} | {len(rows)} games × 22 fields OK | "
              f"{steps} steps, {sum(r[1] for r in rows)/elapsed:.0f} ticks/s")
