"""The phone app reuses the laptop's Learn card drawing. Two copies exist (the Worker serves only cloud/app), so these tests keep them equal."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src/needful/api/web/static"


def test_phone_feed_renderer_is_a_byte_identical_copy_of_the_laptops():
    assert (ROOT / "cloud/app/lib/feed.js").read_bytes() == (STATIC / "feed.js").read_bytes(), "run: cp src/needful/api/web/static/feed.js cloud/app/lib/feed.js"


def test_phone_stylesheet_is_a_byte_identical_copy_of_the_laptops():
    assert (ROOT / "cloud/app/app.css").read_bytes() == (STATIC / "app.css").read_bytes(), "run: cp src/needful/api/web/static/app.css cloud/app/app.css"


def test_the_renderer_never_talks_to_a_server_itself():
    js = (STATIC / "feed.js").read_text()
    assert "fetch(" not in js and "XMLHttpRequest" not in js
