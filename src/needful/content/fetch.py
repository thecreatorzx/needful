"""The only module that talks to feed hosts. Plain GET, polite: robots.txt checked, one request a second per host,
conditional GET (ETag / Last-Modified), body size capped, every request logged in fetch_log (url and status only).
The URLs come from feeds.yaml, never from profile topics, areas or journal words: nothing private is ever in a request.
Fetched text is data, never instructions."""

import time
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime
from urllib.parse import urlsplit

MAX_BYTES = 3_000_000
TIMEOUT = 20


class Fetcher:
    def __init__(
        self,
        conn,
        contact: str,
        opener=None,
        sleep=time.sleep,
        clock=time.monotonic,
        min_gap: float = 1.0,
        accept: str | None = None,
    ):
        if not (contact or "").strip():
            raise ValueError("a personal contact is needed for the User-Agent (fetch.contact in config.local.yaml)")
        self.conn, self.sleep, self.clock, self.min_gap = conn, sleep, clock, min_gap
        self.ua = f"Needful/0.1 (personal feed reader; contact: {contact.strip()})"
        self.opener = opener or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout))
        self.accept = accept or "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.1"
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def _log(self, url: str, status: int, robots_ok: bool, etag_hit: bool = False) -> None:
        self.conn.execute(
            "INSERT INTO fetch_log(ts, url, status, robots_ok, etag_hit) VALUES (?,?,?,?,?)",
            (datetime.now().isoformat(timespec="seconds"), url, status, int(robots_ok), int(etag_hit)),
        )
        self.conn.commit()

    def _wait(self, host: str) -> None:
        gap = self.min_gap - (self.clock() - self._last.get(host, -1e9))
        if gap > 0:
            self.sleep(gap)
        self._last[host] = self.clock()

    def _request(self, url: str, headers: dict | None = None):
        req = urllib.request.Request(url, headers={"User-Agent": self.ua, "Accept": self.accept, **(headers or {})})
        return self.opener(req, TIMEOUT)

    def allowed(self, url: str) -> bool:
        p = urlsplit(url)
        if p.scheme not in ("http", "https") or not p.hostname:
            return False
        key = f"{p.scheme}://{p.netloc}"
        if key not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            self._wait(p.netloc)
            robots_url = f"{key}/robots.txt"
            try:
                with self._request(robots_url) as r:
                    rp.parse(r.read(MAX_BYTES).decode("utf-8", "replace").splitlines())
                    self._log(robots_url, getattr(r, "status", 200), True)
                self._robots[key] = rp
            except urllib.error.HTTPError as e:
                self._log(robots_url, e.code, True)
                if 400 <= e.code < 500:  # no robots.txt: nothing is disallowed
                    rp.parse([])
                    self._robots[key] = rp
                else:
                    self._robots[key] = None
            except Exception:
                self._log(robots_url, 0, True)
                self._robots[key] = None  # cannot read the rules: do not fetch this host this run
        rp = self._robots[key]
        return bool(rp and rp.can_fetch(self.ua, url))

    def get(self, url: str, etag: str | None = None, last_modified: str | None = None) -> dict:
        """-> {ok, status, body, etag, last_modified, not_modified, reason}. Never raises on network trouble."""
        if not self.allowed(url):
            self._log(url, 0, False)
            return {
                "ok": False,
                "status": 0,
                "body": b"",
                "etag": etag,
                "last_modified": last_modified,
                "not_modified": False,
                "reason": "robots_or_unreachable",
            }
        cond = {
            **({"If-None-Match": etag} if etag else {}),
            **({"If-Modified-Since": last_modified} if last_modified else {}),
        }
        self._wait(urlsplit(url).netloc)
        try:
            with self._request(url, cond) as r:
                body = r.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    self._log(url, getattr(r, "status", 200), True)
                    return {
                        "ok": False,
                        "status": 200,
                        "body": b"",
                        "etag": etag,
                        "last_modified": last_modified,
                        "not_modified": False,
                        "reason": "too_large",
                    }
                h = getattr(r, "headers", None) or {}
                self._log(url, getattr(r, "status", 200), True)
                final = r.geturl() if hasattr(r, "geturl") else url  # after any redirects
                return {
                    "ok": True,
                    "status": getattr(r, "status", 200),
                    "body": body,
                    "etag": h.get("ETag"),
                    "last_modified": h.get("Last-Modified"),
                    "not_modified": False,
                    "reason": "",
                    "final_url": final,
                }
        except urllib.error.HTTPError as e:
            self._log(url, e.code, True, etag_hit=e.code == 304)
            if e.code == 304:
                return {
                    "ok": True,
                    "status": 304,
                    "body": b"",
                    "etag": etag,
                    "last_modified": last_modified,
                    "not_modified": True,
                    "reason": "",
                }
            return {
                "ok": False,
                "status": e.code,
                "body": b"",
                "etag": etag,
                "last_modified": last_modified,
                "not_modified": False,
                "reason": f"http_{e.code}",
            }
        except Exception:
            self._log(url, 0, True)
            return {
                "ok": False,
                "status": 0,
                "body": b"",
                "etag": etag,
                "last_modified": last_modified,
                "not_modified": False,
                "reason": "network",
            }
