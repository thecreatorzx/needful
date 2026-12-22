"""Where does the chain phone - cloud - laptop - Tailscale - Syncthing - phone data break? One small check per link, each with a plain
state (ok / warn / bad / unknown), a sentence and what to do. Cheap (one `tailscale status`, one local HTTP call, a few file times),
cached for a minute, never raises. Shown on the laptop Status page, pushed to the phone inside snap-status, and logged as
`app.link name= state=` for anything not ok. Names and times only: no journal text, titles or URLs."""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import claude_log

FRESH_MIN = 10          # the laptop syncs every ~2 minutes while the app runs: a successful sync older than this means it is not syncing
PHONE_FILE_HOURS = 36   # same threshold as the Status warning
_CACHE: dict = {"at": 0.0, "tail": None, "st": None}
_TTL = 60.0

STATE_TO_ROW = {"ok": "PASS", "warn": "WARN", "bad": "FAIL", "unknown": "INFO"}


def _link(id_: str, name: str, state: str, text: str, fix: str = "") -> dict:
    return {"id": id_, "name": name, "state": state, "text": text, "fix": fix}


def _ago(minutes: float) -> str:
    if minutes < 90:
        return f"{int(minutes)} min ago"
    if minutes < 48 * 60:
        return f"{minutes / 60:.0f} h ago"
    return f"{minutes / 1440:.0f} days ago"


