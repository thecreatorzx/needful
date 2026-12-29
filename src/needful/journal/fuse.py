"""M4 fusion of journal episodes and tracker blocks. One clock minute belongs to at most one episode.

The core (`fuse`) is pure: it works on a 1440-slot map of the journal day (04:00 to 04:00) where each
minute has one owner. `fuse_day` is the database glue and is safe to re-run.
"""

import json
import math
import re
from datetime import date, datetime, time, timedelta

from needful import blocklist

# Friendly names for tracker rows, so a row says "VS Code" and not "Code.exe". Names only: no category is implied.
# Add or change entries under fusion.app_names in config.yaml (keys are lower-case program or package names).
APP_NAMES = {
    "code.exe": "VS Code",
    "code": "VS Code",
    "chrome.exe": "Chrome",
    "com.android.chrome": "Chrome",
    "explorer.exe": "File Explorer",
    "windowsterminal.exe": "Windows Terminal",
    "powershell.exe": "PowerShell",
    "pwsh.exe": "PowerShell",
    "cmd.exe": "Command Prompt",
    "msedge.exe": "Edge",
    "firefox.exe": "Firefox",
    "notepad.exe": "Notepad",
    "slack.exe": "Slack",
    "spotify.exe": "Spotify",
    "discord.exe": "Discord",
    "com.google.android.youtube": "YouTube",
    "com.whatsapp": "WhatsApp",
    "com.instagram.android": "Instagram",
    "com.anthropic.claude": "Claude",
}


def app_name(app, extra=None):
    """Display name for an app: the mapped friendly name, else the program name without '.exe', else as recorded."""
    if not app:
        return app
    key = str(app).strip().lower()
    names = {**APP_NAMES, **{str(k).lower(): v for k, v in (extra or {}).items()}}
    if key in names:
        return names[key]
    return app[:-4] if key.endswith(".exe") else app


def is_merged(e: dict) -> bool:
    """A journal entry the tracker already shows (no clock time, no minutes of its own, linked to tracker blocks). It is
    not listed or counted: the tracker rows carry the time. Marked this way because the status column is a fixed list."""
    return (
        e.get("source") == "both"
        and e.get("minutes") is None
        and not e.get("start")
        and bool(e.get("tracker_block_ids"))
    )


COUNTED = ("auto", "confirmed")  # only these statuses count toward totals
N = 1440
CATCH_ALL = "other"  # same id as profile.store.CATCH_ALL


def _dt(s: str | None) -> datetime | None:
    if not s:
        return None
    d = datetime.fromisoformat(s)
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d  # stored times are local and naive


_GENERIC = {
    "www",
    "com",
    "org",
    "net",
    "edu",
    "gov",
    "exe",
    "app",
    "apps",
    "android",
    "google",
    "microsoft",
    "windows",
    "mobile",
    "browser",
    "chrome",
    "firefox",
    "msedge",
    "edge",
    "the",
}


def _names(b: dict) -> list[str]:
    """Words that name what a tracker block was: the site for a browser tab, else the app/package."""
    src = (b.get("domain") or b.get("app") or "").lower()
    return [t for t in re.split(r"[^a-z0-9]+", src) if len(t) >= 4 and t not in _GENERIC]


def _mentions(b: dict, text: str) -> bool:
    return any(re.search(rf"(?<![a-z0-9]){re.escape(t)}s?(?![a-z0-9])", text) for t in _names(b))


def journal_minutes(e: dict) -> float | None:
    """The journal's own number: clock difference, else the stated duration, else unknown."""
    s, t = _dt(e.get("start")), _dt(e.get("end"))
    if s and t and t > s:
        return (t - s).total_seconds() / 60
    return e.get("stated_minutes")


def _span(start, end, base: datetime) -> tuple[int, int] | None:
    a, b = _dt(start), _dt(end)
    if not (a and b and b > a):
        return None
    lo = max(math.floor((a - base).total_seconds() / 60), 0)
    hi = min(math.ceil((b - base).total_seconds() / 60), N)
    return (lo, hi) if hi > lo else None


