"""Where does the chain phone data - Syncthing - laptop - cloud - phone break? One small check per link, each with a plain
state (ok / warn / bad / unknown), a sentence and what to do. Cheap (one local connect, a few file times),
cached for a minute, never raises. Shown on the laptop Status page, pushed to the phone inside snap-status, and logged as
`app.link name= state=` for anything not ok. Names and times only: no journal text, titles or URLs."""

from __future__ import annotations

import platform
import time
from datetime import datetime
from pathlib import Path

from . import claude_log

FRESH_MIN = 10  # the laptop syncs every ~2 minutes while the app runs: a successful sync older than this means it is not syncing
PHONE_FILE_HOURS = 36  # same threshold as the Status warning
_CACHE: dict = {"at": None, "st": None}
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


def _syncthing_up(url: str) -> bool | None:
    """True if anything listens at Syncthing's address (http or https, any reply): a TCP connect, nothing is sent."""
    import socket
    from urllib.parse import urlparse

    u = urlparse(url if "//" in url else "http://" + url)
    try:
        with socket.create_connection(
            (u.hostname or "127.0.0.1", u.port or (443 if u.scheme == "https" else 80)), timeout=2
        ):
            return True
    except OSError:
        return False


def _phone_newest(cfg: dict):
    a = cfg.get("android") or {}
    if not a.get("sync_dir"):
        return None
    root = Path(a["sync_dir"])
    if not root.is_dir():
        return "missing"
    own = platform.node().lower()
    files = [
        f
        for f in root.rglob("*.db")
        if f.is_file() and f.parent != root and f.relative_to(root).parts[0].lower() != own
    ]
    return max(files, key=lambda f: f.stat().st_mtime).stat().st_mtime if files else "none"


def collect(
    cfg: dict,
    conn,
    now: datetime | None = None,
    *,
    fresh: bool = False,
    snapshot: bool = False,
    syncthing=_syncthing_up,
) -> list[dict]:
    now = now or datetime.now()
    mono = time.monotonic()
    if not fresh and _CACHE["at"] is not None and mono - _CACHE["at"] < _TTL:
        st = _CACHE["st"]
    else:
        st = None
        a = cfg.get("android") or {}
        if a.get("sync_dir"):
            st = syncthing(a.get("syncthing_url") or "http://127.0.0.1:8384")
        _CACHE.update(at=mono, st=st)
    links: list[dict] = []
    # laptop - cloud: the last time its own sync with the cloud worked
    if (cfg.get("cloud") or {}).get("url"):
        j = conn.execute("SELECT last_success, last_error FROM job_state WHERE name='sync_cloud'").fetchone()
        ok_at = datetime.fromisoformat(j["last_success"]) if j and j["last_success"] else None
        age = (now - ok_at).total_seconds() / 60 if ok_at else None
        refused = conn.execute("SELECT value FROM app_kv WHERE name='last_push_refused'").fetchone()
        refused = [x for x in (refused["value"].split(",") if refused and refused["value"] else []) if x]
        if refused:
            links.append(
                _link(
                    "laptop_cloud",
                    "Laptop to cloud",
                    "warn",
                    f"the cloud refused: {', '.join(refused)[:80]} (the rest was sent)",
                    "Usually a record over the cloud's 64 KB limit; the next log has app.push_rejected with the reason.",
                )
            )
        elif (
            j and j["last_error"] and not snapshot
        ):  # in a snapshot this run's push has not happened yet: last_error is the PREVIOUS run's
            links.append(
                _link(
                    "laptop_cloud",
                    "Laptop to cloud",
                    "bad",
                    f"the last sync failed: {str(j['last_error'])[:90]}",
                    "The laptop is running but its sync with the cloud failed; see the log (app.job_failed, app.push_rejected).",
                )
            )
        elif age is None:
            links.append(_link("laptop_cloud", "Laptop to cloud", "unknown", "no cloud sync has run yet", ""))
        elif age > FRESH_MIN:
            links.append(
                _link(
                    "laptop_cloud",
                    "Laptop to cloud",
                    "warn",
                    f"last successful sync {_ago(age)}",
                    "Is the app running and the laptop awake?",
                )
            )
        else:
            links.append(_link("laptop_cloud", "Laptop to cloud", "ok", f"synced {_ago(age)}"))
    if "android" in cfg:
        if (cfg.get("android") or {}).get("sync_dir"):
            links.append(
                _link(
                    "syncthing_laptop",
                    "Syncthing on this laptop",
                    "ok" if st else "bad",
                    "running" if st else "not answering on this laptop",
                    "" if st else "Start Syncthing on the laptop (it is a separate program from Needful).",
                )
            )
            newest = _phone_newest(cfg)
            if newest in (None, "missing", "none"):
                links.append(
                    _link(
                        "phone_file",
                        "Phone data file",
                        "warn" if newest == "none" else "unknown",
                        "no phone file in the sync folder yet"
                        if newest == "none"
                        else "sync folder not set or missing",
                        "Finish the phone sync setup (docs/setup-guide.md section A).",
                    )
                )
            else:
                age_h = (now.timestamp() - newest) / 3600
                seen = conn.execute("SELECT cursor FROM sync_cursor WHERE name='aw_sync_seen_mtime'").fetchone()
                waiting = bool(seen) and int(newest) > seen["cursor"]
                last_day = conn.execute("SELECT MAX(date) AS d FROM tracker_block WHERE device='phone'").fetchone()["d"]
                tail = f"; phone data in Needful goes up to {last_day}" if last_day else ""
                if age_h > PHONE_FILE_HOURS:
                    links.append(
                        _link(
                            "phone_file",
                            "Phone data file",
                            "bad",
                            f"last changed {age_h:.0f} h ago{tail}",
                            "Phone not delivering: check Syncthing is running on the phone with Global Discovery and "
                            "Relaying on, and the ActivityWatch app is open.",
                        )
                    )
                elif waiting:
                    links.append(
                        _link(
                            "phone_file",
                            "Phone data file",
                            "warn",
                            f"new file arrived {_ago(age_h * 60)}, not imported yet{tail}",
                            "Press 'Sync now' on the phone's Status page, or 'Sync and check now' on the laptop's.",
                        )
                    )
                else:
                    links.append(_link("phone_file", "Phone data file", "ok", f"changed {_ago(age_h * 60)}{tail}"))
    return links


def where(links: list[dict]) -> str:
    """The first thing that is broken, in the order data travels (phone side last: it needs the laptop side to work)."""
    order = ["laptop_cloud", "syncthing_laptop", "phone_file"]
    bad = sorted(
        (l for l in links if l["state"] in ("bad", "warn")),
        key=lambda l: (l["state"] != "bad", order.index(l["id"]) if l["id"] in order else 9),
    )
    if not bad:
        return "All connections look fine."
    b = bad[0]
    return f"{b['name']}: {b['text']}." + (f" {b['fix']}" if b["fix"] else "")


def rows(links: list[dict]) -> list[tuple[str, str, str]]:
    """The same links as Status check rows (level, name, text)."""
    return [
        (STATE_TO_ROW[l["state"]], l["name"], l["text"] + (f". {l['fix']}" if l["fix"] and l["state"] != "ok" else ""))
        for l in links
    ]


def log_problems(links: list[dict]) -> None:
    for l in links:
        if l["state"] in ("bad", "warn"):
            claude_log.note("link", name=l["id"], state=l["state"])
