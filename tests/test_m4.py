import json
from datetime import date, datetime

from fastapi.testclient import TestClient

from needful import config, db
from needful.api.main import create_app
from needful.journal import fuse, store
from needful.llm import FakeLLM

DAY = date(2026, 12, 3)
D = DAY.isoformat()
CFG = config.load().cfg


def conn_with_day():
    c = db.connect(":memory:")
    db.migrate(c)
    jid = store.save_journal(c, DAY, "x", datetime(2026, 12, 4, 21, 0))
    return c, jid


def ep(c, jid, start, end, area, activity="work", status="auto", stated=None):
    s, e = (f"{D}T{start}" if start else None), (f"{D}T{end}" if end else None)
    if start and end and end < start:  # wraps past midnight
        e = f"2026-12-04T{end}"
    mins = None
    if s and e:
        mins = (datetime.fromisoformat(e) - datetime.fromisoformat(s)).total_seconds() / 60
    mins = mins if mins is not None else stated
    return c.execute(
        "INSERT INTO episode(date,start,end,stated_minutes,minutes,activity,area,source,status,journal_id) "
        "VALUES (?,?,?,?,?,?,?,'journal',?,?)",
        (D, s, e, stated, mins, activity, area, status, jid),
    ).lastrowid


def block(c, start, end, area, label="rule", app="code.exe", domain=None):
    mins = (datetime.fromisoformat(f"{D}T{end}") - datetime.fromisoformat(f"{D}T{start}")).total_seconds() / 60
    return c.execute(
        "INSERT INTO tracker_block(date,start,end,minutes,device,app,domain,area,label_source) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (D, f"{D}T{start}", f"{D}T{end}", mins, "laptop", app, domain, area, label),
    ).lastrowid


def row(c, eid):
    return dict(c.execute("SELECT * FROM episode WHERE id=?", (eid,)).fetchone())


def tracker_rows(c):
    return [dict(r) for r in c.execute("SELECT * FROM episode WHERE source='tracker' ORDER BY start")]


def run(c):
    fuse.fuse_day(c, DAY, CFG)


def test_matching_blocks_set_duration_from_tracker():
    c, j = conn_with_day()
    e = ep(c, j, "10:00", "12:00", "dsa")
    b1, b2 = block(c, "10:05", "10:55", "dsa"), block(c, "11:00", "11:50", "dsa")
    run(c)
    r = row(c, e)
    assert r["source"] == "both" and r["minutes"] == 100 and r["conflict"] == 0
    assert json.loads(r["tracker_block_ids"]) == [b1, b2]
    assert tracker_rows(c) == []  # nothing double counted as a tracker episode


def test_low_coverage_keeps_the_journal_and_mid_coverage_flags_conflict():
    c, j = conn_with_day()
    e = ep(c, j, "10:00", "12:00", "dsa")
    block(c, "10:00", "10:50", "dsa")  # 50 of 120 minutes: under the 50% overlap rule
    run(c)
    assert row(c, e)["source"] == "journal" and row(c, e)["minutes"] == 120 and tracker_rows(c) == []
    c.execute("DELETE FROM tracker_block")
    block(c, "10:00", "11:12", "dsa")  # 72 of 120: matched, but 40% apart
    run(c)
    r = row(c, e)
    assert r["source"] == "both" and r["minutes"] == 72 and r["conflict"] == 1


def test_area_disagreement_rule_label_wins_llm_label_goes_to_review():
    c, j = conn_with_day()
    e = ep(c, j, "14:00", "15:00", "office_work")
    block(c, "14:20", "14:50", "dsa", label="rule")
    run(c)
    r, t = row(c, e), tracker_rows(c)
    assert r["minutes"] == 30 and r["conflict"] == 1 and r["source"] == "journal"
    assert len(t) == 1 and t[0]["area"] == "dsa" and t[0]["minutes"] == 30 and t[0]["status"] == "auto"
    c.execute("DELETE FROM tracker_block")
    block(c, "14:20", "14:50", "dsa", label="llm")
    run(c)
    t = tracker_rows(c)
    assert len(t) == 1 and t[0]["status"] == "needs_review" and t[0]["conflict"] == 1
    assert row(c, e)["minutes"] == 30  # the disputed minutes count for neither side


def test_tracker_only_blocks_need_ten_minutes():
    c, j = conn_with_day()
    block(c, "20:00", "20:25", "dsa", domain="leetcode.com")
    block(c, "20:30", "20:36", "dsa")
    block(c, "21:00", "21:30", None, label="llm")  # no area: kept but must be reviewed
    run(c)
    t = tracker_rows(c)
    assert [(x["minutes"], x["status"]) for x in t] == [(25, "auto"), (30, "needs_review")]
    assert t[0]["activity"] == "VS Code (leetcode.com) [laptop]" and t[0]["source"] == "tracker"


