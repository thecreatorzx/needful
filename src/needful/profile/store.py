"""Profile storage. `areas()` returns the same dict shape the rest of the code already reads."""

import re
import sqlite3
from datetime import datetime

CATCH_ALL = "other"
# every table that stores an area key; merge and the first-run scan walk this list
AREA_TABLES = ("episode", "tracker_block", "label_cache", "need", "weekly_rating", "pick", "bandit")
CLASSES = ("invest", "maintain", "rest", "drain")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _split(s: str | None) -> list[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:40] or "area"


def get_value(conn, key: str, default=None):
    r = conn.execute("SELECT value FROM profile_value WHERE key=?", (key,)).fetchone()
    return r["value"] if r and r["value"] not in (None, "") else default


def set_value(conn, key: str, value, source: str = "stated") -> None:
    if value is None or str(value).strip() == "":
        conn.execute("DELETE FROM profile_value WHERE key=?", (key,))
    else:
        conn.execute(
            "INSERT INTO profile_value(key, value, updated_at, source) VALUES (?,?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at, "
            "source=excluded.source",
            (key, str(value).strip(), _now(), source),
        )


def _hours(conn, area_id: str) -> float | None:
    v = get_value(conn, f"area.{area_id}.weekly_hours")
    try:
        f = float(v) if v is not None else None
    except ValueError:
        return None
    return f if f and f > 0 else None


def areas(conn, include_archived: bool = False) -> dict:
    """{area_id: {label, description, keywords, icatus_divisions, weekly_hours_target}} in the old shape."""
    q = "SELECT * FROM profile_area" + ("" if include_archived else " WHERE archived=0") + " ORDER BY sort, area_id"
    out = {}
    for r in conn.execute(q):
        out[r["area_id"]] = {
            "label": r["label"],
            "description": r["description"] or "",
            "keywords": _split(r["keywords"]),
            "icatus_divisions": [int(x) for x in _split(r["icatus_divisions"]) if x.isdigit()],
            "weekly_hours_target": None if r["area_id"] == CATCH_ALL else _hours(conn, r["area_id"]),
        }
    return out


def area_class(conn, area_id: str) -> str:
    c = get_value(conn, f"area.{area_id}.class")
    return c if c in CLASSES else "maintain"


def add_area(conn, label: str, description: str = "", keywords: str = "") -> str:
    label = " ".join(label.split())[:60]
    if not label:
        raise ValueError("empty label")
    base = slug(label)
    taken = {r[0] for r in conn.execute("SELECT area_id FROM profile_area")}
    aid, n = base, 2
    while aid in taken:
        aid, n = f"{base}_{n}", n + 1
    top = conn.execute("SELECT COALESCE(MAX(sort),0)+1 FROM profile_area").fetchone()[0]
    conn.execute(
        "INSERT INTO profile_area(area_id, label, description, keywords, icatus_divisions, sort, updated_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (aid, label, description.strip()[:200], keywords.strip()[:200], "", top, _now()),
    )
    return aid


def rename_area(conn, area_id: str, label: str) -> None:
    label = " ".join(label.split())[:60]
    if label:  # only the label changes: the id stays, so every old row stays reachable
        conn.execute("UPDATE profile_area SET label=?, updated_at=? WHERE area_id=?", (label, _now(), area_id))


def update_area(conn, area_id: str, description: str | None = None, keywords: str | None = None) -> None:
    if description is not None:
        conn.execute(
            "UPDATE profile_area SET description=?, updated_at=? WHERE area_id=?",
            (description.strip()[:200], _now(), area_id),
        )
    if keywords is not None:
        conn.execute(
            "UPDATE profile_area SET keywords=?, updated_at=? WHERE area_id=?",
            (keywords.strip()[:200], _now(), area_id),
        )


def archive_area(conn, area_id: str, archived: bool = True) -> bool:
    """Delete means archive: old rows keep the id. The catch-all cannot be archived."""
    if area_id == CATCH_ALL:
        return False
    conn.execute("UPDATE profile_area SET archived=?, updated_at=? WHERE area_id=?", (int(archived), _now(), area_id))
    return True


def merge_area(conn, old: str, new: str) -> bool:
    """Move every row of `old` to `new` in one transaction, then archive `old`. Caller holds app.state.lock."""
    if old == new or old == CATCH_ALL:
        return False
    ids = {r[0] for r in conn.execute("SELECT area_id FROM profile_area")}
    if old not in ids or new not in ids:
        return False
    try:
        for t in AREA_TABLES:
            if t in ("need", "weekly_rating", "bandit"):  # primary key includes the area: keep the target's row
                conn.execute(f"UPDATE OR IGNORE {t} SET area=? WHERE area=?", (new, old))
                conn.execute(f"DELETE FROM {t} WHERE area=?", (old,))
            else:
                conn.execute(f"UPDATE {t} SET area=? WHERE area=?", (new, old))
        conn.execute("DELETE FROM profile_value WHERE key LIKE ?", (f"area.{old}.%",))
        archive_area(conn, old)
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    return True


def seed_if_empty(conn, seed: dict) -> bool:
    """First run: the shipped list plus every area key already present in the data. Idempotent."""
    if conn.execute("SELECT 1 FROM profile_area LIMIT 1").fetchone():
        return False
    order = list(seed)
    found = []
    for t in AREA_TABLES:
        for r in conn.execute(f"SELECT DISTINCT area FROM {t} WHERE area IS NOT NULL"):
            if r[0] not in seed and r[0] not in found:
                found.append(r[0])
    if CATCH_ALL not in seed and CATCH_ALL not in found:
        found.append(CATCH_ALL)
    now = _now()
    for i, k in enumerate(order + found):
        a = seed.get(k) or {}
        in_data = k not in seed
        label = a.get("label") or k.replace("_", " ").capitalize()
        conn.execute(
            "INSERT INTO profile_area(area_id, label, description, keywords, icatus_divisions, sort, found_in_data, "
            "updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                k,
                label,
                a.get("description") or "",
                ",".join(a.get("keywords") or []),
                ",".join(str(x) for x in a.get("icatus_divisions") or []),
                i,
                int(in_data),
                now,
            ),
        )
        t = a.get("weekly_hours_target")
        if isinstance(t, (int, float)) and not isinstance(t, bool) and t > 0 and k != CATCH_ALL:
            set_value(conn, f"area.{k}.weekly_hours", t, "seed")
    conn.execute(
        "INSERT OR IGNORE INTO profile_meta(user_id, onboarding_state, step, updated_at) "
        "VALUES ('owner','not_started',1,?)",
        (now,),
    )
    conn.commit()
    return True


def values(conn) -> dict:
    """Every stated scalar as {key: value}. For templates and the Do adapter."""
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM profile_value")}


def anchors(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT id, name, time FROM profile_anchor ORDER BY sort, id")]


def topics(conn) -> list[str]:
    return [r[0] for r in conn.execute("SELECT name FROM profile_topic ORDER BY rank, id")]
