"""Demo mode: `uv run needful --demo` starts the app on MADE-UP data in its own folder (data-demo/), on its own port, with no
background jobs, no cloud and no tracker. Nothing here comes from a real journal or the real database, so it is safe to run
anywhere (also on a shared or borrowed machine) and to look at or screenshot. The data is rebuilt from scratch on every start."""

import os
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from . import config, db, profile
from .content import library
from .needs import calc

PORT = 8766
SHIPPED = ("config.yaml", "areas.yaml", "feeds.yaml", "category_rules.yaml", "routine.yaml", "time_classes.yaml")

JOURNAL = [
    "Morning DSA: two graph problems before work, felt sharp. Office all day, standup and a code review.",
    "Slow start. Interview prep in the evening: system design notes on caching. Skipped the gym.",
    "Long office day. Twenty minutes of DSA at lunch. Scrolled reels on the phone for a while at night.",
    "Good day. DSA after dinner, binary search problems. Called a friend.",
    "Office work, then reading about distributed queues. Evening walk.",
    "Weekend: mock interview in the morning, then a long reel session in the afternoon, regretted it a bit.",
    "Quiet day. Some DSA practice and planning the week.",
]

PART = lambda t, b: {"title": t, "body": b}
DIGESTS = [  # (domain, title, parts, claims, statuses) all invented text
    (
        "www.bbc.co.uk",
        "Central bank holds its main interest rate steady",
        [
            PART(
                "The decision",
                "The central bank kept its main rate at 6.5 percent this quarter, citing inflation that is easing only slowly.",
            ),
            PART(
                "Why it matters",
                "Borrowing costs for homes and small businesses stay where they are, so monthly payments do not change for now.",
            ),
            PART(
                "What to watch",
                "Analysts expect the next review to depend on food prices and on how the currency moves against the dollar.",
            ),
        ],
        [
            ("The main rate stays at 6.5 percent this quarter", "6.5 percent", "https://www.rbi.example/statement"),
            ("Inflation easing only slowly", "4.8 percent", None),
        ],
        ["confirmed", "unchecked"],
    ),
    (
        "www.nature.com",
        "A new method finds graph shortcuts faster",
        [
            PART(
                "The idea",
                "Researchers describe a way to precompute a small set of shortcut edges so that path queries touch far fewer nodes.",
            ),
            PART(
                "The result",
                "On road networks with 20 million nodes the method answered queries about 40 times faster than a standard search.",
            ),
            PART(
                "The catch",
                "Building the shortcuts takes hours and must be repeated when roads change, so it suits mostly static maps.",
            ),
        ],
        [
            ("Queries answered about 40 times faster", "40 times", "https://www.example-journal.example/paper"),
            ("Road networks with 20 million nodes", "20 million", "https://www.example-journal.example/paper"),
        ],
        ["confirmed", "not_found"],
    ),
    (
        "jvns.ca",
        "How a cache really behaves under load",
        [
            PART(
                "Start small",
                "A cache only helps when the same keys are asked for again, so measure the hit rate before adding more memory.",
            ),
            PART(
                "Evictions",
                "When the hottest 10 percent of keys fit in memory, hit rates stay high; when they do not, latency climbs sharply.",
            ),
            PART("Try it", "Log hits and misses for a day, then plot the miss rate against the cache size."),
        ],
        [("The hottest 10 percent of keys decide the hit rate", "10 percent", None)],
        ["unchecked"],
    ),
    (
        "www.nature.com",
        "Sleep timing and learning: what a large study found",
        [
            PART("The study", "About 3,000 students tracked their sleep for a term and sat the same exam."),
            PART(
                "The pattern",
                "Regular bedtimes predicted higher scores more strongly than total hours, though the effect was modest.",
            ),
            PART("Limits", "The data is observational, so it cannot show that changing bedtime would change results."),
        ],
        [("About 3,000 students took part", "3,000", "https://www.example-journal.example/sleep")],
        ["inconclusive"],
    ),
    (
        "www.bbc.co.uk",
        "Why short videos are hard to put down",
        [
            PART(
                "Design",
                "Autoplay and an endless feed remove the natural stopping points that books and episodes have.",
            ),
            PART(
                "Attention",
                "Small experiments link heavy use to slightly worse focus, but the evidence is mixed and mostly correlational.",
            ),
            PART(
                "A habit",
                "Setting one fixed stopping rule, such as a timer or a finite playlist, is the simplest change to try.",
            ),
        ],
        [],
        [],
    ),
    (
        "jvns.ca",
        "Notes on reading a stack trace slowly",
        [
            PART("Read bottom up", "Start at the line in your own code, then work outward to see what called it."),
            PART("Ignore the noise", "Library frames are rarely the bug; look for the first frame you wrote."),
            PART("Reproduce", "Write the smallest input that triggers the same error before changing anything."),
        ],
        [],
        [],
    ),
]
Q = {
    "q": "What decides how well a cache works?",
    "options": ["Its colour", "How often the same keys repeat", "The server brand"],
    "correct": 1,
    "explanation": "Hits only happen when keys repeat.",
    "key_phrase": "same keys",
}


