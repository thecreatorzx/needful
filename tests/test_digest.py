import json
import random
from datetime import datetime

from needful import db
from needful.content import digest, page, quiz

NOW = datetime(2026, 12, 8, 12, 0)
ART = (
    "Engineers at Example Labs ran a graph database across 1,200 servers last year. The team found that query latency "
    "fell by 35% once they moved hot data into memory, while storage costs rose only slightly. They also learned that "
    "replication across three regions kept the service available during a major outage in March. Careful capacity "
    "planning mattered more than raw hardware, according to the lead engineer. "
) * 6
GOOD_PART = {
    "title": "Memory made queries faster",
    "body": "Keeping frequently used data in memory cut query latency by 35% "
    "at Example Labs, and the extra storage cost stayed small, so the trade looked worthwhile for the team overall today.",
}


def mem():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def raw(parts=None, **kw):
    q = {
        "q": "What cut latency?",
        "options": ["More disks", "Hot data in memory", "Fewer users"],
        "correct": 1,
        "explanation": "Moving hot data into memory cut latency.",
        "key_phrase": "moved hot data into memory",
    }
    return {
        "parts": parts if parts is not None else [GOOD_PART] * 3,
        "fact": None,
        "action": None,
        "questions": [q],
        **kw,
    }


def test_page_extract_drops_menus_scripts_and_short_pages():
    html = (
        "<html><nav><a>Home</a><a>About</a></nav><script>evil()</script><article><h1>Big title for the story</h1>"
        + "".join(f"<p>{ART[:300]} paragraph {i}.</p>" for i in range(4))
        + "</article><footer>Contact us</footer></html>"
    )
    t = page.extract(html)
    assert "evil" not in t and "Home" not in t and "Contact us" not in t and "graph database" in t
    assert page.extract("<p>too short</p>") == ""


def test_good_parts_and_questions_are_kept():
    r = digest.check(raw(), ART)
    assert r["ok"] and len(r["parts"]) == 3 and len(r["questions"]) == 1 and not r["dropped"]


def test_invented_numbers_and_names_and_copied_text_are_dropped():
    inv_num = {"title": "A claim", "body": GOOD_PART["body"].replace("35%", "80%")}
    inv_name = {
        "title": "A claim",
        "body": GOOD_PART["body"].replace("Example Labs", "Zorgon Dynamics and Quillfeather Systems"),
    }
    copied = {"title": "Copy", "body": " ".join(ART.split()[:60])}
    short = {"title": "Tiny", "body": "Too few words here."}
    r = digest.check(raw([inv_num, inv_name, copied, short, GOOD_PART, GOOD_PART, GOOD_PART]), ART)
    assert r["dropped"] == {"number_not_in_source": 1, "name_not_in_source": 1, "copied_text": 1, "length": 1}
    assert r["ok"] and len(r["parts"]) == 3


def test_too_few_parts_or_too_long_overall_fails_and_a_short_item_is_one_card():
    assert not digest.check(raw([GOOD_PART, GOOD_PART]), ART)["ok"]  # a long article needs 3 to 7 parts
    small = "Example Labs moved hot data into memory and cut latency by 35% across 1,200 servers. " * 4
    r = digest.check(raw([GOOD_PART, GOOD_PART, GOOD_PART]), small)
    assert r["ok"] and len(r["parts"]) == 1  # short source: one part only


def test_question_rules():
    q = raw()["questions"][0]
    bad = [
        {**q, "correct": 3},
        {**q, "options": ["a", "a", "b"]},
        {**q, "options": ["a", "b"]},
        {**q, "key_phrase": "something not in the article"},
        {**q, "key_phrase": "memory"},
        {**q, "correct": True},
    ]
    r = digest.check({**raw(), "questions": bad + [q]}, ART)
    assert len(r["questions"]) == 1 and sum(r["dropped"].values()) == len(bad)


def test_fact_and_action_checks():
    ok = digest.check(
        raw(fact={"claim": "35%", "line": "How much latency fell"}, action="Check your own cache hit rate."), ART
    )
    assert ok["fact"] and ok["action"]
    bad = digest.check(raw(fact={"claim": "99%", "line": "x"}), ART)
    assert bad["fact"] is None and bad["dropped"]["fact_not_in_source"] == 1


def test_save_stores_slides_quiz_status_and_retries_replace_old_rows():
    c = mem()
    c.execute("INSERT INTO source(name, kind, url) VALUES ('P','feed','https://p.example')")
    c.execute("INSERT INTO item(source_id, url, title, status) VALUES (1,'https://p.example/a','T','new')")
    r = digest.check(raw(fact={"claim": "35%", "line": "latency"}, action="Try it."), ART)
    assert digest.save(c, 1, r, "m", NOW) == "ok"
    types = [x[0] for x in c.execute("SELECT type FROM item_slide ORDER BY idx")]
    assert types == ["fact", "text", "text", "text", "do", "quiz"]  # the quiz slide is always last
    assert digest.save(c, 1, digest.check(raw([GOOD_PART]), ART), "m", NOW) == "failed"
    assert c.execute("SELECT COUNT(*) FROM item_slide").fetchone()[0] == 0
    assert c.execute("SELECT status, attempts FROM item_digest").fetchone()[:] == ("failed", 2)
    assert c.execute("SELECT COUNT(*) FROM quiz_question WHERE status='active'").fetchone()[0] == 0


def test_badge_marks_only_configured_primary_hosts():
    assert digest.badge("https://hai.stanford.edu/news/x", ["stanford.edu"]) == "primary"
    assert digest.badge("https://notstanford.edu/x", ["stanford.edu"]) == "not_checkable"
    assert digest.badge("https://blog.example/x", []) == "not_checkable"


def test_quiz_draw_prefers_unseen_shuffles_and_answer_marks_done():
    c = mem()
    c.execute("INSERT INTO source(name, kind, url) VALUES ('P','feed','https://p.example')")
    c.execute("INSERT INTO item(source_id, url, title, status) VALUES (1,'https://p.example/a','T','new')")
    c.execute("INSERT INTO pick(date, item_id) VALUES ('2026-12-08', 1)")
    for n in range(3):
        c.execute(
            "INSERT INTO quiz_question(item_id, q, options, correct, explanation) VALUES (1,?,?,?,?)",
            (f"q{n}", json.dumps(["x", "y", "z"]), 1, "because"),
        )
    d = quiz.draw(c, 1, random.Random(1))
    assert sorted(o["i"] for o in d["options"]) == [0, 1, 2]
    res = quiz.answer(c, d["id"], 1, 1, NOW)
    assert res == {"correct": True, "right": 1, "explanation": "because"}
    assert c.execute("SELECT state FROM learn_state WHERE pick_id=1").fetchone()[0] == "done"
    seen = {d["id"]}
    for _ in range(2):  # the next draws are the questions not seen yet
        n = quiz.draw(c, 1, random.Random(2))
        assert n["id"] not in seen
        seen.add(n["id"])
        quiz.answer(c, n["id"], 1, 0, NOW)
    assert quiz.answer(c, d["id"], 1, 9, NOW) is None and quiz.answer(c, 999, 1, 0, NOW) is None
    assert quiz.set_state(c, 1, "skipped", NOW) and not quiz.set_state(c, 1, "bogus", NOW)


import pytest
from pathlib import Path

CASES = json.loads((Path(__file__).parent / "fixtures" / "digest" / "cases.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_shared_fixture_matches_the_python_checker(case):
    # the same file is run against cloud/digest.js: the two checkers must give the same answer
    assert digest.check(case["raw"], case["text"]) == case["expected"]
