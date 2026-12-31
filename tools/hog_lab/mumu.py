"""Opt-in lifecycle for the separate offline test player. Never install or replace apps."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import time

from hog_engine.android import adb, start_local_adb
from hog_engine.duel import check
from hog_engine.native_duel import connect

NAME = 'Hog26-Offline-15'
RENDER_NAME = 'Hog26-Render-15'
VMM = Path(os.environ.get('ProgramFiles', 'C:/Program Files'))/'MuMuVMMVbox/Hypervisor/MuMuVMMManage.exe'


def manager(*args):
    program = Path(os.environ.get('ProgramFiles', 'C:/Program Files'))/'Netease/MuMu/nx_main/MuMuManager.exe'
    try:
        result = subprocess.run([program, *args], capture_output=True, timeout=45, check=True,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        obj = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise RuntimeError('MuMu 管理器暂不可用。若正在更新，请等更新完成后重试。') from exc
    check(not (obj.get('error_code') or obj.get('errcode')),
          obj.get('error_msg') or obj.get('errmsg') or 'MuMu 操作失败')
    return obj


def player(index, *, rendered=False):
    vm = manager('info', '-v', index)
    name = RENDER_NAME if rendered else NAME
    check(vm.get('index') == index and vm.get('name') == name and vm.get('created_timestamp'),
          f'只允许使用专用的 {name} 实例')
    return vm


def show(index):
    player(index, rendered=True)
    manager('control', '-v', index, 'show_window')


def _vm_state(index):
    """The window can crash while its Android VM stays alive. Identify one boot."""
    name = 'MuMuPlayer-12.0-' + index
    try:
        result = subprocess.run([VMM, 'showvminfo', name, '--machinereadable'],
                                capture_output=True, timeout=6,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            # MuMu unregisters its VM after an ordinary shutdown.
            if b'VBOX_E_OBJECT_NOT_FOUND' in result.stderr:
                return (None, 'unregistered', None)
            return None
        fields = dict(line.split('=', 1) for line in result.stdout.decode(errors='replace').splitlines()
                      if '=' in line)
        if fields.get('name') == f'"{name}"':
            state = tuple(fields[key].strip('"') for key in ('UUID', 'VMState', 'VMStateChangeTime'))
            if all(state):
                return state
    except (KeyError, OSError, subprocess.SubprocessError):
        pass  # This optional query must never authorize cleanup on an unknown VM.


def _power_button(uuid):
    subprocess.run([VMM, 'controlvm', uuid, 'acpipowerbutton'], check=True, capture_output=True,
                   timeout=8, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def _release_crashed_boot(index, stamp, boot):
    """Only send a normal power-button event to our own unchanged, windowless boot."""
    current = _vm_state(index)
    if not boot or current != boot:
        return False
    vm = player(index, rendered=True)
    if vm['created_timestamp'] != stamp or vm['is_process_started'] or vm['is_android_started']:
        return False
    _power_button(boot[0])
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        time.sleep(.5)
        current = _vm_state(index)
        if current != boot:
            return bool(current and current[:2] == (boot[0], 'poweroff'))
    return False


def _launch(index, stamp, rendered, quiet, initial):
    """Watch for a new window while MuMu's synchronous launch RPC is pending."""
    hidden, pid = False, None
    try:
        if not quiet:
            manager('control', '-v', index, 'launch')
        else:
            with ThreadPoolExecutor(max_workers=1) as pool:
                launch = pool.submit(manager, 'control', '-v', index, 'launch')
                while not wait([launch], timeout=.25).done:
                    try:
                        vm = player(index, rendered=rendered)
                        if vm['created_timestamp'] != stamp:
                            break
                        if vm['is_process_started'] and vm.get('main_wnd') and vm.get('pid'):
                            pid = vm['pid']
                            manager('control', '-v', index, 'hide_window')
                            hidden = True
                            break
                    except RuntimeError:
                        # The manager can be busy until launch returns. The
                        # boot and connection checks also try to hide the window.
                        break
                launch.result()
    except RuntimeError as exc:
        # MuMu can report -502 even though this exact VM has already booted.
        # Never launch twice or adopt an unknown, pre-existing or replaced VM.
        cause = exc.__cause__
        late_reply = (isinstance(cause, subprocess.TimeoutExpired) or
                      isinstance(cause, subprocess.CalledProcessError) and cause.returncode % 2**32 == (-502) % 2**32)
        if not initial or not late_reply:
            raise
        vm = player(index, rendered=rendered)
        boot = _vm_state(index)
        if (vm['created_timestamp'] != stamp or not vm['is_process_started'] or not vm.get('pid')
                or (pid and pid != vm['pid']) or not boot or boot[1] != 'running'
                or initial[0] not in (None, boot[0]) or initial[2] == boot[2]):
            raise
        pid = vm['pid']
    return hidden, pid