class _Cloud:
    def __init__(self, items):
        self.items = items

    def get(self, path):
        return {"items": self.items, "cursor": len(self.items), "more": False, "epoch": 1}


def home_dir(root: Path | None = None) -> Path:
    return (root or config.project_root()) / "data-demo"


def prepare(root: Path | None = None, today: date | None = None) -> Path:
    """Builds data-demo/ from scratch and returns the folder to use as NEEDFUL_HOME."""
    root = root or config.project_root()
    today = today or date.today()
    home = home_dir(root)
    if home.exists():
        shutil.rmtree(home)
    (home / "data").mkdir(parents=True)
    for n in SHIPPED:
        if (root / n).exists():
            shutil.copy(root / n, home / n)
    (home / "config.local.yaml").write_text(
        yaml.safe_dump({"server": {"port": PORT}, "cloud": {"url": None}}), encoding="utf-8"
    )
    s = config.load(home)
    conn = db.connect(s.db_path)
    db.migrate(conn)
    profile.store.seed_if_empty(conn, s.areas)
    _profile(conn)
    _days(conn, s, today)
    _library(conn, s, today)
    conn.commit()
    conn.close()
    return home


def _profile(conn) -> None:
    st = profile.store
    for k, v in {
        "area.dsa.weekly_hours": 6,
        "area.dsa.class": "invest",
        "area.dsa.better_3m": "Solve medium graph problems calmly",
        "area.interview_prep.weekly_hours": 4,
        "area.interview_prep.class": "invest",
        "area.office_work.class": "maintain",
        "area.other.class": "rest",
        "routine.quiet_start": "23:00",
        "routine.quiet_end": "06:30",
        "goal.sentence": "Become a calm, well-prepared backend engineer.",
        "appclass.phone.Instagram": "drain",
    }.items():
        st.set_value(conn, k, v)
    conn.execute("DELETE FROM profile_anchor")
    for i, (n, t) in enumerate([("Morning", "07:30"), ("Lunch", "13:00"), ("Commute", "18:30"), ("Evening", "21:00")]):
        conn.execute("INSERT INTO profile_anchor(name, time, sort) VALUES (?,?,?)", (n, t, i))
    conn.execute("DELETE FROM profile_topic")
    for i, n in enumerate(["Backend engineering", "Careers", "Sleep and focus"]):
        conn.execute("INSERT INTO profile_topic(name, rank) VALUES (?,?)", (n, i))
    profile.onboarding._set_state(conn, "done", 0)


