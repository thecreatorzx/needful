"""System check shared by the /status page ("Check system" button) and scripts/smoke.py.

Rows are (level, name, detail), level PASS / FAIL / INFO. Privacy rule (the output is pasted into chat):
counts, durations, error TYPES and field names only. Never journal text, titles, URLs or exception messages.
It never makes a model call: Ollama is only asked what is loaded (/api/ps).
"""

import json
import re
import time
import urllib.request
from datetime import datetime

from needful import claude_log, connections, db, logs
from needful.capture import android
from needful.capture.aw_client import AWClient

Row = tuple[str, str, str]
GPU_RE = re.compile(r"model on gpu=(\d+%|unknown)")


def _get(url: str, timeout: int = 3):
    with urllib.request.urlopen(url, timeout=timeout) as r:  # localhost services only (config urls)
        return json.loads(r.read())


def _jobs(conn, now: datetime) -> list[Row]:
    rows = []
    for r in conn.execute(
        "SELECT name, last_attempt, last_success, last_error, max_age_minutes FROM job_state ORDER BY name"
    ):
        try:
            rows.append(_job_row(r, now))
        except Exception as e:  # noqa: BLE001 - one odd row must not break the whole check
            rows.append(("FAIL", f"job {r['name']}", f"unreadable state ({type(e).__name__})"))
    return rows or [("INFO", "jobs", "no job has run yet")]


def _job_row(r, now: datetime) -> Row:
    err = logs.safe_err(r["last_error"])
    if err:
        return ("FAIL", f"job {r['name']}", f"last error: {err}")
    if not r["last_success"]:
        return ("INFO", f"job {r['name']}", "never succeeded yet")
    age = (now - datetime.fromisoformat(r["last_success"])).total_seconds() / 60
    late = r["max_age_minutes"] and age > 4 * r["max_age_minutes"]
    return ("FAIL" if late else "PASS", f"job {r['name']}", f"last success {age:.0f} min ago")


def _ollama(cfg: dict, log_text: str) -> list[Row]:
    o = cfg["ollama"]
    try:
        n = len(_get(f"{o['url']}/api/tags").get("models", []))
    except Exception as e:  # noqa: BLE001
        return [("FAIL", "ollama", f"not reachable ({type(e).__name__}); start Ollama")]
    rows = [("PASS", "ollama", f"reachable, {n} models installed")]
    share = None
    try:
        for m in _get(f"{o['url']}/api/ps").get("models", []):
            if o["model"] in {m.get("name"), m.get("model")} or f"{o['model']}:latest" in {
                m.get("name"),
                m.get("model"),
            }:
                share = f"{round(100 * m['size_vram'] / m['size'])}%"
    except Exception:  # noqa: BLE001
        pass
    last = GPU_RE.findall(log_text)
    rows.append(
        (
            "INFO",
            "model on gpu",
            f"now={share or 'not loaded'} last_logged={last[-1] if last else 'none yet'} "
            f"num_ctx={o.get('num_ctx')} num_thread={o.get('num_thread') or 'default'}",
        )
    )
    return rows


