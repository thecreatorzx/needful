"""Machine state checks for GPU jobs. Unknown means 'fine to run' (e.g. on the Linux dev box)."""
import ctypes
import subprocess
import sys


def on_battery() -> bool:
    if sys.platform != "win32":
        return False

    class PowerStatus(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    s = PowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
        return False
    return s.ACLineStatus == 0  # 0 = unplugged, 1 = plugged in, 255 = unknown


def gpu_busy(threshold_pct: int = 60) -> bool:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
        return bool(out) and int(out[0].strip()) >= threshold_pct
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
