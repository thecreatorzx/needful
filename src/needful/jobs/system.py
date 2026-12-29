"""Machine state checks for GPU jobs. Unknown means 'fine to run' (e.g. on the Linux dev box)."""

import ctypes
import subprocess
import sys
from contextlib import contextmanager


def on_battery() -> bool:
    if sys.platform != "win32":
        return False

    class PowerStatus(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_ubyte),
            ("BatteryFlag", ctypes.c_ubyte),
            ("BatteryLifePercent", ctypes.c_ubyte),
            ("SystemStatusFlag", ctypes.c_ubyte),
            ("BatteryLifeTime", ctypes.c_ulong),
            ("BatteryFullLifeTime", ctypes.c_ulong),
        ]

    s = PowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
        return False
    return s.ACLineStatus == 0  # 0 = unplugged, 1 = plugged in, 255 = unknown


def gpu_busy(threshold_pct: int = 60) -> bool:
    try:
        out = (
            subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            .stdout.strip()
            .splitlines()
        )
        return bool(out) and int(out[0].strip()) >= threshold_pct
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _cpu_times() -> tuple[int, int] | None:
    """(idle, total) cumulative CPU time, or None when the platform gives no answer."""
    if sys.platform == "win32":

        class FT(ctypes.Structure):
            _fields_ = [("lo", ctypes.c_ulong), ("hi", ctypes.c_ulong)]

        idle, kern, user = FT(), FT(), FT()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
            return None
        v = lambda f: (f.hi << 32) | f.lo  # noqa: E731
        return v(idle), v(kern) + v(user)  # kernel time already includes the idle time
    try:
        with open("/proc/stat", encoding="ascii") as f:
            n = [int(x) for x in f.readline().split()[1:]]
        return n[3] + (n[4] if len(n) > 4 else 0), sum(n[:8])
    except (OSError, ValueError, IndexError):
        return None


def cpu_percent(sample_seconds: float = 0.4, times=_cpu_times, sleep=None) -> int | None:
    """Share of the whole CPU in use over a short sample (0-100), or None when unknown. Used by the model benchmark's monitor."""
    import time

    a = times()
    (sleep or time.sleep)(sample_seconds)
    b = times()
    if not a or not b or b[1] <= a[1]:
        return None
    return round(100 * (1 - (b[0] - a[0]) / (b[1] - a[1])))


@contextmanager
def background_priority():
    """Runs the block at below-normal priority for THIS thread (Windows), then restores it: the thread may be a pooled web-server thread
    that serves the user's next click. Other platforms: no change."""
    if sys.platform != "win32":
        yield
        return
    k = ctypes.windll.kernel32
    h = k.GetCurrentThread()
    old = k.GetThreadPriority(h)
    ok = k.SetThreadPriority(h, -1)  # THREAD_PRIORITY_BELOW_NORMAL
    try:
        yield
    finally:
        if ok and old != 0x7FFFFFFF:  # 0x7FFFFFFF = THREAD_PRIORITY_ERROR_RETURN
            k.SetThreadPriority(h, old)
