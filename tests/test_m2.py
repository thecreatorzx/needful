from datetime import date, datetime, timedelta, timezone

import pytest

from needful import config, db
from needful.capture import aw_blocks, categorize, ingest
from needful.capture.aw_client import AWClient
from needful.jobs import registry
from needful.journal import fuse, store
from needful.llm import FakeLLM

DAY = date(2026, 12, 3)
S = config.load()
CFG, AREAS = S.cfg, S.areas
RULES = categorize.load_rules(S.root / "category_rules.yaml", AREAS)


def at(hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 12, 3 + (h < 4), h, m)


def ev(start: str, end: str, **data):
    s, e = at(start), at(end)
    return {"timestamp": s.astimezone(timezone.utc).isoformat(), "duration": (e - s).total_seconds(), "data": data}


class FakeAW:
    def __init__(self, buckets, events):
        self.b, self.e = buckets, events

    def buckets(self):
        return self.b

    def events(self, bid, start, end):
        return self.e.get(bid, [])


BUCKETS = {
    "aw-watcher-window_pc": {"type": "currentwindow", "hostname": "pc"},
    "aw-watcher-afk_pc": {"type": "afkstatus", "hostname": "pc"},
    "aw-watcher-web-chrome": {"type": "web.tab.current", "hostname": "unknown"},
}


def label(app, domain):
    return categorize.make_labeler(db_conn(), RULES)(app, domain)


def db_conn():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def test_segments_drop_afk_split_browser_by_site_and_hide_titles():
    win = [ev("10:00", "11:00", app="chrome.exe", title="secret page"), ev("11:00", "11:30", app="Code.exe", title="x")]
    afk = [
        ev("10:00", "10:40", status="not-afk"),
        ev("10:40", "10:50", status="afk"),
        ev("10:50", "11:30", status="not-afk"),
    ]
    web = [
        ev("10:00", "10:20", url="https://www.leetcode.com/problems/two-sum", title="t"),
        ev("10:20", "10:30", url="https://mail.example.org/inbox", incognito=True),
    ]
    segs = aw_blocks.segments(win, afk, web, at("04:00"), at("04:00") + timedelta(days=1))
    got = [(s.app, s.domain, round((s.end - s.start).total_seconds() / 60)) for s in segs]
    assert got == [
        ("chrome.exe", "leetcode.com", 20),
        ("chrome.exe", None, 10),
        ("chrome.exe", None, 10),
        ("chrome.exe", None, 10),
        ("code.exe", None, 30),
    ]
    assert aw_blocks.active_minutes(segs) == 40 + 10 + 30  # the 10 AFK minutes are gone
    assert all(s.domain != "mail.example.org" for s in segs)  # incognito never recorded
    assert not any("secret" in str(vars(s)) for s in segs)


def test_blocks_merge_by_area_across_short_gaps_and_drop_short_ones():
    lab = lambda app, dom: (6, "dsa", "rule") if dom == "leetcode.com" else None  # noqa: E731
    segs = [
        aw_blocks.Seg(at("10:00"), at("10:20"), "chrome.exe", "leetcode.com"),
        aw_blocks.Seg(at("10:23"), at("10:50"), "chrome.exe", "leetcode.com"),  # 3 min gap: merges
        aw_blocks.Seg(at("11:00"), at("11:03"), "code.exe", None),  # 3 min: dropped
        aw_blocks.Seg(at("12:00"), at("12:10"), "chrome.exe", "leetcode.com"),
    ]  # 70 min later: new block
    b = aw_blocks.build_blocks(segs, lab, 5, 5)
    assert [(x["start"].strftime("%H:%M"), x["end"].strftime("%H:%M"), x["minutes"], x["area"]) for x in b] == [
        ("10:00", "10:50", 47.0, "dsa"),
        ("12:00", "12:10", 10.0, "dsa"),
    ]
    assert b[0]["label_source"] == "rule" and b[0]["domain"] == "leetcode.com"


def test_blocks_with_no_floor_keep_alt_tab_fragments_and_their_minutes():
    # chrome and a terminal alternating in 2-3 minute pieces: with a 5-minute floor every piece vanished
    segs = [
        aw_blocks.Seg(at("10:00"), at("10:03"), "chrome.exe", "github.com"),
        aw_blocks.Seg(at("10:03"), at("10:05"), "windowsterminal.exe", None),
        aw_blocks.Seg(at("10:05"), at("10:08"), "chrome.exe", "github.com"),
        aw_blocks.Seg(at("10:08"), at("10:10"), "windowsterminal.exe", None),
    ]
    assert aw_blocks.build_blocks(segs, lambda a, d: None, 5, 5) == []  # the old floor lost all 10 minutes
    b = aw_blocks.build_blocks(segs, lambda a, d: None, 5, 0)
    assert round(sum(x["minutes"] for x in b)) == 10
    assert {x["domain"] for x in b} == {"github.com", None}  # Chrome's website survives with its block


def test_rules_domain_beats_app_and_unknown_area_in_rules_is_skipped(tmp_path):
    assert categorize.rule_label(RULES, "chrome.exe", "leetcode.com") == (6, "dsa")
    assert categorize.rule_label(RULES, "chrome.exe", "problems.leetcode.com") == (6, "dsa")  # subdomain
    assert categorize.rule_label(RULES, "chrome.exe", "notleetcode.com") is None  # not a lookalike match
    assert categorize.rule_label(RULES, "spotify.exe", None) == (8, "other")
    assert categorize.rule_label(RULES, "code.exe", None) is None
    bad = tmp_path / "r.yaml"
    bad.write_text("rules:\n  - {domains: [a.com], division: 6, area: nope}\n")
    assert categorize.load_rules(bad, AREAS) == []  # an archived or removed area just stops matching


def aw_day():
    return FakeAW(
        BUCKETS,
        {
            "aw-watcher-window_pc": [
                ev("10:00", "10:50", app="chrome.exe"),
                ev("11:00", "11:30", app="leetcode-helper.exe"),
            ],
            "aw-watcher-afk_pc": [ev("10:00", "11:30", status="not-afk")],
            "aw-watcher-web-chrome": [ev("10:00", "10:50", url="https://leetcode.com/problems/x")],
        },
    )


