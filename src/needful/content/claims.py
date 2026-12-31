"""Checks the claims stored with each Learn article, with no model and no quota.
A claim is a statement, the figure (number or date) it rests on, and the link the article itself gives as the source of that figure.
A claim counts only if ALL of this holds, so the routine cannot buy a good result by choosing links:
  1. the article page (fetched here) really contains a link to the cited page;
  2. the cited page is on a different site from the article, also after redirects (not an archive copy of the article either);
  3. the cited page contains the figure as a whole number or date, with at least two of the claim's own words within 250 characters.
Statuses: confirmed (all of that), not_found (page read, figure not next to the claim), inconclusive (figure there, claim words not
near: not counted), link_not_on_page (the routine named a link the article does not contain: not counted), also_reported (no usable
cited link; another outlet's digest in this library has the figure: NOT counted, a digest is the routine's own wording),
unreachable / unreadable (retried 3 times, 12 hours apart), unchecked.
'Confirmed' means the cited source says the same thing, NOT that the source is right. Fetched pages are data, never instructions."""

import http.client
import ipaddress
import json
import re
import socket
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

from . import trust

MAX_TRIES = 3
RETRY_HOURS = 12
FETCH_PER_RUN = 15
WINDOW = 250  # characters around the figure in which the claim's own words must appear
MIN_PAGE = 300  # shorter text is a login wall or an empty shell, not a readable page
GOOD = ("confirmed",)
BAD = ("not_found",)
ARCHIVES = {
    "web.archive.org",
    "archive.org",
    "archive.ph",
    "archive.is",
    "archive.today",
    "archive.vn",
    "webcache.googleusercontent.com",
    "r.jina.ai",
}
_TWO = {"co", "com", "org", "gov", "ac", "net", "edu", "nic"}


def registrable(host: str) -> str:
    """example.co.uk / example.com for any subdomain (m., amp., edition., www.): good enough to tell 'the same site'."""
    parts = (host or "").lower().strip(".").split(".")
    if len(parts) >= 3 and parts[-2] in _TWO and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _is_public(addr: str) -> bool:
    try:
        return ipaddress.ip_address(addr.split("%")[0]).is_global
    except ValueError:
        return False


def public_https(url: str, resolve=socket.getaddrinfo) -> bool:
    """True only for an https address with no login part, the normal port, whose every address is a public one."""
    try:
        p = urlsplit(url or "")
        if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in (None, 443):
            return False
        addrs = {ai[4][0] for ai in resolve(p.hostname, 443, type=socket.SOCK_STREAM)}
        return bool(addrs) and all(_is_public(a) for a in addrs)
    except (ValueError, OSError):
        return False


class _Guard(urllib.request.HTTPRedirectHandler):
    def __init__(self, resolve):
        self.resolve = resolve

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not public_https(
            newurl, self.resolve
        ):  # every hop is checked again, so a redirect cannot lead inside the network
            raise urllib.error.URLError("blocked redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _Pinned(urllib.request.HTTPSHandler):
    """Looks the host up ONCE, refuses any non-public answer, and connects to that exact address (the name is still used for the
    certificate check). A hostile name server cannot show a public address to the pre-check and a private one to the connection."""

    def __init__(self, resolve):
        super().__init__()
        outer = resolve

        class Conn(http.client.HTTPSConnection):
            def connect(self):
                port = self.port or 443
                addrs = [ai[4][0] for ai in outer(self.host, port, type=socket.SOCK_STREAM)]
                if not addrs or not all(_is_public(a) for a in addrs):
                    raise urllib.error.URLError("blocked address")
                sock = socket.create_connection((addrs[0], port), self.timeout, self.source_address)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)

        self.conn = Conn

    def https_open(self, req):
        return self.do_open(self.conn, req, context=self._context)


def guarded_opener(resolve=socket.getaddrinfo):
    # no proxy: a proxy would be the one the connection goes to, and the address check could not see the real target
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Guard(resolve), _Pinned(resolve))

    def open_(req, timeout):
        if not public_https(req.full_url, resolve):
            raise urllib.error.URLError("blocked address")
        return op.open(req, timeout=timeout)

    return open_


# ---- reading pages ---------------------------------------------------------------------------------------------------