def _sync_folder(cfg: dict, conn) -> list[Row]:
    """Is the phone's file where aw-sync looks, and has aw-sync run since it changed? Counts and times only."""
    from pathlib import Path

    a = cfg.get("android") or {}
    pre: list[Row] = []
    cmd = a.get("sync_command")
    if isinstance(cmd, list) and cmd and not Path(cmd[0]).is_file():
        pre.append(
            (
                "FAIL",
                "aw-sync program",
                "not found at the path in android.sync_command (config.yaml): the phone "
                "data can never be imported until that path is right",
            )
        )
    if not a.get("sync_dir"):
        return pre
    root = Path(a["sync_dir"])
    if not root.is_dir():
        return pre + [
            ("FAIL", "phone sync folder", "not found (android.sync_dir in config.yaml); copy the phone's folder there")
        ]
    import platform

    files = [f for f in root.rglob("*") if f.is_file() and f.suffix.lower() == ".db"]
    if not files:
        return pre + [
            ("FAIL", "phone sync folder", "no .db file found inside it: copy the phone's ActivityWatch data there")
        ]
    own = platform.node().lower()
    # The laptop's own ActivityWatch file is rewritten all day: it must not make an old phone file look fresh.
    phone_files = [
        f for f in files if f.parent != root and f.relative_to(root).parts[0].lower() != own
    ] or files  # <folder>/<device>/<id>/x.db
    newest = max(phone_files, key=lambda f: f.stat().st_mtime)
    when = datetime.fromtimestamp(newest.stat().st_mtime)
    rows = pre + [
        (
            "INFO",
            "phone sync folder",
            f"{len(files)} .db file(s), newest phone file changed {when:%Y-%m-%d %H:%M}, "
            f"{sum(f.stat().st_size for f in files) / 1e6:.1f} MB",
        )
    ]
    for f in sorted(files, key=lambda f: -f.stat().st_mtime)[
        :6
    ]:  # where each file sits (names only): aw-sync reads <folder>/<device>/<file>.db
        rows.append(
            (
                "INFO",
                "phone sync folder",
                f"{f.relative_to(root)}  changed {datetime.fromtimestamp(f.stat().st_mtime):%Y-%m-%d %H:%M}",
            )
        )
    age_h = (datetime.now() - when).total_seconds() / 3600
    if age_h > 36:  # with automatic phone sync running, the file changes daily: a long silence means the sync stopped
        rows.append(
            (
                "WARN",
                "phone sync folder",
                f"the newest phone file changed {age_h:.0f} hours ago: the phone may have "
                "stopped syncing (is Syncthing running on both devices with Global Discovery and Relaying on, and the ActivityWatch app on the phone?)",
            )
        )
    for f in files:  # a -wal/-shm left from the OLD file is replayed over the new one: stale data or a corrupt read
        for suf in ("-wal", "-shm"):
            side = f.with_name(f.name + suf)
            if side.is_file() and side.stat().st_mtime < f.stat().st_mtime - 2:
                rows.append(
                    (
                        "WARN",
                        "phone sync folder",
                        f"{side.relative_to(root)} is older than {f.name}: it belongs to the "
                        "previous file. Delete it (or copy the matching new one) before syncing",
                    )
                )
    if any(f.parent == root for f in files):
        rows.append(
            (
                "WARN",
                "phone sync folder",
                "a .db file sits directly in the sync folder: aw-sync only reads files inside a "
                "device folder. Put it in the phone's folder, next to where the old file was",
            )
        )
    if not any(f.parent != root and f.parent.name.lower() != own for f in files):
        rows.append(
            (
                "WARN",
                "phone sync folder",
                "no .db file in a folder other than this laptop's own: the phone's data is not there",
            )
        )
    last = conn.execute("SELECT last_success FROM job_state WHERE name='aw_sync'").fetchone()
    done = datetime.fromisoformat(last["last_success"]) if last and last["last_success"] else None
    seen = conn.execute("SELECT cursor FROM sync_cursor WHERE name=?", ("aw_sync_seen_mtime",)).fetchone()
    if done is None:
        stale = True
    elif seen:  # the file time noted right after the last import: only a LATER change means new phone data
        stale = int(newest.stat().st_mtime) > seen["cursor"]
    else:
        stale = when > done
    if stale:
        rows.append(
            (
                "WARN",
                "phone sync folder",
                "the phone file changed after the last aw-sync run, so ActivityWatch "
                "does not have it yet: press 'Sync and check now' (or 'Sync now' on the phone)",
            )
        )
    return rows


def _activitywatch(cfg: dict, conn, now: datetime) -> list[Row]:
    aw = cfg.get("activitywatch", {})
    if not aw.get("enabled"):
        return [("INFO", "activitywatch", "disabled in config (activitywatch.enabled)")]
    try:
        client = android.Memo(AWClient(aw["url"]))  # one fetch per bucket for the whole check
        b = client.buckets()
    except Exception as e:  # noqa: BLE001
        return [("FAIL", "activitywatch", f"not reachable ({type(e).__name__}); is ActivityWatch running?")]
    rows = [("PASS", "activitywatch", f"reachable, {len(b)} buckets")]
    try:
        p = android.probe(client, cfg, now)
        rows.append(("PASS" if p["buckets"] else "INFO", "phone buckets", android.format_probe(p)[0]))
        rows += [("INFO", "phone probe", x) for x in android.format_probe(p)[1:]] if p["buckets"] else []
        if p["buckets"] and p["events_2d"] and not p["app_field_found"]:
            rows.append(("FAIL", "phone app field", "none of android.app_fields exist (see field names above)"))
        if p["buckets"]:
            rows += [
                (lvl, "phone data check", txt) for lvl, txt in android.format_audit(android.audit(client, cfg, now))
            ]
    except Exception as e:  # noqa: BLE001
        rows.append(("FAIL", "phone probe", f"failed ({type(e).__name__})"))
    rows += _sync_folder(cfg, conn)
    last = conn.execute("SELECT MAX(date), COUNT(*) FROM tracker_block WHERE device='phone'").fetchone()
    rows.append(("INFO", "phone data in db", f"blocks={last[1]} last_day={last[0] or 'none'}"))
    return rows


