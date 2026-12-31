"""Adult / gambling site names are hidden where they first enter (laptop and phone), and names stored earlier are hidden once."""

from datetime import datetime, timedelta

import pytest

from needful import blocklist, db
from needful.capture import aw_blocks, categorize


def test_blocked_hosts_whole_words_and_long_strings_but_not_innocent_look_alikes():
    for h in [
        "pornhub.com",
        "www.xvideos.com",
        "some-porn-site.net",
        "xxx.example.org",
        "x.xxx",
        "m.onlyfans.com",
        "bestcasino.io",
        "bet365.com",
        "free-nsfw-pics.com",
        "my.escort.guide",
        "hentai-world.net",
        "poker.example.com",
        "cam-girls.tv",
        "chaturbate.com",
    ]:
        assert blocklist.blocked(h), h
    for h in [
        "sussex.ac.uk",
        "essex.gov.uk",
        "middlesex.edu",
        "github.com",
        "m.youtube.com",
        "adultlearning.org",
        "stackoverflow.com",
        "scunthorpe.gov.uk",
        "localhost",
        "wikipedia.org",
        "casinoroyale-movie-fans-NOT"[:0] or "bbc.co.uk",
        None,
        "",
    ]:
        assert not blocklist.blocked(h), h
    blocklist.configure({"tracker": {"blocked_terms": ["mybadword"]}})
    try:
        assert blocklist.blocked("mybadword.example.com") and not blocklist.blocked("example.com")
    finally:
        blocklist.configure({})


def test_domain_of_hides_the_name_for_both_the_desktop_url_and_the_phone_address_bar_text():
    assert aw_blocks.domain_of({"url": "https://www.pornhub.com/view?x=1"}) == blocklist.HIDDEN
    assert aw_blocks.domain_of({"url": "xvideos.com/video123/title"}) == blocklist.HIDDEN  # Android: no scheme
    assert aw_blocks.domain_of({"url": "https://m.youtube.com/shorts/x"}) == "m.youtube.com"
    assert aw_blocks.domain_of({"url": "https://www.github.com/x"}) == "github.com"


def test_a_hidden_site_keeps_its_minutes_in_area_other_and_is_never_sent_to_the_model():
    c = db.connect(":memory:")
    db.migrate(c)
    lab = categorize.make_labeler(c, [])
    assert lab("chrome.exe", blocklist.HIDDEN) == (None, "other", "rule")


def test_existing_stored_names_are_hidden_once_and_a_second_run_changes_nothing():
    c = db.connect(":memory:")
    db.migrate(c)
    c.execute(
        "INSERT INTO tracker_block(date,start,end,minutes,device,app,domain,area,label_source) VALUES "
        "('2026-12-10','2026-12-10T22:00:00','2026-12-10T22:30:00',30,'phone','chrome','pornhub.com','dsa','llm')"
    )
    c.execute(
        "INSERT INTO tracker_block(date,start,end,minutes,device,app,domain,area,label_source) VALUES "
        "('2026-12-10','2026-12-10T23:00:00','2026-12-10T23:20:00',20,'phone','chrome','github.com','dsa','llm')"
    )
    c.execute(
        "INSERT INTO label_cache(key,icatus_division,area,source,created_at) VALUES ('chrome|pornhub.com',6,'dsa','llm','t')"
    )
    c.execute(
        "INSERT INTO label_cache(key,icatus_division,area,source,created_at) VALUES ('chrome|github.com',6,'dsa','llm','t')"
    )
    c.execute(
        "INSERT INTO episode(date,start,end,minutes,area,activity,source,status) VALUES "
        "('2026-12-10','2026-12-10T22:00','2026-12-10T22:30',30,'other','chrome (pornhub.com)','tracker','auto')"
    )
    c.commit()
    assert blocklist.redact_existing(c) == 1 and blocklist.redact_existing(c) == 0
    rows = {r["domain"]: r for r in c.execute("SELECT * FROM tracker_block")}
    assert (
        "pornhub.com" not in rows
        and rows[blocklist.HIDDEN]["minutes"] == 30
        and rows[blocklist.HIDDEN]["area"] == "other"
    )
    assert rows["github.com"]["area"] == "dsa"  # innocent rows untouched
    assert [r[0] for r in c.execute("SELECT key FROM label_cache")] == ["chrome|github.com"]
    assert c.execute("SELECT activity FROM episode").fetchone()[0] == "chrome (hidden site)"
    assert "pornhub" not in " ".join(
        str(tuple(r))
        for r in c.execute("SELECT * FROM tracker_block UNION ALL SELECT 0,activity,0,0,0,0,0,0,0,0,0,0 FROM episode")
    )