def test_overlapping_journal_episodes_do_not_double_count():
    c, j = conn_with_day()
    a = ep(c, j, "10:00", "11:00", "dsa")
    b = ep(c, j, "10:30", "11:30", "interview_prep")
    run(c)
    assert row(c, a)["minutes"] == 60 and row(c, b)["minutes"] == 30 and row(c, b)["conflict"] == 1
    assert fuse.day_check(c, DAY)["counted"] == 90


def test_wrap_past_midnight_and_unplaced_and_unverified():
    c, j = conn_with_day()
    n = ep(c, j, "22:00", "00:30", "interview_prep")
    u = ep(c, j, None, None, "office_work", stated=120)  # no tracked office time: stays journal-only
    r = ep(c, j, "09:00", "10:00", "dsa", status="needs_review")
    block(c, "10:00", "10:30", "dsa")  # sits on the unverified episode's time: tracker may claim it
    c.execute(
        "INSERT INTO tracker_block(date,start,end,minutes,device,app,area,label_source) VALUES (?,?,?,?,?,?,?,?)",
        (D, f"{D}T22:00", "2026-12-04T00:10", 130, "laptop", "x", "interview_prep", "rule"),
    )
    run(c)
    assert row(c, n)["source"] == "both" and row(c, n)["minutes"] == 130
    assert row(c, u)["minutes"] == 120 and row(c, u)["source"] == "journal"  # unplaced: unchanged
    assert row(c, r)["status"] == "needs_review"
    assert len(tracker_rows(c)) == 1 and tracker_rows(c)[0]["minutes"] == 30


def test_rerun_is_idempotent_and_resets_when_blocks_go_away():
    c, j = conn_with_day()
    e = ep(c, j, "10:00", "12:00", "dsa")
    ep(c, j, "15:00", "16:00", "office_work")
    block(c, "10:00", "11:30", "dsa")
    block(c, "20:00", "20:30", "dsa")
    run(c)
    first = [dict(r) for r in c.execute("SELECT * FROM episode ORDER BY id")]
    run(c)
    assert [dict(r) for r in c.execute("SELECT * FROM episode ORDER BY id")] == first
    assert c.execute("SELECT COUNT(*) FROM episode").fetchone()[0] == 3
    c.execute("DELETE FROM tracker_block")
    run(c)
    r = row(c, e)
    assert r["source"] == "journal" and r["minutes"] == 120 and r["tracker_block_ids"] is None
    assert c.execute("SELECT COUNT(*) FROM episode").fetchone()[0] == 2


def test_no_minute_is_counted_twice_across_a_busy_day():
    c, j = conn_with_day()
    c.execute("INSERT INTO day(date,wake,sleep) VALUES (?,?,?)", (D, f"{D}T07:30", "2026-12-04T01:00"))
    ep(c, j, "09:00", "13:00", "office_work")
    ep(c, j, "12:00", "14:00", "dsa")  # overlaps the first
    ep(c, j, "19:00", "21:00", "interview_prep")
    block(c, "12:30", "13:30", "dsa", label="rule")
    block(c, "13:00", "14:30", "dsa", label="rule")  # overlaps the previous block
    block(c, "19:00", "20:00", "interview_prep")
    block(c, "19:30", "20:30", "interview_prep")
    run(c)
    counted = c.execute("SELECT COALESCE(SUM(minutes),0) FROM episode WHERE status IN ('auto','confirmed')").fetchone()[
        0
    ]
    check = fuse.day_check(c, DAY)
    # 09:00 to 14:30 plus 19:00 to 21:00 is the most clock the day could hold
    assert counted <= (5.5 + 2) * 60 and check["ok"] and check["limit"] == 17.5 * 60


