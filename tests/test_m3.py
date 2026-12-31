from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from needful import config, db
from needful.api.main import create_app
from needful.journal import extract, store
from needful.llm import FakeLLM

DAY = date(2026, 12, 3)
AREAS = config.load().areas

JOURNAL = (
    "Woke at 07:30. Stand-up and tickets from 10:00 to 12:30, felt fine. "
    "Spent about 2 hours on leetcode graph problems, felt great. "
    "Read a book for a while, calm. "
    "Mock interview and system design practice from 22:00 to 00:30, tired. "
    "I must send the resume by 2026-12-10. Slept at 01:00."
)

REPLY = {
    "day": {"wake": "07:30", "sleep": "01:00", "energy": 3, "mood": 4, "note": None},
    "episodes": [
        {
            "start": "10:00",
            "end": "12:30",
            "stated_text": None,
            "activity": "Stand-up and tickets",
            "icatus_division": 1,
            "feeling": 0,
            "energy": None,
            "inferred_fields": [],
            "evidence_quote": "Stand-up and tickets from 10:00 to 12:30",
        },
        {
            "start": None,
            "end": None,
            "stated_text": "about 2 hours",
            "activity": "leetcode graph problems",
            "icatus_division": 6,
            "feeling": 2,
            "energy": None,
            "inferred_fields": [],
            "evidence_quote": "Spent about 2 hours on leetcode graph problems",
        },
        {
            "start": None,
            "end": None,
            "stated_text": None,
            "activity": "Read a book",
            "icatus_division": 6,
            "feeling": 1,
            "energy": None,
            "inferred_fields": [],
            "evidence_quote": "Read a book for a while",
        },
        {
            "start": "22:00",
            "end": "00:30",
            "stated_text": None,
            "activity": "Mock interview and system design practice",
            "icatus_division": 6,
            "feeling": -1,
            "energy": None,
            "inferred_fields": [],
            "evidence_quote": "Mock interview and system design practice from 22:00 to 00:30",
        },
        {
            "start": "15:00",
            "end": "16:00",
            "stated_text": None,
            "activity": "Went for a run",
            "icatus_division": 8,
            "feeling": 2,
            "energy": 4,
            "inferred_fields": [],
            "evidence_quote": "I went for a run in the park",
        },  # invented: not in the journal
    ],
    "commitments": [
        {"text": "Send the resume", "due_date": "2026-12-10"},
        {"text": "Bad date", "due_date": "next week"},
    ],
}


@pytest.mark.parametrize(
    "text,expected",
    [
        ("2 hours", 120),
        ("about 45 min", 45),
        ("1h 30m", 90),
        ("1.5 hrs", 90),
        ("half an hour", 30),
        ("an hour", 60),
        ("two hours and a half", 150),
        ("2 hours and a half", 150),
        ("an hour and a half", 90),
        ("5 straight hours", 300),
        ("a good hour", 60),
        ("90 minutes", 90),
        ("2-3 hours", None),
        ("a while", None),
        (None, None),
    ],
)
def test_parse_minutes(text, expected):
    assert extract.parse_minutes(text) == expected


def test_clock_times_use_the_0400_day():
    assert extract.to_dt(DAY, "10:00").isoformat() == "2026-12-03T10:00:00"
    assert extract.to_dt(DAY, "01:00").isoformat() == "2026-12-04T01:00:00"  # still journal day Dec 3
    assert extract.to_dt(DAY, "25:99") is None and extract.to_dt(DAY, None) is None


def test_area_assignment():
    a = AREAS
    assert extract.assign_area(1, "anything", a) == ("office_work", "division")
    assert extract.assign_area(6, "leetcode graph problems", a) == ("dsa", "keyword")
    assert extract.assign_area(6, "mock interview", a) == ("interview_prep", "keyword")
    assert extract.assign_area(6, "read a book", a) == (None, "ambiguous")
    assert extract.assign_area(6, "dsa and system design", a) == (None, "ambiguous")  # tie
    assert extract.assign_area(6, "update docs", a)[0] is None  # 'dp' must not match inside 'update'
    assert extract.assign_area(None, "x", a) == (None, "no_candidate")
    scorer = lambda text, cands: {"dsa": 0.80, "interview_prep": 0.60}  # noqa: E731
    assert extract.assign_area(6, "read a book", a, scorer) == ("dsa", "embedding")
    close = lambda text, cands: {"dsa": 0.61, "interview_prep": 0.60}  # noqa: E731
    assert extract.assign_area(6, "read a book", a, close) == (None, "ambiguous")


def test_quote_check_ignores_whitespace_and_case():
    assert extract.quote_ok("spent  about 2 hours", "I Spent about\n2 hours on it")
    assert not extract.quote_ok("I went for a run", JOURNAL)
    assert not extract.quote_ok("", JOURNAL)


