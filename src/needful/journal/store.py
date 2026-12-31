"""Journal persistence: one journal per journal day; re-saving replaces that journal's episodes."""

import json
import sqlite3
from datetime import date, datetime, timedelta

from needful.journal import schema_json as sj

EP_COLS = [
    "date",
    "start",
    "end",
    "stated_text",
    "stated_minutes",
    "minutes",
    "activity",
    "icatus_division",
    "area",
    "feeling",
    "energy",
    "source",
    "inferred_fields",
    "evidence_quote",
    "confidence",
    "status",
    "conflict",
    "journal_id",
    "tracker_block_ids",
]


def journal_day(now: datetime, day_start_hour: int = 4) -> date:
    """A day runs 04:00 to 04:00, so 01:30 still belongs to the previous day."""
    return (now - timedelta(hours=day_start_hour)).date()


def reliability(day: date, today: date) -> str:
    return "fresh" if day >= today - timedelta(days=1) else "stale"  # yesterday is most accurate


def phase(day: date, picks_enabled_from) -> str:
    if picks_enabled_from and day >= date.fromisoformat(str(picks_enabled_from)):
        return "picks"
    return "baseline"


def save_journal(conn: sqlite3.Connection, day: date, text: str, now: datetime) -> int:
    row = conn.execute("SELECT id FROM journal WHERE date=?", (day.isoformat(),)).fetchone()
    if row:
        conn.execute(
            "UPDATE journal SET text=?, saved_at=?, extracted_at=NULL WHERE id=?",
            (text, now.isoformat(timespec="seconds"), row["id"]),
        )
        jid = row["id"]
    else:
        jid = conn.execute(
            "INSERT INTO journal(date, text, saved_at) VALUES (?,?,?)",
            (day.isoformat(), text, now.isoformat(timespec="seconds")),
        ).lastrowid
    conn.commit()
    return jid


def apply_extraction(
    conn: sqlite3.Connection,
    jid: int,
    day: date,
    result: dict,
    now: datetime,
    model: str,
    day_start_hour: int = 4,
    picks_enabled_from=None,
) -> None:
    d = day.isoformat()
    conn.execute("DELETE FROM episode WHERE journal_id=? AND source IN ('journal','both')", (jid,))
    conn.execute("DELETE FROM commitment WHERE journal_id=?", (jid,))
    f = result["day"]
    today = journal_day(now, day_start_hour)
    conn.execute(
        "INSERT INTO day(date, wake, sleep, energy, mood, note, reliability, phase, journal_id) "
        "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(date) DO UPDATE SET wake=excluded.wake, "
        "sleep=excluded.sleep, energy=excluded.energy, mood=excluded.mood, note=excluded.note, "
        "reliability=excluded.reliability, phase=excluded.phase, journal_id=excluded.journal_id",
        (
            d,
            f["wake"],
            f["sleep"],
            f["energy"],
            f["mood"],
            f["note"],
            reliability(day, today),
            phase(day, picks_enabled_from),
            jid,
        ),
    )
    for e in result["episodes"]:
        row = dict(
            e, journal_id=jid, conflict=0, tracker_block_ids=None, inferred_fields=json.dumps(e["inferred_fields"])
        )
        conn.execute(
            f"INSERT INTO episode({','.join(EP_COLS)}) VALUES ({','.join('?' * len(EP_COLS))})",
            [row.get(c) for c in EP_COLS],
        )
    for c in result["commitments"]:
        conn.execute(
            "INSERT INTO commitment(journal_id, date, text, due_date) VALUES (?,?,?,?)",
            (jid, d, c["text"], c["due_date"]),
        )
    conn.execute(
        "UPDATE journal SET extracted_at=?, model=?, prompt_version=? WHERE id=?",
        (now.isoformat(timespec="seconds"), model, sj.PROMPT_VERSION, jid),
    )
    conn.commit()


def breakdown(conn: sqlite3.Connection, day: date) -> dict:
    eps = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM episode WHERE date=? ORDER BY COALESCE(start, '9999'), id", (day.isoformat(),)
        )
    ]
    totals: dict[str, float] = {}
    for e in eps:
        # only verified episodes count: needs_review (e.g. a quote not in the journal) waits for the user
        if e["minutes"] is not None and e["status"] in ("auto", "confirmed"):
            totals[e["area"] or "unassigned"] = totals.get(e["area"] or "unassigned", 0) + e["minutes"]
    from needful.journal.fuse import is_merged

    merged = [e for e in eps if is_merged(e)]  # mentions the tracker already shows: not listed twice
    eps = [e for e in eps if not is_merged(e)]
    return {
        "episodes": eps,
        "totals": totals,
        "merged": merged,
        "unknown_duration": sum(1 for e in eps if e["minutes"] is None),
        "needs_review": sum(1 for e in eps if e["status"] == "needs_review"),
        "journal": conn.execute("SELECT * FROM journal WHERE date=?", (day.isoformat(),)).fetchone(),
    }