def fuse(episodes: list[dict], blocks: list[dict], day: date, cfg: dict, hour: int = 4):
    """episodes: journal-side rows (id, start, end, area, status, minutes). blocks: tracker rows.
    Returns ({episode id: updates}, [new tracker-only episodes])."""
    f = cfg.get("fusion", {})
    min_overlap = f.get("min_overlap", 0.5)
    ratio = f.get("conflict_ratio", 0.3)
    keep_min = f.get("tracker_only_min_minutes", 10)
    base = datetime.combine(day, time(hour))
    owner: list[tuple | None] = [None] * N
    tracked = [False] * N

    by_id = {e["id"]: e for e in episodes}
    out = {
        e["id"]: {"source": "journal", "minutes": journal_minutes(e), "conflict": 0, "tracker_block_ids": None}
        for e in episodes
    }

    # 1. verified journal episodes with clock times claim their minutes, earliest first
    placed: dict[int, dict] = {}
    spans = {}
    for e in episodes:
        sp = _span(e["start"], e["end"], base) if e["status"] in COUNTED else None
        if sp:
            spans[e["id"]] = sp
    for e in sorted((e for e in episodes if e["id"] in spans), key=lambda e: (spans[e["id"]][0], e["id"])):
        lo, hi = spans[e["id"]]
        st = {"area": e["area"], "lo": lo, "hi": hi, "lost": 0, "agree": 0, "hits": set(), "disputed": False}
        for m in range(lo, hi):
            if owner[m] is None:
                owner[m] = ("j", e["id"])
            else:
                st["lost"] += 1  # an earlier episode already owns this minute
        placed[e["id"]] = st

    # 2. tracker blocks, earliest first: agree with the journal, win on a rule label, or are disputed
    blocks = sorted(blocks, key=lambda b: (b["start"], b["id"]))
    for i, b in enumerate(blocks):
        sp = _span(b["start"], b["end"], base)
        if not sp:
            continue
        for m in range(*sp):
            if tracked[m]:  # overlapping blocks (two devices) must not count a minute twice
                continue
            tracked[m] = True
            o = owner[m]
            if o is None:
                owner[m] = ("t", i)
            elif o[0] == "j":
                st = placed[o[1]]
                if b["area"] is None:
                    continue  # unknown is not disagreement: the journal keeps the minute
                if b["area"] == st["area"]:
                    st["agree"] += 1
                    st["hits"].add(b["id"])
                else:
                    st["disputed"] = True
                    owner[m] = ("t", i) if (b["area"] is not None and b.get("label_source") == "rule") else ("d", i)

    # 2b/2c. A journal entry with NO clock times that the tracker already shows is NOT a second activity: "watched youtube"
    # with youtube in ActivityWatch is the tracker's row, so the entry is absorbed (status "merged", hidden, listed as a note)
    # and the tracker rows stay as they are (with their times, device and minutes), marked source "both".
    # Only what the tracker cannot see (lunch, going out, work on another device) stays a journal row.
    #  2b: the entry names an app or site the tracker saw (aliases: "utube" = "youtube").
    #  2c: the entry names none, but has a real area (not the catch-all "other") with tracker time in that area.
    # The tracker is the record: minutes are never taken from the journal. A big gap to what the journal said is a conflict.
    def norm(e):
        text = f"{e.get('activity') or ''} {e.get('evidence_quote') or ''}".lower()
        for a, w in f.get("aliases", {}).items():
            text = re.sub(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9])", w, text)
        return text

    loose_eps = sorted(
        (e for e in episodes if e["status"] in COUNTED and e["id"] not in spans and e.get("area")),
        key=lambda e: e["id"],
    )
    mentioned: dict[int, list[int]] = {}  # tracker block index -> journal entries that describe it
    conflict_blocks: set[int] = set()
    groups: dict[frozenset, list[dict]] = {}
    unnamed = []
    for e in loose_eps:
        text = norm(e)
        bidx = {
            o[1]
            for o in owner
            if o and o[0] == "t" and blocks[o[1]]["area"] in (None, e["area"]) and _mentions(blocks[o[1]], text)
        }
        if bidx:
            groups.setdefault(frozenset(bidx), []).append(e)
        elif e["area"] != CATCH_ALL:
            unnamed.append(e)
    for e in unnamed:
        taken = {i for i in mentioned} | {i for k in groups for i in k}
        bidx = {o[1] for o in owner if o and o[0] == "t" and blocks[o[1]]["area"] == e["area"] and o[1] not in taken}
        if bidx:
            groups.setdefault(frozenset(bidx), []).append(e)
    for bidx, eps in groups.items():
        got = sum(1 for o in owner if o and o[0] == "t" and o[1] in bidx)
        ids = json.dumps(sorted(blocks[i]["id"] for i in bidx))
        said = [journal_minutes(e) for e in eps]
        total_said = sum(said) if all(said) else None
        if total_said and abs(got - total_said) / total_said > ratio:
            conflict_blocks |= bidx
        for e in eps:
            # absorbed: no minutes of its own (the tracker rows carry them); see is_merged()
            out[e["id"]].update(source="both", minutes=None, tracker_block_ids=ids, conflict=0)
        for i in bidx:
            mentioned.setdefault(i, []).extend(e["id"] for e in eps)

    # 3. finish the placed journal episodes
    for eid, st in placed.items():
        span_len = st["hi"] - st["lo"]
        flagged = st["lost"] > 0 or st["disputed"]
        if st["agree"] > 0 and st["agree"] / span_len >= min_overlap:
            out[eid].update(
                source="both",
                minutes=float(st["agree"]),
                tracker_block_ids=json.dumps(sorted(st["hits"])),
                conflict=int(flagged or abs(st["agree"] - span_len) / span_len > ratio),
            )
        else:
            owned = sum(1 for m in range(st["lo"], st["hi"]) if owner[m] == ("j", eid))
            out[eid].update(minutes=float(owned), conflict=int(flagged))

    # 4. leftover tracker minutes become tracker-only episodes (disputed ones wait for review)
    # Pieces of one session (same app/site and area) within fusion.join_gap_minutes of each other become ONE row, even when
    # a short run of another app sits between them (a phone launcher blip, a laptop tab): the row spans them, its Min is
    # only the app's own tracked minutes, and the other app's minutes stay its own.
    gap = f.get("join_gap_minutes", 10)

    def sig(o):
        b = blocks[o[1]]
        return (o[0], b.get("device"), b.get("app"), b.get("domain"), b["area"])  # phone and laptop never merge

    new, consumed = [], [False] * N
    for m in range(N):
        o = owner[m]
        if consumed[m] or not o or o[0] == "j":
            continue
        s, k, last, mins, ids, bix = sig(o), m, m, 0, [], set()
        while k < N:
            ok = owner[k]
            if ok and ok[0] in ("t", "d") and sig(ok) == s and not consumed[k]:
                consumed[k] = True
                bix.add(ok[1])
                mins, last, k = mins + 1, k, k + 1
                if blocks[ok[1]]["id"] not in ids:
                    ids.append(blocks[ok[1]]["id"])
                continue
            g = 0  # minutes that are empty or another app's tracker time (never the journal's) between two pieces
            while (
                k + g < N
                and g <= gap
                and not (owner[k + g] and owner[k + g][0] == "j")
                and not (
                    owner[k + g] and owner[k + g][0] in ("t", "d") and sig(owner[k + g]) == s and not consumed[k + g]
                )
            ):
                g += 1
            nxt = owner[k + g] if k + g < N else None
            if 0 < g <= gap and nxt and nxt[0] in ("t", "d") and sig(nxt) == s and not consumed[k + g]:
                k += g
                continue
            break
        end = last + 1
        if mins >= keep_min:
            b = blocks[o[1]]
            disputed = o[0] == "d"
            ments = [eid for i in sorted(bix) for eid in mentioned.get(i, [])]
            first = by_id.get(ments[0]) if ments else None  # the journal entry that describes this tracker row
            area = b["area"] or (first["area"] if first else None)  # an unlabelled app takes the journal's area
            area_ok = area is not None and not disputed
            label = " ".join(
                x
                for x in (
                    app_name(b.get("app"), f.get("app_names")),
                    f"({b['domain']})" if b.get("domain") else None,
                    f"[{b['device']}]" if b.get("device") else None,
                )
                if x
            )
            new.append(
                {
                    "date": day.isoformat(),
                    "start": (base + timedelta(minutes=m)).isoformat(timespec="minutes"),
                    "end": (base + timedelta(minutes=end)).isoformat(timespec="minutes"),
                    "stated_text": None,
                    "stated_minutes": None,
                    "minutes": float(mins),
                    "activity": label or "tracked time",
                    "icatus_division": b.get("icatus_division") or (first or {}).get("icatus_division"),
                    "area": area,
                    "feeling": None,
                    "energy": None,
                    "source": "tracker",  # journal_id set = the journal also mentioned it (shown as both)
                    "inferred_fields": "[]",
                    "evidence_quote": (first or {}).get("evidence_quote"),
                    "confidence": 0.8 if (b.get("label_source") == "rule" or first) else 0.6,
                    "status": "auto" if area_ok else "needs_review",
                    "conflict": int(disputed or any(i in conflict_blocks for i in bix)),
                    "journal_id": (first or {}).get("journal_id"),
                    "tracker_block_ids": json.dumps(sorted(ids)),
                }
            )
    return out, new


