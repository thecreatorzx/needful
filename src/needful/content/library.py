"""Downloads approved library items from the cloud into the local item, slide and quiz tables. The cloud already checked
each item against its source text (the same guards as digest.py) and dropped that text, so this only checks shape."""

from urllib.parse import urlsplit

from . import digest, trust
from .ingest import tag_area

CURSOR = "library"
EPOCH = "library_epoch"
PAGE = 100


def _cursor(conn) -> int:
    r = conn.execute("SELECT cursor FROM sync_cursor WHERE name=?", (CURSOR,)).fetchone()
    return r["cursor"] if r else 0


def _set_cursor(conn, n: int, now) -> None:
    conn.execute(
        "INSERT INTO sync_cursor(name, cursor, updated_at) VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET "
        "cursor=excluded.cursor, updated_at=excluded.updated_at",
        (CURSOR, n, now.isoformat(timespec="seconds")),
    )


def _ok_shape(it: dict) -> bool:
    parts = it.get("parts")
    return (
        isinstance(it.get("url"), str)
        and it["url"].startswith(("http://", "https://"))
        and str(it.get("title") or "").strip()
        and str(it.get("publisher") or "").strip()
        and isinstance(parts, list)
        and 1 <= len(parts) <= 7
        and all(
            isinstance(p, dict) and str(p.get("title") or "").strip() and str(p.get("body") or "").strip()
            for p in parts
        )
    )


def _epoch_check(conn, data: dict, since: int, now) -> int:
    """The cloud library has a random epoch made when its tables were first used. If it differs from the one this laptop saw,
    the library was recreated and its numbering restarted, so the saved cursor would silently skip every new item: start again from 0."""
    ep = data.get("epoch")
    if not isinstance(ep, int):
        return since
    r = conn.execute("SELECT cursor FROM sync_cursor WHERE name=?", (EPOCH,)).fetchone()
    conn.execute(
        "INSERT INTO sync_cursor(name, cursor, updated_at) VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET "
        "cursor=excluded.cursor, updated_at=excluded.updated_at",
        (EPOCH, ep, now.isoformat(timespec="seconds")),
    )
    if r and r["cursor"] != ep:
        _set_cursor(conn, 0, now)
        return 0
    return since


def pull(conn, cloud, areas: dict, now, progress=None) -> dict:
    stats = {"new": 0, "known": 0, "skipped": 0, "pages": 0, "restarted": 0}
    since = _cursor(conn)
    while True:
        data = cloud.get(f"/v1/library/approved?since={since}&limit={PAGE}")
        fixed = _epoch_check(conn, data, since, now)
        if fixed != since:  # the cloud library was recreated: ask again from the start, once
            stats["restarted"] = 1
            since = fixed
            continue
        stats["pages"] += 1
        for it in data.get("items") or []:
            if not isinstance(it, dict) or not _ok_shape(it):
                stats["skipped"] += 1
                continue
            if conn.execute("SELECT 1 FROM item WHERE url=?", (it["url"],)).fetchone():
                stats["known"] += 1
                continue
            name = str(it["publisher"]).strip()[:100]
            conn.execute(
                "INSERT INTO source(name, kind, url) VALUES (?, 'library', NULL) ON CONFLICT(name) DO NOTHING", (name,)
            )
            sid = conn.execute("SELECT id FROM source WHERE name=?", (name,)).fetchone()["id"]
            first = it["parts"][0]["body"]
            text = " ".join(p["title"] + " " + p["body"] for p in it["parts"])
            pub = it.get("published") if isinstance(it.get("published"), str) else None
            cur = conn.execute(
                "INSERT INTO item(source_id, url, domain, title, published, fetched, summary, area, type, status) "
                "VALUES (?,?,?,?,?,?,?,?, 'digest', 'new')",
                (
                    sid,
                    it["url"],
                    urlsplit(it["url"]).hostname,
                    str(it["title"]).strip()[:200],
                    pub,
                    now.isoformat(timespec="seconds"),
                    first[:500],
                    tag_area(f"{it['title']} {text}", areas),
                ),
            )
            trust.save_signals(conn, cur.lastrowid, it.get("signals"))
            trust.save_claims(conn, cur.lastrowid, it.get("claims"))
            digest.save(
                conn,
                cur.lastrowid,
                {
                    "ok": True,
                    "parts": [{"title": p["title"].strip(), "body": p["body"].strip()} for p in it["parts"]],
                    "fact": it.get("fact") if isinstance(it.get("fact"), dict) else None,
                    "action": it.get("action") if isinstance(it.get("action"), str) else None,
                    "questions": [q for q in it.get("questions") or [] if isinstance(q, dict)],
                    "dropped": {},
                },
                "cloud",
                now,
            )
            stats["new"] += 1
        since = data.get("cursor", since) if isinstance(data.get("cursor"), int) else since
        _set_cursor(conn, since, now)
        conn.commit()
        if progress:
            progress(f"Downloaded library page {stats['pages']}")
        if not data.get("more"):
            return stats
