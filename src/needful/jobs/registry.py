"""The jobs the app knows about. Later milestones append to this list (ingest, feeds, tagging...)."""

from datetime import datetime, time, timedelta

from needful.capture import android, categorize, ingest
from needful.capture.aw_client import AWClient
from needful.content import claims as cclaims, cloud as ccloud, fetch as cfetch, ingest as cingest, library as clibrary
from needful.jobs.runner import Job
from needful.journal import fuse, store
from needful import blocklist, claude_log
from needful.sync import worker as sync_worker
from needful.needs import calc


INGEST_VERSION = "3"  # bump when the tracker ingest or fusion rules change: the app then rebuilds the last 14 days once


def _fuse_recent(ctx: dict) -> None:
    today = store.journal_day(ctx["now"], ctx["hour"])
    days = {today - timedelta(days=b) for b in range(3)} | set(
        ctx.get("days_read") or []
    )  # the last three days, and any day just read
    for day in sorted(days):
        fuse.fuse_day(ctx["conn"], day, ctx["cfg"], ctx["hour"])


def _rules(ctx: dict) -> list:
    return categorize.load_rules(ctx["root"] / "category_rules.yaml", ctx["areas"]) + categorize.load_rules(
        ctx["root"] / "android_rules.yaml", ctx["areas"]
    )  # phone package names


def _ingest_tracker(ctx: dict) -> None:
    aw = ctx["cfg"].get("activitywatch", {})
    if not aw.get("enabled"):  # off until ActivityWatch is installed on the personal laptop
        return
    client = ctx.get("aw") or AWClient(aw["url"])
    today = store.journal_day(ctx["now"], ctx["hour"])
    rules = _rules(ctx)
    blocklist.configure(ctx["cfg"])
    hidden = blocklist.redact_existing(ctx["conn"])  # names stored before the check existed are hidden once
    if hidden:
        claude_log.note("sites_hidden", domains=hidden)
    window = ctx.get("reingest_days", 14)
    days = [today - timedelta(days=b) for b in range(window)]
    todo = [d for d in days if _needs_read(ctx, d)]
    extra = int(
        (ctx["cfg"].get("tracker") or {}).get("extra_days", 1)
    )  # the newest already-settled day(s) are read once more every run:
    late, marks = _late_phone_days(ctx, days)  # phone data that arrived for a day already settled: read that day again
    todo = sorted(
        set(todo) | set([d for d in days if d not in todo][:extra]) | set(late), reverse=True
    )  # (and the newest settled day always)
    for i, day in enumerate(todo, 1):  # only days not read yet, or not settled yet; a settled day is never read again
        ctx.get("progress", lambda line: None)(f"Reading ActivityWatch: {day} ({i} of {len(todo)})")
        ingest.ingest_day(ctx["conn"], client, day, ctx["cfg"], rules, ctx["hour"])
        _mark_read(ctx, day)
    _save_phone_marks(
        ctx, marks
    )  # only now: a failed read leaves the old marker, so the next run still sees the late data
    ctx["days_read"] = todo
    claude_log.note("tracker_read", days=len(todo), window=window, extra=extra)


def _save_phone_marks(ctx: dict, marks: list) -> None:
    for name, value in marks:
        ctx["conn"].execute(
            "INSERT INTO app_kv(name, value, at) VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value, at=excluded.at",
            (name, value, ctx["now"].isoformat(timespec="seconds")),
        )
    ctx["conn"].commit()


def _late_phone_days(ctx: dict, days: list) -> tuple[list, list]:
    """Days (inside the window) that a NEW phone file may cover, however old the day is. The signal is the modification time of each
    phone file in the Syncthing folder (<sync_dir>/<device>/<id>/x.db; the laptop's own device folder is skipped, it changes all day):
    when it moves forward, every day from its old time to the new one is read again even if it was settled. (ActivityWatch's bucket
    `last_updated` was tried first and moves on every aw-sync import, so it fired with no new data.) Markers are returned, not saved:
    the caller saves them after the days were read."""
    import platform
    from pathlib import Path

    root = (ctx["cfg"].get("android") or {}).get("sync_dir")
    if not root or not Path(root).is_dir():
        return [], []
    own, conn = platform.node().lower(), ctx["conn"]
    late, marks, files = set(), [], 0
    for f in sorted(Path(root).rglob("*.db")):
        rel = f.relative_to(root)
        if len(rel.parts) < 2 or rel.parts[0].lower() == own:
            continue
        files += 1
        cur, name = datetime.fromtimestamp(f.stat().st_mtime), f"phone_file:{rel.as_posix()}"[:120]
        row = conn.execute("SELECT value FROM app_kv WHERE name=?", (name,)).fetchone()
        marks.append((name, cur.isoformat(timespec="seconds")))
        if row and cur > datetime.fromisoformat(row["value"]):
            lo, hi = (
                store.journal_day(datetime.fromisoformat(row["value"]), ctx["hour"]),
                store.journal_day(cur, ctx["hour"]),
            )
            late |= {d for d in days if lo <= d <= hi}
    claude_log.note("phone_late", days=len(late), files=files)
    return sorted(late), marks


def _needs_read(ctx: dict, day) -> bool:
    """A day is settled once it was read at least `tracker.settle_hours` (default 24) after it ended: by then the phone's late
    Syncthing files for that day have arrived. Until then it is read again; the version stamp rereads everything once."""
    r = (
        ctx["conn"]
        .execute("SELECT read_at, ingest_version FROM tracker_day_read WHERE date=?", (day.isoformat(),))
        .fetchone()
    )
    if r is None or r["ingest_version"] != INGEST_VERSION:
        return True
    settle = float((ctx["cfg"].get("tracker") or {}).get("settle_hours", 24))
    day_end = datetime.combine(day + timedelta(days=1), time(ctx["hour"]))
    return datetime.fromisoformat(r["read_at"]) < day_end + timedelta(hours=settle)