def test_ingest_is_idempotent_and_labels_from_rules_then_cache():
    c = db_conn()
    assert ingest.ingest_day(c, aw_day(), DAY, CFG, RULES) == 2
    ingest.ingest_day(c, aw_day(), DAY, CFG, RULES)
    rows = [dict(r) for r in c.execute("SELECT * FROM tracker_block ORDER BY start")]
    assert (
        len(rows) == 2 and rows[0]["area"] == "dsa" and rows[0]["label_source"] == "rule" and rows[0]["device"] == "pc"
    )
    assert rows[1]["area"] is None and rows[1]["label_source"] is None  # unknown app waits for the model
    llm = FakeLLM("x", {"tracker_label": {"division": 6}})
    assert categorize.label_unknown(c, llm, AREAS, datetime(2026, 12, 4, 9, 0)) == 1
    assert [r["area"] for r in c.execute("SELECT area FROM tracker_block ORDER BY start")] == ["dsa", "dsa"]
    assert c.execute("SELECT label_source FROM tracker_block WHERE app='leetcode-helper.exe'").fetchone()[0] == "llm"
    assert categorize.label_unknown(c, llm, AREAS, datetime(2026, 12, 4, 9, 0)) == 0 and len(llm.calls) == 1
    ingest.ingest_day(c, aw_day(), DAY, CFG, RULES)  # a rebuild picks the cached label up without asking again
    assert c.execute("SELECT label_source FROM tracker_block WHERE app='leetcode-helper.exe'").fetchone()[0] == "llm"
    assert len(llm.calls) == 1


def test_day_without_events_keeps_old_blocks():
    c = db_conn()
    ingest.ingest_day(c, aw_day(), DAY, CFG, RULES)
    assert ingest.ingest_day(c, FakeAW(BUCKETS, {}), DAY, CFG, RULES) == 0
    assert c.execute("SELECT COUNT(*) FROM tracker_block").fetchone()[0] == 2


def test_no_afk_watcher_means_all_window_time_counts():
    b = {k: v for k, v in BUCKETS.items() if "afk" not in k}
    c = db_conn()
    ingest.ingest_day(c, FakeAW(b, aw_day().e), DAY, CFG, RULES)
    assert c.execute("SELECT SUM(minutes) FROM tracker_block").fetchone()[0] == 80


def test_jobs_are_off_by_default_and_run_end_to_end_with_fusion():
    c = db_conn()
    now = datetime(2026, 12, 4, 9, 0)
    cfg = {**CFG, "activitywatch": {"url": "http://localhost:5600", "enabled": False}}
    ctx = {
        "conn": c,
        "cfg": cfg,
        "areas": AREAS,
        "now": now,
        "hour": 4,
        "root": S.root,
        "aw": aw_day(),
        "llm": lambda: FakeLLM("x", {"tracker_label": {"division": 6}}),
    }
    jobs = {j.name: j for j in registry.build()}
    assert (
        list(jobs)
        == [
            "sync_cloud",
            "aw_sync",
            "ingest_tracker",
            "label_unknown",
            "fuse_recent",
            "compute_needs",
            "fetch_content",
            "library_pull",
            "check_claims",
        ]
        and jobs["label_unknown"].gpu
    )
    jobs["ingest_tracker"].fn(ctx)
    assert c.execute("SELECT COUNT(*) FROM tracker_block").fetchone()[0] == 0  # disabled: does nothing
    ctx["cfg"] = {**CFG, "activitywatch": {"url": "http://localhost:5600", "enabled": True}}
    jid = store.save_journal(c, DAY, "x", now)
    c.execute(
        "INSERT INTO episode(date,start,end,minutes,activity,area,source,status,journal_id) VALUES (?,?,?,?,?,?,?,?,?)",
        (DAY.isoformat(), "2026-12-03T10:00", "2026-12-03T11:00", 60, "leetcode", "dsa", "journal", "auto", jid),
    )
    for name in ("ingest_tracker", "label_unknown", "fuse_recent"):
        jobs[name].fn(ctx)
    r = dict(c.execute("SELECT source, minutes FROM episode WHERE journal_id=?", (jid,)).fetchone())
    assert r == {"source": "both", "minutes": 50}  # 50 of the journal's 60 minutes are on the tracker
    t = [dict(x) for x in c.execute("SELECT area, minutes, status FROM episode WHERE source='tracker'")]
    assert t == [{"area": "dsa", "minutes": 30, "status": "auto"}]  # 11:00-11:30 was tracked but not journaled
    assert fuse.day_check(c, DAY)["ok"]


def test_client_refuses_non_local_servers():
    with pytest.raises(ValueError):
        AWClient("http://example.com:5600")
    AWClient("http://localhost:5600")
    AWClient("http://127.0.0.1:5600")


# ---- batch 1: phone (Android) buckets ----
PHONE_ID = "aw-watcher-android-synced-from-phone1"


def phone_buckets():
    return {**BUCKETS, PHONE_ID: {"type": "currentwindow", "hostname": "phone1"}}


def test_phone_buckets_become_device_phone_using_the_configured_field_and_ignore_systemui():
    c = db_conn_()
    ev_phone = [
        ev("20:00", "20:40", package="com.instagram.android", label="Instagram"),
        ev("20:40", "20:50", package="com.android.systemui"),
        ev("20:50", "21:10", other="x"),
    ]  # no configured field: skipped, never guessed
    cfg = {
        **CFG,
        "android": {
            "bucket_prefix": "aw-watcher-android",
            "app_fields": ["package", "app"],
            "ignore_apps": ["com.android.systemui"],
        },
    }
    rules = RULES + categorize.load_rules(S.root / "android_rules.yaml", AREAS)
    assert ingest.ingest_day(c, FakeAW(phone_buckets(), {PHONE_ID: ev_phone}), DAY, cfg, rules) == 1
    r = c.execute("SELECT device, app, minutes, area, label_source FROM tracker_block").fetchall()
    assert [tuple(x) for x in r] == [("phone", "com.instagram.android", 40.0, "other", "rule")]


