"""Feeds -> `source` and `item` rows. Only what a feed itself provides is stored (title, link, date, its own short text),
so every card can show its publisher and link out to the owner's page. Counts only are logged, never titles."""

import hashlib
import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import yaml

from . import feeds as F


def load_feeds(path) -> list[dict]:
    try:
        data = yaml.safe_load(open(path, encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    return [
        f
        for f in data.get("feeds") or []
        if isinstance(f, dict) and str(f.get("name") or "").strip() and F.safe_url(f.get("url"))
    ]


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def _words(v) -> list[str]:
    if isinstance(v, str):
        v = v.split(",")
    return [w.strip().lower() for w in (v or []) if str(w).strip()]


def tag_area(text: str, areas: dict) -> str | None:
    """The area whose keywords appear most in the text. A tie or no hit gives None (never guessed)."""
    flat = f" {_norm(text)} "
    scores = {}
    for k, a in areas.items():
        hit = sum(1 for w in set(_words(a.get("keywords"))) if f" {_norm(w)} " in flat)
        if hit:
            scores[k] = hit
    if not scores:
        return None
    best = max(scores.values())
    top = [k for k, v in scores.items() if v == best]
    return top[0] if len(top) == 1 else None


def run(conn, areas: dict, fetcher, feed_list: list[dict], now: datetime, progress=None) -> dict:
    stats = {"sources": 0, "failed": 0, "not_modified": 0, "new": 0, "duplicates": 0, "dropped": 0}
    since = (now - timedelta(days=14)).isoformat(timespec="seconds")
    for f in feed_list:
        if not f.get("enabled"):
            continue
        name, url = str(f["name"]).strip(), f["url"].strip()
        stats["sources"] += 1
        if progress:
            progress(f"Reading feed {stats['sources']}")
        conn.execute(
            "INSERT INTO source(name, kind, url) VALUES (?, 'feed', ?) ON CONFLICT(name) DO UPDATE SET url=excluded.url",
            (name, url),
        )
        src = conn.execute("SELECT id, etag, last_modified FROM source WHERE name=?", (name,)).fetchone()
        res = fetcher.get(url, src["etag"], src["last_modified"])
        conn.execute(
            "UPDATE source SET last_fetch=?, etag=?, last_modified=?, robots_ok=? WHERE id=?",
            (
                now.isoformat(timespec="seconds"),
                res["etag"],
                res["last_modified"],
                0 if res["reason"] == "robots_or_unreachable" else 1,
                src["id"],
            ),
        )
        if not res["ok"]:
            stats["failed"] += 1
            continue
        if res["not_modified"]:
            stats["not_modified"] += 1
            continue
        for e in F.parse(res["body"]):
            if conn.execute("SELECT 1 FROM item WHERE url=?", (e["url"],)).fetchone():
                continue
            h = hashlib.sha256(_norm(e["title"]).encode()).hexdigest()
            dup = conn.execute(
                "SELECT id FROM item WHERE content_hash=? AND fetched>=? AND duplicate_of IS NULL", (h, since)
            ).fetchone()
            area = tag_area(f"{e['title']} {e['summary']}", areas)
            conn.execute(
                "INSERT INTO item(source_id, url, domain, title, published, fetched, summary, content_hash, area, type, "
                "duplicate_of, status) VALUES (?,?,?,?,?,?,?,?,?, 'feed', ?, ?)",
                (
                    src["id"],
                    e["url"],
                    urlsplit(e["url"]).hostname,
                    e["title"],
                    e["published"],
                    now.isoformat(timespec="seconds"),
                    e["summary"],
                    h,
                    area,
                    dup["id"] if dup else None,
                    "duplicate" if dup else "new",
                ),
            )
            stats["duplicates" if dup else "new"] += 1
        conn.commit()
    conn.commit()
    return stats
