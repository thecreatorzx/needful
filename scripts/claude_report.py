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
from datetime import datetime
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
    text = re.sub(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}\b", "<secret>", text)  # long random strings
    text = re.sub(r"(?i)\b(password|passphrase|token|secret|api[_ -]?key)\b\s*[:=]\s*\S+", r"\1=<secret>", text)
    text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<ip>", text)
    return re.sub(r"\b[\w-]+\.ts\.net\b", "<tailnet-host>", text)


def run_script(args: list[str], timeout: int = 240) -> str:
    """Output of one of our own scripts. A crash shows only the exit code and the error TYPE (messages can quote text)."""
    try:
        r = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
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
    rows.append("BUILD " + (build.read_text(encoding="utf-8").strip().replace("\n", " ") if build.exists() else "missing"))
    rows.append(f"aw-sync on PATH: {'yes' if shutil.which('aw-sync') else 'no'}")
    rows.append(f"node: {tool_version('node')}   wrangler: {tool_version('wrangler')}")
    ts = shutil.which("tailscale")
    if ts:
        try:  # yes/no only: the output names this machine
            r = subprocess.run([ts, "serve", "status"], capture_output=True, text=True, timeout=20)
            rows.append(f"tailscale serve configured: {'yes' if re.search(r'https?://', r.stdout) else 'no'}")
        except (OSError, subprocess.TimeoutExpired):
            rows.append("tailscale serve configured: unknown")
    else:
        rows.append("tailscale: not on PATH")
    if os.name == "nt":
        ps = shutil.which("powershell")
        if ps:
            try:
                r = subprocess.run([ps, "-NoProfile", "-Command", "Get-ExecutionPolicy -List | Format-Table -HideTableHeaders | Out-String"],
                                   capture_output=True, text=True, timeout=30)
                rows.append("powershell execution policy: " + " | ".join(" ".join(x.split()) for x in r.stdout.splitlines() if x.strip()))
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
        dates = [r[0] for r in con.execute("SELECT DISTINCT date FROM tracker_block ORDER BY date DESC LIMIT ?", (days,))]
        if not dates:
            return ["(no tracker data yet)"]
        out = []
        for d in dates:
            tot = con.execute("SELECT COUNT(*), ROUND(SUM(minutes)), COUNT(DISTINCT device) FROM tracker_block WHERE date=?", (d,)).fetchone()
            out.append(f"{d} blocks={tot[0]} minutes={tot[1]:.0f} devices={tot[2]}")
            for col, name in (("app", "apps"), ("domain", "domains")):
                rows = con.execute(
                    f"SELECT {col}, device, ROUND(SUM(minutes)), COALESCE(MAX(area), '-'), COALESCE(MAX(label_source), 'none') "
                    f"FROM tracker_block WHERE date=? AND {col} IS NOT NULL AND {col} != '' "
                    f"GROUP BY {col}, device ORDER BY SUM(minutes) DESC LIMIT ?", (d, top)).fetchall()
                out += [f"  {name}: " + ("; ".join(f"{a} [{dev}] {m:.0f}min area={ar} label={ls}" for a, dev, m, ar, ls in rows) or "none")]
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
        return [f"--- {title} ({len(rows)}) ---", *("  " + " | ".join("-" if v is None else str(v) for v in r) for r in rows)]

    try:
        out = []
        out += q("profile areas (id, label, description, keywords, divisions, archived, found_in_data)",
                 "SELECT area_id, label, description, keywords, icatus_divisions, archived, found_in_data FROM profile_area ORDER BY sort, area_id")
        out += q("profile values (key, value, source)", "SELECT key, value, source FROM profile_value ORDER BY key")
        out += q("profile anchors (name, time)", "SELECT name, time FROM profile_anchor ORDER BY sort, id")
        out += q("profile topics (rank, name)", "SELECT rank, name FROM profile_topic ORDER BY rank")
        out += q("onboarding", "SELECT onboarding_state, step FROM profile_meta")
        out += q("days (date, wake, sleep, energy, mood, reliability, phase)",
                 "SELECT date, wake, sleep, energy, mood, reliability, phase FROM day ORDER BY date DESC LIMIT ?", (days,))
        out += q("episodes (date, start-end, min, area, div, source, status, feeling, energy, conflict | activity)",
                 "SELECT date, COALESCE(start,'?') || '-' || COALESCE(end,'?'), minutes, area, icatus_division, source, status, feeling, energy, "
                 "conflict, activity FROM episode WHERE date >= (SELECT MIN(date) FROM (SELECT DISTINCT date FROM episode ORDER BY date DESC LIMIT ?)) "
                 "ORDER BY date, COALESCE(start,'')", (days,))
        out += q("needs (date, area, actual_min_7d, target_min_7d, gap, coverage_days)",
                 "SELECT date, area, actual_minutes_7d, target_minutes_7d, gap, coverage_days FROM need "
                 "WHERE date = (SELECT MAX(date) FROM need) ORDER BY area")
        out += q("weekly ratings (week, area, rating)", "SELECT week, area, rating FROM weekly_rating ORDER BY week DESC, area LIMIT 40")
        out += q("do feedback (date, area, answer)", "SELECT date, area, answer FROM do_feedback ORDER BY id DESC LIMIT 40")
        out += q("phone commands (type, status, code, count, last)",
                 "SELECT type, status, code, COUNT(*), MAX(at) FROM command_log GROUP BY type, status, code ORDER BY MAX(at) DESC")
        out += q("tracker days read (date, read_at, ingest_version)",
                 "SELECT date, read_at, ingest_version FROM tracker_day_read ORDER BY date DESC LIMIT 20")
        out += q("last system check (at)", "SELECT at FROM app_kv WHERE name='last_check'")
        out += q("label cache (key, division, area, source)", "SELECT key, icatus_division, area, source FROM label_cache ORDER BY key LIMIT 300")
        return out
    finally:
        con.close()


def main() -> int:
    parts = [f"=== run {datetime.now():%Y-%m-%d %H:%M:%S} ==="]
    parts += ["--- environment ---", *environment_rows()]
    from needful import config  # imported here: the rest of this script needs only the standard library
    print("[claude_report] tracker usage ...", flush=True)
    parts += ["--- tracker usage, last 7 days (apps and domains) ---", *usage_rows(config.load().db_path)]
    print("[claude_report] profile, episodes, journal ...", flush=True)
    s = config.load()
    parts += ["--- profile, days, episodes, needs, labels ---", *data_rows(s.db_path)]
    sys.path.insert(0, str(HERE))
    import debug_report  # same folder; builds the counts, jobs, last log lines and the last journal entries
    try:
        parts += ["--- debug report with the last 5 journal entries ---", debug_report.build(s, with_journal=True, journal_n=5)]
    except Exception as e:  # a failing section must not lose the others; the type only
        parts += [f"FAIL  debug report error_type={type(e).__name__}"]
    for title, args in (("smoke (pages + status checks)", ["scripts/smoke.py"]),
                        ("activitywatch laptop check", ["scripts/windows/aw_check.py"]),
                        ("activitywatch phone probe", ["scripts/windows/aw_android_probe.py"])):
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