def _learn_feed(s, conn) -> list[Row]:
    """Counts only: whether Learn can read feeds yet, and how the last reads went (never titles or addresses)."""
    from needful.content import ingest

    fc = s.cfg.get("fetch") or {}
    feeds = ingest.load_feeds(s.root / fc.get("feeds_file", "feeds.yaml"))
    on = sum(1 for f in feeds if f.get("enabled"))
    has = bool((fc.get("contact") or "").strip())
    if not has or not on:
        why = [
            x
            for x, bad in (
                ("a personal contact (fetch.contact in config.local.yaml)", not has),
                ("a feed switched on in feeds.yaml", not on),
            )
            if bad
        ]
        return [("INFO", "learn feed", f"off: needs {' and '.join(why)}")]
    items = conn.execute("SELECT COUNT(*) FROM item WHERE status='new'").fetchone()[0]
    bad = conn.execute("SELECT COUNT(*) FROM source WHERE robots_ok=0").fetchone()[0]
    rows = [("INFO", "learn feed", f"{on} feed(s) on, {items} unread item(s)")]
    if bad:
        rows.append(("WARN", "learn feed", f"{bad} source(s) blocked by robots.txt or unreachable on the last read"))
    return rows


def _library(s, conn) -> list[Row]:
    """Counts only: whether the cloud library can be downloaded, and what has arrived (no network call here)."""
    from needful.content import cloud as ccloud

    url = (s.cfg.get("cloud") or {}).get("url")
    if not url or not ccloud.token(s.root):
        why = [
            x
            for x, bad in (
                ("cloud.url in config.local.yaml", not url),
                ("NEEDFUL_CLOUD_TOKEN in .env", not ccloud.token(s.root)),
            )
            if bad
        ]
        return [("INFO", "learn library", f"off: needs {' and '.join(why)}")]
    if not ccloud.valid_url(url):
        return [("FAIL", "learn library", "cloud.url must be an https address")]
    n = conn.execute("SELECT COUNT(*) FROM item WHERE type='digest'").fetchone()[0]
    cur = conn.execute("SELECT cursor, updated_at FROM sync_cursor WHERE name='library'").fetchone()
    last = f", last download {cur['updated_at'][:16].replace('T', ' ')}" if cur else ", nothing downloaded yet"
    v2 = conn.execute("SELECT COUNT(*) FROM item_trust WHERE json_extract(signals, '$.v') >= 2").fetchone()[0]
    with_claims, claims = conn.execute("SELECT COUNT(DISTINCT item_id), COUNT(*) FROM item_claim").fetchone()
    by = {r[0]: r[1] for r in conn.execute("SELECT status, COUNT(*) FROM item_claim GROUP BY status")}
    done = (
        ", ".join(
            f"{k} {by[k]}"
            for k in (
                "confirmed",
                "not_found",
                "inconclusive",
                "link_not_on_page",
                "also_reported",
                "unreachable",
                "unreadable",
            )
            if by.get(k)
        )
        or "none checked yet"
    )
    contact = bool(((s.cfg.get("fetch") or {}).get("contact") or "").strip())
    note = "" if contact else "; cited links are not read until fetch.contact is set in config.local.yaml"
    return [
        (
            "INFO",
            "learn library",
            f"{n} digest item(s) on this laptop{last}; {v2} with versioned checks, {with_claims} with claims ({claims} claims: {done}){note}",
        )
    ]