def _mark_read(ctx: dict, day) -> None:
    ctx["conn"].execute(
        "INSERT INTO tracker_day_read(date, read_at, ingest_version) VALUES (?,?,?) ON CONFLICT(date) DO UPDATE SET "
        "read_at=excluded.read_at, ingest_version=excluded.ingest_version",
        (day.isoformat(), ctx["now"].isoformat(timespec="seconds"), INGEST_VERSION),
    )
    ctx["conn"].commit()


def _aw_sync(ctx: dict) -> None:
    ran = android.run_sync(ctx["cfg"])
    if ran == "ran":  # no-op unless android.sync_command is set
        android.remember_seen(ctx["conn"], ctx["cfg"], ctx["now"])
    claude_log.note("aw_synced", result=str(ran) if str(ran).isidentifier() else "other")


def _label_unknown(ctx: dict) -> None:
    c = ctx["conn"]
    batch = int((ctx["cfg"].get("ollama") or {}).get("label_batch", 8))  # pairs per request; 1 = one request per pair
    if batch <= 1 and (n := categorize.forget_batch_labels(c)):
        claude_log.note(
            "batch_labels_forgotten", pairs=n
        )  # label_batch was set back to 1: the batched answers are asked again alone
    if c.execute("SELECT 1 FROM tracker_block WHERE label_source IS NULL AND area IS NULL LIMIT 1").fetchone():
        st: dict = {}
        n = categorize.label_unknown(
            c, (ctx.get("label_llm") or ctx["llm"])(), ctx["areas"], ctx["now"], batch=batch, stats=st
        )
        claude_log.note("labelled", pairs=n, batch=batch, calls=st.get("calls", 0), fallback=st.get("fallback", 0))


def _compute_needs(ctx: dict) -> None:
    today = store.journal_day(ctx["now"], ctx["hour"])
    calc.save(ctx["conn"], today, calc.compute(ctx["conn"], today, ctx["areas"], ctx["cfg"]), ctx["now"])


def _fetch_content(ctx: dict) -> None:
    """Reads the approved feeds. Quietly does nothing until a personal contact is set and a feed is switched on."""
    fc = ctx["cfg"].get("fetch") or {}
    feed_list = cingest.load_feeds(ctx["root"] / fc.get("feeds_file", "feeds.yaml"))
    if not (fc.get("contact") or "").strip() or not any(f.get("enabled") for f in feed_list):
        return
    fetcher = ctx.get("fetcher") or cfetch.Fetcher(ctx["conn"], fc["contact"])
    claude_log.counts(
        "feeds_fetched", cingest.run(ctx["conn"], ctx["areas"], fetcher, feed_list, ctx["now"], ctx.get("progress"))
    )


def _library_pull(ctx: dict) -> None:
    """Downloads the library items the cloud approved. Does nothing until cloud.url and the token are set."""
    url = (ctx["cfg"].get("cloud") or {}).get("url")
    tok = ccloud.token(ctx["root"])
    if not url or not tok:
        return
    cloud = ctx.get("cloud") or ccloud.Cloud(url, tok)
    claude_log.counts(
        "library_pulled", clibrary.pull(ctx["conn"], cloud, ctx["areas"], ctx["now"], ctx.get("progress"))
    )


def _check_claims(ctx: dict) -> None:
    """Checks the claims stored with Learn articles. The library cross-check always runs; reading cited pages needs fetch.contact."""
    fc = ctx["cfg"].get("fetch") or {}
    fetcher = ctx.get("claim_fetcher")
    if fetcher is None and (fc.get("contact") or "").strip():
        fetcher = cfetch.Fetcher(
            ctx["conn"],
            fc["contact"],
            opener=cclaims.guarded_opener(),
            accept="text/html, application/xhtml+xml;q=0.9, */*;q=0.1",
        )
    bf = cclaims.backfill_links(
        ctx["conn"], fetcher, ctx["now"]
    )  # older items: find the link in the article's own paragraph
    if bf["items"]:
        claude_log.counts("claim_links_backfilled", bf)
    open_n, linked = (
        ctx["conn"].execute("SELECT COUNT(*), COUNT(cited_url) FROM item_claim WHERE status='unchecked'").fetchone()
    )
    stats = cclaims.run(ctx["conn"], fetcher, ctx["now"])
    claude_log.counts("claims_checked", stats, fetcher=fetcher is not None, open_claims=open_n, with_link=linked)


def _sync_cloud(ctx: dict) -> None:
    stats = sync_worker.run(ctx)  # quiet until the cloud address, token and passphrase are set
    if stats and (stats.get("commands") or stats.get("ignored") or stats.get("snapshots")):
        claude_log.note("cloud_sync", **{k: v for k, v in stats.items() if isinstance(v, int)})  # counts only


def build() -> list[Job]:
    # sync_cloud runs FIRST: phone actions and fresh snapshots never wait behind a slow job (tracker read, labelling)
    return [
        Job("sync_cloud", _sync_cloud, 3),
        Job("aw_sync", _aw_sync, 15),
        Job("ingest_tracker", _ingest_tracker, 15),
        Job("label_unknown", _label_unknown, 30, gpu=True),  # local model: waits on battery or a busy GPU
        Job("fuse_recent", _fuse_recent, 30),
        Job("compute_needs", _compute_needs, 60),
        Job("fetch_content", _fetch_content, 180),
        Job("library_pull", _library_pull, 30),
        Job("check_claims", _check_claims, 120),
    ]