def test_phone_buckets_are_not_treated_as_a_second_laptop_and_no_phone_means_no_phone_rows():
    c = db_conn_()
    cfg = {**CFG, "android": {"bucket_prefix": "aw-watcher-android", "app_fields": ["package"]}}
    aw = FakeAW(phone_buckets(), {PHONE_ID: [ev("20:00", "20:30", package="com.whatsapp")]})
    ingest.ingest_day(c, aw, DAY, cfg, RULES)
    assert {r[0] for r in c.execute("SELECT DISTINCT device FROM tracker_block")} == {"phone"}
    c2 = db_conn_()
    ingest.ingest_day(c2, FakeAW(BUCKETS, {}), DAY, cfg, RULES)
    assert c2.execute("SELECT COUNT(*) FROM tracker_block").fetchone()[0] == 0


def test_probe_prints_field_names_only_and_flags_a_wrong_config():
    from needful.capture import android

    secret = "com.SECRETAPP.name"
    aw = FakeAW(phone_buckets(), {PHONE_ID: [ev("20:00", "20:30", package=secret, title="SECRET TITLE")]})
    now = at("21:00")
    ok = android.probe(aw, {"android": {"bucket_prefix": "aw-watcher-android", "app_fields": ["package"]}}, now)
    bad = android.probe(aw, {"android": {"bucket_prefix": "aw-watcher-android", "app_fields": ["app"]}}, now)
    text = "\n".join(android.format_probe(ok) + android.format_probe(bad))
    assert (
        ok["fields"] == ["package", "title"] and ok["app_field_found"] == "package" and bad["app_field_found"] is None
    )
    assert "SECRET" not in text and "NONE of them exist" in text
    assert android.format_probe(
        android.probe(FakeAW(BUCKETS, {}), {"android": {"bucket_prefix": "aw-watcher-android"}}, now)
    )[0].startswith("no phone buckets")


def test_aw_sync_job_is_a_noop_without_a_command_and_refuses_a_non_list(monkeypatch):
    from needful.capture import android

    assert android.run_sync({}) == "skipped"
    with pytest.raises(ValueError):
        android.run_sync({"android": {"sync_command": "aw-sync sync"}})  # a string would invite a shell
    ran = []
    monkeypatch.setattr(
        android.subprocess,
        "run",
        lambda cmd, **k: (ran.append((cmd, k["shell"])), type("R", (), {"returncode": 0})())[1],
    )
    assert android.run_sync({"android": {"sync_command": ["x.exe", "sync"]}}) == "ran" and ran == [
        (["x.exe", "sync"], False)
    ]
    envs = []
    monkeypatch.setattr(
        android.subprocess, "run", lambda cmd, **k: (envs.append(k["env"]), type("R", (), {"returncode": 0})())[1]
    )
    android.run_sync({"android": {"sync_command": ["x.exe", "sync"], "sync_dir": "S:\\Sync"}})
    assert envs[0]["AW_SYNC_DIR"] == "S:\\Sync"


def db_conn_():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def test_probe_lists_every_bucket_with_field_names_so_a_site_bucket_would_show():
    from needful.capture import android

    web_id = "aw-watcher-web-android_phone"
    bk = {**phone_buckets(), web_id: {"id": web_id, "type": "web.tab.current"}}
    aw = FakeAW(
        bk,
        {
            PHONE_ID: [ev("20:00", "20:30", package="com.SECRETAPP.x")],
            web_id: [ev("20:00", "20:30", url="https://SECRET.example/page", title="SECRET TITLE")],
        },
    )
    text = "\n".join(
        android.format_probe(
            android.probe(
                aw, {"android": {"bucket_prefix": "aw-watcher-android", "app_fields": ["package"]}}, at("21:00")
            )
        )
    )
    assert f"bucket {web_id} type=web.tab.current events_2d=1 fields=title,url" in text
    assert "SECRET" not in text


def test_phone_web_watcher_names_the_site_of_phone_browser_time():
    c = db_conn_()
    web_id = "aw-watcher-android-web-synced-from-phone1"
    bk = {**phone_buckets(), web_id: {"type": "web.tab.current", "hostname": "phone1"}}
    aw = FakeAW(
        bk,
        {
            PHONE_ID: [ev("20:00", "20:40", package="com.android.chrome")],
            web_id: [
                ev("20:00", "20:25", url="https://m.youtube.com/watch?v=x", title="t", browser="com.android.chrome"),
                ev("20:25", "20:30", url="Search or type URL", title="", browser="com.android.chrome"),
            ],
        },
    )
    cfg = {**CFG, "android": {"bucket_prefix": "aw-watcher-android", "app_fields": ["package"]}}
    ingest.ingest_day(c, aw, DAY, cfg, RULES)
    rows = c.execute("SELECT device, app, domain, minutes FROM tracker_block ORDER BY start").fetchall()
    assert {(r[0], r[1]) for r in rows} == {("phone", "com.android.chrome")}
    assert any(r[2] == "m.youtube.com" for r in rows)  # the site, not just "chrome"
    assert sum(r[3] for r in rows) == 40  # the web events never add or remove tracked minutes


def test_phone_media_and_unlock_buckets_never_count_as_app_time():
    # the real phone db has aw-watcher-android-media (media.playback, with app/package) beside the currentwindow bucket:
    # audio playing with the screen off must not become minutes on the phone
    c = db_conn_()
    bk = {
        **phone_buckets(),
        "aw-watcher-android-media": {"type": "media.playback", "hostname": "phone1"},
        "aw-watcher-android-unlock": {"type": "os.lockscreen.unlocks", "hostname": "phone1"},
    }
    aw = FakeAW(
        bk,
        {
            PHONE_ID: [ev("20:00", "20:30", package="com.android.chrome")],
            "aw-watcher-android-media": [
                ev("20:30", "21:30", package="com.android.chrome", app="Chrome", state="playing")
            ],
            "aw-watcher-android-unlock": [ev("20:00", "20:01", unlocked=True)],
        },
    )
    cfg = {**CFG, "android": {"bucket_prefix": "aw-watcher-android", "app_fields": ["package"]}}
    ingest.ingest_day(c, aw, DAY, cfg, RULES)
    assert c.execute("SELECT SUM(minutes) FROM tracker_block WHERE device='phone'").fetchone()[0] == 30


