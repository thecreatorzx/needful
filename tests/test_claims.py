import socket
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

import pytest

from needful.content import claims, library
from test_library import AREAS, FakeCloud, item, mem

NOW = datetime(2026, 12, 11, 12, 0)
BODY = (
    "<p>The Reserve Bank said the repo rate stays at 6.5% this quarter, as inflation worries linger across the country. </p>"
    * 6
)
PAGE = f"<html><body><article>{BODY}</article></body></html>"
ART = "https://blog.example/1"


def article(*links):
    return "<html><body><p>Story.</p>" + "".join(f'<a href="{u}">link</a>' for u in links) + "</body></html>"


class FakeFetcher:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get(self, url):
        self.calls.append(url)
        v = self.pages.get(url)
        final = v[0] if isinstance(v, tuple) else url
        body = v[1] if isinstance(v, tuple) else v
        return {
            "ok": body is not None,
            "body": (body or "").encode(),
            "reason": "" if body else "http_404",
            "final_url": final,
        }


def add(c, claim_list, n=1, **kw):
    library.pull(c, FakeCloud([item(n, claims=claim_list, **kw)], page=5), AREAS, NOW)
    return c.execute("SELECT id FROM item ORDER BY id DESC").fetchone()[0]


def status(c, i=0):
    return c.execute("SELECT status, evidence, tries FROM item_claim WHERE idx=?", (i,)).fetchone()


CL = {"text": "Repo rate held at 6.5% this quarter", "figure": "6.5%", "cited_url": "https://rbi.example/p"}


def test_found_needs_the_whole_figure_and_two_whole_claim_words_nearby():
    t = (
        "The bank kept the repo rate at 6.5% on Friday. "
        + "Weather was mild and the market was calm that week. " * 12
        + "Elsewhere, 4 people attended."
    )
    assert claims.found(t, "6.5%", "Repo rate held at 6.5% this quarter")
    assert not claims.found(
        t, "4", "Repo rate held at 6.5% this quarter"
    )  # a bare 4 elsewhere on the page proves nothing
    assert not claims.found("rate was 4.5 percent here", "4", "The rate was 4 percent here")  # 4 inside 4.5 is not 4
    assert not claims.found("the figure 5% inside 6.5% today", "5%", "Repo rate held at 5% this quarter")
    assert claims.found("revenue was 1,200,000 dollars in the period", "1200000", "revenue reached 1,200,000 dollars")
    assert not claims.found(
        "corporate profits hit 9% in the quarter", "9%", "The rate hit 9% quarterly"
    )  # "rate" is not inside "corporate"
    assert not claims.found(
        "it was 9% in 2024 overall", "9%", "It was 9%"
    )  # fewer than two usable words: never confirmed


def test_a_confirmed_claim_needs_the_link_on_the_article_the_cited_page_and_the_figure():
    c = mem()
    add(
        c,
        [
            CL,
            {"text": "Repo rate was cut to 4% this quarter", "figure": "4%", "cited_url": "https://rbi.example/p"},
            {"text": "Inflation reached 9% this year", "figure": "9%", "cited_url": "https://gone.example/x"},
        ],
    )
    f = FakeFetcher(
        {ART: article("https://rbi.example/p?utm_source=x", "https://gone.example/x"), "https://rbi.example/p": PAGE}
    )
    claims.run(c, f, NOW)
    assert [r[0] for r in c.execute("SELECT status FROM item_claim ORDER BY idx")] == [
        "confirmed",
        "not_found",
        "unreachable",
    ]
    assert f.calls.count(ART) == 1 and f.calls.count("https://rbi.example/p") == 1  # each page read once
    s = claims.summary(c, 1)
    assert (s["good"], s["bad"]) == (1, 1) and "pct" not in s


def test_a_link_the_article_does_not_contain_is_never_confirmed():
    c = mem()
    add(c, [CL])
    f = FakeFetcher({ART: article("https://other.example/zzz"), "https://rbi.example/p": PAGE})
    claims.run(c, f, NOW)
    assert status(c)["status"] == "link_not_on_page" and "https://rbi.example/p" not in f.calls
    assert claims.summary(c, 1)["good"] == 0


