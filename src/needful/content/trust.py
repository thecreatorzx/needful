"""What a Learn card says about how far to trust it. No blended number: plain facts, then the claim check (content/claims.py).
  labels  the kind of site (from the link's domain and the tier lists in config.yaml, which you can edit), whether our summary
          parts all passed the cloud's checks against the article, dated or not, and whether other sites in this library
          carried the same story. Older items without stored signals simply say so.
  claims  how many of the article's claims a source was found for (see claims.py).
Neither says that the article is true."""

import csv
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

TIER_TEXT = {
    "primary": "an institution, regulator or research body",
    "established": "an established outlet or company blog",
    "independent": "an independent writer",
    "unknown": "a site not on your lists",
}
STOP = set(
    "with from that this have will what when your their about into after over more than been were they them also "
    "just says said new how why who can its are for the and not you but all out one two".split()
)


_RATINGS: dict[str, float] | None = None
_DOMAIN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")


def _ratings() -> dict[str, float]:
    """Published news-domain quality ratings (Lin et al. 2023, CC BY 4.0, see DOMAIN_RATINGS_NOTICE.md): domain -> 0..1."""
    global _RATINGS
    if _RATINGS is None:
        _RATINGS = {}
        try:
            with open(Path(__file__).with_name("domain_ratings.csv"), encoding="utf-8", newline="") as f:
                for r in csv.DictReader(f):
                    d = (r.get("domain") or "").strip().lower()
                    try:
                        v = float(r.get("pc1"))
                    except (TypeError, ValueError):
                        continue
                    if _DOMAIN.fullmatch(d) and 0 <= v <= 1:  # malformed rows (a path, an odd dash) are skipped
                        _RATINGS[d] = v
        except OSError:
            pass
    return _RATINGS


def rating_of(host: str) -> float | None:
    """The domain's rating, trying the name and then its parents (news.example.co.uk, example.co.uk, co.uk is never tried alone)."""
    r, parts = _ratings(), (host or "").lower().removeprefix("www.").split(".")
    for i in range(len(parts) - 1):
        if ".".join(parts[i:]) in r:
            return r[".".join(parts[i:])]
    return None


def rating_band(v: float) -> str:
    return "high" if v >= 0.7 else "mixed" if v >= 0.4 else "low"


def host_of(url: str) -> str:
    return (urlsplit(url or "").hostname or "").lower().removeprefix("www.")


def tier_of(host: str, tiers: dict | None) -> str:
    for name in ("primary", "established", "independent"):
        for d in (tiers or {}).get(name) or []:
            d = str(d).lower().strip().removeprefix("www.")
            if d and (host == d or host.endswith("." + d)):
                return name
    return "unknown"


def _tokens(title: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (title or "").lower()) if len(w) >= 4 and w not in STOP}


def corroboration(conn, item_id: int, days: int = 3) -> int:
    """How many OTHER sites carried the same story: items from a different domain within `days` of this one whose headline
    shares at least 3 meaningful words and at least half of the shorter headline."""
    me = conn.execute(
        "SELECT title, domain, COALESCE(published, substr(fetched,1,10)) d FROM item WHERE id=?", (item_id,)
    ).fetchone()
    if not me or not me["d"]:
        return 0
    mine, mydom = _tokens(me["title"]), (me["domain"] or "").lower().removeprefix("www.")
    if len(mine) < 3:
        return 0
    seen = set()
    for r in conn.execute(
        "SELECT title, domain FROM item WHERE id<>? AND COALESCE(published, substr(fetched,1,10)) BETWEEN date(?, ?) AND date(?, ?)",
        (item_id, me["d"], f"-{days} day", me["d"], f"+{days} day"),
    ):
        dom = (r["domain"] or "").lower().removeprefix("www.")
        if not dom or dom == mydom:
            continue
        other = _tokens(r["title"])
        both = mine & other
        if len(both) >= 3 and len(both) / max(1, min(len(mine), len(other))) >= 0.5:
            seen.add(dom)
    return len(seen)


def labels(url: str, signals: dict | None, tiers: dict | None, corroborated: int) -> list[str]:
    """Plain statements about the source and the summary; each one is a checked fact or says it is not known."""
    host = host_of(url)
    tier, rating = tier_of(host, tiers), rating_of(host)
    out = []
    if rating is not None:
        out.append(
            f"Site rating: {rating_band(rating)} ({rating:.2f} of 1) in published news-quality rating sets (rates the site, not this article)."
        )
    if tier != "unknown" or rating is None:
        out.append(
            f"Source: {TIER_TEXT[tier]}."
            if tier != "unknown"
            else "Source: a site not on your lists or in the published rating sets."
        )
    sg = signals if isinstance(signals, dict) else None
    if not sg:
        out.append("Stored before the checks were recorded, so the summary checks and date are not known.")
    else:
        if isinstance(sg.get("sent"), int) and sg["sent"] > 0:
            kept = max(0, min(int(sg.get("kept") or 0), sg["sent"]))
            out.append(
                "Every part of our summary passed the checks against the article."
                if kept == sg["sent"]
                else f"{sg['sent'] - kept} of {sg['sent']} summary parts failed the checks and were left out."
            )
        out.append("Dated." if sg.get("dated") else "No publication date found.")
    out.append(
        "No other site in your library covered this story."
        if corroborated < 1
        else f"{corroborated} other site{'s' if corroborated != 1 else ''} in your library covered this story."
    )
    return out


def save_signals(conn, item_id: int, signals) -> None:
    if isinstance(signals, dict):
        text = json.dumps(signals, separators=(",", ":"))[:2000]
        conn.execute("INSERT OR REPLACE INTO item_trust(item_id, signals) VALUES (?,?)", (item_id, text))


def save_claims(conn, item_id: int, claims) -> None:
    """The claims the routine reported (up to 3, one per figure); the cloud already checked each figure appears in the article. Status starts 'unchecked'."""
    seen = set()
    for i, c in enumerate(claims[:3] if isinstance(claims, list) else []):
        if (
            isinstance(c, dict)
            and isinstance(c.get("text"), str)
            and isinstance(c.get("figure"), str)
            and c["figure"].strip().lower() not in seen
        ):
            seen.add(c["figure"].strip().lower())
            cited = (
                c.get("cited_url")
                if isinstance(c.get("cited_url"), str) and c["cited_url"].startswith("https://")
                else None
            )
            conn.execute(
                "INSERT OR REPLACE INTO item_claim(item_id, idx, claim, figure, cited_url) VALUES (?,?,?,?,?)",
                (item_id, i, c["text"][:300], c["figure"][:40], cited),
            )


def for_item(conn, item_id: int, url: str, tiers: dict | None) -> dict:
    from . import claims

    r = conn.execute("SELECT signals FROM item_trust WHERE item_id=?", (item_id,)).fetchone()
    try:
        sg = json.loads(r["signals"]) if r else None
    except ValueError:
        sg = None
    return {"labels": labels(url, sg, tiers, corroboration(conn, item_id)), "claims": claims.summary(conn, item_id)}
