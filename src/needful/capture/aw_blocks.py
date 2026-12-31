"""ActivityWatch events -> blocks. Window time that is not AFK, split by browser site, merged by area.

Only the app name and the site's host are kept. Window titles and full URLs are never stored.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlparse

from needful import blocklist

BROWSERS = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "chromium",
    "google-chrome",
    "firefox",
    # Android packages: the phone's web watcher (url + title) names the site of these apps
    "com.android.chrome",
    "com.brave.browser",
    "org.mozilla.firefox",
    "com.sec.android.app.sbrowser",
    "com.opera.browser",
    "com.microsoft.emmx",
    "app.vanadium.browser",
    "org.ironfoxoss.ironfox",
    "org.mozilla.fennec_fdroid",
}
IGNORED_APPS = {"lockapp.exe", "logonui.exe"}


@dataclass
class Seg:
    start: datetime
    end: datetime
    app: str
    domain: str | None


def to_local(ts: str) -> datetime:
    d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d  # stored times are local and naive


def intervals(events: list[dict], lo: datetime, hi: datetime) -> list[tuple]:
    out = []
    for e in events:
        s = to_local(e["timestamp"])
        t = s + timedelta(seconds=float(e.get("duration") or 0))
        s, t = max(s, lo), min(t, hi)
        if t > s:
            out.append((s, t, e.get("data") or {}))
    return sorted(out, key=lambda x: x[0])


def web_intervals(events: list[dict], lo: datetime, hi: datetime, carry_minutes: float = 0) -> list[tuple]:
    """Web events as (start, end, data). The Android web watcher logs a page when its address CHANGES, so a page you stay on
    (a video) has a zero or tiny duration and the minutes after it would have no site. With carry_minutes > 0 each event
    runs on until the next web event, at most that long: the last known site while the browser stays in the foreground.
    Real phone file 12-07: events named 12 of 28 browser minutes; carrying 10 minutes names 21."""
    if not carry_minutes:
        return intervals(events, lo, hi)
    raw = sorted(
        ((to_local(e["timestamp"]), float(e.get("duration") or 0), e.get("data") or {}) for e in events),
        key=lambda x: x[0],
    )
    out = []
    for i, (s, dur, d) in enumerate(raw):
        t = s + timedelta(seconds=dur)
        nxt = raw[i + 1][0] if i + 1 < len(raw) else None
        cap = t + timedelta(minutes=carry_minutes)
        t = max(t, min(nxt, cap) if nxt else cap)
        s2, t2 = max(s, lo), min(t, hi)
        if t2 > s2:
            out.append((s2, t2, d))
    return out


def _merge(spans: list[tuple]) -> list[tuple]:
    out: list[list] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [tuple(x) for x in out]


def _cut(piece: tuple, spans: list[tuple]) -> list[tuple]:
    res = []
    for a, b in spans:
        s, e = max(piece[0], a), min(piece[1], b)
        if e > s:
            res.append((s, e))
    return res


def domain_of(data: dict) -> str | None:
    """The site of a web event. The desktop extension sends full URLs; the Android web watcher sends the address bar text
    ("m.youtube.com/shorts/x", no scheme), and sometimes placeholder text ("Search or type URL") that is not a site."""
    if data.get("incognito"):
        return None
    url = (data.get("url") or "").strip()
    if not url:
        return None
    host = urlparse(url if "://" in url else "//" + url).hostname
    if not host or " " in url.split("/")[0] or "." not in host and host != "localhost":
        return None
    host = host[4:] if host.startswith("www.") else host
    return (
        blocklist.HIDDEN if blocklist.blocked(host) else host
    )  # adult / gambling site names are never kept (laptop and phone alike)


def _split_domains(s: datetime, e: datetime, app: str, web: list[tuple]) -> list[Seg]:
    out, t = [], s
    for ws, we, d in web:
        if we <= t or ws >= e:
            continue
        a, b = max(ws, t), min(we, e)
        if a > t:
            out.append(Seg(t, a, app, None))
        out.append(Seg(a, b, app, domain_of(d)))
        t = b
        if t >= e:
            break
    if t < e:
        out.append(Seg(t, e, app, None))
    return out


def segments(
    window: list[dict],
    afk: list[dict] | None,
    web: list[dict],
    lo: datetime,
    hi: datetime,
    app_fields: tuple = ("app",),
    ignore: frozenset | set = frozenset(),
    web_carry_minutes: float = 0,
) -> list[Seg]:
    """afk=None means no AFK watcher exists: all window time counts as active.
    app_fields: the event data keys that name the app (the first present wins); ignore: extra app names to skip."""
    active = (
        None if afk is None else _merge([(s, e) for s, e, d in intervals(afk, lo, hi) if d.get("status") == "not-afk"])
    )
    cache: dict[str, list] = {}

    def wb_for(app: str) -> list:
        # web events that name their browser (the phone's do) only apply to that browser's window time, and the carry-forward
        # is worked out per browser: a Brave page must not name Chrome time
        if app not in cache:
            mine = [
                e for e in web if not (e.get("data") or {}).get("browser") or str(e["data"]["browser"]).lower() == app
            ]
            cache[app] = web_intervals(mine, lo, hi, web_carry_minutes)
        return cache[app]

    out: list[Seg] = []
    cursor = lo
    for s, e, d in intervals(window, lo, hi):
        s = max(s, cursor)  # tolerate overlapping heartbeats
        if e <= s:
            continue
        cursor = e
        app = str(next((d[f] for f in app_fields if d.get(f)), "")).lower()
        if not app or app in IGNORED_APPS or app in ignore:
            continue
        for ps, pe in [(s, e)] if active is None else _cut((s, e), active):
            wb = wb_for(app) if app in BROWSERS else []
            out += _split_domains(ps, pe, app, wb) if wb else [Seg(ps, pe, app, None)]
    return sorted(out, key=lambda x: x.start)


def active_minutes(segs: list[Seg]) -> float:
    return sum((x.end - x.start).total_seconds() for x in segs) / 60


def build_blocks(segs: list[Seg], label, max_gap_min: float, min_minutes: float) -> list[dict]:
    """label(app, domain) -> (division, area, source) or None. Neighbours with the same area (or the
    same app and site when unlabelled) merge across gaps up to max_gap_min. Short blocks are dropped."""
    groups: list[dict] = []
    for sg in segs:
        lab = label(sg.app, sg.domain)
        key = lab[1] if lab and lab[1] else ("k", sg.app, sg.domain)
        cur = groups[-1] if groups else None
        if cur and cur["key"] == key and sg.start - cur["end"] <= timedelta(minutes=max_gap_min):
            cur["end"] = sg.end
        else:
            cur = {"key": key, "start": sg.start, "end": sg.end, "by": {}}
            groups.append(cur)
        k = (sg.app, sg.domain)
        cur["by"][k] = cur["by"].get(k, 0.0) + (sg.end - sg.start).total_seconds()
    out = []
    for g in groups:
        minutes = sum(g["by"].values()) / 60
        if minutes < min_minutes:
            continue
        app, domain = max(g["by"], key=g["by"].get)  # the app or site that held most of the block
        lab = label(app, domain)
        out.append(
            {
                "start": g["start"],
                "end": g["end"],
                "minutes": round(minutes, 1),
                "app": app,
                "domain": domain,
                "icatus_division": lab[0] if lab else None,
                "area": lab[1] if lab else None,
                "label_source": lab[2] if lab else None,
            }
        )
    return out