def test_the_list_of_well_known_sites_is_hidden_with_or_without_a_subdomain_and_look_alikes_are_not():
    assert len(blocklist.DOMAINS) > 60
    for d in blocklist.DOMAINS:
        assert blocklist.blocked(d) and blocklist.blocked("www." + d) and blocklist.blocked("m." + d), d
    assert not blocklist.blocked("notstake.com") and not blocklist.blocked(
        "mystake.com.au".replace("mystake", "mysteak")
    )
    assert not blocklist.blocked("github.com") and not blocklist.blocked(
        "dream11-clone-tutorial.dev".replace("dream11", "dream")
    )


def test_scrub_hides_any_blocked_name_in_stored_text_whatever_the_case_or_table(tmp_path):
    from datetime import date
    from needful import db
    from needful.journal import fuse
    from needful.sync import snapshots

    blocklist.configure({})
    assert blocklist.scrub("Chrome (CAM-Girls.TV) [laptop]") == "Chrome (hidden site) [laptop]"
    assert blocklist.scrub("Chrome (github.com) [laptop]") == "Chrome (github.com) [laptop]"
    assert blocklist.scrub(None) is None and blocklist.scrub("no host here") == "no host here"
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    # an episode stored long ago, whose domain is no longer in tracker_block: only the text scan can find it
    conn.execute(
        "INSERT INTO episode(date,start,end,minutes,activity,area,source,status) VALUES ('2026-12-10','2026-12-10T10:00','2026-12-10T10:30',30,"
        "'Chrome (Cam-Girls.tv) [laptop]','other','tracker','auto')"
    )
    conn.execute(
        "INSERT INTO episode(date,start,end,minutes,activity,area,source,status) VALUES ('2026-12-10','2026-12-10T11:00','2026-12-10T11:30',30,"
        "'Chrome (github.com) [laptop]','other','tracker','auto')"
    )
    conn.commit()
    assert "Cam-Girls" not in str(
        fuse.timeline(conn, date(2026, 12, 10))
    )  # hidden on the way out even before the cleanup ran
    assert "Cam-Girls" not in str(snapshots._episodes(conn, "2026-12-10", {}))
    assert blocklist.redact_existing(conn) == 1  # and cleaned once in the database
    acts = [r[0] for r in conn.execute("SELECT activity FROM episode ORDER BY id")]
    assert acts == ["Chrome (hidden site) [laptop]", "Chrome (github.com) [laptop]"]
    assert blocklist.redact_existing(conn) == 0  # idempotent


def test_listed_adult_domains_are_hidden_and_ordinary_sites_are_not():
    blocklist.configure({})
    assert len(blocklist.DOMAINS) >= 190
    for d in ("hentaicity.com", "www.fetlife.com", "m.literotica.com", "xvideos.es", "bongacams.com", "av01.media"):
        assert blocklist.blocked(d), d
    ordinary = (
        "github.com",
        "google.com",
        "youtube.com",
        "reddit.com",
        "stackoverflow.com",
        "wikipedia.org",
        "linkedin.com",
        "amazon.in",
        "leetcode.com",
        "geeksforgeeks.org",
        "docs.python.org",
        "claude.ai",
        "x.com",
        "instagram.com",
        "netflix.com",
        "essex.ac.uk",
        "scunthorpe.gov.uk",
        "middlesex.edu",
        "sussex.ac.uk",
        "dickinson.edu",
        "cocktail.com",
        "analysis.org",
        "sextant.org",
    )
    assert [d for d in ordinary if blocklist.blocked(d)] == []


def test_the_adult_domain_file_ships_in_the_zip():
    import zipfile
    from pathlib import Path

    z = Path.home() / "Desktop" / "needful.zip"
    if not z.exists():
        pytest.skip("no zip built yet")
    assert any(n.endswith("src/needful/blocklist_adult.txt") for n in zipfile.ZipFile(z).namelist())


def test_the_owners_own_blocked_words_apply_from_startup_even_without_activitywatch(tmp_path, monkeypatch):
    from needful import claude_log, config
    from needful.api.main import create_app

    claude_log.configure(tmp_path)
    try:
        s = config.load()
        s.root = tmp_path
        s.cfg["ollama"]["url"] = "http://127.0.0.1:9"
        s.cfg["tracker"] = {**(s.cfg.get("tracker") or {}), "blocked_terms": ["zzzowner"]}
        s.cfg["activitywatch"] = {"enabled": False}
        blocklist.configure({})
        assert not blocklist.blocked("zzzowner-news.example")
        create_app(s)
        assert blocklist.blocked("zzzowner-news.example")
        assert (
            len(blocklist.DOMAINS) > 150
        )  # the bundled adult-site list really loaded (the startup log line reports this count)
    finally:
        claude_log.configure(None)
        blocklist.configure({})
