"""Setup / About me from the phone: the snapshot, the per-step revision (stale saves are refused) and the two commands."""

import json

import pytest

from needful import profile
from needful.profile import phone as pp
from test_phone_learn import NOW, real_app, real_run

SECRET = "SECRET journal words"


def snap(c):
    return pp.snapshot(c)


def test_snapshot_is_plain_json_with_one_revision_per_step_and_changes_only_for_that_step(tmp_path):
    app, c, _ = real_app(tmp_path)
    s1 = snap(c)
    json.dumps(s1)
    assert set(s1["rev"]) == {"1", "2", "3", "4", "5", "6"} and s1["state"] == "not_started"
    profile.store.set_value(c, "goal.sentence", "get better")
    s2 = snap(c)
    assert s2["rev"]["5"] != s1["rev"]["5"] and all(s2["rev"][k] == s1["rev"][k] for k in "12346")


def test_save_through_the_command_uses_the_laptop_savers_and_walks_the_first_run_forward(tmp_path):
    app, c, _ = real_app(tmp_path)
    s = snap(c)
    assert real_run(app, "profile.save", {"step": 1, "base": s["rev"]["1"], "form": {"new_areas": "Chess\nPiano"}}) == (
        "done",
        "ok",
    )
    assert {"Chess", "Piano"} <= {a["label"] for a in snap(c)["areas"]}
    assert profile.onboarding.state(c) == ("step", 2)  # the first-run flow moved on
    s = snap(c)
    aid = next(a["id"] for a in s["areas"] if a["label"] == "Chess")
    form = {f"hours_{a['id']}": "3" for a in s["areas"]} | {
        f"class_{aid}": "invest",
        f"short_run_{aid}": "keeps me sharp",
    }
    assert real_run(app, "profile.save", {"step": 2, "base": s["rev"]["2"], "form": form}) == ("done", "ok")
    row = next(a for a in snap(c)["areas"] if a["id"] == aid)
    assert row["hours"] == "3" and row["class"] == "invest" and row["short_run"] == "keeps me sharp"
    # re-editing an EARLIER step never moves the first-run flow back
    s = snap(c)
    assert real_run(app, "profile.save", {"step": 1, "base": s["rev"]["1"], "form": {}}) == ("done", "ok")
    assert profile.onboarding.state(c)[1] == 3


def test_a_save_made_from_old_data_is_refused_and_changes_nothing(tmp_path):
    app, c, _ = real_app(tmp_path)
    s = snap(c)
    old2, old3 = s["rev"]["2"], s["rev"]["3"]
    aid = next(a["id"] for a in s["areas"])
    # the laptop edits an area's hours AFTER the phone drew step 2
    profile.store.set_value(c, f"area.{aid}.weekly_hours", "9")
    c.commit()
    before = json.dumps(snap(c))
    assert real_run(app, "profile.save", {"step": 2, "base": old2, "form": {f"hours_{aid}": "1"}}) == (
        "rejected",
        "stale",
    )
    assert json.dumps(snap(c)) == before  # the laptop's 9 hours survived
    # a different step's revision is untouched, so an older step-3 save still goes through
    assert real_run(
        app, "profile.save", {"step": 3, "base": old3, "form": {"quiet_start": "22:00", "quiet_end": "07:00"}}
    ) == ("done", "ok")
    # adding an area on the laptop also makes an old step-2 form stale (its fields do not cover the new area)
    s = snap(c)
    profile.store.add_area(c, "Gardening")
    c.commit()
    assert real_run(app, "profile.save", {"step": 2, "base": s["rev"]["2"], "form": {}}) == ("rejected", "stale")


@pytest.mark.parametrize(
    "bad",
    [
        {"step": 9, "base": "x", "form": {}},
        {"step": True, "base": "x", "form": {}},
        {"step": 1, "base": 5, "form": {}},
        {"step": 1, "base": "x", "form": []},
        {"step": 1, "base": "x", "form": {"bad key!": "v"}},
        {"step": 1, "base": "x", "form": {"label_x": "y" * 301}},
        {"step": 1, "base": "x", "form": {f"k{i}": "v" for i in range(201)}},
        {"step": 1, "base": "x", "form": {"chip_area": ["a"] * 21}},
        {"step": 1, "base": "x", "form": {"label_x": 5}},
    ],
)
def test_oversized_or_malformed_forms_are_rejected_before_anything_is_read(tmp_path, bad):
    app, c, _ = real_app(tmp_path)
    assert real_run(app, "profile.save", bad) == ("rejected", "bad_args")


def test_long_text_is_allowed_only_for_the_two_list_fields(tmp_path):
    app, c, _ = real_app(tmp_path)
    s = snap(c)
    assert real_run(
        app,
        "profile.save",
        {"step": 4, "base": s["rev"]["4"], "form": {"topics": "\n".join(f"Topic {i}" for i in range(12)) + " " * 900}},
    ) == ("done", "ok")
    assert len(snap(c)["topics"]) == 12


def test_drain_apps_never_carry_a_blocked_name_to_the_phone_and_only_listed_apps_can_be_classified(tmp_path):
    app, c, _ = real_app(tmp_path)
    for d in range(8):
        for a in ("chrome.exe", "com.cam.girls.app", "code.exe"):
            c.execute(
                "INSERT INTO tracker_block(date, start, end, minutes, device, app, domain, area, label_source) VALUES (?,?,?,?,?,?,NULL,'other','rule')",
                (f"2026-12-0{d + 1}", f"2026-12-0{d + 1}T10:0{d}", f"2026-12-0{d + 1}T10:3{d}", 30, "laptop", a),
            )
    c.commit()
    apps = {x["app"] for x in snap(c)["apps"]}
    assert apps == {"chrome.exe", "code.exe"} and "SECRET" not in json.dumps(snap(c))
    assert real_run(app, "appclass.set", {"device": "laptop", "app": "chrome.exe", "cls": "drain"}) == ("done", "ok")
    assert profile.store.get_value(c, "appclass.laptop.chrome.exe") == "drain"
    assert real_run(app, "appclass.set", {"device": "laptop", "app": "com.cam.girls.app", "cls": "drain"}) == (
        "rejected",
        "unknown_app",
    )
    assert real_run(app, "appclass.set", {"device": "laptop", "app": "chrome.exe", "cls": "bogus"}) == (
        "rejected",
        "bad_class",
    )
    assert real_run(app, "appclass.set", {"device": 1, "app": "chrome.exe", "cls": "drain"}) == ("rejected", "bad_args")
