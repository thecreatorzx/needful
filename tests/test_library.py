import json
import urllib.error
from datetime import datetime

import pytest

from needful import db
from needful.content import cloud as ccloud, library
from needful.jobs import registry

NOW = datetime(2026, 12, 8, 12, 0)
AREAS = {"dsa": {"label": "DSA", "keywords": ["graph"]}, "other": {"label": "Everything else", "keywords": []}}
PART = {
    "title": "Memory made queries faster",
    "body": "Keeping frequently used graph data in memory cut latency a lot.",
}
Q = {
    "q": "What helped?",
    "options": ["Disks", "Memory", "Users"],
    "correct": 1,
    "explanation": "Memory.",
    "key_phrase": "data in memory",
}


def mem():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def item(n, **kw):
    return {
        "ext_id": f"{n:032x}",
        "url": f"https://blog.example/{n}",
        "title": f"Story {n}",
        "publisher": "Example Blog",
        "published": "2026-12-07",
        "parts": [PART, {**PART, "title": "Second"}, {**PART, "title": "Third"}],
        "fact": None,
        "action": "Try it.",
        "questions": [Q],
        **kw,
    }


class FakeCloud:
    def __init__(self, items, page=2):
        self.items, self.page, self.calls = items, page, []

    def get(self, path):
        self.calls.append(path)
        since = int(path.split("since=")[1].split("&")[0])
        rows = [dict(it, seq=i + 1) for i, it in enumerate(self.items) if i + 1 > since][: self.page + 1]
        page = rows[: self.page]
        return {
            "items": [{k: v for k, v in r.items() if k != "seq"} for r in page],
            "cursor": page[-1]["seq"] if page else since,
            "more": len(rows) > self.page,
        }


def test_pull_downloads_pages_stores_slides_and_quiz_and_remembers_the_cursor():
    c = mem()
    cl = FakeCloud([item(i) for i in range(1, 6)])
    st = library.pull(c, cl, AREAS, NOW)
    assert st["new"] == 5 and st["pages"] == 3
    assert c.execute("SELECT COUNT(*) FROM item WHERE type='digest'").fetchone()[0] == 5
    assert [r[0] for r in c.execute("SELECT type FROM item_slide WHERE item_id=1 ORDER BY idx")] == [
        "text",
        "text",
        "text",
        "do",
        "quiz",
    ]
    assert c.execute("SELECT COUNT(*) FROM quiz_question WHERE status='active'").fetchone()[0] == 5
    assert c.execute("SELECT area FROM item WHERE id=1").fetchone()[0] == "dsa"
    cl.calls.clear()
    st2 = library.pull(c, cl, AREAS, NOW)  # nothing new: asks from the saved cursor, stores nothing
    assert st2["new"] == 0 and "since=5" in cl.calls[0]


def test_known_urls_and_bad_shapes_are_not_stored_twice_or_at_all():
    c = mem()
    bad = [item(1, parts=[]), item(2, url="javascript:alert(1)"), item(3, publisher=" "), {"nonsense": True}, item(4)]
    st = library.pull(c, FakeCloud(bad, page=10), AREAS, NOW)
    assert st["new"] == 1 and st["skipped"] == 4
    c.execute("UPDATE sync_cursor SET cursor=0")
    assert library.pull(c, FakeCloud([item(4)], page=10), AREAS, NOW)["known"] == 1


def test_cloud_client_rules_and_errors_never_leak_the_token(monkeypatch):
    with pytest.raises(ccloud.CloudError):
        ccloud.Cloud("http://evil.example", "tok")  # plain http is only for localhost
    with pytest.raises(ccloud.CloudError):
        ccloud.Cloud("https://w.example", "")
    ccloud.Cloud("http://127.0.0.1:8787", "tok")

    class R:
        def __init__(s, b):
            s.b = b

        def read(s, n=-1):
            return s.b

        def __enter__(s):
            return s

        def __exit__(s, *a):
            return False

    seen = []
    ok = ccloud.Cloud(
        "https://w.example", "SECRET-TOKEN", lambda req, t: (seen.append(req.headers), R(b'{"items": []}'))[1]
    )
    assert ok.get("/v1/library/approved") == {"items": []} and seen[0]["Authorization"] == "Bearer SECRET-TOKEN"

    def boom(req, t):
        raise urllib.error.HTTPError(req.full_url, 401, "bad SECRET-TOKEN", {}, None)

    with pytest.raises(ccloud.CloudError) as e:
        ccloud.Cloud("https://w.example", "SECRET-TOKEN", boom).get("/x")
    assert str(e.value) == "http_401" and "SECRET" not in repr(e.value)
    with pytest.raises(ccloud.CloudError, match="bad_json"):
        ccloud.Cloud("https://w.example", "t", lambda req, t: R(b"[1]")).get("/x")


