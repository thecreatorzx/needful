"""Pull recent days from ActivityWatch into tracker_block. Safe to re-run: a day is rebuilt from the raw events."""

from datetime import date, datetime, time, timedelta

from needful.capture import aw_blocks, categorize

BLOCK_COLS = [
    "date",
    "start",
    "end",
    "minutes",
    "device",
    "app",
    "domain",
    "aw_category",
    "icatus_division",
    "area",
    "label_source",
]


def _by_type(buckets: dict, typ: str) -> list[tuple[str, dict]]:
    return [(i, b) for i, b in buckets.items() if b.get("type") == typ]


def android_bucket_ids(buckets: dict, android: dict | None) -> list[str]:
    prefix = (android or {}).get("bucket_prefix")
    return [i for i in buckets if prefix and i.startswith(prefix)]


def day_segments(client, buckets: dict, day: date, hour: int, android: dict | None = None) -> dict[str, list]:
    """{device: segments} for one journal day. Web buckets with an unknown host attach to every device.
    Synced Android buckets become device 'phone' (no AFK watcher: all app time counts as active)."""
    phone_ids = android_bucket_ids(buckets, android)
    lo = datetime.combine(day, time(hour))
    hi = lo + timedelta(days=1)
    afk_b, web_b = _by_type(buckets, "afkstatus"), _by_type(buckets, "web.tab.current")
    out = {}
    for bid, b in _by_type(buckets, "currentwindow"):
        if bid in phone_ids:
            continue
        dev = b.get("hostname") or bid
        win = client.events(bid, lo, hi)
        if not win:
            continue
        afk = (
            [e for i, x in afk_b if x.get("hostname") == dev for e in client.events(i, lo, hi)]
            if any(x.get("hostname") == dev for _, x in afk_b)
            else None
        )
        web = [
            e
            for i, x in web_b
            if i not in phone_ids and x.get("hostname") in (dev, "unknown", None)
            for e in client.events(i, lo, hi)
        ]
        out[dev] = aw_blocks.segments(win, afk, web, lo, hi)
    if phone_ids:
        # window time comes ONLY from the phone's currentwindow bucket. Its other buckets also carry app/package fields
        # (media.playback: audio playing with the screen off) and must never count as time on the phone; the web watcher
        # bucket (web.tab.current: url, title, browser) names the site of browser app time.
        kind = lambda i: buckets[i].get("type") if isinstance(buckets[i], dict) else None  # noqa: E731
        win = [e for bid in phone_ids if kind(bid) == "currentwindow" for e in client.events(bid, lo, hi)]
        web = [e for bid in phone_ids if kind(bid) == "web.tab.current" for e in client.events(bid, lo, hi)]
        if win:
            out["phone"] = aw_blocks.segments(
                win,
                None,
                web,
                lo,
                hi,
                tuple(android.get("app_fields") or ("app",)),
                {a.lower() for a in android.get("ignore_apps") or []},
                float(android.get("web_carry_minutes") or 0),
            )
    return out


def ingest_day(conn, client, day: date, cfg: dict, rules: list[dict], hour: int = 4) -> int:
    """Rebuild one day's blocks. A device with no events that day keeps what it had. Returns blocks written."""
    bl = cfg.get("blocks", {})
    label = categorize.make_labeler(conn, rules)
    n = 0
    for dev, segs in day_segments(client, client.buckets(), day, hour, cfg.get("android")).items():
        blocks = aw_blocks.build_blocks(segs, label, bl.get("max_gap_minutes", 5), bl.get("min_minutes", 5))
        conn.execute("DELETE FROM tracker_block WHERE date=? AND device=?", (day.isoformat(), dev))
        for b in blocks:
            row = {
                **b,
                "date": day.isoformat(),
                "device": dev,
                "aw_category": None,
                "start": b["start"].isoformat(timespec="seconds"),
                "end": b["end"].isoformat(timespec="seconds"),
            }
            conn.execute(
                f"INSERT OR IGNORE INTO tracker_block({','.join(BLOCK_COLS)}) "
                f"VALUES ({','.join('?' * len(BLOCK_COLS))})",
                [row[c] for c in BLOCK_COLS],
            )
            n += 1
    conn.commit()
    return n