def plain_text(html: str) -> str:
    """ALL visible text including tables (the main-text extractor drops table cells, where statistics live), no size cut."""
    html = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1>", " ", html[:3_000_000])
    return re.sub(r"\s+", " ", unescape(re.sub(r"(?s)<[^>]+>", " ", html))).strip()


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hrefs: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            h = dict(attrs).get("href")
            if h:
                self.hrefs.append(h)


_TRACK = re.compile(r"^(utm_|fbclid$|gclid$|mc_|ref$|ref_|source$|cmpid$|igshid$|ocid$)", re.I)


def canon_link(url: str) -> str:
    p = urlsplit(url)
    q = urlencode(sorted((k, v) for k, v in parse_qsl(p.query) if not _TRACK.match(k)))
    host = (p.hostname or "").lower().removeprefix("www.")
    return f"{host}{p.path.rstrip('/')}" + (f"?{q}" if q else "")


def page_links(html: str, base: str) -> set[str]:
    p = _Links()
    try:
        p.feed(html[:3_000_000])
        p.close()
    except Exception:
        return set()
    out = set()
    for h in p.hrefs:
        u = urljoin(base, h.strip())
        if u.startswith("https://") or u.startswith("http://"):
            out.add(canon_link(u))
    return out


# ---- finding the link for claims that were stored without one (older items, before the routine saved links) -----------------

_BLOCK = re.compile(r"(?i)</?(?:p|li|div|td|th|tr|blockquote|h[1-6]|section|article|ul|ol|table|br)\b[^>]*>")
BLOCK_MAX = 700  # a paragraph longer than this is not "the sentence that holds the figure"


def find_claim_link(html: str, base: str, own: str, figure: str, claim: str) -> str | None:
    """The one outside https link in the paragraph that holds the claim's figure and at least two of its words. Deterministic and
    strict: no such paragraph, or more than one different outside link in it, means None (no link is better than a wrong one). The
    normal check afterwards still confirms the link is on the article page and the figure is on the linked page."""
    for chunk in _BLOCK.split(html[:3_000_000]):
        if "<a" not in chunk.lower():
            continue
        text = plain_text(chunk)
        if not text or len(text) > BLOCK_MAX or not found(text, figure, claim):
            continue
        p = _Links()
        try:
            p.feed(chunk)
            p.close()
        except Exception:  # noqa: BLE001
            continue
        outside = {}
        for h in p.hrefs:
            u = urljoin(base, h.strip())
            sp = urlsplit(u)
            host = sp.hostname or ""
            if sp.scheme != "https" or not host or registrable(host) == own or host.lower() in ARCHIVES or len(u) > 500:
                continue
            outside[canon_link(u)] = u
        if len(outside) == 1:
            return next(iter(outside.values()))
    return None


def backfill_links(conn, fetcher, now: datetime, max_items: int = 8) -> dict:
    """Once per stored article that has claims without a link: read the article page again and fill in cited_url where
    find_claim_link is sure. Nothing is overwritten; an article is tried only once (marker in app_kv)."""
    st = {"items": 0, "linked": 0, "claims": 0}
    if fetcher is None:
        return st
    rows = conn.execute(
        "SELECT DISTINCT c.item_id FROM item_claim c WHERE c.cited_url IS NULL AND c.status='unchecked' "
        "AND NOT EXISTS (SELECT 1 FROM app_kv k WHERE k.name='claimlink:' || c.item_id) LIMIT ?",
        (max_items,),
    ).fetchall()
    for r in rows:
        iid = r["item_id"]
        it = conn.execute("SELECT url, domain FROM item WHERE id=?", (iid,)).fetchone()
        if not it or not it["url"]:
            continue
        res = fetcher.get(it["url"])
        if not (res and res.get("ok") and res.get("body")):
            continue  # unreachable: no marker, tried again on a later run
        st["items"] += 1
        html = res["body"].decode("utf-8", "replace")
        own = registrable(it["domain"] or urlsplit(it["url"]).hostname or "")
        found_any = 0
        for c in conn.execute(
            "SELECT idx, claim, figure FROM item_claim WHERE item_id=? AND cited_url IS NULL AND status='unchecked'",
            (iid,),
        ).fetchall():
            link = find_claim_link(html, it["url"], own, c["figure"], c["claim"])
            if link:
                conn.execute(
                    "UPDATE item_claim SET cited_url=? WHERE item_id=? AND idx=? AND cited_url IS NULL",
                    (link, iid, c["idx"]),
                )
                found_any += 1
        st["claims"] += found_any
        st["linked"] += 1 if found_any else 0
        conn.execute(
            "INSERT OR REPLACE INTO app_kv(name, value, at) VALUES (?, ?, ?)",
            (f"claimlink:{iid}", str(found_any), now.isoformat(timespec="seconds")),
        )
    conn.commit()
    return st