def test_timeline_route_and_reextract_does_not_duplicate():
    reply = {
        "day": {},
        "episodes": [
            {
                "start": "10:00",
                "end": "12:00",
                "stated_text": None,
                "activity": "leetcode",
                "icatus_division": 6,
                "feeling": 1,
                "energy": None,
                "inferred_fields": [],
                "evidence_quote": "leetcode",
            }
        ],
        "commitments": [],
    }
    s = config.load()
    llm = FakeLLM("x", {"journal_extract": reply})
    app = create_app(s, conn=db.connect(":memory:"), llm=llm, now=lambda: datetime(2026, 12, 4, 21, 0))
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    H = {"origin": "http://127.0.0.1:8765"}
    block(app.state.conn, "10:00", "11:30", "dsa")
    for text in (
        "leetcode for two hours",
        "leetcode for 2 hours",
    ):  # save twice: the fused episode is replaced, not duplicated
        c.post("/journal", data={"date": D, "text": text}, headers=H)
    assert len(llm.calls) == 2  # the second save really re-extracted
    n = app.state.conn.execute("SELECT COUNT(*) FROM episode").fetchone()[0]
    assert n == 1
    page = c.get(f"/timeline?date={D}")
    assert page.status_code == 200 and "leetcode" in page.text and "both" in page.text
    assert c.get("/timeline?date=garbage").status_code == 200  # bad date falls back to today


def test_unknown_area_block_leaves_the_journal_minutes_alone():
    c, j = conn_with_day()
    e = ep(c, j, "10:00", "12:00", "dsa")
    block(c, "10:30", "11:30", None, label="llm")  # e.g. an editor the model could not place in an area
    run(c)
    r = row(c, e)
    assert r["minutes"] == 120 and r["conflict"] == 0 and r["source"] == "journal" and tracker_rows(c) == []


def test_confirmed_and_rejected_survive_a_refuse_even_when_the_block_grows_and_ids_change():
    c, _ = conn_with_day()
    block(c, "20:00", "20:30", "dsa")
    block(c, "21:00", "21:30", "office_work")
    run(c)
    t = tracker_rows(c)
    assert [r["status"] for r in t] == ["auto", "auto"]
    c.execute("UPDATE episode SET status='confirmed' WHERE id=?", (t[0]["id"],))
    c.execute("UPDATE episode SET status='rejected' WHERE id=?", (t[1]["id"],))
    # a later ingest: new block ids, the first block stretched by 5 minutes
    c.execute("DELETE FROM tracker_block")
    block(c, "20:00", "20:35", "dsa")
    block(c, "21:00", "21:30", "office_work")
    run(c)
    t = tracker_rows(c)
    assert [(r["start"][-5:], r["end"][-5:], r["status"]) for r in t] == [
        ("20:00", "20:35", "confirmed"),
        ("21:00", "21:30", "rejected"),
    ]


def test_a_decision_does_not_carry_to_another_area_or_a_disjoint_time():
    c, _ = conn_with_day()
    block(c, "20:00", "20:30", "dsa")
    run(c)
    c.execute("UPDATE episode SET status='confirmed' WHERE source='tracker'")
    c.execute("DELETE FROM tracker_block")
    block(c, "20:00", "20:30", "office_work")  # same time, different area
    block(c, "22:00", "22:30", "dsa")  # same area, different time
    run(c)
    assert [r["status"] for r in tracker_rows(c)] == ["auto", "auto"]


def test_tap_assigned_area_on_an_unlabelled_block_survives_a_refuse():
    c, _ = conn_with_day()
    block(c, "20:00", "20:30", None, label="llm")
    run(c)
    t = tracker_rows(c)
    assert [(r["area"], r["status"]) for r in t] == [(None, "needs_review")]
    c.execute("UPDATE episode SET area='dsa', status='confirmed' WHERE id=?", (t[0]["id"],))  # what tap-to-assign does
    c.execute("DELETE FROM tracker_block")
    block(c, "20:00", "20:35", None, label="llm")  # a later ingest stretched the block, ids changed
    run(c)
    assert [(r["area"], r["status"]) for r in tracker_rows(c)] == [("dsa", "confirmed")]
    c.execute("DELETE FROM tracker_block")
    block(c, "20:00", "20:35", "office_work")  # the block now has its own area: the old assignment must not override it
    run(c)
    assert [(r["area"], r["status"]) for r in tracker_rows(c)] == [("office_work", "auto")]


def test_unplaced_journal_episode_merges_with_the_tracker_time_it_names():
    c, j = conn_with_day()
    e = ep(c, j, None, None, "other", activity="Watched youtube videos", stated=60)
    block(c, "20:00", "20:25", "other", app="chrome.exe", domain="youtube.com")
    block(c, "21:00", "21:35", "other", app="chrome.exe", domain="www.youtube.com")
    block(c, "22:00", "22:40", "other", app="chrome.exe", domain="reddit.com")
    run(c)
    # the youtube mention adds nothing: the tracker rows stay (once, with their times), the entry is absorbed
    assert fuse.is_merged(row(c, e))
    t = tracker_rows(c)
    assert sorted((x["activity"], x["minutes"], x["journal_id"] is not None, x["conflict"]) for x in t) == [
        ("Chrome (reddit.com) [laptop]", 40.0, False, 0),
        ("Chrome (www.youtube.com) [laptop]", 35.0, True, 0),
        ("Chrome (youtube.com) [laptop]", 25.0, True, 0),
    ]  # 25 + 35 = the 60 minutes the journal said
    run(c)  # idempotent
    assert fuse.is_merged(row(c, e)) and len(tracker_rows(c)) == 3