def _days(conn, s, today: date) -> None:
    plan = [  # minutes per area for each of the last 7 days (oldest first)
        {"office_work": 480, "dsa": 75, "other": 60},
        {"office_work": 420, "interview_prep": 50, "other": 90},
        {"office_work": 500, "dsa": 20, "other": 70},
        {"office_work": 460, "dsa": 80, "other": 50},
        {"office_work": 440, "interview_prep": 40, "other": 60},
        {"interview_prep": 60, "other": 200},
        {"dsa": 45, "other": 90},
    ]
    for i, mins in enumerate(plan):
        d = (today - timedelta(days=len(plan) - i)).isoformat()
        jid = conn.execute(
            "INSERT INTO journal(date, text, saved_at, extracted_at, model) VALUES (?,?,?,?, 'demo')",
            (d, JOURNAL[i], f"{d}T22:00:00", f"{d}T22:01:00"),
        ).lastrowid
        conn.execute(
            "INSERT INTO day(date, journal_id, mood, energy, reliability, phase) VALUES (?,?,?,?, 'fresh', 'picks')",
            (
                d,
                jid,
                4 if i != 2 else 3,
                3,
            ),
        )
        for area, m in mins.items():
            conn.execute(
                "INSERT INTO episode(date, minutes, area, activity, source, status, journal_id, feeling, energy, icatus_division) "
                "VALUES (?,?,?,?, 'journal', 'auto', ?, 1, 3, 6)",
                (d, m, area, f"demo {area}", jid),
            )
        if i in (2, 5):  # phone reels, from the tracker
            b = conn.execute(
                "INSERT INTO tracker_block(date, start, end, minutes, device, app, area) VALUES (?,?,?,?, 'phone', 'Instagram', 'other')",
                (d, f"{d}T22:10", f"{d}T23:10", 60),
            ).lastrowid
            conn.execute(
                "INSERT INTO episode(date, minutes, area, source, status, tracker_block_ids, icatus_division) VALUES (?,60,'other','tracker','auto',?,7)",
                (d, f"[{b}]"),
            )
    d = today.isoformat()  # today: a few episodes with clock times so the Timeline has something to show
    jid = conn.execute(
        "INSERT INTO journal(date, text, saved_at, extracted_at, model) VALUES (?,?,?,?, 'demo')",
        (d, "Early DSA before work, then the office until lunch.", f"{d}T09:00:00", f"{d}T09:01:00"),
    ).lastrowid
    conn.execute(
        "INSERT INTO day(date, journal_id, mood, energy, reliability, phase) VALUES (?,?,4,3,'fresh','picks')", (d, jid)
    )
    for st, en, area, mins, act in [
        ("07:30", "08:15", "dsa", 45, "Two graph problems"),
        ("09:30", "13:00", "office_work", 210, "Standup, code review, tickets"),
        ("13:00", "13:30", "other", 30, "Lunch and a walk"),
    ]:
        conn.execute(
            "INSERT INTO episode(date, start, end, minutes, area, activity, source, status, journal_id, feeling, energy, icatus_division) "
            "VALUES (?,?,?,?,?,?, 'journal', 'auto', ?, 1, 3, 6)",
            (d, f"{d}T{st}", f"{d}T{en}", mins, area, act, jid),
        )
    now = datetime.combine(today, datetime.min.time()).replace(hour=9)
    calc.save(conn, today, calc.compute(conn, today, profile.store.areas(conn), s.cfg), now)


def _library(conn, s, today: date) -> None:
    items, pub = [], today.isoformat()
    for n, (domain, title, parts, claims, _st) in enumerate(DIGESTS, 1):
        items.append(
            {
                "url": f"https://{domain}/demo-{n}",
                "title": title,
                "publisher": domain.replace("www.", ""),
                "published": pub,
                "parts": parts,
                "fact": None,
                "action": "Try it today for ten minutes.",
                "questions": [Q],
                "signals": {"v": 2, "rules": 1, "sent": 3, "kept": 3, "dated": True},
                "claims": [{"text": t, "figure": f, "cited_url": u} for t, f, u in claims],
            }
        )
    library.pull(conn, _Cloud(items), s.areas, datetime.combine(today, datetime.min.time()).replace(hour=9))
    for n, (_d, _t, _p, claims, statuses) in enumerate(DIGESTS, 1):
        iid = conn.execute("SELECT id FROM item WHERE url LIKE ?", (f"%/demo-{n}",)).fetchone()[0]
        for i, st in enumerate(statuses):
            ev = (
                None
                if st == "unchecked"
                else "rbi.example"
                if "rbi" in (claims[i][2] or "")
                else "example-journal.example"
            )
            conn.execute("UPDATE item_claim SET status=?, evidence=? WHERE item_id=? AND idx=?", (st, ev, iid, i))


def activate() -> Path:
    """Called by `needful --demo`: builds the demo folder and points the app at it (before config is loaded)."""
    home = prepare()
    os.environ["NEEDFUL_HOME"] = str(home)
    os.environ["NEEDFUL_NO_JOBS"] = "1"
    os.environ["NEEDFUL_DEMO"] = "1"
    return home