def _tailscale_json(run=subprocess.run) -> dict | None:
    exe = shutil.which("tailscale") or next((p for p in (r"C:\Program Files\Tailscale\tailscale.exe",) if Path(p).is_file()), None)
    if not exe:
        return None
    try:
        r = run([exe, "status", "--json"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=4)
        return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {"BackendState": "Unknown"}
    except Exception:  # noqa: BLE001  (timeout, bad json, not allowed to run)
        return {"BackendState": "Unknown"}


def _syncthing_up(url: str) -> bool | None:
    """True if anything listens at Syncthing's address (http or https, any reply): a TCP connect, nothing is sent."""
    import socket
    from urllib.parse import urlparse
    u = urlparse(url if "//" in url else "http://" + url)
    try:
        with socket.create_connection((u.hostname or "127.0.0.1", u.port or (443 if u.scheme == "https" else 80)), timeout=2):
            return True
    except OSError:
        return False


def _tailscale_links(ts: dict | None, now: datetime) -> list[dict]:
    if ts is None:
        return [_link("tailscale_laptop", "Tailscale on this laptop", "unknown", "the tailscale command was not found here",
                      "Install or start Tailscale on the laptop; Syncthing needs it to reach the phone.")]
    state = ts.get("BackendState")
    me = ts.get("Self") or {}
    if state == "Unknown":   # the command timed out or printed something unreadable: we do not know, which is not the same as "off"
        return [_link("tailscale_laptop", "Tailscale on this laptop", "unknown", "could not read its state", "Press Sync and check now again; if it stays, run `tailscale status` in PowerShell.")]
    if state != "Running":
        return [_link("tailscale_laptop", "Tailscale on this laptop", "bad", f"not running (state {state or 'unknown'})",
                      "Open Tailscale on the laptop and sign in / turn it on.")]
    out = [_link("tailscale_laptop", "Tailscale on this laptop", "ok" if me.get("Online", True) else "bad",
                 "connected" if me.get("Online", True) else "running but offline", "" if me.get("Online", True) else "Check the laptop's internet.")]
    phones = [p for p in (ts.get("Peer") or {}).values() if str(p.get("OS", "")).lower() == "android"]
    if not phones:
        out.append(_link("tailscale_phone", "Tailscale on the phone", "unknown", "no Android device on your tailnet",
                         "Install Tailscale on the phone and sign in with the same account."))
        return out
    on = [p for p in phones if p.get("Online")]
    if on:
        out.append(_link("tailscale_phone", "Tailscale on the phone", "ok", "ON (the laptop can see the phone)"))
    else:
        seen = max((str(p.get("LastSeen", "")) for p in phones), default="")
        when = ""
        try:
            when = f", last seen {_ago((now - datetime.fromisoformat(seen.replace('Z', '+00:00')).astimezone().replace(tzinfo=None)).total_seconds() / 60)}"
        except Exception:  # noqa: BLE001
            pass
        out.append(_link("tailscale_phone", "Tailscale on the phone", "bad", "OFF (the laptop cannot see the phone)" + when,
                         "Turn Tailscale ON on the phone: Syncthing only connects over it."))
    return out


def _phone_newest(cfg: dict):
    a = cfg.get("android") or {}
    if not a.get("sync_dir"):
        return None
    root = Path(a["sync_dir"])
    if not root.is_dir():
        return "missing"
    own = platform.node().lower()
    files = [f for f in root.rglob("*.db") if f.is_file() and f.parent != root and f.relative_to(root).parts[0].lower() != own]
    return max(files, key=lambda f: f.stat().st_mtime).stat().st_mtime if files else "none"


def collect(cfg: dict, conn, now: datetime | None = None, *, fresh: bool = False, snapshot: bool = False, run=subprocess.run, syncthing=_syncthing_up) -> list[dict]:
    now = now or datetime.now()
    mono = time.monotonic()
    if not fresh and _CACHE["tail"] is not None and mono - _CACHE["at"] < _TTL:
        ts, st = _CACHE["tail"], _CACHE["st"]
    else:
        ts, st = _tailscale_json(run), None
        a = cfg.get("android") or {}
        if a.get("sync_dir"):
            st = syncthing(a.get("syncthing_url") or "http://127.0.0.1:8384")
        _CACHE.update(at=mono, tail=ts, st=st)
    links: list[dict] = []
    # laptop - cloud: the last time its own sync with the cloud worked
    if (cfg.get("cloud") or {}).get("url"):
        j = conn.execute("SELECT last_success, last_error FROM job_state WHERE name='sync_cloud'").fetchone()
        ok_at = datetime.fromisoformat(j["last_success"]) if j and j["last_success"] else None
        age = (now - ok_at).total_seconds() / 60 if ok_at else None
        refused = conn.execute("SELECT value FROM app_kv WHERE name='last_push_refused'").fetchone()
        refused = [x for x in (refused["value"].split(",") if refused and refused["value"] else []) if x]
        if refused:
            links.append(_link("laptop_cloud", "Laptop to cloud", "warn", f"the cloud refused: {', '.join(refused)[:80]} (the rest was sent)",
                               "Usually a record over the cloud's 64 KB limit; the next log has app.push_rejected with the reason."))
        elif j and j["last_error"] and not snapshot:   # in a snapshot this run's push has not happened yet: last_error is the PREVIOUS run's
            links.append(_link("laptop_cloud", "Laptop to cloud", "bad", f"the last sync failed: {str(j['last_error'])[:90]}",
                               "The laptop is running but its sync with the cloud failed; see the log (app.job_failed, app.push_rejected)."))
        elif age is None:
            links.append(_link("laptop_cloud", "Laptop to cloud", "unknown", "no cloud sync has run yet", ""))
        elif age > FRESH_MIN:
            links.append(_link("laptop_cloud", "Laptop to cloud", "warn", f"last successful sync {_ago(age)}", "Is the app running and the laptop awake?"))
        else:
            links.append(_link("laptop_cloud", "Laptop to cloud", "ok", f"synced {_ago(age)}"))
    if "android" in cfg:
        links += _tailscale_links(ts, now)
        if (cfg.get("android") or {}).get("sync_dir"):
            links.append(_link("syncthing_laptop", "Syncthing on this laptop", "ok" if st else "bad",
                               "running" if st else "not answering on this laptop",
                               "" if st else "Start Syncthing on the laptop (it is a separate program from Needful)."))
            newest = _phone_newest(cfg)
            if newest in (None, "missing", "none"):
                links.append(_link("phone_file", "Phone data file", "warn" if newest == "none" else "unknown",
                                   "no phone file in the sync folder yet" if newest == "none" else "sync folder not set or missing",
                                   "Finish the phone sync setup (docs/setup-guide.md section A)."))
            else:
                age_h = (now.timestamp() - newest) / 3600
                seen = conn.execute("SELECT cursor FROM sync_cursor WHERE name='aw_sync_seen_mtime'").fetchone()
                waiting = bool(seen) and int(newest) > seen["cursor"]
                last_day = conn.execute("SELECT MAX(date) AS d FROM tracker_block WHERE device='phone'").fetchone()["d"]
                tail = f"; phone data in Needful goes up to {last_day}" if last_day else ""
                if age_h > PHONE_FILE_HOURS:
                    links.append(_link("phone_file", "Phone data file", "bad", f"last changed {age_h:.0f} h ago{tail}",
                                       "Phone not delivering: check Tailscale is ON on the phone, Syncthing is running there, "
                                       "and the ActivityWatch app is open."))
                elif waiting:
                    links.append(_link("phone_file", "Phone data file", "warn", f"new file arrived {_ago(age_h * 60)}, not imported yet{tail}",
                                       "Press 'Sync now' on the phone's Status page, or 'Sync and check now' on the laptop's."))
                else:
                    links.append(_link("phone_file", "Phone data file", "ok", f"changed {_ago(age_h * 60)}{tail}"))
    return links


def where(links: list[dict]) -> str:
    """The first thing that is broken, in the order data travels (phone side last: it needs the laptop side to work)."""
    order = ["laptop_cloud", "tailscale_laptop", "tailscale_phone", "syncthing_laptop", "phone_file"]
    bad = sorted((l for l in links if l["state"] in ("bad", "warn")), key=lambda l: (l["state"] != "bad", order.index(l["id"]) if l["id"] in order else 9))
    if not bad:
        return "All connections look fine."
    b = bad[0]
    return f"{b['name']}: {b['text']}." + (f" {b['fix']}" if b["fix"] else "")


def rows(links: list[dict]) -> list[tuple[str, str, str]]:
    """The same links as Status check rows (level, name, text)."""
    return [(STATE_TO_ROW[l["state"]], l["name"], l["text"] + (f". {l['fix']}" if l["fix"] and l["state"] != "ok" else "")) for l in links]


def log_problems(links: list[dict]) -> None:
    for l in links:
        if l["state"] in ("bad", "warn"):
            claude_log.note("link", name=l["id"], state=l["state"])