def _phone_sync(s, conn) -> list[Row]:
    """Counts only: whether the phone app can talk to this laptop through the cloud, and what has been done (no network call)."""
    from needful.content import cloud as ccloud

    url = (s.cfg.get("cloud") or {}).get("url")
    miss = [
        x
        for x, bad in (
            ("cloud.url in config.local.yaml", not url),
            ("NEEDFUL_CLOUD_TOKEN in .env", not ccloud.token(s.root)),
            ("NEEDFUL_SYNC_PASSPHRASE in .env", not ccloud.token(s.root, "NEEDFUL_SYNC_PASSPHRASE")),
        )
        if bad
    ]
    if miss:
        return [("INFO", "phone sync", f"off: needs {', '.join(miss)}")]
    if not ccloud.valid_url(url):
        return [("FAIL", "phone sync", "cloud.url must be an https address")]
    cmds = {r[0]: r[1] for r in conn.execute("SELECT status, COUNT(*) FROM command_log GROUP BY status")}
    snaps = conn.execute("SELECT COUNT(*), MAX(at) FROM snapshot_state").fetchone()
    job = conn.execute("SELECT last_success, last_error FROM job_state WHERE name='sync_cloud'").fetchone()
    err = f", last error: {job['last_error']}" if job and job["last_error"] else ""
    last = (
        f", last sync {job['last_success'][:16].replace('T', ' ')}"
        if job and job["last_success"]
        else ", has not synced yet"
    )
    done = ", ".join(f"{n} {k}" for k, n in sorted(cmds.items())) or "no commands yet"
    return [
        (
            "WARN" if err else "INFO",
            "phone sync",
            f"{snaps[0]} snapshot(s) sent; commands from the phone: {done}{last}{err}",
        )
    ]


def log_problems(rows) -> None:
    """One log line per FAIL or WARN row (its name only), so a count of problems always says which."""
    for level, name, _ in rows:
        if level in ("FAIL", "WARN"):
            slug = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")[:30] or "row"
            claude_log.note("status_row", level=level.lower(), name=slug if slug[0].isalpha() else "r_" + slug)


def run_checks(s, conn, now: datetime | None = None, progress=None) -> list[Row]:
    now = now or datetime.now()
    say = progress or (lambda line: None)
    rows: list[Row] = []
    took: dict[str, float] = {}  # seconds per step, logged as one line so a slow check can be traced to its step
    mark = [time.perf_counter()]

    def lap(name: str) -> None:
        t = time.perf_counter()
        took[name] = round(t - mark[0], 2)
        mark[0] = t

    say("Checking the database")
    try:
        rows.append(
            (
                "PASS",
                "database",
                f"{len(db.tables(conn))} tables, "
                f"{conn.execute('SELECT COUNT(*) FROM journal').fetchone()[0]} journals saved",
            )
        )
    except Exception as e:  # noqa: BLE001
        rows.append(("FAIL", "database", f"error ({type(e).__name__})"))
        return rows
    lap("db")
    say("Checking background jobs")
    rows += _jobs(conn, now)
    lap("jobs")
    say("Checking the log file")
    log = s.root / "data" / "logs" / "needful.log"
    try:
        text = log.read_text(encoding="utf-8", errors="replace")[-200_000:] if log.exists() else ""
        with open(log, "a", encoding="utf-8"):  # append mode: proves it is writable, writes nothing
            pass
        rows.append(("PASS", "log file", f"writable, {log.stat().st_size // 1024} KB"))
    except OSError as e:
        text = ""
        rows.append(("FAIL", "log file", f"not writable ({type(e).__name__})"))
    lap("log")
    say("Checking Ollama (the local model)")
    rows += _ollama(s.cfg, text)
    lap("ollama")
    say("Checking ActivityWatch and the phone data (reading bucket names and counts)")
    rows += _activitywatch(s.cfg, conn, now)
    lap("aw")
    say("Checking the Learn feed")
    rows += _learn_feed(s, conn)
    rows += _library(s, conn)
    lap("learn")
    rows += _phone_sync(s, conn)
    lap("phone")
    links = connections.collect(s.cfg, conn, now, fresh=True)  # the chain: laptop-cloud, Syncthing, phone file
    rows += connections.rows(links)
    connections.log_problems(links)
    lap("links")
    claude_log.note("status_steps", **took)
    return rows


def summary(rows: list[Row]) -> str:
    bad = sum(1 for r in rows if r[0] == "FAIL")
    return f"{bad} problem{'s' if bad != 1 else ''}" if bad else "all checks passed"
