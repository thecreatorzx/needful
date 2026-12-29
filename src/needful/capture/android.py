"""Phone side of the tracker: a field-NAME probe and the optional aw-sync command.

Privacy: the probe reports counts and field names only, never an app name, title or value.
"""

import logging
import os
import subprocess
from datetime import datetime, timedelta

from needful.capture import ingest

log = logging.getLogger("needful.android")


class Memo:
    """Wraps an ActivityWatch client for ONE check: the same buckets / events question is asked once, however many parts need it
    (Check system used to fetch the phone buckets three times, which cost most of its 44 seconds)."""

    def __init__(self, client):
        self._c, self._b, self._e = client, None, {}

    def buckets(self):
        if self._b is None:
            self._b = self._c.buckets()
        return self._b

    def events(self, bid, start, end):
        k = (bid, start, end)
        if k not in self._e:
            self._e[k] = self._c.events(bid, start, end)
        return self._e[k]


def probe(client, cfg: dict, now: datetime | None = None) -> dict:
    """What the synced phone buckets look like, so the field names in config can be fixed without guessing."""
    a = cfg.get("android") or {}
    ids = ingest.android_bucket_ids(client.buckets(), a)
    now = now or datetime.now()
    lo = now - timedelta(days=2)
    fields: set[str] = set()
    n, last = 0, None
    for bid in ids:
        for e in client.events(bid, lo, now + timedelta(hours=1)):
            n += 1
            fields |= {str(k) for k in (e.get("data") or {})}
            if e.get("timestamp") and (last is None or e["timestamp"] > last):
                last = e["timestamp"]
    # every bucket (type, event count, field NAMES only): shows whether any bucket carries a site/url. The laptop's own window and afk
    # buckets are skipped: they hold the most events, nothing about them is checked here, and they were most of this call's time.
    per_bucket = []
    all_b = client.buckets()
    for bid in sorted(all_b):
        meta = all_b[bid] if isinstance(all_b[bid], dict) else {}
        if bid not in ids and meta.get("type") in ("currentwindow", "afkstatus"):
            continue
        ev = client.events(bid, lo, now + timedelta(hours=1))
        names = sorted({str(k) for e in ev for k in (e.get("data") or {})})
        per_bucket.append((bid, str(meta.get("type") or "?"), len(ev), names))
    wanted = list(a.get("app_fields") or ["app"])
    usable = [f for f in wanted if f in fields]
    return {
        "buckets": len(ids),
        "events_2d": n,
        "fields": sorted(fields),
        "app_fields": wanted,
        "app_field_found": usable[0] if usable else None,
        "last_event": last,
        "per_bucket": per_bucket,
    }


def format_probe(p: dict) -> list[str]:
    if not p["buckets"]:
        return ["no phone buckets yet (is Syncthing synced and has aw-sync imported them?)"]
    lines = [
        f"phone buckets={p['buckets']} events_last_2_days={p['events_2d']} last_event={p['last_event']}",
        "event data field names: " + (", ".join(p["fields"]) or "(no events)"),
    ]
    for bid, typ, n, names in p.get("per_bucket", []):
        lines.append(f"  bucket {bid} type={typ} events_2d={n} fields={','.join(names) or '-'}")
    if p["events_2d"]:
        ok = p["app_field_found"]
        lines.append(
            f"app field in config={p['app_fields']} -> "
            + (f"using '{ok}'" if ok else "NONE of them exist: set android.app_fields to one of the names above")
        )
    return lines


