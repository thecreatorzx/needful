"""Main text of an article page, standard library only. Untrusted input: scripts, styles, navigation and forms are
dropped, everything is plain text, and the result is capped. Good enough for blogs and news; a stronger extractor
(trafilatura) can replace `extract` later without touching the callers."""

import re
from html.parser import HTMLParser

MAX_CHARS = 12000
MIN_CHARS = 400
_DROP = {"script", "style", "nav", "footer", "header", "aside", "form", "noscript", "svg", "iframe", "button", "figure"}
_BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "blockquote", "pre"}


class _Main(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth_drop = 0
        self.in_article = 0
        self.saw_article = False
        self.blocks: list[tuple[bool, str]] = []  # (inside <article>/<main>, text)
        self._buf: list[str] = []
        self._cur = False

    def handle_starttag(self, tag, attrs):
        if tag in _DROP:
            self.depth_drop += 1
        if tag in ("article", "main"):
            self.in_article += 1
            self.saw_article = True
        if tag in _BLOCK:
            self._flush()
            self._cur = bool(self.in_article)

    def handle_endtag(self, tag):
        if tag in _DROP and self.depth_drop:
            self.depth_drop -= 1
        if tag in ("article", "main") and self.in_article:
            self.in_article -= 1
        if tag in _BLOCK:
            self._flush()

    def handle_data(self, data):
        if not self.depth_drop:
            self._buf.append(data)

    def _flush(self):
        t = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        self._buf = []
        if t:
            self.blocks.append((self._cur, t))


def extract(html: str) -> str:
    """-> the article text ('' when there is too little to be an article)."""
    p = _Main()
    try:
        p.feed(html[:2_000_000])
        p.close()
    except Exception:
        return ""
    p._flush()
    blocks = [t for inside, t in p.blocks if inside] if p.saw_article else [t for _, t in p.blocks]
    # keep sentence-like blocks (menus and captions are short and have no full stop)
    keep = [t for t in blocks if len(t) >= 60 or t.endswith((".", "!", "?", ":"))]
    text = "\n\n".join(keep)
    if len(text) < MIN_CHARS:
        return ""
    return text[:MAX_CHARS].rsplit(" ", 1)[0]