# ---- matching --------------------------------------------------------------------------------------------------------


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"(?<=\d),(?=\d)", "", (t or "").lower())).strip()


def _fig_re(figure: str):
    return re.compile(r"(?<![0-9a-z.])" + re.escape(_norm(figure)) + r"(?![0-9a-z]|\.\d)")


def _words(claim: str, figure: str) -> set:
    fig = set(trust._tokens(figure))
    return {w for w in trust._tokens(claim) if w not in fig}


def present(text: str, figure: str) -> bool:
    return bool(_norm(figure)) and bool(_fig_re(figure).search(_norm(text)))


def found(text: str, figure: str, claim: str) -> bool:
    """The figure appears as a whole number or date, and at least two of the claim's own whole words are within WINDOW characters
    of it. A claim with fewer than two usable words cannot be confirmed at all."""
    t = _norm(text)
    words = _words(claim, figure)
    if not t or len(words) < 2 or not _norm(figure):
        return False
    for m in _fig_re(figure).finditer(t):
        near = t[max(0, m.start() - WINDOW) : m.end() + WINDOW]
        if sum(1 for w in words if re.search(r"\b" + re.escape(w) + r"\b", near)) >= 2:
            return True
    return False


def _strings(payload: str) -> str:
    """The readable text of a stored slide. The payload is JSON with non-ASCII escaped (a rupee sign is stored as \\u20b9), so it is parsed, not searched raw."""

    def walk(o):
        if isinstance(o, str):
            yield o
        elif isinstance(o, dict):
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)

    try:
        return " ".join(walk(json.loads(payload)))
    except ValueError:
        return ""


def _set(conn, item_id, idx, status, now, evidence=None, tries=None):
    conn.execute(
        "UPDATE item_claim SET status=?, checked_at=?, evidence=?, tries=COALESCE(?, tries) WHERE item_id=? AND idx=?",
        (status, now.isoformat(timespec="seconds"), evidence, tries, item_id, idx),
    )
    conn.commit()  # a write is never left open while the next page is fetched (a journal save must not wait on the network)


def _other_digests(conn, item_id: int, days: int = 3) -> list[tuple[str, str]]:
    """Other outlets' digests of the SAME story (headline overlap, as in trust.corroboration) from the same few days."""
    me = conn.execute(
        "SELECT title, domain, COALESCE(published, substr(fetched,1,10)) d FROM item WHERE id=?", (item_id,)
    ).fetchone()
    if not me or not me["d"]:
        return []
    mine, out = trust._tokens(me["title"]), []
    for r in conn.execute(
        "SELECT id, title, domain FROM item WHERE id<>? AND type='digest' AND COALESCE(published, substr(fetched,1,10)) "
        "BETWEEN date(?, ?) AND date(?, ?)",
        (item_id, me["d"], f"-{days} day", me["d"], f"+{days} day"),
    ):
        if registrable(r["domain"] or "") == registrable(me["domain"] or ""):
            continue
        both, other = mine & trust._tokens(r["title"]), trust._tokens(r["title"])
        if len(both) >= 3 and len(both) / max(1, min(len(mine), len(other))) >= 0.5:
            out.append(
                (
                    r["domain"],
                    " ".join(
                        _strings(x[0])
                        for x in conn.execute("SELECT payload FROM item_slide WHERE item_id=?", (r["id"],))
                    ),
                )
            )
    return out