def test_golden_extraction_validates_everything():
    res = extract.extract_journal(FakeLLM("x", {"journal_extract": REPLY}), JOURNAL, DAY, AREAS)
    eps = {e["activity"]: e for e in res["episodes"]}
    assert eps["Stand-up and tickets"]["minutes"] == 150 and eps["Stand-up and tickets"]["area"] == "office_work"
    assert eps["leetcode graph problems"]["minutes"] == 120 and eps["leetcode graph problems"]["area"] == "dsa"
    assert eps["Read a book"]["minutes"] is None and eps["Read a book"]["area"] is None
    assert eps["Read a book"]["status"] == "needs_review"  # ambiguous division-6 activity
    night = eps["Mock interview and system design practice"]
    assert night["minutes"] == 150 and night["end"] == "2026-12-04T00:30"  # wraps past midnight
    assert eps["Went for a run"]["status"] == "needs_review"  # invented quote
    assert [e["status"] for e in res["episodes"]].count("auto") == 3
    assert res["day"]["sleep"] == "2026-12-04T01:00" and res["day"]["wake"] == "2026-12-03T07:30"
    assert res["commitments"] == [
        {"text": "Send the resume", "due_date": "2026-12-10"},
        {"text": "Bad date", "due_date": None},
    ]


def test_out_of_range_values_become_null():
    raw = dict(REPLY["episodes"][0], icatus_division=12, feeling=5, energy=9)
    e = extract.validate_episode(raw, JOURNAL, DAY, AREAS)
    assert (e["icatus_division"], e["feeling"], e["energy"]) == (None, None, None)
    assert e["status"] == "needs_review"


def test_implausible_duration_needs_review():
    raw = dict(REPLY["episodes"][1], stated_text="20 hours")
    assert extract.validate_episode(raw, JOURNAL + " I studied for 20 hours.", DAY, AREAS)["status"] == "needs_review"


def test_a_stated_duration_not_in_the_journal_is_dropped():
    raw = dict(REPLY["episodes"][1], stated_text="120 minutes")  # the model invented it
    e = extract.validate_episode(raw, JOURNAL, DAY, AREAS)
    assert e["stated_text"] is None and e["minutes"] is None


def test_store_rules_and_idempotent_resave():
    conn = db.connect(":memory:")
    db.migrate(conn)
    now = datetime(2026, 12, 4, 21, 0)
    assert store.journal_day(datetime(2026, 12, 4, 1, 30)) == date(2026, 12, 3)
    assert store.reliability(DAY, date(2026, 12, 4)) == "fresh"
    assert store.reliability(date(2026, 12, 1), date(2026, 12, 4)) == "stale"
    assert store.phase(DAY, None) == "baseline" and store.phase(DAY, "2026-12-01") == "picks"
    res = extract.extract_journal(FakeLLM("x", {"journal_extract": REPLY}), JOURNAL, DAY, AREAS)
    for _ in range(2):  # saving twice must not duplicate episodes
        jid = store.save_journal(conn, DAY, JOURNAL, now)
        store.apply_extraction(conn, jid, DAY, res, now, "fake")
    assert conn.execute("SELECT COUNT(*) FROM episode").fetchone()[0] == 5
    assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM commitment").fetchone()[0] == 2
    b = store.breakdown(conn, DAY)
    assert b["totals"] == {"office_work": 150.0, "dsa": 120.0, "interview_prep": 150.0}
    assert b["unknown_duration"] == 1 and b["needs_review"] == 2
    day = conn.execute("SELECT * FROM day").fetchone()
    assert day["phase"] == "baseline" and day["reliability"] == "fresh" and day["mood"] == 4


def make_client(llm):
    s = config.load()
    app = create_app(s, conn=db.connect(":memory:"), llm=llm, now=lambda: datetime(2026, 12, 4, 21, 0))
    return TestClient(app, base_url="http://127.0.0.1:8765"), app


H = {"origin": "http://127.0.0.1:8765"}


def test_journal_screen_saves_and_shows_breakdown():
    c, app = make_client(FakeLLM("x", {"journal_extract": REPLY}))
    r = c.post("/journal", data={"date": "2026-12-03", "text": JOURNAL}, headers=H, follow_redirects=True)
    assert r.status_code == 200 and "Saved and extracted." in r.text
    assert "leetcode graph problems" in r.text and "duration unknown" in r.text
    assert c.post("/journal", data={"date": "2026-12-03", "text": JOURNAL}).status_code == 403


def test_extraction_failure_keeps_the_journal_text():
    c, app = make_client(FakeLLM("x"))  # no reply recorded -> KeyError, like Ollama being down
    r = c.post("/journal", data={"date": "2026-12-03", "text": JOURNAL}, headers=H, follow_redirects=True)
    assert "extraction failed" in r.text and JOURNAL[:20] in r.text
    assert app.state.conn.execute("SELECT COUNT(*) FROM episode").fetchone()[0] == 0
    assert app.state.conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 1