def test_own_site_links_subdomains_archives_and_redirects_back_do_not_count():
    c = mem()
    add(
        c,
        [
            {**CL, "cited_url": "https://amp.blog.example/the-same"},
            {
                **CL,
                "figure": "7%",
                "text": "Repo rate held at 7% this quarter",
                "cited_url": "https://web.archive.org/web/1/https://blog.example/1",
            },
            {**CL, "figure": "8%", "text": "Repo rate held at 8% this quarter", "cited_url": "https://short.example/x"},
        ],
    )
    f = FakeFetcher(
        {ART: article("https://short.example/x"), "https://short.example/x": ("https://www.blog.example/1", PAGE)}
    )
    claims.run(c, f, NOW)
    s = [r[0] for r in c.execute("SELECT status FROM item_claim ORDER BY idx")]
    assert s == [
        "unchecked",
        "unchecked",
        "link_not_on_page",
    ]  # the first two never fetched, the third was a redirect home
    assert claims.registrable("m.news.bbc.co.uk") == "bbc.co.uk" and claims.registrable("edition.cnn.com") == "cnn.com"


def test_unreachable_pages_are_retried_a_limited_number_of_times():
    c = mem()
    add(c, [{**CL, "cited_url": "https://gone.example/x"}])
    f = FakeFetcher({ART: article("https://gone.example/x")})
    claims.run(c, f, NOW)
    assert status(c)["status"] == "unreachable" and status(c)["tries"] == 1
    claims.run(c, f, NOW + timedelta(hours=1))  # too soon
    assert status(c)["tries"] == 1
    for h in (13, 26, 39):
        claims.run(c, f, NOW + timedelta(hours=h))
    assert status(c)["tries"] == 3


def test_without_a_contact_nothing_is_fetched_and_a_cited_claim_waits():
    c = mem()
    add(c, [CL])
    claims.run(c, None, NOW)
    assert status(c)["status"] == "unchecked"


def test_a_figure_on_the_page_but_not_next_to_the_claim_is_inconclusive_and_not_counted():
    c = mem()
    add(
        c,
        [
            {
                "text": "Hospital admissions rose to 6.5% this winter",
                "figure": "6.5%",
                "cited_url": "https://rbi.example/p",
            }
        ],
    )
    page = (
        "<html><article>"
        + "<p>The weather stayed dry and the roads were quiet all week long. </p>" * 12
        + "<p>Separately, the central bank said the policy rate remained at 6.5% for the quarter, officials added.</p></article></html>"
    )
    claims.run(c, FakeFetcher({ART: article("https://rbi.example/p"), "https://rbi.example/p": page}), NOW)
    assert status(c)["status"] == "inconclusive"
    s = claims.summary(c, 1)
    assert (s["good"], s["bad"]) == (0, 0)


def test_figures_in_tables_and_long_pages_are_found():
    c = mem()
    add(c, [CL])
    table = (
        "<html><body>"
        + "<p>Introductory text that fills the page well beyond the old size cut. </p>" * 400
        + "<table><tr><td>Repo rate held</td><td>6.5%</td><td>this quarter</td></tr></table></body></html>"
    )
    claims.run(c, FakeFetcher({ART: article("https://rbi.example/p"), "https://rbi.example/p": table}), NOW)
    assert status(c)["status"] == "confirmed"


def test_another_outlets_digest_is_noted_but_never_counted_and_must_be_the_same_story():
    c = mem()
    mine = item(
        1, title="Reserve Bank holds repo rate steady amid inflation worries", claims=[{**CL, "cited_url": None}]
    )
    same = item(
        2,
        url="https://other.example/2",
        title="Reserve Bank holds repo rate steady as inflation worries linger",
        published="2026-12-07",
        parts=[{"title": "Rates", "body": "The central bank held the repo rate at 6.5% this quarter, officials said."}]
        * 3,
    )
    unrelated = item(
        3,
        url="https://third.example/3",
        title="Gardening tips for a dry winter season",
        published="2026-12-07",
        parts=[{"title": "Rates", "body": "Repo rate held at 6.5% this quarter, says a gardener."}] * 3,
    )
    library.pull(c, FakeCloud([mine, unrelated, same], page=5), AREAS, NOW)
    claims.run(c, None, NOW)
    r = status(c)
    assert r["status"] == "also_reported" and r["evidence"] == "other.example"
    s = claims.summary(c, 1)
    assert (s["good"], s["bad"]) == (0, 0)  # a digest is the routine's own wording: it earns nothing


def test_cross_check_reads_non_ascii_characters_in_stored_slides():
    c = mem()
    mine = item(
        1,
        title="Fund raises rupees five hundred crore for growth",
        claims=[{"text": "The fund raised ₹500 crore this year", "figure": "₹500 crore", "cited_url": None}],
    )
    other = item(
        2,
        url="https://other.example/2",
        title="Fund raises rupees five hundred crore for growth plans",
        published="2026-12-07",
        parts=[{"title": "Funding", "body": "The fund raised ₹500 crore this year, according to its filing."}] * 3,
    )
    library.pull(c, FakeCloud([mine, other], page=5), AREAS, NOW)
    claims.run(c, None, NOW)
    assert status(c)["status"] == "also_reported"