def test_merge_needs_the_name_the_area_and_a_counted_episode():
    c, j = conn_with_day()
    named_other_area = ep(c, j, None, None, "dsa", activity="Watched youtube", stated=60)
    unnamed = ep(c, j, None, None, "other", activity="Scrolled around", stated=30)
    review = ep(c, j, None, None, "other", activity="youtube again", stated=30, status="needs_review")
    block(c, "20:00", "20:30", "other", domain="youtube.com")
    run(c)
    assert [row(c, x)["source"] for x in (named_other_area, unnamed, review)] == ["journal"] * 3
    assert len(tracker_rows(c)) == 1  # the tracker time stays its own episode


def test_merged_episode_flags_a_big_gap_between_what_was_said_and_tracked():
    c, j = conn_with_day()
    e = ep(c, j, None, None, "other", activity="youtube", stated=120)
    block(c, "20:00", "20:30", "other", domain="youtube.com")
    run(c)
    t = tracker_rows(c)
    assert fuse.is_merged(row(c, e)) and [(x["minutes"], x["conflict"]) for x in t] == [
        (30.0, 1)
    ]  # gap to "2 hours" flagged


def test_loose_journal_episode_takes_tracker_time_in_its_area():
    # "studied for 2 hours" names no app, but the tracker saw 53 min of dsa: one row, not two
    c, j = conn_with_day()
    u = ep(c, j, None, None, "dsa", stated=120)
    block(c, "20:00", "20:30", "dsa")
    block(c, "20:32", "20:53", "dsa")
    run(c)
    t = tracker_rows(c)
    assert fuse.is_merged(row(c, u))
    assert [(x["minutes"], x["conflict"], x["status"]) for x in t] == [
        (51, 1, "auto")
    ]  # tracker minutes; gap to "2 hours" flagged


def test_loose_episode_without_numbers_gets_tracker_minutes_and_catch_all_is_never_taken():
    c, j = conn_with_day()
    u = ep(c, j, None, None, "dsa")
    v = ep(c, j, None, None, "other")
    block(c, "20:00", "20:40", "dsa")
    block(c, "21:00", "21:30", "other")
    run(c)
    assert fuse.is_merged(row(c, u)) and not fuse.is_merged(row(c, v)) and row(c, v)["source"] == "journal"
    assert sorted((x["minutes"], x["journal_id"] is not None) for x in tracker_rows(c)) == [(30, False), (40, True)]


def test_same_session_pieces_become_one_tracker_row():
    # alt-tabbing splits the game into pieces; gaps up to 5 min bridge, a longer gap does not
    c, j = conn_with_day()
    block(c, "20:07", "20:50", "other", app="game.exe")
    block(c, "20:51", "21:01", "other", app="game.exe")
    block(c, "21:20", "21:40", "other", app="game.exe")
    run(c)
    t = tracker_rows(c)
    assert [(x["start"][-5:], x["end"][-5:], x["minutes"]) for x in t] == [
        ("20:07", "21:01", 53),
        ("21:20", "21:40", 20),
    ]


def phone_block(c, start, end, area, app="com.android.chrome"):
    c.execute(
        "INSERT INTO tracker_block(date,start,end,minutes,device,app,domain,area,label_source) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (D, f"{D}T{start}", f"{D}T{end}", 1, "phone", app, None, area, "llm"),
    )


def test_pieces_within_ten_minutes_join_even_with_another_app_between():
    # laptop log 12-06: phone Chrome 16:17-17:35 and 17:36-17:59 stayed two rows (a 1-minute other-app blip sat between)
    c, j = conn_with_day()
    phone_block(c, "16:17", "17:35", "other")
    phone_block(c, "17:35", "17:36", "other", app="com.android.launcher")  # 1-minute blip, too short to be a row
    phone_block(c, "17:36", "17:59", "other")
    phone_block(c, "18:09", "18:30", "other")  # 10 minutes after 17:59: still joined
    phone_block(c, "18:41", "19:00", "other")  # 11 minutes after 18:30: a new row
    run(c)
    t = tracker_rows(c)
    assert [(x["start"][-5:], x["end"][-5:], x["minutes"]) for x in t] == [
        ("16:17", "18:30", 78 + 23 + 21),
        ("18:41", "19:00", 19),
    ]  # Min = the app's own minutes, not the span
    assert all(x["activity"] == "Chrome [phone]" for x in t)


