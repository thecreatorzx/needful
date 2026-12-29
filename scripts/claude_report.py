"""One command, one file for the assistant. Run from the project folder:
    uv run python scripts\\claude_report.py
Appends a section to data/claude_logs.txt (the app also writes its own lines there while it runs). Send that one file.
It holds counts, timings, PASS/FAIL rows and reason codes, plus (owner's OK, 2026-12-07: "everything except credentials,
whatever helps development") tracker usage, profile values, episodes, the last journal entries and the day rows.
Never: credentials, tokens, keys, .env or config.local.yaml contents (a pattern scrub backs this up), and no e-mails, IPs
or machine names. Delete this script, claude_log.py and the data file after development.
"""

import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
ERR_TYPE = re.compile(r"^([A-Za-z_][\w.]*)(?::|$)")


def scrub(text: str) -> str:
    """Drop the Windows user name and anything that looks like an address, in case a tool printed one."""
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    if len(user) >= 3:
        text = re.sub(re.escape(user), "<user>", text, flags=re.I)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>", text)
    text = re.sub(r"\b(?:sk|pk|ghp|gho|xox[abp]|AKIA|eyJ)[\w-]{12,}", "<secret>", text)  # API keys, tokens, JWTs
    text = re.sub(
        r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}\b", "<secret>", text
    )  # long random strings
    text = re.sub(r"(?i)\b(password|passphrase|token|secret|api[_ -]?key)\b\s*[:=]\s*\S+", r"\1=<secret>", text)
    text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<ip>", text)
    return re.sub(r"\b[\w-]+\.ts\.net\b", "<tailnet-host>", text)