def test_no_write_is_left_open_while_a_page_is_being_fetched():
    c = mem()
    add(
        c,
        [
            {
                "text": f"Rate {n} held at {n}.5% this quarter",
                "figure": f"{n}.5%",
                "cited_url": f"https://s{n}.example/p",
            }
            for n in range(1, 4)
        ],
    )
    seen = []

    class Probe(FakeFetcher):
        def get(self, url):
            seen.append(c.in_transaction)
            return super().get(url)

    claims.run(c, Probe({ART: article("https://s1.example/p", "https://s2.example/p", "https://s3.example/p")}), NOW)
    assert seen and not any(seen)


def test_the_cap_per_run_limits_how_many_pages_are_fetched():
    c = mem()
    add(
        c,
        [
            {
                "text": f"Rate {n} held at {n}.5% this quarter",
                "figure": f"{n}.5%",
                "cited_url": f"https://s{n}.example/p",
            }
            for n in range(1, 4)
        ],
    )
    f = FakeFetcher({ART: article("https://s1.example/p", "https://s2.example/p", "https://s3.example/p")})
    claims.run(c, f, NOW, max_fetch=2)
    assert len(f.calls) == 2


def test_only_public_https_addresses_are_allowed_including_after_a_redirect():
    pub = lambda h, p, **k: [(0, 0, 0, "", ("93.184.216.34", 443))]
    priv = lambda h, p, **k: [(0, 0, 0, "", ("192.168.1.5", 443))]
    mixed = lambda h, p, **k: [(0, 0, 0, "", ("93.184.216.34", 443)), (0, 0, 0, "", ("10.0.0.1", 443))]
    assert claims.public_https("https://example.com/a", pub)
    assert not claims.public_https("http://example.com/a", pub)
    assert not claims.public_https("https://example.com/a", priv)
    assert not claims.public_https("https://example.com/a", mixed)
    assert not claims.public_https("https://user:pw@example.com/a", pub)
    assert not claims.public_https("https://example.com:8443/a", pub)
    assert not claims.public_https("https://127.0.0.1/a", lambda *a, **k: [(0, 0, 0, "", ("127.0.0.1", 443))])
    assert not claims.public_https("https://[::1]/a", lambda *a, **k: [(0, 0, 0, "", ("::1", 443))])
    assert not claims.public_https(
        "https://nonexistent.invalid/a", lambda *a, **k: (_ for _ in ()).throw(socket.gaierror())
    )
    op = claims.guarded_opener(priv)
    with pytest.raises(urllib.error.URLError):
        op(urllib.request.Request("https://intranet.example/x"), 5)
    with pytest.raises(urllib.error.URLError):
        claims._Guard(priv).redirect_request(
            urllib.request.Request("https://example.com/a"), None, 302, "Found", {}, "https://intranet.example/secret"
        )


def test_learn_posts_carry_what_the_card_script_reads():
    from needful.content import learn

    c = mem()
    i = add(c, [CL])
    claims.run(c, FakeFetcher({ART: article("https://rbi.example/p"), "https://rbi.example/p": PAGE}), NOW)
    c.execute("INSERT INTO pick(date,item_id,area,slot) VALUES (?,?,?,1)", (date(2026, 12, 11).isoformat(), i, "dsa"))
    c.commit()
    t = learn.posts(c, date(2026, 12, 11))[0]["trust"]
    assert set(t) == {"labels", "claims"} and set(t["claims"]) == {"claims", "good", "bad"}
    assert (
        t["claims"]["claims"][0]["status"] == "confirmed"
        and t["claims"]["good"] == 1
        and isinstance(t["labels"][0], str)
    )


def test_duplicate_figures_are_stored_once_and_at_most_three_claims():
    c = mem()
    add(
        c,
        [
            {**CL, "text": "Rate A at 6.5% now"},
            {**CL, "text": "Rate B at 6.5% now"},
            {**CL, "figure": "7%", "text": "Other 7% thing here"},
            {**CL, "figure": "8%", "text": "Another 8% thing here"},
            {**CL, "figure": "9%", "text": "Fourth 9% thing here"},
        ],
    )
    assert [r[0] for r in c.execute("SELECT figure FROM item_claim ORDER BY idx")] == [
        "6.5%",
        "7%",
    ]  # first three entries; one was a repeat