def test_domain_of_reads_android_address_bar_text_and_ignores_placeholders():
    from needful.capture.aw_blocks import domain_of

    assert domain_of({"url": "m.youtube.com/shorts/abc"}) == "m.youtube.com"  # Android: no scheme
    assert domain_of({"url": "https://www.reddit.com/r/x"}) == "reddit.com"
    assert domain_of({"url": "localhost:8765/journal"}) == "localhost"
    assert domain_of({"url": "Search or type URL"}) is None and domain_of({"url": ""}) is None
    assert domain_of({"url": "m.youtube.com/x", "incognito": True}) is None


def _audit(buckets, events, now="21:00"):
    from needful.capture import android

    cfg = {"android": {"bucket_prefix": "aw-watcher-android", "app_fields": ["package", "app"]}}
    a = android.audit(FakeAW(buckets, events), cfg, at(now))
    return a, "\n".join(f"{lvl} {t}" for lvl, t in android.format_audit(a))


def test_audit_names_each_phone_bucket_role_and_flags_the_real_world_traps():
    web_id, media_id = "aw-watcher-android-web", "aw-watcher-android-media"
    bk = {
        **phone_buckets(),
        media_id: {"type": "media.playback"},
        web_id: {"type": "web.tab.current"},
        "aw-watcher-android-odd": {"type": "something.new"},
    }
    a, text = _audit(
        bk,
        {
            PHONE_ID: [ev("20:00", "20:30", package="com.android.chrome")],
            media_id: [ev("20:30", "21:00", package="com.android.chrome")],
            web_id: [ev("20:00", "20:10", url="Search or type URL"), ev("20:10", "20:20", url="")],
        },
    )
    assert (
        f"{media_id} type=media.playback -> ignored" in text and f"{web_id} type=web.tab.current -> site names" in text
    )
    assert "unknown type something.new" in text and "2 of 2 phone web events have no readable site" in text


def test_audit_warns_when_phone_browser_time_has_no_web_bucket_and_fails_without_a_window_bucket():
    _, text = _audit(phone_buckets(), {PHONE_ID: [ev("20:00", "20:30", package="com.android.chrome")]})
    assert "WARN phone browser time has no site names" in text
    _, text = _audit({"aw-watcher-android-media": {"type": "media.playback"}}, {})
    assert "FAIL the phone has no currentwindow bucket" in text
    _, text = _audit(phone_buckets(), {PHONE_ID: [ev("20:00", "20:30", other="x")]})
    assert "FAIL none of the 1 phone window events has an app name" in text


def test_audit_says_since_when_site_names_exist_and_prints_no_values():
    web_id = "aw-watcher-android-web"
    bk = {**phone_buckets(), web_id: {"type": "web.tab.current"}}
    _, text = _audit(
        bk,
        {
            PHONE_ID: [ev("20:00", "20:30", package="com.SECRETAPP")],
            web_id: [ev("20:05", "20:10", url="SECRET.example/page", title="SECRET TITLE")],
        },
    )
    assert "phone site names exist only since" in text and "SECRET" not in text and "WARN" not in text


def test_phone_web_site_carries_forward_until_the_next_page_but_at_most_ten_minutes():
    from needful.capture import aw_blocks

    win = [ev("20:00", "20:40", package="com.android.chrome")]
    web = [
        ev("20:00", "20:00", url="m.youtube.com/shorts/a"),  # zero length: the watcher logged a page change only
        ev("20:12", "20:17", url="reddit.com/r/x"),
    ]
    segs = aw_blocks.segments(win, None, web, at("20:00"), at("21:00"), ("package",), set(), 10)
    mins = {}
    for sg in segs:
        mins[sg.domain] = mins.get(sg.domain, 0) + (sg.end - sg.start).total_seconds() / 60
    assert mins == {"m.youtube.com": 10, None: 2 + 13, "reddit.com": 15}  # 20:10-20:12 and 20:27-20:40 stay unnamed
    plain = aw_blocks.segments(win, None, web, at("20:00"), at("21:00"), ("package",), set())  # desktop path unchanged
    assert {sg.domain for sg in plain} == {None, "reddit.com"}


def test_phone_web_bucket_never_names_laptop_browser_time_and_browsers_stay_apart():
    from needful.capture import aw_blocks

    # a phone web bucket whose hostname is "unknown" must not attach to the laptop's chrome.exe
    web_id = "aw-watcher-android-web-synced-from-phone1"
    bk = {
        **BUCKETS,
        PHONE_ID: {"type": "currentwindow", "hostname": "phone1"},
        web_id: {"type": "web.tab.current", "hostname": "unknown"},
    }
    laptop_win = [k for k, v in BUCKETS.items() if v.get("type") == "currentwindow"][0]
    aw = FakeAW(
        bk,
        {
            laptop_win: [ev("20:00", "20:30", app="chrome.exe")],
            "aw-watcher-afk_pc": [ev("20:00", "20:30", status="not-afk")],
            PHONE_ID: [ev("20:00", "20:30", package="com.android.chrome")],
            web_id: [ev("20:00", "20:30", url="m.youtube.com/x", browser="com.android.chrome")],
        },
    )
    segs = ingest.day_segments(
        aw, bk, DAY, 4, {"bucket_prefix": "aw-watcher-android", "app_fields": ["package", "app"]}
    )
    assert {s.domain for k, v in segs.items() if k != "phone" for s in v} == {None}
    assert {s.domain for s in segs["phone"]} == {"m.youtube.com"}
    # two phone browsers: a Brave page never names Chrome time and its carry-forward stops at Brave's own events
    win = [ev("20:00", "20:20", package="com.android.chrome"), ev("20:20", "20:40", package="com.brave.browser")]
    web = [
        ev("20:00", "20:00", url="reddit.com/r/x", browser="com.brave.browser"),
        ev("20:20", "20:20", url="youtube.com/x", browser="com.android.chrome"),
    ]
    segs = aw_blocks.segments(win, None, web, at("20:00"), at("21:00"), ("package",), set(), 10)
    got = {(s.app, s.domain) for s in segs}
    assert ("com.android.chrome", "reddit.com") not in got and ("com.brave.browser", "youtube.com") not in got


