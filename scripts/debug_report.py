"""Report to paste back when something breaks. Run from the project folder:
    uv run python scripts\\debug_report.py                 counts only: no journal text, window titles or URLs
    uv run python scripts\\debug_report.py --with-journal  also the last 3 journal entries and the episodes read from them
Writes data/debug_report.txt. The journal part is opt-in: it is real text, skim it before you paste.
"""

import platform
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from needful import config, logs


_err = logs.safe_err


def build(s: config.Settings, with_journal: bool = False, journal_n: int = 3) -> str:
    out = [
        f"=== needful debug report {datetime.now():%Y-%m-%d %H:%M} ===",
        f"python {sys.version.split()[0]} on {platform.platform()}",
    ]  # no paths: they contain the user name
    c = s.cfg
    out += [
        "--- config ---",
        f"port={c['server']['port']} activitywatch_enabled={bool(c.get('activitywatch', {}).get('enabled'))}",
        f"ollama model={c['ollama']['model']} num_ctx={c['ollama'].get('num_ctx', 4096)} keep_alive={c['ollama'].get('keep_alive')}",
    ]
    db = s.db_path
    if not db.exists():
        out.append(f"--- database --- missing: {db}")
    else:
        con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        q = lambda sql: [tuple(r) for r in con.execute(sql)]  # noqa: E731
        out.append("--- table row counts ---")
        for (t,) in q("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
            out.append(f"{t:<16} {q(f'SELECT COUNT(*) FROM "{t}"')[0][0]}")
        j = q("SELECT COUNT(*), MIN(date), MAX(date), MAX(saved_at), SUM(extracted_at IS NULL) FROM journal")[0]
        out += [
            "--- journals ---",
            f"count={j[0]} first_day={j[1]} last_day={j[2]} last_saved={j[3]} never_extracted={j[4] or 0}",
            "--- episodes (status, source: count) ---",
        ]
        out += [
            f"{a}, {b}: {n}" for a, b, n in q("SELECT status, source, COUNT(*) FROM episode GROUP BY 1,2 ORDER BY 1,2")
        ]
        out.append("--- tracker blocks, last 7 days (day, blocks, minutes, unlabeled, devices) ---")
        out += [
            f"{d} blocks={n} minutes={m:.0f} unlabeled={u} devices={dv}"
            for d, n, m, u, dv in q(
                "SELECT date, COUNT(*), SUM(minutes), SUM(area IS NULL AND label_source IS NULL), COUNT(DISTINCT device) "
                "FROM tracker_block GROUP BY date ORDER BY date DESC LIMIT 7"
            )
        ]
        out.append("--- jobs (name, last_attempt, last_success, last_error) ---")
        out += [
            "  ".join(str(x) for x in (a, b, c, _err(d)))
            for a, b, c, d in q("SELECT name, last_attempt, last_success, last_error FROM job_state ORDER BY name")
        ]
        if with_journal:
            out.append(f"--- last {journal_n} journal entries (opted in with --with-journal) ---")
            days = []
            for jid, day, saved, ext, text in q(
                f"SELECT id, date, saved_at, extracted_at, text FROM journal ORDER BY saved_at DESC LIMIT {int(journal_n)}"
            ):
                days.append(day)
                out.append(f"[journal {jid}] day={day} saved={saved} extracted={ext} chars={len(text)}")
                out += ["    " + ln for ln in text[:4000].splitlines()] + (
                    ["    ... (cut at 4000 chars)"] if len(text) > 4000 else []
                )
            out.append(
                "--- episodes for those days (day, start-end, minutes, area, division, source, status, feeling, energy | activity) ---"
            )
            for day in dict.fromkeys(days):
                out += [
                    f"{day} {st or '?'}-{en or '?'} min={mi} area={ar} div={dv} src={so} status={stt} feel={fe} energy={ee} | {ac}"
                    for st, en, mi, ar, dv, so, stt, fe, ee, ac in con.execute(
                        "SELECT start, end, minutes, area, icatus_division, source, status, feeling, energy, activity "
                        "FROM episode WHERE date=? ORDER BY COALESCE(start, '')",
                        (day,),
                    )
                ]
        con.close()
    log = s.root / "data" / "logs" / "needful.log"
    out.append("--- last 600 log lines ---")
    lines = (
        log.read_text(encoding="utf-8", errors="replace").split("\n")[-600:] if log.exists() else ["(no log file yet)"]
    )
    out += [x if x.isprintable() else repr(x) for x in lines]  # split on \n only; odd characters shown escaped
    out.append("=== end ===")
    return "\n".join(out)


def main() -> None:
    s = config.load()
    text = build(s, with_journal="--with-journal" in sys.argv[1:])
    path = Path(s.root) / "data" / "debug_report.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(text)
    print(f"\nsaved: {path}")


if __name__ == "__main__":
    main()