def test_token_comes_from_the_environment_then_the_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("NEEDFUL_CLOUD_TOKEN", raising=False)
    assert ccloud.token(tmp_path) == ""
    (tmp_path / ".env").write_text('OTHER=1\nNEEDFUL_CLOUD_TOKEN="from-file"\n')
    assert ccloud.token(tmp_path) == "from-file"
    monkeypatch.setenv("NEEDFUL_CLOUD_TOKEN", "from-env")
    assert ccloud.token(tmp_path) == "from-env"


def test_job_is_quiet_without_a_url_or_token_and_downloads_when_ready(tmp_path, monkeypatch):
    monkeypatch.delenv("NEEDFUL_CLOUD_TOKEN", raising=False)
    c = mem()
    base = {"conn": c, "areas": AREAS, "now": NOW, "root": tmp_path}
    registry._library_pull({**base, "cfg": {"cloud": {"url": None}}})
    registry._library_pull({**base, "cfg": {"cloud": {"url": "https://w.example"}}})  # no token: nothing happens
    assert c.execute("SELECT COUNT(*) FROM item").fetchone()[0] == 0
    (tmp_path / ".env").write_text("NEEDFUL_CLOUD_TOKEN=t\n")
    registry._library_pull({**base, "cfg": {"cloud": {"url": "https://w.example"}}, "cloud": FakeCloud([item(1)])})
    assert c.execute("SELECT COUNT(*) FROM item").fetchone()[0] == 1


def test_status_row_for_the_library(tmp_path, monkeypatch):
    from needful import config, status

    monkeypatch.delenv("NEEDFUL_CLOUD_TOKEN", raising=False)
    s = config.load()
    s.root = tmp_path
    c = mem()
    assert "needs cloud.url" in status._library(s, c)[0][2] and "NEEDFUL_CLOUD_TOKEN" in status._library(s, c)[0][2]
    (tmp_path / ".env").write_text("NEEDFUL_CLOUD_TOKEN=SECRET-VALUE\n")
    s.cfg["cloud"] = {"url": "http://evil.example"}
    assert status._library(s, c)[0][0] == "FAIL"
    s.cfg["cloud"] = {"url": "https://w.example"}
    library.pull(c, FakeCloud([item(1)]), AREAS, NOW)
    row = status._library(s, c)[0]
    assert row[2].startswith("1 digest item(s) on this laptop, last download 2026-12-08 12:00") and "SECRET" not in str(
        row
    )


def test_a_recreated_cloud_library_restarts_the_cursor_instead_of_skipping_new_items():
    c = mem()
    cl = FakeCloud([item(i) for i in range(1, 4)])
    orig = cl.get
    cl.get = lambda p: {**orig(p), "epoch": 111}
    assert library.pull(c, cl, AREAS, NOW)["new"] == 3
    assert library.pull(c, cl, AREAS, NOW)["new"] == 0  # same epoch: normal
    fresh = FakeCloud(
        [item(i) for i in range(10, 12)], page=5
    )  # cloud wiped and recreated: numbering restarts at 1, new epoch
    o2 = fresh.get
    fresh.get = lambda p: {**o2(p), "epoch": 222}
    st = library.pull(c, fresh, AREAS, NOW)
    assert st["restarted"] == 1 and st["new"] == 2  # without the epoch these two would be skipped (cursor 3 > seq 1, 2)


