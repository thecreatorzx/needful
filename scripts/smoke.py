"""One smoke check for the whole app. Run from the project folder:  uv run python scripts\\smoke.py
Starts Needful if it is not already running, waits up to 60 s for /health, loads the main pages, then runs the same
checks as the /status page's "Check system" button. Writes data/smoke_report.txt. Counts, durations, error types
and field names only: never journal text, titles or URLs (the output is pasted into chat). No model call.
"""

import os
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

from needful import config, db, status

PAGES = ["journal", "timeline", "week", "status", "static/offline.html", "static/manifest.webmanifest", "sw.js"]


def _code(url: str, timeout: int = 10):
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": "needful-smoke"}), timeout=timeout
        ) as r:
            return r.status
    except Exception as e:  # noqa: BLE001 - the type only
        return type(e).__name__


def _wait(base: str, secs: int = 60) -> bool:
    end = time.time() + secs
    while time.time() < end:
        if _code(f"{base}/health", 3) == 200:
            return True
        time.sleep(2)
    return False


def _lan_exposed(port: int) -> bool:
    """True if the server answers on this machine's non-loopback address: the page has no login, it must not."""
    try:
        ip = socket.gethostbyname(socket.gethostname())
    except OSError:
        return False
    if ip.startswith("127."):
        return False
    try:
        with socket.create_connection((ip, port), timeout=2):
            return True
    except OSError:
        return False


def build(s, conn, base: str, started: bool, up: bool, now: datetime | None = None) -> list[str]:
    now = now or datetime.now()
    out = [f"=== needful smoke {now:%Y-%m-%d %H:%M} ==="]
    out.append(f"{'PASS' if up else 'FAIL':<5} app_health{' (started by this script)' if started else ''}")
    if up:
        port = s.cfg["server"]["port"]
        out.append(f"{'FAIL' if _lan_exposed(port) else 'PASS':<5} binds_127.0.0.1_only")
        for p in PAGES:
            c = _code(f"{base}/{p}")
            out.append(f"{'PASS' if c == 200 else 'FAIL':<5} page /{p}  http={c}")
    out += [f"{lv:<5} {name}: {detail}" for lv, name, detail in status.run_checks(s, conn, now)]
    out.append("=== end ===")
    return out


def main() -> int:
    s = config.load()
    base = f"http://127.0.0.1:{s.cfg['server']['port']}"
    proc = None
    up = _code(f"{base}/health", 3) == 200
    started = False
    if not up:
        print("[smoke] app not running, starting it (can take a minute)")
        proc = subprocess.Popen(
            [sys.executable, "-c", "from needful.api.main import run; run()"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={**os.environ, "NEEDFUL_NO_JOBS": "1"},
        )  # no labelling or sync from a check
        started = True
        up = _wait(base)
    s.db_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        conn = db.connect(s.db_path)
        lines = build(s, conn, base, started, up)
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
    text = "\n".join(lines)
    path = s.root / "data" / "smoke_report.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(text, f"\nsaved: {path}", sep="\n")
    return 1 if any(x.startswith("FAIL") for x in lines) else 0


if __name__ == "__main__":
    sys.exit(main())