def test_an_upgrade_rebuilds_the_last_fourteen_days_once(tmp_path, monkeypatch):
    from needful.api.main import create_app
    from needful.jobs import runner

    s = config.load()
    s.root = tmp_path
    s.cfg = {**s.cfg, "activitywatch": {"url": "http://x", "enabled": True}}
    seen = []
    monkeypatch.setattr(registry, "_ingest_tracker", lambda ctx: seen.append(ctx.get("reingest_days", 3)))
    monkeypatch.setattr(registry, "_aw_sync", lambda ctx: None)
    app = create_app(s, now=lambda: datetime(2026, 12, 7, 12, 0), job_env=runner.Env(lambda: False, lambda: False))
    app.state.run_jobs()
    assert seen == [14] and (tmp_path / "data" / "ingest_version.txt").read_text() == registry.INGEST_VERSION
    app.state.run_jobs()  # same version, jobs still fresh: nothing is rebuilt again
    assert seen == [14]


def test_sync_folder_rows_say_whether_the_phone_file_is_there_and_whether_aw_sync_has_seen_it(tmp_path):
    from needful import status

    c = db_conn_()
    cfg = {"android": {"sync_dir": str(tmp_path / "missing")}}
    assert status._sync_folder(cfg, c)[0][:2] == ("FAIL", "phone sync folder")  # folder not found
    d = tmp_path / "sync" / "phone1"
    d.mkdir(parents=True)
    cfg = {"android": {"sync_dir": str(tmp_path / "sync")}}
    assert "no .db file" in status._sync_folder(cfg, c)[0][2]
    (d / "test.db").write_bytes(b"x" * 2000)
    rows = status._sync_folder(cfg, c)
    assert (
        rows[0][0] == "INFO" and "1 .db file" in rows[0][2] and "WARN" in [r[0] for r in rows]
    )  # aw-sync has never run
    stamp = (datetime.now() + timedelta(seconds=5)).isoformat(timespec="seconds")  # after the file last changed
    c.execute("INSERT INTO job_state(name, last_success) VALUES ('aw_sync', ?)", (stamp,))
    c.commit()
    assert "WARN" not in [r[0] for r in status._sync_folder(cfg, c)]  # aw-sync ran after the file last changed