def test_claims_from_the_cloud_are_stored_unchecked_and_junk_is_ignored():
    c = mem()
    claims = [
        {"text": "Latency fell 40 percent", "figure": "40", "cited_url": "https://source.example/r"},
        {"text": "x", "figure": "9", "cited_url": "http://insecure.example"},
        "junk",
        {"text": 5},
    ]
    library.pull(c, FakeCloud([item(1, claims=claims, signals={"v": 2, "rules": 1})], page=5), AREAS, NOW)
    rows = [tuple(r) for r in c.execute("SELECT idx, figure, cited_url, status FROM item_claim ORDER BY idx")]
    assert rows == [(0, "40", "https://source.example/r", "unchecked"), (1, "9", None, "unchecked")]


def test_purge_removes_an_item_and_everything_that_points_at_it_and_nothing_else():
    from needful.content import purge

    c = mem()
    library.pull(c, FakeCloud([item(1), item(2)], page=5), AREAS, NOW)
    ids = purge.library_item_ids(c)
    keep, gone = ids[0], ids[1]
    for i in ids:
        c.execute("INSERT INTO pick(date,item_id,area,slot) VALUES ('2026-12-08',?,'dsa',1)", (i,))
        pid = c.execute("SELECT id FROM pick WHERE item_id=?", (i,)).fetchone()[0]
        qid = c.execute("SELECT id FROM quiz_question WHERE item_id=?", (i,)).fetchone()[0]
        c.execute("INSERT INTO quiz_answer(question_id,pick_id,chosen,correct,at) VALUES (?,?,1,1,'t')", (qid, pid))
        c.execute("INSERT INTO learn_state(pick_id,state,at) VALUES (?,'done','t')", (pid,))
        c.execute("INSERT INTO item_claim(item_id,idx,claim,figure) VALUES (?,0,'c','1')", (i,))
    c.execute("INSERT INTO item_trust(item_id,signals) VALUES (?,'{}')", (gone,))
    c.commit()
    counts = purge.remove_items(c, [gone])
    assert counts["item"] == 1 and counts["quiz_answer"] == 1 and counts["item_slide"] == 5
    for t in ("item_slide", "quiz_question", "pick", "item_claim", "item_digest"):
        assert c.execute(f"SELECT COUNT(*) FROM {t} WHERE item_id=?", (gone,)).fetchone()[0] == 0
        assert (
            c.execute(f"SELECT COUNT(*) FROM {t} WHERE item_id=?", (keep,)).fetchone()[0] > 0
        )  # the other item is untouched
    assert c.execute("SELECT COUNT(*) FROM quiz_answer").fetchone()[0] == 1
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []


def test_reset_script_needs_the_typed_word_backs_up_first_and_stops_if_the_cloud_step_fails(tmp_path):
    import importlib.util, sqlite3
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("reset_library", Path("scripts/reset_library.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    dbp = tmp_path / "data" / "needful.db"
    c = db.connect(dbp)
    db.migrate(c)
    library.pull(c, FakeCloud([item(1), item(2)], page=5), AREAS, NOW)
    c.commit()
    said, cloud_calls = [], []
    assert (
        mod.reset(c, dbp, tmp_path, NOW, confirm=lambda _: "delete", cloud=cloud_calls.append, say=said.append) is None
    )  # wrong word: nothing happens
    assert not cloud_calls and c.execute("SELECT COUNT(*) FROM item").fetchone()[0] == 2

    def boom(_root):
        raise SystemExit("cloud failed")

    with pytest.raises(SystemExit):
        mod.reset(c, dbp, tmp_path, NOW, confirm=lambda _: "DELETE", cloud=boom, say=said.append)
    assert c.execute("SELECT COUNT(*) FROM item").fetchone()[0] == 2  # cloud step failed first: laptop untouched
    counts = mod.reset(c, dbp, tmp_path, NOW, confirm=lambda _: "DELETE", cloud=cloud_calls.append, say=said.append)
    assert cloud_calls and counts["item"] == 2 and c.execute("SELECT COUNT(*) FROM item").fetchone()[0] == 0
    bk = list((tmp_path / "data" / "backups").glob("*.db"))
    assert (
        bk and sqlite3.connect(bk[0]).execute("SELECT COUNT(*) FROM item").fetchone()[0] == 2
    )  # the backup still holds them