def audit(client, cfg: dict, now: datetime | None = None) -> dict:
    """Says plainly which phone buckets are used, which are ignored, and what looks wrong. Counts and names only.
    Written after the laptop run of 12-06 where three silent assumptions each hid a problem: the web bucket was never read,
    the media bucket counted as app time, and scheme-less addresses were parsed to no site."""
    from needful.capture.aw_blocks import BROWSERS, domain_of

    a = cfg.get("android") or {}
    now = now or datetime.now()
    lo = now - timedelta(days=2)
    all_b = client.buckets()
    ids = ingest.android_bucket_ids(all_b, a)
    kind = lambda i: all_b[i].get("type") if isinstance(all_b[i], dict) else None  # noqa: E731
    fields = list(a.get("app_fields") or ["app"])
    roles, warn = [], []
    win_n = win_app = browser_n = web_n = web_site = 0
    web_first = None
    for bid in sorted(ids):
        typ = kind(bid) or "?"
        role = {"currentwindow": "app time", "web.tab.current": "site names"}.get(typ, "ignored")
        ev = client.events(bid, lo, now + timedelta(hours=1))
        roles.append((bid, typ, role, len(ev)))
        if role == "app time":
            for e in ev:
                d = e.get("data") or {}
                app = next((str(d[f]).lower() for f in fields if d.get(f)), "")
                win_n += 1
                win_app += bool(app)
                browser_n += app in BROWSERS
        elif role == "site names":
            for e in ev:
                web_n += 1
                web_site += domain_of(e.get("data") or {}) is not None
            made = all_b[bid].get("created") if isinstance(all_b[bid], dict) else None
            if made:  # the bucket's own creation time: no 60-day event pull
                web_first = min(filter(None, [web_first, str(made)]))
            else:
                old = client.events(bid, now - timedelta(days=60), now + timedelta(hours=1))
                web_first = min((e["timestamp"] for e in old if e.get("timestamp")), default=web_first)
        elif typ not in ("media.playback", "os.lockscreen.unlocks"):
            warn.append(("WARN", f"phone bucket {bid} has the unknown type {typ}: it is not used"))
    if ids and not any(r[2] == "app time" for r in roles):
        warn.append(("FAIL", "the phone has no currentwindow bucket: no phone time can be counted"))
    if win_n and not win_app:
        warn.append(("FAIL", f"none of the {win_n} phone window events has an app name (android.app_fields={fields})"))
    elif win_n and win_app < 0.5 * win_n:
        warn.append(("WARN", f"{win_n - win_app} of {win_n} phone window events have no app name and are skipped"))
    has_web = any(r[2] == "site names" for r in roles)
    if browser_n and not has_web:
        warn.append(
            (
                "WARN",
                "phone browser time has no site names: there is no web.tab.current bucket "
                "(ActivityWatch needs its Accessibility permission, and a supported browser)",
            )
        )
    elif browser_n and has_web and not web_n:
        warn.append(("WARN", "phone browser time has no site names: the web bucket has no events in the last 2 days"))
    if web_n and web_site < 0.5 * web_n:
        warn.append(
            (
                "WARN",
                f"{web_n - web_site} of {web_n} phone web events have no readable site (placeholder or empty address)",
            )
        )
    if web_first:
        warn.append(
            ("INFO", f"phone site names exist only since {web_first[:16]}: earlier phone browser time has no site")
        )
    return {"roles": roles, "warnings": warn}


def format_audit(a: dict) -> list[tuple[str, str]]:
    rows = [("INFO", f"phone bucket {bid} type={typ} -> {role} (events_2d={n})") for bid, typ, role, n in a["roles"]]
    return rows + a["warnings"]


def run_sync(cfg: dict, timeout: int = 180) -> str:
    """Runs android.sync_command if set. No shell. The exit code and the last lines of its output are logged."""
    cmd = (cfg.get("android") or {}).get("sync_command")
    if not cmd:
        return "skipped"
    if not isinstance(cmd, list) or not all(isinstance(x, str) for x in cmd):
        raise ValueError("android.sync_command must be a list of strings")
    env = None
    sync_dir = (cfg.get("android") or {}).get("sync_dir")  # aw-sync reads its folder from AW_SYNC_DIR
    if sync_dir:
        env = {**os.environ, "AW_SYNC_DIR": str(sync_dir)}
    r = subprocess.run(cmd, shell=False, timeout=timeout, capture_output=True, check=False, env=env)
    log.info("aw-sync exit=%d", r.returncode)
    # what aw-sync said (bucket and host names, counts): the report shows it, so a skipped or partial import is visible
    out = (getattr(r, "stdout", None) or b"") + b"\n" + (getattr(r, "stderr", None) or b"")
    tail = [ln.strip()[:160] for ln in out.decode("utf-8", "replace").splitlines() if ln.strip()][-15:]
    log.info("aw-sync output (last %d lines): %s", len(tail), " | ".join(tail) if tail else "(none)")
    if r.returncode != 0:
        raise RuntimeError(f"aw-sync exit {r.returncode}")
    return "ran"


SEEN = "aw_sync_seen_mtime"


def phone_files(cfg: dict) -> list:
    """The phone's .db files in the sync folder (not this laptop's own, which is rewritten all day)."""
    import platform
    from pathlib import Path

    root = (cfg.get("android") or {}).get("sync_dir")
    if not root or not Path(root).is_dir():
        return []
    files = [f for f in Path(root).rglob("*") if f.is_file() and f.suffix.lower() == ".db"]
    own = platform.node().lower()
    return [f for f in files if f.parent != Path(root) and f.parent.name.lower() != own] or files


def remember_seen(conn, cfg: dict, now) -> None:
    """After a successful import: note the newest phone-file time AS IT IS NOW. aw-sync itself opens (and so touches) that file,
    so comparing the file time with the job's start time would leave the 'phone file changed' warning on for ever."""
    files = phone_files(cfg)
    if files:
        conn.execute(
            "INSERT INTO sync_cursor(name, cursor, updated_at) VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET "
            "cursor=excluded.cursor, updated_at=excluded.updated_at",
            (SEEN, int(max(f.stat().st_mtime for f in files)), now.isoformat(timespec="seconds")),
        )
        conn.commit()
