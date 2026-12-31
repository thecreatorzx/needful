"""Sites whose NAME should never be stored, shown, synced or sent to the local model (adult / 18+, gambling). The check runs where a
site name first enters the app (the ActivityWatch reader, laptop and phone), so the name never reaches the database, the timeline,
the phone snapshots, the logs or the labelling model. The time still counts, under the neutral name HIDDEN, in area "other".
Whole-word tokens and a few long unambiguous strings, so "sussex.ac.uk" is not hit. Extra words: config `tracker.blocked_terms`."""

import re

HIDDEN = "hidden site"
TOKENS = {
    "porn",
    "porno",
    "xxx",
    "xnxx",
    "sex",
    "sexcam",
    "nsfw",
    "adult",
    "adults",
    "nude",
    "nudes",
    "escort",
    "escorts",
    "fetish",
    "milf",
    "camgirl",
    "camgirls",
    "hentai",
    "rule34",
    "erotic",
    "erotica",
    "casino",
    "casinos",
    "betting",
    "sportsbook",
    "poker",
    "slots",
    "gambling",
    "bet365",
    "1xbet",
}
STRONG = (
    "porn",
    "hentai",
    "xvideos",
    "xhamster",
    "xnxx",
    "onlyfans",
    "fansly",
    "chaturbate",
    "livejasmin",
    "redtube",
    "youporn",
    "spankbang",
    "brazzers",
    "stripchat",
    "bongacams",
    "camgirl",
    "erotic",
    "casino",
    "sportsbook",
)
TLDS = {"xxx", "adult", "porn", "sex", "sexy", "bet", "casino", "poker"}
# Well-known sites, matched as the domain itself or any subdomain of it (so "m.xhamster.com" and "xhamster.com" both). Adult: the biggest
# tube, cam, studio, creator and hentai sites. Gambling: the betting brands and real-money fantasy apps named in 2026 India rankings.
DOMAINS = {
    "pornhub.com",
    "xvideos.com",
    "xnxx.com",
    "xhamster.com",
    "redtube.com",
    "youporn.com",
    "spankbang.com",
    "eporner.com",
    "tube8.com",
    "beeg.com",
    "tnaflix.com",
    "motherless.com",
    "thisvid.com",
    "xtube.com",
    "youjizz.com",
    "drtuber.com",
    "hqporner.com",
    "txxx.com",
    "hclips.com",
    "ixxx.com",
    "sunporno.com",
    "nuvid.com",
    "4tube.com",
    "porn.com",
    "pornone.com",
    "erome.com",
    "redgifs.com",
    "fapello.com",
    "coomer.su",
    "miku-doujin.com",
    "onlyfans.com",
    "fansly.com",
    "chaturbate.com",
    "stripchat.com",
    "bongacams.com",
    "livejasmin.com",
    "cam4.com",
    "myfreecams.com",
    "camsoda.com",
    "brazzers.com",
    "realitykings.com",
    "bangbros.com",
    "naughtyamerica.com",
    "mofos.com",
    "nhentai.net",
    "e-hentai.org",
    "exhentai.org",
    "hanime.tv",
    "rule34.xxx",
    "gelbooru.com",
    "e621.net",
    "literotica.com",
    "fetlife.com",
    "adultfriendfinder.com",
    "ashleymadison.com",
    "stake.com",
    "parimatch.com",
    "dafabet.com",
    "1xbet.com",
    "betway.com",
    "melbet.com",
    "22bet.com",
    "bc.game",
    "bet365.com",
    "betfair.com",
    "williamhill.com",
    "unibet.com",
    "bovada.lv",
    "pokerstars.com",
    "draftkings.com",
    "fanduel.com",
    "dream11.com",
    "my11circle.com",
    "howzat.com",
}


def _load_listed() -> set[str]:
    """Extra well-known adult domains from blocklist_adult.txt (one per line, # comments); a malformed line is ignored."""
    from pathlib import Path

    try:
        lines = (Path(__file__).with_name("blocklist_adult.txt")).read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    ok = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")
    return {
        x
        for x in (ln.strip().lower() for ln in lines if ln.strip() and not ln.lstrip().startswith("#"))
        if ok.fullmatch(x)
    }


DOMAINS |= _load_listed()
_EXTRA: set[str] = set()


def configure(cfg: dict) -> None:
    """Adds the owner's own words (tracker.blocked_terms in config.yaml / config.local.yaml)."""
    global _EXTRA
    _EXTRA = {
        str(t).strip().lower() for t in ((cfg or {}).get("tracker") or {}).get("blocked_terms") or [] if str(t).strip()
    }


def blocked(host: str | None) -> bool:
    if not host or host == HIDDEN:
        return False
    h = host.lower().strip(".")
    if any(h == d or h.endswith("." + d) for d in DOMAINS):
        return True
    parts = [p for p in re.split(r"[.\-_]", h) if p]
    if not parts:
        return False
    joined = "".join(parts)  # "cam-girls.tv" is also read as "camgirlstv"
    if parts[-1] in TLDS or any(p in TOKENS for p in parts) or any(s in joined for s in STRONG):
        return True
    return any(t in h for t in _EXTRA)


_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.[A-Za-z0-9-]{2,}")


def scrub(text):
    """Any site name inside free text that the check blocks becomes "hidden site". Catch-all for text stored before the check existed
    (case-insensitive, no matter which table the name came from); used when stored rows are cleaned and when a timeline is shown or sent."""
    if not text or not isinstance(text, str) or "." not in text:
        return text
    return _HOST.sub(lambda m: HIDDEN if blocked(m.group(0)) else m.group(0), text)


def redact_existing(conn) -> int:
    """One-time and idempotent: hides blocked names already stored (tracker blocks, label cache, episode text). Returns domains hidden."""
    names = [r[0] for r in conn.execute("SELECT DISTINCT domain FROM tracker_block WHERE domain IS NOT NULL")]
    bad = [d for d in names if blocked(d)]
    for d in bad:
        conn.execute(
            "UPDATE tracker_block SET domain=?, area='other', icatus_division=NULL, label_source='rule' WHERE domain=?",
            (HIDDEN, d),
        )
        conn.execute("DELETE FROM label_cache WHERE key LIKE ?", ("%|" + d,))
        conn.execute("UPDATE episode SET activity=REPLACE(activity, ?, ?) WHERE activity LIKE ?", (d, HIDDEN, f"%{d}%"))
    stale = [r[0] for r in conn.execute("SELECT key FROM label_cache")]
    for k in stale:
        if blocked(k.split("|", 1)[-1]):
            conn.execute("DELETE FROM label_cache WHERE key=?", (k,))
    changed = 0
    for eid, act in conn.execute("SELECT id, activity FROM episode WHERE activity LIKE '%.%'").fetchall():
        new = scrub(act)
        if new != act:
            conn.execute("UPDATE episode SET activity=? WHERE id=?", (new, eid))
            changed += 1
    if bad or changed:
        conn.commit()
    return len(bad) + changed
