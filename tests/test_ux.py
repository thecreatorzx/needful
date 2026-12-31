"""UI remodel guards (plan section 18): the pieces every page now relies on stay in the markup."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from needful import config
from needful.api.main import create_app

ROOT = Path(__file__).resolve().parents[1]


def make(tmp_path):
    s = config.load()
    s.root = tmp_path
    s.cfg["ollama"]["url"] = "http://127.0.0.1:9"
    app = create_app(s)
    return s, app, TestClient(app, base_url="http://127.0.0.1:8765")


def test_every_laptop_page_loads_the_theme_script_and_has_the_theme_button(tmp_path):
    s, app, c = make(tmp_path)
    for path in (
        "/",
        "/learn",
        "/journal",
        "/week",
        "/timeline",
        "/status",
        "/about",
        "/review",
        "/privacy",
        "/model",
        "/setup",
    ):
        html = c.get(path).text
        assert '<script src="/static/theme.js"></script>' in html and 'id="theme-btn"' in html, path
        assert html.index("/static/theme.js") < html.index("/static/app.css"), path  # set before the stylesheet paints


def test_journal_day_strip_shows_14_days_with_dots_only_where_an_entry_is_saved(tmp_path):
    s, app, c = make(tmp_path)
    html = c.get("/journal").text
    strip = re.search(r'<nav class="daystrip".*?</nav>', html, re.S).group(0)
    days = re.findall(r'<a href="/journal\?date=(\d{4}-\d{2}-\d{2})"', strip)
    assert len(days) == 14 and days == sorted(days)  # oldest first, ending on today
    assert (
        'aria-current="date"' in strip and "has an entry" not in strip
    )  # a fresh install has no entries: no dot, no claim
    app.state.conn.execute(
        "INSERT INTO journal(date,text,saved_at) VALUES (?,?,?)", (days[-1], "x", days[-1] + "T10:00:00")
    )
    app.state.conn.commit()
    strip = re.search(r'<nav class="daystrip".*?</nav>', c.get("/journal").text, re.S).group(0)
    assert strip.count(', has an entry"') == 1  # exactly today's chip says so (its accessible label)


def test_phone_shell_has_the_chip_the_theme_button_and_one_neutral_manifest_colour():
    html = (ROOT / "cloud/app/index.html").read_text(encoding="utf-8")
    assert 'id="chip"' in html and 'id="theme-btn"' in html and '<script src="/theme.js"></script>' in html
    assert "<style" not in html and " style=" not in html  # the phone CSP forbids inline style
    man = (ROOT / "cloud/app/manifest.webmanifest").read_text(encoding="utf-8")
    assert '"theme_color": "#f3f4f1"' in man and "#1d4ed8" not in man
    js = re.sub(r"\s+", " ", (ROOT / "cloud/app/app.js").read_text(encoding="utf-8"))
    assert '"review", "privacy", "model"' in js  # the report can count these pages


def test_laptop_status_leads_with_the_one_sentence_summary(tmp_path):
    s, app, c = make(tmp_path)
    html = c.get("/status").text
    assert '<p class="lead">' in html and html.index('class="lead"') < html.index(
        "Sync and check now"
    )  # the sentence comes before the buttons


def test_keyboard_focus_ring_stays_global_and_only_main_may_hide_it():
    css = (ROOT / "src/needful/api/web/static/app.css").read_text(encoding="utf-8")
    assert re.search(
        r"^:focus-visible \{ outline: 3px solid var\(--focus\)", css, re.M
    )  # chip, day strips, folds, theme button all rely on this
    hidden = re.findall(r"([^{}\n]+)\{[^{}]*outline:\s*none", css)
    assert [h.strip() for h in hidden] == [
        "main:focus"
    ]  # the focus-moved-here target of the router; nothing else loses its ring


def test_text_size_and_sidebar_contracts_between_theme_js_and_the_stylesheet():
    css = (ROOT / "src/needful/api/web/static/app.css").read_text(encoding="utf-8")
    js = (ROOT / "src/needful/api/web/static/theme.js").read_text(encoding="utf-8")
    for size in ("large", "larger"):
        assert (
            f"html[data-size={size}]" in css and f'"{size}"' in js
        )  # the script sets exactly what the stylesheet reads
    assert "@media (min-width: 1000px)" in css and "::view-transition-old(root)" in css
    assert "mountAppearance" in (ROOT / "cloud/app/app.js").read_text(encoding="utf-8")
    assert "mountAppearance" in (ROOT / "src/needful/api/web/templates/appearance.html").read_text(encoding="utf-8")


def test_week_template_draws_the_bars_before_the_table_fold_and_the_page_has_the_fold(tmp_path):
    tpl = (ROOT / "src/needful/api/web/templates/week.html").read_text(encoding="utf-8")
    assert (
        tpl.index('<ul class="bars"')
        < tpl.index('<details class="fold"><summary>Details</summary>')
        < tpl.index("<table")
    )  # always, not only when data exists
    s, app, c = make(tmp_path)
    assert '<details class="fold"><summary>Details</summary>' in c.get("/week").text


def test_laptop_day_strip_asks_before_throwing_away_typed_text_and_respects_the_analysis_lock():
    page = (ROOT / "src/needful/api/web/templates/journal.html").read_text(encoding="utf-8")
    block = page[page.index('querySelectorAll(".daystrip a")') :]
    block = block[: block.index("save.dataset.label")]
    assert (
        "save.dataset.busy" in block
        and "t.value !== firstText" in block
        and "window.confirm" in block
        and "preventDefault" in block
    )


def test_day_strip_links_carry_a_full_date_for_screen_readers(tmp_path):
    s, app, c = make(tmp_path)
    for path in ("/journal", "/timeline"):
        strip = re.search(r'<nav class="daystrip".*?</nav>', c.get(path).text, re.S).group(0)
        assert len(re.findall(r'aria-label="[A-Z][a-z]{2} \d{2} [A-Z][a-z]{2} \d{4}', strip)) == 14, path


def test_font_files_are_real_woff2_identical_on_phone_and_laptop_and_cached_by_both_service_workers():
    names = [f"nunito-latin-{w}-normal.woff2" for w in (400, 600, 700, 800)]
    css = (ROOT / "src/needful/api/web/static/app.css").read_text(encoding="utf-8")
    phone_sw = (ROOT / "cloud/app/sw.js").read_text(encoding="utf-8")
    laptop_sw = (ROOT / "src/needful/api/web/static/sw.js").read_text(encoding="utf-8")
    for n in names:
        a, b = (ROOT / "cloud/app/fonts" / n).read_bytes(), (ROOT / "src/needful/api/web/static/fonts" / n).read_bytes()
        assert a == b and a[:4] == b"wOF2" and 10_000 < len(a) < 40_000, n
        assert f'url("fonts/{n}")' in css and f"/fonts/{n}" in phone_sw and f"/static/fonts/{n}" in laptop_sw, n
    assert (ROOT / "cloud/app/fonts/OFL-LICENSE.txt").read_text(encoding="utf-8").count(
        "SIL Open Font License"
    ) >= 1  # the license travels with the font


def test_first_run_phone_has_no_tab_bar_rule_and_render_sets_the_class():
    css = (ROOT / "src/needful/api/web/static/app.css").read_text(encoding="utf-8")
    assert (
        "body.first-run .tabs > a, body.first-run .tabs .more { display: none; }" in css
    )  # links hide, the theme button stays
    assert 'classList.toggle("first-run", setup)' in (ROOT / "cloud/app/app.js").read_text(encoding="utf-8")


def test_setup_save_bar_is_sticky():
    assert 'class="actions sticky"' in (ROOT / "src/needful/api/web/templates/setup.html").read_text(encoding="utf-8")
    assert ".actions.sticky { position: sticky;" in (ROOT / "src/needful/api/web/static/app.css").read_text(
        encoding="utf-8"
    )


def test_static_files_are_always_revalidated_so_new_pages_never_meet_an_old_stylesheet(tmp_path):
    s, app, c = make(tmp_path)
    for path in ("/static/app.css", "/static/theme.js", "/static/feed.js"):
        r = c.get(path)
        assert r.status_code == 200 and r.headers.get("cache-control") == "no-cache", path


def test_appearance_is_reachable_from_the_more_menu_on_both_devices(tmp_path):
    s, app, c = make(tmp_path)
    assert 'href="/appearance" >App settings</a>' in c.get("/").text
    assert 'data-tab="appearance"' in (ROOT / "cloud/app/index.html").read_text(encoding="utf-8")
    assert "viewAppearance" in (ROOT / "cloud/app/app.js").read_text(encoding="utf-8")


def test_no_learn_card_is_locked_behind_another():
    for f in ("cloud/app/lib/feed.js", "cloud/app/app.css", "src/needful/api/web/static/app.css"):
        t = (ROOT / f).read_text(encoding="utf-8")
        assert "isLocked" not in t and ".post.locked" not in t and "lock-note" not in t, (
            f
        )  # every card opens whatever the others' state


def test_phone_switches_pages_from_a_cache_without_a_fade():
    js = (ROOT / "cloud/app/app.js").read_text(encoding="utf-8")
    assert "startViewTransition" not in js and "fadeNext" not in js  # a fade made every tab switch feel slow
    assert "function showCached()" in js and "pageCache" in js
    assert re.search(
        r"function renderPage\(\) \{[^}]*showCached\(\);\s*render\(\);\s*\}", js
    )  # the last-built page is shown at once, then refreshed
    assert "pageCache.size > 12" in js  # the cache stays small


def test_release_version_is_one_number_in_three_places_and_shown_and_logged(tmp_path):
    import needful

    pyproject = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
    phone = re.search(r'RELEASE = "([^"]+)"', (ROOT / "cloud/app/version.js").read_text(encoding="utf-8")).group(1)
    assert needful.__version__ == pyproject == phone and re.fullmatch(r"\d+\.\d+\.\d+", phone)
    js = (ROOT / "cloud/app/app.js").read_text(encoding="utf-8")
    assert '" shell=" + SHELL + " release=" + RELEASE' in js and "`Needful ${RELEASE} (build ${SHELL})`" in js
    s, app, c = make(tmp_path)
    assert f"Needful {needful.__version__}" in c.get("/status").text
    assert "release=" in (ROOT / "src/needful/api/main.py").read_text(encoding="utf-8")


def test_learn_on_the_phone_is_a_one_card_pager_with_no_page_scrolling(tmp_path):
    css = (ROOT / "src/needful/api/web/static/app.css").read_text(encoding="utf-8")
    block = css[css.index("/* ===== Learn pager (phone)") :]
    assert (
        ".pager {" in block and "touch-action: pan-x" in block and "overflow: hidden" in block
    )  # one fixed viewport; vertical swipes belong to the script
    assert (
        ".pager .track { height: 100%" in block
        and "body.on-learn { height: 100vh; height: 100svh; overflow: hidden" in block
    )  # cards are the viewport's own height: no unit guessing
    assert (
        "scroll-snap" not in block and "dvh" not in block and "position: sticky" not in block
    )  # no page-level snapping, no dynamic units, no sticky header
    js = (ROOT / "cloud/app/learnfeed.js").read_text(encoding="utf-8")
    assert (
        'track.dataset.view = "pager"' in js
        and 'el("div", "feedend")' in js
        and 'el("div", "feedbar")' in js
        and 'el("div", "pager")' in js
    )
    assert (
        "bindSwipeGuard" not in js
    )  # the script that forced the page back to a stop during momentum is gone from the phone
    assert 'class="feedend"' in (ROOT / "src/needful/api/web/templates/learn.html").read_text(encoding="utf-8")


def test_pager_never_scrolls_the_page_and_the_phone_does_not_redraw_cards_under_a_finger():
    pager = (ROOT / "cloud/app/lib/pager.js").read_text(encoding="utf-8")
    code = "\n".join(line.split("//")[0] for line in pager.splitlines())
    for banned in ("scrollTo(", "scrollIntoView", "scroll-behavior", "scrollBy("):
        assert banned not in code, banned  # a script scroll during a fling is what made the old feed flicker
    assert "setPointerCapture" in code and "busy:" in code and "inert" in code
    js = (ROOT / "cloud/app/learnfeed.js").read_text(encoding="utf-8")
    assert (
        "onGesture" in pager and "learn swipe" in js and "live.pager.destroy()" in js
    )  # every swipe is logged; the old pager's listener is removed
    assert (
        'el("div", "pager-nav")' in js and "Previous card" in js and "Next card" in js
    )  # the tap alternative to swiping stays
    assert (
        "live.pager.busy()" in js and "c.__sig !== sigOf(" in js
    )  # no change while swiping, and a card is rebuilt only when its own data changed
    assert "learn.mounted()) return learn.update()" in (ROOT / "cloud/app/app.js").read_text(
        encoding="utf-8"
    )  # the page itself is never built again while it is on screen
    for f in ("src/needful/api/web/static/feed.js", "cloud/app/lib/feed.js"):
        assert "export function bindSwipeGuard" in (ROOT / f).read_text(
            encoding="utf-8"
        )  # the laptop's narrow Learn view still uses it
    assert "bindSwipeGuard();" in (ROOT / "src/needful/api/web/static/feed-page.js").read_text(encoding="utf-8")


def test_swipe_navigation_is_passive_and_switchable():
    js = (ROOT / "cloud/app/lib/swipenav.js").read_text(encoding="utf-8")
    assert "preventDefault" not in js, "a page swipe must never block scrolling"
    assert js.count("passive: true") >= 4 and "enabled()" in js  # decided at touchend; the user can turn it off
    assert "input, textarea" in js and "dialog[open]" in js  # never inside a field or a sheet
    app = (ROOT / "cloud/app/app.js").read_text(encoding="utf-8")
    assert 'getOpt("swipe")' in app and "html[data-swipe], html[data-swipe] body { overscroll-behavior-x: none; }" in (
        ROOT / "cloud/app/app.css"
    ).read_text(encoding="utf-8")


def test_word_suggestions_stay_on_the_phone():
    app = (ROOT / "cloud/app/app.js").read_text(encoding="utf-8")
    assert app.count('"kv:predict"') >= 3  # read, write and clear: its own key in the phone store
    for name in ("sync.js", "outbox.js", "log.js"):
        assert "predict" not in (ROOT / "cloud/app" / name).read_text(encoding="utf-8"), (
            name
        )  # never queued, synced or logged
    bar = (ROOT / "cloud/app/lib/suggestbar.js").read_text(encoding="utf-8")
    assert (
        'addEventListener("pointerdown", (e) => e.preventDefault())' in bar
        and "setRangeText" in bar
        and "compositionend" in bar
    )
    assert "fetch(" not in bar and "fetch(" not in (ROOT / "cloud/app/lib/predict.js").read_text(encoding="utf-8")


def test_laptop_copies_and_features():
    for n in ("predict.js", "suggestbar.js", "theme.js"):
        a = ROOT / "cloud/app/lib" / n if n != "theme.js" else ROOT / "cloud/app/theme.js"
        assert a.read_bytes() == (ROOT / "src/needful/api/web/static" / n).read_bytes(), n
    for n in ("web.svg", "spidey-bust.svg", "spidey-eyes.svg"):
        assert (ROOT / "cloud/app/themes" / n).read_bytes() == (
            ROOT / "src/needful/api/web/static/themes" / n
        ).read_bytes(), n
    lp = (ROOT / "src/needful/api/web/static/laptop-predict.js").read_text(encoding="utf-8")
    assert 'e.key === "Tab"' in lp and "/journal/texts.json" in lp  # Tab accepts, texts come from this laptop only
    learn = (ROOT / "src/needful/api/web/templates/learn.html").read_text(encoding="utf-8")
    assert "Load more" not in learn and 'id="feedend"' in learn  # the laptop Learn page is endless too
    sw = (ROOT / "cloud/app/sw.js").read_text(encoding="utf-8")
    assert (
        all(f"/themes/{n}" in sw for n in ("web.svg", "spidey-bust.svg", "spidey-eyes.svg")) and "/lib/predict.js" in sw
    )
    assert not (ROOT / "cloud/app/themes/swish.wav").exists() and "swish" not in sw  # the sound is synthesised now


def test_media_routine_prompt_matches_the_server_and_keeps_the_token_safe():
    text = (ROOT / "docs/media-routine-prompt.txt").read_text(encoding="utf-8")
    assert (
        "/v1/media/submit" in text
        and "/v1/media/known" in text
        and "$LIBRARY_TOKEN" in text
        and "Do not print the token" in text
    )
    assert "untrusted DATA" in text and "On 401" in text
    ids = re.findall(r"^- .+ \| (\S+)$", text, re.M)
    assert len(ids) >= 5 and len(set(ids)) == len(ids) and all(re.fullmatch(r"UC[A-Za-z0-9_-]{22}", i) for i in ids)
    server = (ROOT / "cloud/media.js").read_text(encoding="utf-8")
    for word in (
        "title_only",
        "image_caption",
        "publisher_captions",
        "no_copyright_field",
        "nasa_images",
        "nasa_svs",
        "nasa_apod",
        "commons",
        "youtube",
    ):
        assert word in text and word in server, word
