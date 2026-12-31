from datetime import datetime

from needful.content import library, trust
from test_library import AREAS, FakeCloud, item, mem

TIERS = {
    "primary": ["rbi.org.in", "nature.com"],
    "established": ["bbc.co.uk", "thehindu.com"],
    "independent": ["jvns.ca"],
}
FULL = {"domain": "x", "sent": 4, "kept": 4, "dropped": 0, "dated": True, "reported": {"author": True, "cites": 5}}
NOW = datetime(2026, 12, 10, 12, 0)


def test_tier_comes_from_the_link_domain_and_matches_subdomains_and_www():
    assert trust.tier_of(trust.host_of("https://www.rbi.org.in/x"), TIERS) == "primary"
    assert trust.tier_of(trust.host_of("https://news.nature.com/a"), TIERS) == "primary"
    assert trust.tier_of(trust.host_of("https://evilrbi.org.in.example.com/a"), TIERS) == "unknown"
    assert trust.tier_of("notbbc.co.uk", TIERS) == "unknown"  # a suffix of the name is not a subdomain
    assert trust.tier_of("jvns.ca", None) == "unknown"


def test_labels_state_only_checked_facts_and_say_when_something_is_not_known():
    full = trust.labels("https://rbi.org.in/a", FULL, TIERS, 0)
    assert "institution, regulator or research body" in full[0] and "Every part of our summary passed" in full[1]
    assert "Dated." in full and "No other site in your library covered this story." in full
    part = trust.labels("https://random.example/a", {**FULL, "kept": 2, "dated": False}, TIERS, 2)
    assert "not on your lists or in the published rating sets" in part[0] and any(
        "2 of 4 summary parts failed" in x for x in part
    )
    assert "No publication date found." in part and "2 other sites in your library covered this story." in part
    old = trust.labels("https://thehindu.com/a", None, TIERS, 0)
    assert any("Stored before the checks were recorded" in x for x in old)
    assert trust.labels("https://thehindu.com/a", {"nonsense": 1}, TIERS, 0)  # junk signals never crash


def test_corroboration_counts_other_domains_in_the_same_days_only():
    c = mem()

    def add(i, title, domain, pub):
        c.execute("INSERT INTO source(name, kind) VALUES (?, 'library') ON CONFLICT(name) DO NOTHING", (domain,))
        c.execute(
            "INSERT INTO item(id, source_id, url, domain, title, published, fetched, status) VALUES (?, 1, ?, ?, ?, ?, '2026-12-10T10:00:00', 'new')",
            (i, f"https://{domain}/{i}", domain, title, pub),
        )

    add(1, "Reserve Bank holds repo rate steady amid inflation worries", "thehindu.com", "2026-12-09")
    add(
        2, "RBI holds repo rate steady as inflation worries linger", "bbc.co.uk", "2026-12-10"
    )  # same story, other site: counts
    add(
        3, "Reserve Bank holds repo rate steady amid inflation worries", "thehindu.com", "2026-12-09"
    )  # same domain: does not count
    add(
        4, "Reserve Bank holds repo rate steady amid inflation worries", "nature.com", "2026-11-20"
    )  # weeks away: does not count
    add(5, "Quantum computers reach a new milestone this week", "nature.com", "2026-12-09")  # other story
    assert trust.corroboration(c, 1) == 1
    assert trust.corroboration(c, 5) == 0


def test_pull_stores_the_cloud_signals_and_the_card_gets_labels_and_a_claims_summary():
    c = mem()
    it = item(
        1,
        signals={"v": 2, "domain": "blog.example", "sent": 3, "kept": 3, "dropped": 0, "dated": True},
        claims=[{"text": "Latency fell by 40 percent", "figure": "40", "cited_url": None}],
    )
    library.pull(c, FakeCloud([it, item(2)], page=10), AREAS, NOW)
    r = trust.for_item(c, 1, "https://blog.example/1", {"independent": ["blog.example"]})
    assert (
        "an independent writer" in r["labels"][0]
        and r["claims"]["claims"][0]["status"] == "unchecked"
        and r["claims"]["good"] == 0
    )
    old = trust.for_item(c, 2, "https://blog.example/2", {"independent": ["blog.example"]})
    assert any("Stored before" in x for x in old["labels"]) and old["claims"]["claims"] == []
    c.execute("INSERT OR REPLACE INTO item_trust(item_id, signals) VALUES (2, 'not json')")
    assert trust.for_item(c, 2, "https://blog.example/2", None)["labels"]  # damaged signals never crash a card


def test_published_domain_ratings_are_loaded_looked_up_through_parents_and_banded():
    assert trust.rating_of("npr.org") > 0.8 and trust.rating_of("www.npr.org") == trust.rating_of("npr.org")
    assert (
        trust.rating_of("news.bbc.co.uk") == trust.rating_of("bbc.co.uk") and trust.rating_of("bbc.co.uk") is not None
    )
    assert trust.rating_of("jvns.ca") is None and trust.rating_of("co.uk") is None and trust.rating_of("") is None
    assert all(_ok for _ok in (0 <= v <= 1 for v in trust._ratings().values())) and len(trust._ratings()) > 11000
    assert "rfi.fr/en" not in trust._ratings()  # a malformed row is skipped
    assert (trust.rating_band(0.9), trust.rating_band(0.5), trust.rating_band(0.1)) == ("high", "mixed", "low")


def test_labels_show_the_site_rating_beside_your_own_tier_and_never_call_it_article_truth():
    out = trust.labels("https://www.npr.org/a", FULL, {"established": ["npr.org"]}, 0)
    assert (
        out[0].startswith("Site rating: high")
        and "rates the site, not this article" in out[0]
        and "established outlet" in out[1]
    )
    only_rating = trust.labels("https://www.sciencedaily.com/a", FULL, None, 0)
    assert only_rating[0].startswith("Site rating") and not any(x.startswith("Source:") for x in only_rating)
