"""RSS 2.0 and Atom parsing with the standard library only. Untrusted input: entity declarations are refused, all HTML is
stripped to plain text, only http(s) links are kept, and every text field is cut to a fixed length."""

import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit

SUMMARY_MAX = 500
TITLE_MAX = 200


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def plain(html: str | None, limit: int) -> str:
    if not html:
        return ""
    p = _Text()
    try:
        p.feed(html)
        p.close()
    except Exception:
        return ""
    t = re.sub(r"\s+", " ", " ".join(p.parts)).strip()
    if len(t) <= limit:
        return t
    cut = t[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:.") + "..."


def safe_url(u: str | None) -> str | None:
    u = (u or "").strip()
    p = urlsplit(u)
    return u if p.scheme in ("http", "https") and p.hostname and len(u) <= 2000 else None


def _date(s: str | None) -> str | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo:
        d = d.astimezone(timezone.utc)
    return d.date().isoformat()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, name):
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def parse(body: bytes) -> list[dict]:
    """-> [{title, url, published, summary}]; [] when the body is not a feed or looks hostile."""
    if not body or b"<!ENTITY" in body or b"<!entity" in body:
        return []
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    out = []
    items = [e for e in root.iter() if _local(e.tag) in ("item", "entry")]
    for e in items[:200]:
        title = plain((_child(e, "title").text if _child(e, "title") is not None else ""), TITLE_MAX)
        link = None
        for c in e:
            if _local(c.tag) == "link":
                href = c.get("href") or (c.text or "")
                if c.get("rel") in (None, "alternate") and safe_url(href):
                    link = safe_url(href)
                    break
        summ_el = (
            _child(e, "description")
            if _child(e, "description") is not None
            else (_child(e, "summary") if _child(e, "summary") is not None else _child(e, "content"))
        )
        date_el = next(
            (_child(e, n) for n in ("pubDate", "published", "updated", "date") if _child(e, n) is not None), None
        )
        if title and link:
            out.append(
                {
                    "title": title,
                    "url": link,
                    "published": _date(date_el.text if date_el is not None else None),
                    "summary": plain(summ_el.text if summ_el is not None else "", SUMMARY_MAX),
                }
            )
    return out