def test_sync_phone_button_forces_the_import_even_when_the_jobs_are_fresh(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from needful.api.main import create_app
    from needful.jobs import runner

    s = config.load()
    s.root = tmp_path
    s.cfg = {**s.cfg, "activitywatch": {"url": "http://x", "enabled": True}}
    ran = []
    monkeypatch.setattr(registry, "_ingest_tracker", lambda ctx: ran.append(("ingest", ctx.get("reingest_days"))))
    monkeypatch.setattr(registry, "_aw_sync", lambda ctx: ran.append(("sync", None)))
    app = create_app(s, now=lambda: datetime(2026, 12, 7, 12, 0), job_env=runner.Env(lambda: False, lambda: False))
    app.state.run_jobs()
    ran.clear()
    app.state.run_jobs()  # everything is fresh: nothing runs
    assert ran == []
    cl = TestClient(app, base_url="http://127.0.0.1:8765")
    r = cl.post("/status/sync-phone", headers={"origin": "http://127.0.0.1:8765"})
    assert r.status_code == 200 and "Sync result" in r.text and "aw_sync=ran" in r.text
    assert ("sync", None) in ran and ("ingest", 14) in ran


def test_sync_folder_warns_when_the_phone_file_is_not_inside_a_device_folder(tmp_path, monkeypatch):
    import platform
    from needful import status

    monkeypatch.setattr(platform, "node", lambda: "Laptop-Own")
    c = db_conn_()
    root = tmp_path / "sync"
    (root / "laptop-own").mkdir(parents=True)
    (root / "laptop-own" / "test.db").write_bytes(b"x")
    (root / "test.db").write_bytes(b"x")  # pasted straight into the sync folder
    cfg = {"android": {"sync_dir": str(root)}}
    text = " | ".join(r[2] for r in status._sync_folder(cfg, c))
    assert "directly in the sync folder" in text and "no .db file in a folder other than this laptop's own" in text
    (root / "phone1").mkdir()
    (root / "phone1" / "test.db").write_bytes(b"x")
    text = " | ".join(f"{r[0]} {r[2]}" for r in status._sync_folder(cfg, c))
    assert "no .db file in a folder other" not in text


def test_aw_sync_output_is_logged_and_a_missing_program_is_flagged(tmp_path, monkeypatch, caplog):
    import logging
    from needful import status
    from needful.capture import android

    class R:
        returncode = 0
        stdout = b"Syncing bucket aw-watcher-android-web\nimported 22 events\n"
        stderr = b""

    monkeypatch.setattr(android.subprocess, "run", lambda cmd, **k: R())
    with caplog.at_level(logging.INFO):
        assert android.run_sync({"android": {"sync_command": ["aw-sync", "sync"]}}) == "ran"
    assert "imported 22 events" in caplog.text
    rows = status._sync_folder({"android": {"sync_command": [str(tmp_path / "nope.exe"), "sync"]}}, db_conn_())
    assert rows and rows[0][:2] == ("FAIL", "aw-sync program")


def test_sync_folder_flags_a_wal_or_shm_left_over_from_the_previous_db_file(tmp_path):
    import os
    import time
    from needful import status

    d = tmp_path / "sync" / "phone1"
    d.mkdir(parents=True)
    (d / "test.db-wal").write_bytes(b"old")
    (d / "test.db-shm").write_bytes(b"old")
    old = time.time() - 3600
    os.utime(d / "test.db-wal", (old, old))
    os.utime(d / "test.db-shm", (old, old))
    (d / "test.db").write_bytes(b"new" * 100)  # replaced afterwards: newer than its side files
    text = " | ".join(r[2] for r in status._sync_folder({"android": {"sync_dir": str(tmp_path / "sync")}}, db_conn_()))
    assert (
        "test.db-wal is older than test.db" in text.replace("\\", "/").replace("phone1/", "") and "test.db-shm" in text
    )
    os.utime(d / "test.db-wal", None)
    os.utime(d / "test.db-shm", None)
    text = " | ".join(r[2] for r in status._sync_folder({"android": {"sync_dir": str(tmp_path / "sync")}}, db_conn_()))
    assert "is older than" not in text


def test_jobs_report_a_progress_line_before_each_step(tmp_path, monkeypatch):
    from needful.jobs import runner

    seen = []
    monkeypatch.setattr(registry, "_ingest_tracker", lambda ctx: None)
    monkeypatch.setattr(registry, "_aw_sync", lambda ctx: None)
    c = db_conn_()
    runner.run_due(
        c,
        registry.build(),
        datetime(2026, 12, 7, 12, 0),
        runner.Env(lambda: False, lambda: False),
        tmp_path / "jobs.lock",
        {
            "conn": c,
            "cfg": CFG,
            "areas": AREAS,
            "now": datetime(2026, 12, 7, 12, 0),
            "hour": 4,
            "root": S.root,
            "llm": lambda: None,
            "progress": seen.append,
        },
        {},
    )
    assert (
        seen[0].startswith("Syncing with your phone")
        and seen[1].startswith("Importing the phone's ActivityWatch data")
        and "Reading ActivityWatch" in seen[2]
    )
    assert any("Placing your journal" in x for x in seen)


def test_sync_folder_warns_when_the_phone_file_has_not_changed_for_a_day_and_a_half(tmp_path):
    import os
    import time
    from needful import status

    d = tmp_path / "sync" / "phone1"
    d.mkdir(parents=True)
    f = d / "test.db"
    f.write_bytes(b"x")
    old = time.time() - 40 * 3600
    os.utime(f, (old, old))
    cfg = {"android": {"sync_dir": str(tmp_path / "sync")}}
    assert any("40 hours ago" in r[2] for r in status._sync_folder(cfg, db_conn_()))
    os.utime(f, None)
    assert not any("hours ago" in r[2] for r in status._sync_folder(cfg, db_conn_()))


def test_the_laptops_own_fresh_file_does_not_hide_a_stale_phone_file(tmp_path):
    import os
    import platform
    import time
    from needful import status

    root = tmp_path / "sync"
    (root / "phone1").mkdir(parents=True)
    (root / platform.node()).mkdir()
    phone, own = root / "phone1" / "test.db", root / platform.node() / "sync.db"
    phone.write_bytes(b"x")
    own.write_bytes(b"y")  # fresh, like ActivityWatch rewriting the laptop's own file
    old = time.time() - 40 * 3600
    os.utime(phone, (old, old))
    rows = status._sync_folder({"android": {"sync_dir": str(root)}}, db_conn_())
    assert any("40 hours ago" in r[2] for r in rows)


def test_tracker_ingest_reads_only_days_not_read_yet_and_never_a_settled_day_again():
    from datetime import date, datetime
    from needful.jobs import registry

    c = db.connect(":memory:")
    db.migrate(c)
    read = []
    orig = registry.ingest.ingest_day
    registry.ingest.ingest_day = lambda conn, client, day, cfg, rules, hour=4: read.append(day)
    try:
        cfg = {"activitywatch": {"enabled": True, "url": "http://x"}, "tracker": {"settle_hours": 24, "extra_days": 0}}

        def run(now, window=3):
            read.clear()
            registry._ingest_tracker(
                {
                    "conn": c,
                    "cfg": cfg,
                    "now": now,
                    "hour": 4,
                    "root": None,
                    "areas": {},
                    "aw": object(),
                    "reingest_days": window,
                }
            )
            return list(read)

        registry._rules = lambda ctx: []
        d = date(2026, 12, 11)
        assert run(datetime(2026, 12, 11, 12, 0)) == [
            d,
            date(2026, 12, 10),
            date(2026, 12, 9),
        ]  # first run: nothing read yet
        assert run(datetime(2026, 12, 11, 12, 30)) == [
            d,
            date(2026, 12, 10),
        ]  # 12-09 was read 32 h after it ended: settled; the others are still open
        assert run(datetime(2026, 12, 12, 12, 0), 3) == [
            date(2026, 12, 12),
            d,
            date(2026, 12, 10),
        ]  # 12-12 is new; 12-11 read before settling
        assert run(datetime(2026, 12, 13, 12, 0), 3) == [
            date(2026, 12, 13),
            date(2026, 12, 12),
            d,
        ]  # 12-10 was read 36 h after it ended: settled
        assert run(datetime(2026, 12, 15, 12, 0), 5) == [
            date(2026, 12, 15),
            date(2026, 12, 14),
            date(2026, 12, 13),
            date(2026, 12, 12),
        ]  # 12-11 settled now
        assert date(2026, 12, 10) not in read and date(2026, 12, 11) not in read
        registry.INGEST_VERSION, old = "999", registry.INGEST_VERSION
        try:
            assert date(2026, 12, 11) in run(
                datetime(2026, 12, 15, 12, 5), 5
            )  # a new ingest version rereads everything once
        finally:
            registry.INGEST_VERSION = old
    finally:
        registry.ingest.ingest_day = orig


def test_the_newest_settled_day_is_always_read_once_more_so_late_phone_data_still_lands():
    from datetime import date, datetime
    from needful.jobs import registry

    c = db.connect(":memory:")
    db.migrate(c)
    read = []
    orig, orig_rules = registry.ingest.ingest_day, registry._rules
    registry.ingest.ingest_day = lambda conn, client, day, cfg, rules, hour=4: read.append(day)
    registry._rules = lambda ctx: []
    try:
        cfg = {"activitywatch": {"enabled": True, "url": "http://x"}, "tracker": {"settle_hours": 24, "extra_days": 1}}

        def run(now, window):
            read.clear()
            registry._ingest_tracker(
                {
                    "conn": c,
                    "cfg": cfg,
                    "now": now,
                    "hour": 4,
                    "root": None,
                    "areas": {},
                    "aw": object(),
                    "reingest_days": window,
                }
            )
            return list(read)

        run(datetime(2026, 12, 15, 12, 0), 4)  # reads 15, 14, 13, 12 (nothing known yet)
        again = run(datetime(2026, 12, 20, 12, 0), 4)  # 12-17..12-20 window, all new
        assert again == [date(2026, 12, 20), date(2026, 12, 19), date(2026, 12, 18), date(2026, 12, 17)]
        run(datetime(2026, 12, 21, 12, 0), 5)
        got = run(datetime(2026, 12, 23, 12, 0), 5)  # 12-19..12-23: 12-19 and 12-20 were read well after ending
        # 23, 22, 21 and 20 are not settled yet; 19 is settled but is the newest settled day, so it is read once more
        assert got == [
            date(2026, 12, 23),
            date(2026, 12, 22),
            date(2026, 12, 21),
            date(2026, 12, 20),
            date(2026, 12, 19),
        ]
        again2 = run(
            datetime(2026, 12, 23, 12, 5), 7
        )  # everything just read: only 23 and 22 are unsettled, 21 is the one extra
        assert again2 == [date(2026, 12, 23), date(2026, 12, 22), date(2026, 12, 21)]
    finally:
        registry.ingest.ingest_day, registry._rules = orig, orig_rules


def test_check_asks_activitywatch_once_per_bucket_and_never_reads_the_laptop_window_buckets():
    from needful.capture import android

    class Counting(FakeAW):
        calls: list = []

        def events(self, bid, start, end):
            Counting.calls.append((bid, start))
            return super().events(bid, start, end)

    web_id = "aw-watcher-android-web"
    bk = {**BUCKETS, **phone_buckets(), web_id: {"type": "web.tab.current", "created": "2026-12-01T10:00:00+00:00"}}
    aw = android.Memo(
        Counting(
            bk,
            {
                PHONE_ID: [ev("20:00", "20:30", package="com.android.chrome")],
                web_id: [ev("20:00", "20:10", url="https://x.org/")],
            },
        )
    )
    cfg = {"android": {"bucket_prefix": "aw-watcher-android", "app_fields": ["package"]}}
    now = at("21:00")
    p = android.probe(aw, cfg, now)
    a = android.audit(aw, cfg, now)
    ids = [c[0] for c in Counting.calls]
    assert "aw-watcher-window_pc" not in ids and "aw-watcher-afk_pc" not in ids  # the biggest buckets are never read
    assert sorted(set(ids)) == sorted(ids)  # each remaining bucket exactly once
    assert len(ids) == len(Counting.calls) and p["events_2d"] == 2
    assert any(
        "site names exist only since 2026-12-01T10:00" in t for _, t in android.format_audit(a)
    )  # from the bucket's own date


def _phone_files(tmp_path, monkeypatch):
    import os, platform

    monkeypatch.setattr(platform, "node", lambda: "Dark-Shadow")
    root = tmp_path / "sync"
    files = {}
    for dev, name in (("dark-shadow", "sync.db"), ("oneplus_nord_5", "test.db")):
        d = root / dev / "abc"
        d.mkdir(parents=True)
        (d / name).write_bytes(b"x")
        files[dev] = d / name

    def stamp(dev, y, m, d, h):
        t = datetime(y, m, d, h).timestamp()
        os.utime(files[dev], (t, t))

    return root, stamp


def test_a_settled_day_is_read_again_when_a_new_phone_file_arrives_and_never_for_the_laptops_own_file(
    tmp_path, monkeypatch
):
    from datetime import date, datetime
    from needful.jobs import registry

    root, stamp = _phone_files(tmp_path, monkeypatch)
    c = db.connect(":memory:")
    db.migrate(c)
    read = []
    orig = registry.ingest.ingest_day
    registry.ingest.ingest_day = lambda conn, client, day, cfg, rules, hour=4: read.append(day)
    try:
        cfg = {
            "activitywatch": {"enabled": True, "url": "http://x"},
            "tracker": {"settle_hours": 24, "extra_days": 0},
            "android": {"sync_dir": str(root)},
        }
        registry._rules = lambda ctx: []

        def run(now):
            read.clear()
            registry._ingest_tracker(
                {
                    "conn": c,
                    "cfg": cfg,
                    "now": now,
                    "hour": 4,
                    "root": None,
                    "areas": {},
                    "aw": object(),
                    "reingest_days": 5,
                }
            )
            return list(read)

        stamp("oneplus_nord_5", 2026, 12, 10, 12)
        stamp("dark-shadow", 2026, 12, 15, 11)
        run(datetime(2026, 12, 15, 12, 0))  # first run reads everything and remembers the phone file's time
        stamp("dark-shadow", 2026, 12, 15, 12)  # the laptop's own file changes all day: no effect
        assert run(datetime(2026, 12, 15, 12, 5)) == [date(2026, 12, 15), date(2026, 12, 14)]
        stamp("oneplus_nord_5", 2026, 12, 13, 12)  # Syncthing delivered a new phone file (12-10 -> 12-13)
        assert run(datetime(2026, 12, 15, 12, 10)) == [
            date(2026, 12, 15),
            date(2026, 12, 14),
            date(2026, 12, 13),
            date(2026, 12, 12),
            date(2026, 12, 11),
        ]
        assert run(datetime(2026, 12, 15, 12, 15)) == [date(2026, 12, 15), date(2026, 12, 14)]  # and only once
    finally:
        registry.ingest.ingest_day = orig


def test_a_failed_read_keeps_the_old_phone_marker_so_the_late_days_are_read_next_time(tmp_path, monkeypatch):
    from datetime import date, datetime
    from needful.jobs import registry

    root, stamp = _phone_files(tmp_path, monkeypatch)
    c = db.connect(":memory:")
    db.migrate(c)
    orig, calls, boom = registry.ingest.ingest_day, [], {"on": False}

    def fake(conn, client, day, cfg, rules, hour=4):
        calls.append(day)
        if boom["on"] and day == date(2026, 12, 13):
            raise RuntimeError("aw went away")

    registry.ingest.ingest_day = fake
    try:
        cfg = {
            "activitywatch": {"enabled": True, "url": "http://x"},
            "tracker": {"settle_hours": 24, "extra_days": 0},
            "android": {"sync_dir": str(root)},
        }
        registry._rules = lambda ctx: []
        ctx = lambda now: {
            "conn": c,
            "cfg": cfg,
            "now": now,
            "hour": 4,
            "root": None,
            "areas": {},
            "aw": object(),
            "reingest_days": 5,
        }  # noqa: E731
        stamp("oneplus_nord_5", 2026, 12, 10, 12)
        registry._ingest_tracker(ctx(datetime(2026, 12, 15, 12, 0)))
        stamp("oneplus_nord_5", 2026, 12, 13, 12)  # a late file for 12-11..12-13
        boom["on"] = True
        with pytest.raises(RuntimeError):
            registry._ingest_tracker(ctx(datetime(2026, 12, 15, 12, 10)))
        boom["on"] = False
        calls.clear()
        registry._ingest_tracker(ctx(datetime(2026, 12, 15, 12, 20)))
        assert {date(2026, 12, 13), date(2026, 12, 12), date(2026, 12, 11)} <= set(
            calls
        )  # the marker had NOT moved: they are read now
        calls.clear()
        registry._ingest_tracker(ctx(datetime(2026, 12, 15, 12, 30)))
        assert date(2026, 12, 12) not in calls  # and once the read worked, only once
    finally:
        registry.ingest.ingest_day = orig


def test_a_laptop_file_nested_under_its_device_folder_does_not_hide_a_stale_phone_file(tmp_path, monkeypatch):
    import os, platform, time
    from needful import status

    monkeypatch.setattr(platform, "node", lambda: "Dark-Shadow")
    root = tmp_path / "sync"
    for dev, name in (("dark-shadow", "sync.db"), ("oneplus_nord_5", "test.db")):
        d = root / dev / "abc123"
        d.mkdir(parents=True)
        (d / name).write_bytes(b"x")
    old = time.time() - 120 * 3600
    os.utime(
        root / "oneplus_nord_5" / "abc123" / "test.db", (old, old)
    )  # the phone stopped 5 days ago; the laptop's own file is fresh
    rows = status._sync_folder({"android": {"sync_dir": str(root)}}, db_conn_())
    assert any(r[0] == "WARN" and "120 hours ago" in r[2] for r in rows)


def test_smoke_requests_are_not_logged_as_page_opens(tmp_path):
    from fastapi.testclient import TestClient
    from needful import claude_log
    from needful import config
    from needful.api.main import create_app

    s = config.load()
    s.root = tmp_path
    s.cfg["ollama"]["url"] = "http://127.0.0.1:9"
    claude_log.configure(tmp_path)
    try:
        c = TestClient(create_app(s), base_url="http://127.0.0.1:8765")
        c.get("/week", headers={"user-agent": "needful-smoke"})
        c.get("/week")
        assert (tmp_path / "data" / "claude_logs.txt").read_text(encoding="utf-8").count("app.page name=week") == 1
    finally:
        claude_log.configure(None)


class BatchLLM:
    """Answers the batched labelling request from `plan` and single requests from `single`; records every call's purpose."""

    def __init__(self, batch_reply, single_div=6):
        self.batch_reply, self.single_div, self.calls, self.users = batch_reply, single_div, [], []

    def chat_json(self, system, user, schema, purpose):
        self.calls.append(purpose)
        self.users.append(user)
        return self.batch_reply if purpose == "tracker_label_batch" else {"division": self.single_div}


def _unknown_apps(c, names):
    for i, n in enumerate(names):
        c.execute(
            "INSERT INTO tracker_block(date, start, end, minutes, device, app, domain) VALUES ('2026-12-04', ?, ?, 5, 'pc', ?, NULL)",
            (f"10:{i:02d}", f"10:{i:02d}:59", n),
        )
    c.commit()


def test_batched_labelling_uses_one_request_for_several_pairs_and_asks_alone_only_for_missed_ones():
    c = db_conn()
    _unknown_apps(c, ["a1.exe", "a2.exe", "a3.exe", "a4.exe"])
    llm = BatchLLM(
        {
            "labels": [
                {"n": 1, "division": 8},
                {"n": 2, "division": 6},
                {"n": 2, "division": 1},
                {"n": 9, "division": 6},
                {"n": 4, "division": 99},
                {"n": "x", "division": 6},
                "junk",
            ]
        }
    )  # 3 is missing, 4 invalid, 2 repeated
    st = {}
    assert categorize.label_unknown(c, llm, AREAS, datetime(2026, 12, 4, 9, 0), batch=8, stats=st) == 4
    assert llm.calls == ["tracker_label_batch", "tracker_label", "tracker_label"]  # one batch, then pairs 3 and 4 alone
    assert st == {"calls": 3, "fallback": 2}
    div = dict(c.execute("SELECT app, icatus_division FROM tracker_block").fetchall())
    assert div == {
        "a1.exe": 8,
        "a2.exe": 6,
        "a3.exe": 6,
        "a4.exe": 6,
    }  # first answer for 2 wins; singles filled 3 and 4
    assert "1. app: a1.exe | website: none" in llm.users[0] and "4. app: a4.exe" in llm.users[0]


def test_batch_size_one_keeps_one_request_per_pair_and_a_bad_reply_never_raises():
    c = db_conn()
    _unknown_apps(c, ["b1.exe", "b2.exe"])
    llm = BatchLLM({"labels": "nope"})
    assert categorize.label_unknown(c, llm, AREAS, datetime(2026, 12, 4, 9, 0)) == 2
    assert llm.calls == ["tracker_label", "tracker_label"]
    c2 = db_conn()
    _unknown_apps(c2, ["c1.exe", "c2.exe", "c3.exe"])
    llm2 = BatchLLM({"labels": "nope"})
    assert categorize.label_unknown(c2, llm2, AREAS, datetime(2026, 12, 4, 9, 0), batch=2) == 3  # chunks of 2 and 1
    assert llm2.calls == ["tracker_label_batch", "tracker_label", "tracker_label", "tracker_label"]


def test_batched_labels_are_marked_and_label_batch_1_forgets_them_so_they_are_asked_again_alone():
    c = db_conn()
    _unknown_apps(c, ["d1.exe", "d2.exe"])
    llm = BatchLLM({"labels": [{"n": 1, "division": 8}, {"n": 2, "division": 8}]})
    categorize.label_unknown(c, llm, AREAS, datetime(2026, 12, 4, 9, 0), batch=8)
    assert {r[0] for r in c.execute("SELECT source FROM label_cache")} == {"llm_batch"}
    assert categorize.forget_batch_labels(c) == 2
    assert c.execute("SELECT COUNT(*) FROM label_cache").fetchone()[0] == 0
    assert (
        c.execute("SELECT COUNT(*) FROM tracker_block WHERE label_source IS NULL AND area IS NULL").fetchone()[0] == 2
    )  # blocks are open again
    categorize.label_unknown(c, BatchLLM({}, single_div=6), AREAS, datetime(2026, 12, 4, 9, 1))
    assert {r[0] for r in c.execute("SELECT source FROM label_cache")} == {"llm"}