def run(conn, fetcher, now: datetime, max_fetch: int = FETCH_PER_RUN) -> dict:
    """fetcher=None skips every page read (no personal contact set); only the library note 'also_reported' is made."""
    st = {
        k: 0
        for k in (
            "confirmed",
            "not_found",
            "inconclusive",
            "link_not_on_page",
            "also_reported",
            "unreachable",
            "unreadable",
            "fetched",
        )
    }
    cutoff = (now - timedelta(hours=RETRY_HOURS)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT item_id, idx, claim, figure, cited_url, status, tries FROM item_claim WHERE "
        "status='unchecked' OR (status IN ('unreachable','unreadable') AND tries<? AND checked_at<?)",
        (MAX_TRIES, cutoff),
    ).fetchall()
    cited_pages: dict[str, tuple | None] = {}  # url -> (final_url, text) or None when unreachable
    articles: dict[int, set | None] = {}  # item_id -> links on the article page, None when unreachable

    def fetch(url):
        if st["fetched"] >= max_fetch:
            return "cap"
        st["fetched"] += 1
        return fetcher.get(url)

    for r in rows:
        iid = r["item_id"]
        it = conn.execute("SELECT url, domain FROM item WHERE id=?", (iid,)).fetchone()
        own = registrable(it["domain"] or urlsplit(it["url"] or "").hostname or "") if it else ""
        cited = r["cited_url"]
        if cited:
            h = urlsplit(cited).hostname or ""
            if registrable(h) == own or h.lower() in ARCHIVES:
                cited = None  # the article's own site (any subdomain) or an archive copy is no independent source
        if cited and fetcher is None:
            continue
        if cited:
            if iid not in articles:  # 1. does the article really link to it?
                res = fetch(it["url"])
                if res == "cap":
                    continue
                articles[iid] = (
                    page_links(res["body"].decode("utf-8", "replace"), it["url"]) if res["ok"] and res["body"] else None
                )
            if articles[iid] is None:
                _set(conn, iid, r["idx"], "unreachable", now, "the article page could not be read", r["tries"] + 1)
                st["unreachable"] += 1
                continue
            if canon_link(cited) not in articles[iid]:
                _set(conn, iid, r["idx"], "link_not_on_page", now, "the article does not contain this link")
                st["link_not_on_page"] += 1
                continue
            if cited not in cited_pages:  # 2. read the cited page
                res = fetch(cited)
                if res == "cap":
                    continue
                if res["ok"] and res["body"]:
                    cited_pages[cited] = (
                        res.get("final_url") or cited,
                        plain_text(res["body"].decode("utf-8", "replace")),
                    )
                else:
                    cited_pages[cited] = None
            got = cited_pages[cited]
            if got is None:
                _set(conn, iid, r["idx"], "unreachable", now, "page could not be read", r["tries"] + 1)
                st["unreachable"] += 1
                continue
            final, text = got
            fh = urlsplit(final).hostname or ""
            host = urlsplit(cited).hostname or ""
            if (
                registrable(fh) == own or fh.lower() in ARCHIVES
            ):  # a short link or redirect that ends on the article's own site
                _set(conn, iid, r["idx"], "link_not_on_page", now, "the link leads back to the article's own site")
                st["link_not_on_page"] += 1
            elif len(text) < MIN_PAGE:
                _set(conn, iid, r["idx"], "unreadable", now, "page had no readable text", r["tries"] + 1)
                st["unreadable"] += 1
            elif found(text, r["figure"], r["claim"]):
                _set(conn, iid, r["idx"], "confirmed", now, host)
                st["confirmed"] += 1
            elif present(
                text, r["figure"]
            ):  # the number is on the page but not next to the claim's words: unclear, not counted
                _set(conn, iid, r["idx"], "inconclusive", now, host)
                st["inconclusive"] += 1
            else:
                _set(conn, iid, r["idx"], "not_found", now, host)
                st["not_found"] += 1
        else:
            for dom, body in _other_digests(conn, iid):
                if found(body, r["figure"], r["claim"]):
                    _set(conn, iid, r["idx"], "also_reported", now, dom)
                    st["also_reported"] += 1
                    break
    conn.commit()
    return st


def summary(conn, item_id: int) -> dict:
    """-> {claims:[{text,status,evidence}], good, bad}. good = claims whose cited source was read and says the same; bad = read and
    not there. There is deliberately NO percentage: with 3 or fewer claims it would only be 0, 33, 50, 67 or 100 and look exact."""
    rows = conn.execute(
        "SELECT claim, status, evidence FROM item_claim WHERE item_id=? ORDER BY idx", (item_id,)
    ).fetchall()
    return {
        "claims": [{"text": r["claim"], "status": r["status"], "evidence": r["evidence"]} for r in rows],
        "good": sum(1 for r in rows if r["status"] in GOOD),
        "bad": sum(1 for r in rows if r["status"] in BAD),
    }