def test_phone_and_laptop_time_are_never_joined_and_are_labelled():
    c, j = conn_with_day()
    phone_block(c, "20:00", "20:30", "other", app="chrome")
    block(c, "20:31", "21:00", "other", app="chrome")  # same app name on the laptop
    run(c)
    assert sorted((x["activity"], x["minutes"]) for x in tracker_rows(c)) == [
        ("chrome [laptop]", 29),
        ("chrome [phone]", 30),
    ]


def test_short_names_in_the_journal_match_the_site_they_stand_for():
    c, j = conn_with_day()
    block(c, "20:00", "20:40", "other", app="chrome.exe", domain="youtube.com")
    e = ep(c, j, None, None, "other", "watched utube")
    run(c)
    assert [x["minutes"] for x in tracker_rows(c)] == [40] and fuse.is_merged(
        row(c, e)
    )  # utube = youtube: one row, not two


def test_journal_youtube_joins_phone_chrome_time_once_the_site_is_known():
    # real phone file 12-07: the web watcher names m.youtube.com; "watched youtube" and "watched utube" must join it
    c, j = conn_with_day()
    c.execute(
        "INSERT INTO tracker_block(date,start,end,minutes,device,app,domain,area,label_source) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (D, f"{D}T20:00", f"{D}T20:40", 40, "phone", "com.android.chrome", "m.youtube.com", "other", "llm"),
    )
    e1 = ep(c, j, None, None, "other", "watched youtube")
    run(c)
    t = tracker_rows(c)
    assert fuse.is_merged(row(c, e1)) and [(x["activity"], x["minutes"]) for x in t] == [
        ("Chrome (m.youtube.com) [phone]", 40)
    ]


def test_several_entries_naming_the_same_site_are_all_absorbed_and_the_time_counts_once():
    c, j = conn_with_day()
    c.execute(
        "INSERT INTO tracker_block(date,start,end,minutes,device,app,domain,area,label_source) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (D, f"{D}T20:00", f"{D}T21:00", 60, "phone", "com.android.chrome", "m.youtube.com", "other", "llm"),
    )
    ids = [ep(c, j, None, None, "other", a) for a in ("watched youtube", "watched utube", "watched youtube")]
    run(c)
    assert all(fuse.is_merged(row(c, i)) for i in ids)  # three mentions, none listed or counted again
    assert [x["minutes"] for x in tracker_rows(c)] == [60]
    assert fuse.day_check(c, DAY)["counted"] == 60


def test_the_tracker_is_the_record_when_it_and_the_journal_disagree():
    # placed journal span 14:00-16:00 says dsa; a rule-labelled game was tracked 15:00-15:30 inside it
    c, j = conn_with_day()
    e = ep(c, j, "14:00", "16:00", "dsa", activity="studied graphs")
    block(c, "15:00", "15:30", "other", label="rule", app="game.exe")
    run(c)
    t = tracker_rows(c)
    assert [(x["activity"], x["minutes"], x["status"]) for x in t] == [
        ("game [laptop]", 30.0, "auto")
    ]  # the tracker keeps its minutes
    r = row(c, e)
    assert r["minutes"] == 90.0 and r["conflict"] == 1  # the journal only keeps what the tracker did not contradict
    # an unplaced entry with its own number never adds minutes where the tracker has data
    c2, j2 = conn_with_day()
    u = ep(c2, j2, None, None, "other", activity="youtube", stated=120)
    block(c2, "20:00", "20:30", "other", domain="youtube.com")
    run(c2)
    assert fuse.day_check(c2, DAY)["counted"] == 30 and fuse.is_merged(row(c2, u))


def test_tracker_rows_use_friendly_app_names_and_a_config_override():
    assert fuse.app_name("Code.exe") == "VS Code" and fuse.app_name("explorer.exe") == "File Explorer"
    assert fuse.app_name("MyTool.exe") == "MyTool"  # unknown program: named, just without ".exe"
    assert fuse.app_name("com.some.app") == "com.some.app"  # unknown package: kept as recorded
    assert fuse.app_name("Code.exe", {"code.exe": "Editor"}) == "Editor"
    assert fuse.app_name(None) is None