def run_script(args: list[str], timeout: int = 240) -> str:
    """Output of one of our own scripts. A crash shows only the exit code and the error TYPE (messages can quote text)."""
    try:
        r = subprocess.run(
            [sys.executable, *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return f"FAIL  timed out after {timeout}s"
    out = r.stdout.strip()
    if r.returncode != 0 and not out:
        last = (r.stderr.strip().splitlines() or [""])[-1]
        m = ERR_TYPE.match(last)
        return f"FAIL  exit={r.returncode} error_type={m.group(1) if m else 'unknown'}"
    return out


def tool_version(name: str) -> str:
    exe = shutil.which(name)
    if not exe:
        return "not found"
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30)
        return (r.stdout.strip().splitlines() or ["?"])[0][:40]
    except (OSError, subprocess.TimeoutExpired):
        return "found, version unreadable"


def environment_rows() -> list[str]:
    rows = [f"python {platform.python_version()} os={platform.system()} {platform.release()}"]
    build = ROOT / "BUILD"
    rows.append(
        "BUILD " + (build.read_text(encoding="utf-8").strip().replace("\n", " ") if build.exists() else "missing")
    )
    rows.append(f"aw-sync on PATH: {'yes' if shutil.which('aw-sync') else 'no'}")
    rows.append(f"node: {tool_version('node')}   wrangler: {tool_version('wrangler')}")
    if os.name == "nt":
        ps = shutil.which("powershell")
        if ps:
            try:
                r = subprocess.run(
                    [
                        ps,
                        "-NoProfile",
                        "-Command",
                        "Get-ExecutionPolicy -List | Format-Table -HideTableHeaders | Out-String",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                rows.append(
                    "powershell execution policy: "
                    + " | ".join(" ".join(x.split()) for x in r.stdout.splitlines() if x.strip())
                )
            except (OSError, subprocess.TimeoutExpired):
                rows.append("powershell execution policy: unreadable")
    return rows


def usage_rows(db_path: Path, days: int = 7, top: int = 15) -> list[str]:
    """Tracker usage the owner allowed in the log: per day, top apps and top domains by minutes, with how each was labelled.
    tracker_block holds app and domain only (no window titles, no URLs), so none can leak from here."""
    if not Path(db_path).exists():
        return ["(no database yet)"]
    con = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        dates = [
            r[0] for r in con.execute("SELECT DISTINCT date FROM tracker_block ORDER BY date DESC LIMIT ?", (days,))
        ]
        if not dates:
            return ["(no tracker data yet)"]
        out = []
        for d in dates:
            tot = con.execute(
                "SELECT COUNT(*), ROUND(SUM(minutes)), COUNT(DISTINCT device) FROM tracker_block WHERE date=?", (d,)
            ).fetchone()
            out.append(f"{d} blocks={tot[0]} minutes={tot[1]:.0f} devices={tot[2]}")
            for col, name in (("app", "apps"), ("domain", "domains")):
                rows = con.execute(
                    f"SELECT {col}, device, ROUND(SUM(minutes)), COALESCE(MAX(area), '-'), COALESCE(MAX(label_source), 'none') "
                    f"FROM tracker_block WHERE date=? AND {col} IS NOT NULL AND {col} != '' "
                    f"GROUP BY {col}, device ORDER BY SUM(minutes) DESC LIMIT ?",
                    (d, top),
                ).fetchall()
                out += [
                    f"  {name}: "
                    + (
                        "; ".join(f"{a} [{dev}] {m:.0f}min area={ar} label={ls}" for a, dev, m, ar, ls in rows)
                        or "none"
                    )
                ]
        return out
    finally:
        con.close()


def data_rows(db_path: Path, days: int = 7) -> list[str]:
    """Rows the assistant needs to judge extraction, fusion, needs and Do. The owner allowed personal content here
    (not credentials). Read-only. Journal text lives in debug_report's section, not here."""
    if not Path(db_path).exists():
        return ["(no database yet)"]
    con = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)

    def q(title, sql, args=()):
        try:
            rows = con.execute(sql, args).fetchall()
        except sqlite3.Error:
            return [f"--- {title} --- (table missing)"]
        return [
            f"--- {title} ({len(rows)}) ---",
            *("  " + " | ".join("-" if v is None else str(v) for v in r) for r in rows),
        ]

    try:
        out = []
        out += q(
            "profile areas (id, label, description, keywords, divisions, archived, found_in_data)",
            "SELECT area_id, label, description, keywords, icatus_divisions, archived, found_in_data FROM profile_area ORDER BY sort, area_id",
        )
        out += q("profile values (key, value, source)", "SELECT key, value, source FROM profile_value ORDER BY key")
        out += q("profile anchors (name, time)", "SELECT name, time FROM profile_anchor ORDER BY sort, id")
        out += q("profile topics (rank, name)", "SELECT rank, name FROM profile_topic ORDER BY rank")
        out += q("onboarding", "SELECT onboarding_state, step FROM profile_meta")
        out += q(
            "days (date, wake, sleep, energy, mood, reliability, phase)",
            "SELECT date, wake, sleep, energy, mood, reliability, phase FROM day ORDER BY date DESC LIMIT ?",
            (days,),
        )
        out += q(
            "episodes (date, start-end, min, area, div, source, status, feeling, energy, conflict | activity)",
            "SELECT date, COALESCE(start,'?') || '-' || COALESCE(end,'?'), minutes, area, icatus_division, source, status, feeling, energy, "
            "conflict, activity FROM episode WHERE date >= (SELECT MIN(date) FROM (SELECT DISTINCT date FROM episode ORDER BY date DESC LIMIT ?)) "
            "ORDER BY date, COALESCE(start,'')",
            (days,),
        )
        out += q(
            "needs (date, area, actual_min_7d, target_min_7d, gap, coverage_days)",
            "SELECT date, area, actual_minutes_7d, target_minutes_7d, gap, coverage_days FROM need "
            "WHERE date = (SELECT MAX(date) FROM need) ORDER BY area",
        )
        out += q(
            "weekly ratings (week, area, rating)",
            "SELECT week, area, rating FROM weekly_rating ORDER BY week DESC, area LIMIT 40",
        )
        out += q(
            "do feedback (date, area, answer)", "SELECT date, area, answer FROM do_feedback ORDER BY id DESC LIMIT 40"
        )
        out += q(
            "phone commands (type, status, code, count, last)",
            "SELECT type, status, code, COUNT(*), MAX(at) FROM command_log GROUP BY type, status, code ORDER BY MAX(at) DESC",
        )
        out += q(
            "tracker days read (date, read_at, ingest_version)",
            "SELECT date, read_at, ingest_version FROM tracker_day_read ORDER BY date DESC LIMIT 20",
        )
        out += q("last system check (at)", "SELECT at FROM app_kv WHERE name='last_check'")
        out += q(
            "label cache (key, division, area, source)",
            "SELECT key, icatus_division, area, source FROM label_cache ORDER BY key LIMIT 300",
        )
        return out
    finally:
        con.close()


def page_rows(path: Path, days: int = 14) -> list[str]:
    """How often each page was opened, per day and in total, from the lines already in claude_logs.txt (laptop: app.page, phone: phone.page).
    Names and counts only. Used to decide which pages belong in the bottom bar."""
    import re
    from collections import Counter

    if not path.exists():
        return ["(no log yet)"]
    cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    pat = re.compile(r"^(\d{4}-\d\d-\d\d) \S+ (?:app\.page name=|phone\.page )([a-z]+)")
    by_src: dict[str, Counter] = {"laptop": Counter(), "phone": Counter()}
    day_set: set[str] = set()
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = pat.match(ln)
        if m and m.group(1) >= cut:
            by_src["phone" if " phone.page " in ln else "laptop"][m.group(2)] += 1
            day_set.add(m.group(1))
    out = [f"days with page lines: {len(day_set)}"]
    for src, c in by_src.items():
        out.append(f"{src}: " + (", ".join(f"{k}={v}" for k, v in c.most_common()) or "none yet"))
    return out


def evidence_rows(db_path: Path, log_path: Path, days: int = 3) -> list[str]:
    """Which checklist steps the data shows you did, counted ONLY from the current zip's first start onward (SEEN / NOT SEEN /
    CANT TELL), so nothing has to be reported by hand. Reads the debug log and the database; counts, times and event names only."""
    import re
    from collections import Counter

    cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    lines = [
        ln
        for ln in (log_path.read_text(encoding="utf-8", errors="replace").splitlines() if log_path.exists() else [])
        if ln[:10] >= cut
    ]
    # "since": the first start of the build that ran last (app_config carries build=); with no build stamp, the last start.
    cfg = [(i, re.search(r"build=(\S+)", ln)) for i, ln in enumerate(lines) if " app.app_config " in ln]
    cfg = [(i, m.group(1)) for i, m in cfg if m]
    starts = [i for i, ln in enumerate(lines) if " app.app_start" in ln]
    if cfg:
        first_i = next(i for i, b in cfg if b == cfg[-1][1])
        since_i = max([i for i in starts if i <= first_i] or [first_i])
    else:
        since_i = starts[-1] if starts else 0
    mine = lines[since_i:]
    text = "\n".join(mine)
    since = mine[0][:19] if mine else ""
    since_iso = since.replace(" ", "T")
    cmds: dict[str, tuple[int, str]] = {}
    last_phone_day, oc, merged, ex = None, (None, None), 0, {}
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        for t, n, last in conn.execute(
            "SELECT type, COUNT(*), MAX(at) FROM command_log WHERE status='done' AND at>=? GROUP BY type", (since_iso,)
        ):
            cmds[t] = (n, last)
        merged = conn.execute(
            "SELECT COUNT(*) FROM command_log WHERE type='journal.submit' AND code='replaced' AND at>=?", (since_iso,)
        ).fetchone()[0]
        last_phone_day = conn.execute("SELECT MAX(date) FROM tracker_block WHERE device='phone'").fetchone()[0]
        oc = conn.execute("SELECT COUNT(*), COUNT(cited_url) FROM item_claim WHERE status='unchecked'").fetchone()
        one = lambda sql, a=(): conn.execute(sql, a).fetchone()[0]  # noqa: E731
        ex.update(
            queue=one("SELECT COUNT(*) FROM pick_reserve"),
            slots=dict(
                conn.execute(
                    "SELECT slot, COUNT(*) FROM pick WHERE date>=date('now','-3 day') AND id NOT IN (SELECT pick_id FROM pick_reserve) GROUP BY slot"
                ).fetchall()
            ),
            direct=one(
                "SELECT COUNT(*) FROM pick WHERE reason='Picked at random from the library' AND date>=date('now','-3 day')"
            ),
            reshow=one("SELECT COUNT(*) FROM pick WHERE slot=4"),
            recall_due=one("SELECT COUNT(*) FROM recall WHERE answered_at IS NULL AND due<=date('now')"),
            recall_done=one("SELECT COUNT(*) FROM recall WHERE answered_at IS NOT NULL"),
            recall_ok=one("SELECT COUNT(*) FROM recall WHERE correct=1"),
            claims=dict(conn.execute("SELECT status, COUNT(*) FROM item_claim GROUP BY status").fetchall()),
            bandit=one("SELECT COUNT(*) FROM learn_bandit"),
            lost=dict(
                conn.execute(
                    "SELECT status||':'||COALESCE(code,''), COUNT(*) FROM command_log WHERE status<>'done' AND at>=? GROUP BY 1",
                    (since_iso,),
                ).fetchall()
            ),
            review=one("SELECT COUNT(*) FROM episode WHERE status='needs_review' AND date>=date('now','-14 day')"),
        )
        conn.close()
    except sqlite3.Error:
        pass
    try:
        shell = re.search(
            r'SHELL = "([^"]+)"', (ROOT / "cloud" / "app" / "version.js").read_text(encoding="utf-8")
        ).group(1)
    except (OSError, AttributeError):
        shell = None

    def cmd(*types):
        return sum(cmds.get(t, (0, ""))[0] for t in types), max((cmds.get(t, (0, ""))[1] for t in types), default="")

    out: list[str] = [
        f"counted from: {since or 'no app start in the log'}  build={cfg[-1][1] if cfg else 'no stamp (old build)'}  phone shell expected={shell or '?'}"
    ]

    def row(step, seen, detail):
        out.append(f"{step:<34} {'SEEN' if seen else ('NOT SEEN' if seen is False else 'CANT TELL'):<9} {detail}")

    row("new zip running (app start)", bool(starts) and bool(mine), f"started {since}")
    opened = re.findall(r"phone\.app_opened \S+ shell=(\S+)", text)
    row(
        "phone app is the new version",
        None if shell is None else shell in opened,
        f"phone opens since then: {', '.join(sorted(set(opened))) or 'none'} (new = {shell})",
    )
    row(
        "5 repeated Save",
        True if merged else None,
        f"{merged} quick repeated saves were merged into one analysis (code replaced)"
        if merged
        else "cannot tell: no merged saves seen; tell me what the button said",
    )
    off = re.findall(r"^(\S+ \S+) phone\.connection offline", text, re.M)
    on = re.findall(r"^(\S+ \S+) phone\.connection online", text, re.M)
    done = re.findall(r"^(\S+ \S+) app\.phone_command type=journal_submit status=done", text, re.M)
    row(
        "6 airplane mode",
        bool(off and on and done),
        f"offline {off[-1] if off else '-'}, online {on[-1] if on else '-'}, last journal analysed {done[-1] if done else '-'}",
    )
    n, last = cmd("week.rate", "episode.assign", "learn.more", "status.check")
    row(
        "8 new phone screens",
        n > 0,
        ", ".join(
            f"{t}={cmds[t][0]}"
            for t in ("week.rate", "episode.assign", "learn.more", "status.check", "appclass.set")
            if t in cmds
        )
        or "none done yet",
    )
    n, last = cmd("profile.save")  # step 10 is a Setup step saved from the phone; app-class taps are step 8
    row(
        "10 Setup on the phone",
        n > 0,
        f"{n} step saves, last {last or '-'}"
        + (
            "" if n else " (appclass.set=%s does not count)" % cmds["appclass.set"][0] if "appclass.set" in cmds else ""
        ),
    )
    steps = re.findall(r"app\.status_steps .*", text)
    row(
        "12 Check system timings",
        bool(steps),
        steps[-1][:120] if steps else "press Sync now on the phone or Sync and check now on the laptop once",
    )
    pg = Counter(m.group(1) for m in re.finditer(r"(?:app\.page name=|phone\.page )([a-z]+)", text))
    row(
        "11 page-open log filling",
        sum(pg.values()) > 0,
        ", ".join(f"{k}={v}" for k, v in pg.most_common(7)) or "no page lines",
    )
    from datetime import date as _d

    age = (_d.today() - _d.fromisoformat(last_phone_day)).days if last_phone_day else None
    row(
        "15 phone tracking data fresh",
        None if age is None else age <= 1,
        f"newest phone tracker day {last_phone_day or 'none'}" + (f" ({age} days ago)" if age is not None else ""),
    )
    oll = re.findall(r"app\.ollama_ok purpose=journal_extract model=(\S+) seconds=([\d.]+) .*?gpu_pct=(\d+)", text)
    row(
        "model: journal analysis speed",
        bool(oll),
        f"last: model={oll[-1][0]} {oll[-1][1]} s gpu={oll[-1][2]}%"
        if oll
        else "no journal analysed since the new zip started",
    )
    lab = re.findall(r"app\.labelled pairs=(\d+) batch=(\d+) calls=(\d+) fallback=(\d+)", text)
    row(
        "16 labelling speed (batched)",
        bool(lab),
        (
            f"last: pairs={lab[-1][0]} batch={lab[-1][1]} calls={lab[-1][2]} fallback={lab[-1][3]}"
            if lab
            else "nothing labelled since the new zip started"
        ),
    )
    cl = re.findall(r"app\.claims_checked .*", text)
    row(
        "claims",
        None if oc[0] is None else bool(oc[1]),
        f"open={oc[0]} with_link={oc[1]}; last check: {cl[-1][:150] if cl else 'none'}",
    )
    # M8-M10 (phone v15): what the data shows about the new Learn behaviour, so nothing has to be reported by hand
    sl = ex.get("slots") or {}
    n, _ = cmd("learn.more")
    row(
        "learn: queue and Load more",
        None if not ex else (n > 0),
        f"learn.more done={n}; hidden queue now={ex.get('queue', '?')}; cards shown in the last 3 days by slot {sl or 'none'}",
    )
    n, _ = cmd("learn.direct")
    row(
        "learn: random library cards",
        None if not ex else (n > 0),
        f"learn.direct done={n}; adopted random picks (3 days)={ex.get('direct', '?')}; failed or refused commands: {ex.get('lost') or 'none'}",
    )
    n, _ = cmd("learn.recall")
    row(
        "learn: recall questions",
        None if not ex else (n > 0 or ex.get("recall_done", 0) > 0),
        f"answered={ex.get('recall_done', '?')} (correct {ex.get('recall_ok', '?')}), due and unanswered={ex.get('recall_due', '?')}",
    )
    row(
        "learn: cards shown again (slot 4)",
        None if not ex else (ex.get("reshow", 0) > 0),
        f"re-shown picks so far={ex.get('reshow', '?')} (needs a card rated Helped and 14 days)",
    )
    row(
        "learn: badges",
        None if not ex else bool(ex.get("claims")),
        f"claim rows by status {ex.get('claims') or 'none'}; learned preferences (source/area rows)={ex.get('bandit', '?')}",
    )
    n, _ = cmd("episode.confirm", "episode.reject", "model.quotas", "model.reset")
    pgs = {k: pg.get(k, 0) for k in ("review", "privacy", "model")}
    row(
        "review / privacy / my model",
        None if not ex else (n > 0 or any(pgs.values())),
        f"confirm/reject/quotas/reset done={n}; page opens {pgs}; episodes waiting for review={ex.get('review', '?')}",
    )
    big = re.findall(r"app\.snap_largest name=(\S+) kb=(\d+)", text)
    rej = len(re.findall(r"app\.push_rejected", text))
    row(
        "sync: biggest record and refusals",
        bool(big) and rej == 0,
        f"largest {max(big, key=lambda b: int(b[1])) if big else 'none'} KB (limit 64); push_rejected lines={rej}",
    )
    row("13 GitHub private/untracked", None, "not visible from the app: tell me when done")
    return out


def main() -> int:
    parts = [f"=== run {datetime.now():%Y-%m-%d %H:%M:%S} ==="]
    parts += ["--- environment ---", *environment_rows()]
    parts += ["--- pages opened, last 14 days ---", *page_rows(ROOT / "data" / "claude_logs.txt")]
    from needful import config  # imported here: the rest of this script needs only the standard library

    parts += [
        "--- checklist evidence: what this data shows you did (no need to tell me) ---",
        *evidence_rows(config.load().db_path, ROOT / "data" / "claude_logs.txt"),
    ]
    print("[claude_report] tracker usage ...", flush=True)
    parts += ["--- tracker usage, last 7 days (apps and domains) ---", *usage_rows(config.load().db_path)]
    print("[claude_report] profile, episodes, journal ...", flush=True)
    s = config.load()
    parts += ["--- profile, days, episodes, needs, labels ---", *data_rows(s.db_path)]
    sys.path.insert(0, str(HERE))
    import debug_report  # same folder; builds the counts, jobs, last log lines and the last journal entries

    try:
        parts += [
            "--- debug report with the last 5 journal entries ---",
            debug_report.build(s, with_journal=True, journal_n=5),
        ]
    except Exception as e:  # a failing section must not lose the others; the type only
        parts += [f"FAIL  debug report error_type={type(e).__name__}"]
    for title, args in (
        ("smoke (pages + status checks)", ["scripts/smoke.py"]),
        ("activitywatch laptop check", ["scripts/windows/aw_check.py"]),
        ("activitywatch phone probe", ["scripts/windows/aw_android_probe.py"]),
    ):
        print(f"[claude_report] {title} ...", flush=True)
        parts += [f"--- {title} ---", run_script(args)]
    parts.append("=== end run ===")
    text = scrub("\n".join(parts))
    path = ROOT / "data" / "claude_logs.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(text + "\n")
    print(f"\nDone. Send this one file: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