def test_the_connection_goes_to_the_address_that_was_checked_not_to_a_second_lookup(monkeypatch):
    lookups, connected = [], []
    answers = iter(
        [[(0, 0, 0, "", ("93.184.216.34", 443))], [(0, 0, 0, "", ("10.0.0.7", 443))]]
    )  # a hostile name server: public, then private

    def resolve(host, port, **k):
        lookups.append(host)
        return next(answers)

    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda addr, *a, **k: connected.append(addr) or (_ for _ in ()).throw(OSError("stop here")),
    )
    pinned = claims._Pinned(resolve)
    conn = pinned.conn("evil.example", timeout=5)
    with pytest.raises(OSError):
        conn.connect()
    assert lookups == ["evil.example"] and connected == [
        ("93.184.216.34", 443)
    ]  # one lookup, connected to its public answer
    conn2 = pinned.conn("evil.example", timeout=5)
    with pytest.raises(urllib.error.URLError):  # the next answer is private: refused outright
        conn2.connect()
    assert len(connected) == 1


def test_label_model_is_optional_and_the_cpu_probe_never_raises():
    from needful import config
    from needful.jobs import system

    assert config.load().cfg["ollama"]["label_model"] is None
    assert system.cpu_percent(sample_seconds=0, times=lambda: None) is None
    seq = iter([(100, 1000), (150, 2000)])
    assert (
        system.cpu_percent(sample_seconds=0, times=lambda: next(seq), sleep=lambda s: None) == 95
    )  # 50 idle ticks of 1000
    with system.background_priority():
        pass


# ---- backfill: claims stored without a link get one from the article's own paragraph ----
BCL = {"text": "The repo rate stays at 6.5% this quarter amid inflation worries", "figure": "6.5%", "cited_url": None}


def para(inner):
    return f"<html><body><p>Intro words.</p><p>{inner}</p></body></html>"


def test_backfill_takes_the_single_outside_link_in_the_paragraph_that_holds_the_figure_then_the_normal_check_confirms():
    c = mem()
    iid = add(c, [BCL])
    html = para(
        'According to <a href="https://stats.example/report?utm_source=x">the RBI report</a>, the repo rate stays at 6.5% this quarter amid inflation worries.'
    )
    f = FakeFetcher({ART: html, "https://stats.example/report?utm_source=x": PAGE})
    st = claims.backfill_links(c, f, NOW)
    assert st == {"items": 1, "linked": 1, "claims": 1}
    assert c.execute("SELECT cited_url FROM item_claim").fetchone()[0].startswith("https://stats.example/report")
    claims.run(c, f, NOW)
    assert status(c)["status"] == "confirmed"
    # one try per article: a second pass does not fetch the article again
    f2 = FakeFetcher({})
    claims.backfill_links(c, f2, NOW)
    assert f2.calls == [] and iid


def test_backfill_is_strict_two_outside_links_the_own_site_or_a_different_paragraph_give_no_link():
    c = mem()
    add(c, [BCL])
    two = para(
        'The repo rate stays at 6.5% this quarter amid inflation worries (<a href="https://a.example/x">a</a>, <a href="https://b.example/y">b</a>).'
    )
    own = para(
        'The repo rate stays at 6.5% this quarter amid inflation worries, <a href="https://blog.example/other">earlier post</a>.'
    )
    elsewhere = '<p>The repo rate stays at 6.5% this quarter amid inflation worries.</p><p><a href="https://a.example/x">source</a></p>'
    for html in (two, own, elsewhere):
        c.execute("DELETE FROM app_kv WHERE name LIKE 'claimlink:%'")
        st = claims.backfill_links(c, FakeFetcher({ART: html}), NOW)
        assert st["claims"] == 0, html
    assert c.execute("SELECT cited_url FROM item_claim").fetchone()[0] is None


def test_backfill_leaves_an_unreachable_article_for_a_later_run_and_never_overwrites_a_link():
    c = mem()
    add(c, [BCL])
    assert claims.backfill_links(c, FakeFetcher({}), NOW)["items"] == 0
    assert (
        c.execute("SELECT COUNT(*) FROM app_kv WHERE name LIKE 'claimlink:%'").fetchone()[0] == 0
    )  # no marker: retried later
    c.execute("UPDATE item_claim SET cited_url='https://kept.example/p'")
    claims.backfill_links(
        c,
        FakeFetcher(
            {
                ART: para(
                    'The repo rate stays at 6.5% this quarter amid inflation worries <a href="https://a.example/x">s</a>.'
                )
            }
        ),
        NOW,
    )
    assert c.execute("SELECT cited_url FROM item_claim").fetchone()[0] == "https://kept.example/p"
    assert claims.backfill_links(c, None, NOW) == {"items": 0, "linked": 0, "claims": 0}