def test_bad_date_and_empty_text():
    c, _ = make_client(FakeLLM("x"))
    assert c.post("/journal", data={"date": "nope", "text": "x"}, headers=H).status_code == 400
    r = c.post("/journal", data={"date": "2026-12-03", "text": "   "}, headers=H, follow_redirects=True)
    assert "Nothing to save." in r.text


def test_plans_for_tomorrow_become_commitments_not_episodes():
    from needful.journal.extract import is_future_plan

    text = "Today I attended the team meeting. Tomorrow, I will start working on the next set of tasks."
    assert not is_future_plan({"evidence_quote": "attended the team meeting"}, text)
    assert is_future_plan({"evidence_quote": "I will start working on the next set of tasks"}, text)
    assert not is_future_plan({"evidence_quote": None}, text)


def test_run_on_journal_with_a_future_tail_keeps_its_episodes():
    from needful.journal.extract import is_future_plan

    text = "woke up at 2 then played marvel rivals for 5 hours then watched youtube then slept at 2.30 tomorrow i will do dsa"
    for q in ("played marvel rivals for 5 hours", "watched youtube", "slept at 2.30"):
        assert not is_future_plan({"evidence_quote": q}, text)
    assert is_future_plan({"evidence_quote": "tomorrow i will do dsa"}, text)
    assert not is_future_plan({"evidence_quote": "played marvel for 2 hours"}, "Tonight I played marvel for 2 hours.")
    assert is_future_plan(
        {"evidence_quote": "I\u2019ll start the report"}, "Done today. I\u2019ll start the report soon."
    )


def test_plans_get_their_due_date_from_their_own_words():
    # laptop 12-07: "tonight ... marvel" and "tomorrow ... dsa" were stored with no due date
    from needful.journal.extract import plan_due

    text = (
        "I woke up at 1 pm today, then i used utube till 4 and then at 4 i went for lunch, then i have been working "
        "on needful. and tonight i am planning to play marvel rivals around 8-10pm and tomorrow i will do dsa at 9am for 2 hours."
    )
    d = date(2026, 12, 7)
    assert plan_due("dsa at 9am for 2 hours", text, d) == "2026-12-08"
    assert plan_due("play marvel rivals around 8-10pm", text, d) == "2026-12-07"
    assert plan_due("went for lunch", text, d) is None  # a past activity is never dated
    assert plan_due("not in the journal", text, d) is None


def test_past_activities_are_not_kept_as_commitments():
    from needful.journal.extract import _is_past_activity

    text = "I ate lunch, then coding the whole afternoon. I need to finish the report. Tomorrow I will do dsa."
    assert _is_past_activity("coding", text)
    assert not _is_past_activity("finish the report", text)
    assert not _is_past_activity("do dsa", text)
    assert not _is_past_activity("something the model reworded", text)  # not found: kept


def test_meals_and_waking_are_self_care_whatever_the_model_says():
    # laptop log 12-06: "went for lunch" came back as division 1 (Office work), "waked" as Learning
    from needful.journal.extract import validate_episode

    areas = config.load().areas
    text = "woke at 2 then went for lunch then did some work"
    for act, quote, div in (("went for lunch", "went for lunch", 1), ("waked", "woke at 2", 6)):
        e = validate_episode(
            {
                "start": None,
                "end": None,
                "stated_text": None,
                "activity": act,
                "icatus_division": div,
                "feeling": None,
                "energy": None,
                "inferred_fields": [],
                "evidence_quote": quote,
            },
            text,
            date(2026, 12, 6),
            areas,
        )
        assert e["icatus_division"] == 9 and e["area"] != "office_work" and e["status"] == "auto"
    w = validate_episode(
        {
            "start": None,
            "end": None,
            "stated_text": None,
            "activity": "did some work",
            "icatus_division": 1,
            "feeling": None,
            "energy": None,
            "inferred_fields": [],
            "evidence_quote": "did some work",
        },
        text,
        date(2026, 12, 6),
        areas,
    )
    assert w["icatus_division"] == 1 and w["area"] == "office_work"


def test_a_wake_time_is_never_the_start_of_the_next_activity():
    # laptop log 12-06: "I woke up at 2 and then watched some utube" came back with start 02:00 on the video episode
    from needful.journal.extract import validate_episode

    areas = config.load().areas

    def ep(text, quote, start, activity="x"):
        return validate_episode(
            {
                "start": start,
                "end": None,
                "stated_text": None,
                "activity": activity,
                "icatus_division": 8,
                "feeling": None,
                "energy": None,
                "inferred_fields": [],
                "evidence_quote": quote,
            },
            text,
            date(2026, 12, 6),
            areas,
        )

    t = "I woke up at 2 and then watched some utube and then I ate lunch"
    assert ep(t, "watched some utube", "02:00")["start"] is None
    assert ep("I woke up at 6 then at 7 I studied graphs", "at 7 I studied graphs", "07:00")["start"] is not None
    assert ep("2pm to 3pm, studied graphs", "studied graphs", "14:00")["start"] is not None
    assert ep("woke at 14:00, then 14:30 gaming", "14:30 gaming", "14:30")["start"] is not None