EP_INSERT = [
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


def _decided(decided: list[dict], e: dict) -> tuple[str, str | None] | None:
    """(status, area) of the earlier user decision whose time range overlaps this new episode most.
    Same area only, except: a new episode with NO area also takes a confirmed decision that gave one (tap-to-assign),
    otherwise the user's area would be lost on every rebuild. Matched by overlap, not exact times: a later ingest can
    stretch a block. Never by block id (ids change)."""
    a, b = _dt(e["start"]), _dt(e["end"])
    best, best_d = 0.0, None
    for o in decided:
        if not o["start"] or not o["end"]:
            continue
        if o["area"] != e["area"] and not (e["area"] is None and o["area"] is not None and o["status"] == "confirmed"):
            continue
        ov = (min(b, _dt(o["end"])) - max(a, _dt(o["start"]))).total_seconds()
        if ov > best:
            best, best_d = ov, (o["status"], o["area"])
    return best_d


def fuse_day(conn, day: date, cfg: dict, hour: int = 4) -> None:
    """Recompute one day's fusion from the journal episodes and tracker blocks. Idempotent."""
    d = day.isoformat()
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")  # read, delete and re-insert as one unit: the job thread may fuse the same day
    # a user's confirmed/rejected choice on a tracker-only episode must survive the rebuild below
    decided = [
        dict(r)
        for r in conn.execute(
            "SELECT start, end, area, status FROM episode WHERE date=? AND source='tracker' "
            "AND status IN ('confirmed','rejected')",
            (d,),
        )
    ]
    conn.execute("DELETE FROM episode WHERE date=? AND source='tracker'", (d,))
    rows = [dict(r) for r in conn.execute("SELECT * FROM episode WHERE date=? AND source IN ('journal','both')", (d,))]
    blocks = [dict(r) for r in conn.execute("SELECT * FROM tracker_block WHERE date=?", (d,))]
    out, new = fuse(rows, blocks, day, cfg, hour)  # starts from the journal's own numbers every time
    for eid, u in out.items():
        conn.execute(
            "UPDATE episode SET source=?, minutes=?, conflict=?, tracker_block_ids=? WHERE id=?",
            (u["source"], u["minutes"], u["conflict"], u["tracker_block_ids"], eid),
        )
    for e in new:
        prior = _decided(decided, e)
        if prior:
            e["status"], e["area"] = prior
        conn.execute(
            f"INSERT INTO episode({','.join(EP_INSERT)}) VALUES ({','.join('?' * len(EP_INSERT))})",
            [e[c] for c in EP_INSERT],
        )
    conn.commit()


def day_check(conn, day: date) -> dict:
    """Counted minutes must not exceed the time awake (wake to sleep), or 24 h when unknown."""
    d = day.isoformat()
    counted = conn.execute(
        "SELECT COALESCE(SUM(minutes),0) FROM episode WHERE date=? AND status IN ('auto','confirmed') "
        "AND minutes IS NOT NULL",
        (d,),
    ).fetchone()[0]
    r = conn.execute("SELECT wake, sleep FROM day WHERE date=?", (d,)).fetchone()
    limit = N
    if r and r["wake"] and r["sleep"]:
        awake = (_dt(r["sleep"]) - _dt(r["wake"])).total_seconds() / 60
        if awake > 0:
            limit = awake
    return {"counted": counted, "limit": limit, "ok": counted <= limit}


def timeline(conn, day: date) -> dict:
    eps = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM episode WHERE date=? ORDER BY COALESCE(start,'9999'), id", (day.isoformat(),)
        )
    ]
    for e in eps:
        e["activity"] = blocklist.scrub(
            e["activity"]
        )  # a blocked site name never reaches the page or the phone, whatever is stored
    merged = [e for e in eps if is_merged(e)]
    eps = [e for e in eps if not is_merged(e)]
    return {
        "placed": [e for e in eps if e["start"]],
        "unplaced": [e for e in eps if not e["start"]],
        "merged": merged,
        "check": day_check(conn, day),
    }
