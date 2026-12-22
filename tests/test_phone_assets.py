"""The phone app reuses the laptop's Learn card drawing. Two copies exist (the Worker serves only cloud/app), so these tests keep them equal."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src/needful/api/web/static"


def test_phone_feed_renderer_is_a_byte_identical_copy_of_the_laptops():
    assert (ROOT / "cloud/app/lib/feed.js").read_bytes() == (STATIC / "feed.js").read_bytes(), "run: cp src/needful/api/web/static/feed.js cloud/app/lib/feed.js"


def test_phone_stylesheet_is_a_byte_identical_copy_of_the_laptops():
    assert (ROOT / "cloud/app/app.css").read_bytes() == (STATIC / "app.css").read_bytes(), "run: cp src/needful/api/web/static/app.css cloud/app/app.css"


def test_theme_switch_script_is_a_byte_identical_copy_and_has_no_network_or_inline_use():
    a = (ROOT / "cloud/app/theme.js").read_bytes()
    assert a == (STATIC / "theme.js").read_bytes(), "run: cp src/needful/api/web/static/theme.js cloud/app/theme.js"
    src = a.decode("utf-8")
    assert "fetch(" not in src and "XMLHttpRequest" not in src and "eval(" not in src   # a theme script only touches <html> and one button


def test_the_dark_palette_is_neutral_not_blue_and_both_dark_selectors_carry_the_same_values():
    import re
    css = (STATIC / "app.css").read_text(encoding="utf-8").split("/* ===== Styles")[0]   # the base palette; the optional Orange and Spider-Man styles come after it
    dark = [m.group(1) for m in re.finditer(r"--bg:(#[0-9a-f]{6}); --surface:(#[0-9a-f]{6})", css)]
    assert len(dark) == 3 and dark[1] == dark[2] == "#1a1b1a"   # light, then dark by attribute, then dark by system setting
    bg = re.search(r":root\[data-theme=dark\] \{\s*color-scheme: dark;\s*--bg:#([0-9a-f]{6})", css).group(1)   # read the real value, not a literal
    r, g, b = (int(bg[i:i + 2], 16) for i in (0, 2, 4))
    assert b - r <= 4   # warm/neutral charcoal: blue channel never leads (the old #0d1218 was 11 over red)
    assert css.count("--accent:#72c2b4") == 2
    blocks = re.findall(r"(--bg:#1a1b1a;.*?--shadow:[^;]+;)", css, re.S)   # the attribute block and the system-setting block must be the same list
    assert len(blocks) == 2 and re.sub(r"\s+", " ", blocks[0]) == re.sub(r"\s+", " ", blocks[1])


def test_the_renderer_never_talks_to_a_server_itself():
    js = (STATIC / "feed.js").read_text()
    assert "fetch(" not in js and "XMLHttpRequest" not in js


def test_spiderman_is_one_complete_style():
    import re
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    js = (STATIC / "theme.js").read_text(encoding="utf-8")
    assert "data-sv" not in css and "data-sv" not in js and "VARIANTS" not in js        # the four old looks are gone
    assert ":root[data-style=spidey] {" in css                                            # light
    assert ":root[data-style=spidey][data-theme=dark] {" in css                           # dark by the switch
    assert ":root[data-style=spidey]:not([data-theme=light]) {" in css                    # dark by the system setting
    for tok in ("--accent", "--on-accent", "--band", "--band-fg", "--edge", "--shadow-c"):
        assert css.count(tok + ":") >= 3                                                   # defined in all three palettes
    assert "prefers-reduced-motion: reduce" in css and 'data-motion=reduce][data-style=spidey]' in css   # every decorative animation can be stopped
    assert re.search(r"transition:\s*all", css) is None
