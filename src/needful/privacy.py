"""The privacy ledger: what left this laptop, when, and to which host. Counts, kinds, hosts and sizes only. No journal text, no activity
text, no titles and no URL paths are ever written here or shown: a push is recorded as {"records": N} and a fetch as a host name."""

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

KEEP_DAYS = 90
LEDGER_DAYS = 14
PHONE_DAYS = 7
MAX_HOSTS_PER_DAY = 25

NEVER = [
    "What never leaves your laptop unencrypted: journals, tracker data, profile.",
    "Snapshots for your phone are encrypted on this laptop with your passphrase before they are sent. The cloud keeps ciphertext it cannot read.",
    "The cloud can see that something was sent: the record names (they include a date for journal and timeline days), the sizes and the times.",
    "Feed and page fetches ask public websites for public pages from a fixed list (feeds.yaml). No journal, tracker or profile word is in a request.",
    "Asking the cloud for new commands or library items sends only a position number, nothing about you.",
]
_DATE_TAIL = re.compile(r"-\d{4}-\d{2}-\d{2}$")
_SAFE = re.compile(r"[^a-z0-9_-]+")


def purpose_of(record: dict) -> str:
    """A fixed, date-free word for a pushed record: 'snap-journal' for snap-journal-2026-12-07, 'result' for a command result."""
    if record.get("kind") == "snapshot":
        return _SAFE.sub("", _DATE_TAIL.sub("", str(record.get("id", "")).lower()))[:40] or "snapshot"
    return _SAFE.sub("", str(record.get("kind", "")).lower())[:20] or "record"


def record_push(conn, host: str, records: list[dict], now: datetime) -> None:
    """One row per purpose for the records the cloud accepted in this push. Prunes rows older than 90 days. Commits."""
    groups: dict[str, list[dict]] = {}
    for r in records:
        groups.setdefault(purpose_of(r), []).append(r)
    ts = now.isoformat(timespec="seconds")
    for purpose, recs in groups.items():
        sha = hashlib.sha256(
            "".join(r.get("ct", "") for r in sorted(recs, key=lambda x: str(x.get("id")))).encode()
        ).hexdigest()
        conn.execute(
            "INSERT INTO egress_log(ts, host, endpoint, model, purpose, payload_json, payload_bytes, payload_sha256, item_ids) VALUES (?,?,?,?,?,?,?,?,NULL)",
            (
                ts,
                (host or "unknown")[:100],
                "/v1/push",
                None,
                purpose,
                json.dumps({"records": len(recs)}),
                sum(len(json.dumps(r)) for r in recs),
                sha,
            ),
        )
    conn.execute(
        "DELETE FROM egress_log WHERE ts < ?", ((now - timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds"),)
    )
    conn.commit()


def host_of(url) -> str | None:
    try:
        return (urlsplit(url).hostname or None) if isinstance(url, str) else None
    except ValueError:
        return None


def ledger(conn, today: date, days: int = LEDGER_DAYS, skip_newest_push: bool = False) -> dict:
    """{days: [{date, sent: [{host, purpose, count, kb}], fetched: [{host, count}]}], never: [...]}, newest day first.
    `count` is the number of sends. Fetches are grouped by day and host only (the path and query are dropped at once).
    skip_newest_push leaves out the newest send: the phone's copy is itself part of that send, so including it would change the copy on every sync."""
    first = (today - timedelta(days=days - 1)).isoformat()
    newest = (conn.execute("SELECT MAX(ts) FROM egress_log").fetchone()[0] or "") if skip_newest_push else ""
    sent: dict = {}
    for r in conn.execute(
        "SELECT substr(ts,1,10) d, host, purpose, COUNT(*) c, COALESCE(SUM(payload_bytes),0) b FROM egress_log "
        "WHERE substr(ts,1,10)>=? AND substr(ts,1,10)<=? AND (?='' OR ts<?) GROUP BY d, host, purpose ORDER BY host, purpose",
        (first, today.isoformat(), newest, newest),
    ):
        sent.setdefault(r["d"], []).append(
            {"host": r["host"], "purpose": r["purpose"] or "", "count": r["c"], "kb": round(r["b"] / 1024, 1)}
        )
    fetched: dict = {}
    for r in conn.execute(
        "SELECT substr(ts,1,10) d, url FROM fetch_log WHERE substr(ts,1,10)>=? AND substr(ts,1,10)<=?",
        (first, today.isoformat()),
    ):
        h = host_of(r["url"]) or "unknown"
        day_hosts = fetched.setdefault(r["d"], {})
        day_hosts[h] = day_hosts.get(h, 0) + 1
    out = []
    for back in range(days):
        d = (today - timedelta(days=back)).isoformat()
        hosts = sorted(fetched.get(d, {}).items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_HOSTS_PER_DAY]
        out.append({"date": d, "sent": sent.get(d, []), "fetched": [{"host": h, "count": c} for h, c in hosts]})
    return {"today": today.isoformat(), "days": out, "never": NEVER}


def snapshot(conn, today: date) -> dict:
    """For the phone: the last 7 days of the same rows (days with nothing are left out), up to the send before the newest."""
    full = ledger(conn, today, PHONE_DAYS, skip_newest_push=True)
    return {**full, "days": [d for d in full["days"] if d["sent"] or d["fetched"]]}