@contextmanager
def offline(index, *, rendered=False, background=False):
    """Leave user-started instances alone. Hide new test windows as soon as MuMu exposes them."""
    check(index.isdecimal(), '需要单个 MuMu 实例编号')
    vm = player(index, rendered=rendered)
    stamp = vm['created_timestamp']
    launched, attached = False, False
    initial = boot = None
    hidden, pid = False, None
    quiet = background or not rendered
    missing = retries = 0
    try:
        if not vm['is_process_started']:
            if rendered and vm.get('android_version') == '12.0':
                initial = _vm_state(index)
                if initial and initial[1] not in ('unregistered', 'poweroff'):
                    raise RuntimeError('MuMu 窗口已关闭，后台实例仍在运行或挂起，请检查专用实例。')
            hidden, pid = _launch(index, stamp, rendered, quiet, initial)
            launched = True
        deadline = time.monotonic() + 120

        def hide_test_window(current):
            nonlocal hidden
            check(not pid or not current['is_process_started'] or current.get('pid') == pid, '专用实例进程已改变')
            if launched and quiet and not hidden and current.get('main_wnd'):
                manager('control', '-v', index, 'hide_window')
                hidden = True

        while not vm['is_android_started']:
            check(time.monotonic() < deadline, '等待离线实例启动超时')
            time.sleep(.2 if quiet and launched and not hidden else 1)
            vm = player(index, rendered=rendered)
            check(vm['created_timestamp'] == stamp, '专用实例已改变')
            if not vm['is_android_started'] and vm.get('launch_err_code'):
                reason = vm.get('launch_err_msg') or str(vm['launch_err_code'])
                if reason == 'VERR_NEM_MAP_PAGES_FAILED':
                    raise RuntimeError('MuMu 无法分配内存，请释放内存后重试。' + reason)
                raise RuntimeError(f'MuMu 启动失败。{reason}')
            hide_test_window(vm)
            if initial and not vm['is_android_started']:
                if vm['is_process_started']:
                    missing = 0
                    if not boot:
                        state = _vm_state(index)
                        if (state and state[1] == 'running' and initial[0] in (None, state[0])
                                and state[2] != initial[2]):
                            boot = state
                elif boot:
                    missing += 1
                    if missing >= 2:
                        # The manager's shutdown command needs the missing window.
                        launched = False
                        released = _release_crashed_boot(index, stamp, boot)
                        if not released or retries:
                            raise RuntimeError('MuMu 游戏窗口在启动时异常退出，请检查专用实例后重试。')
                        vm = player(index, rendered=True)
                        check(vm['created_timestamp'] == stamp and not vm['is_process_started']
                              and not vm['is_android_started'], '专用实例已改变')
                        hidden, pid = _launch(index, stamp, rendered, quiet, boot)
                        retries, boot, missing = 1, None, 0
                        launched = True
                        continue
        check(vm.get('adb_host_ip') == '127.0.0.1' and type(vm.get('adb_port')) is int, '需要本机 ADB')
        serial = '127.0.0.1:' + str(vm['adb_port'])
        def check_endpoint():
            current = player(index, rendered=rendered)
            check(current['created_timestamp'] == stamp and current['is_android_started']
                  and current.get('adb_host_ip') == '127.0.0.1' and current.get('adb_port') == vm['adb_port'],
                  '专用实例已改变')
            # Android can be ready before MuMu publishes its window handle.
            hide_test_window(current)

        # During a cold boot MuMu can briefly publish a transport and drop it
        # again. Probe Android read-only before starting offline setup. Never
        # retry a partially applied preflight or a game command here.
        ready = tried_start = False
        while True:
            check(time.monotonic() < deadline, '等待专用实例 ADB 上线超时')
            try:
                devices = adb(serial, 'devices').splitlines()
            except RuntimeError as exc:
                if tried_start or 'cannot connect to daemon at tcp:127.0.0.1:5037' not in str(exc):
                    raise
                check_endpoint()
                tried_start, ready = True, False
                start_local_adb()
                continue
            if serial + '\tdevice' in devices:
                if not launched:
                    break
                try:
                    complete = adb(serial, 'shell', 'getprop sys.boot_completed') == '1'
                except RuntimeError:
                    complete = False
                if complete and ready:
                    check_endpoint()
                    break
                ready = complete
                time.sleep(3 if ready else .6)
                continue
            ready = False
            check_endpoint()
            if serial + '\toffline' in devices:
                adb(serial, 'disconnect', serial)
            answer = adb(serial, 'connect', serial)
            attached |= answer == 'connected to ' + serial
            time.sleep(.6)
        context = connect(serial, rendered=True) if rendered else connect(serial)
        with context as connection:
            yield connection
    finally:
        try:
            if attached:
                adb(serial, 'disconnect', serial)
        finally:
            current = player(index, rendered=rendered) if launched else None
            if current and current['created_timestamp'] == stamp and (not pid or current.get('pid') == pid):
                manager('control', '-v', index, 'shutdown')
                if rendered:
                    # A reload can queue another open before shutdown finishes.
                    deadline = time.monotonic() + 40
                    while time.monotonic() < deadline:
                        vm = player(index, rendered=True)
                        if vm['created_timestamp'] != stamp or not vm['is_process_started']:
                            break
                        time.sleep(.5)
