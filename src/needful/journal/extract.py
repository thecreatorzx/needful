"""Journal -> validated episode rows. The model proposes; code checks, computes and decides."""

import re
from datetime import date, datetime, time, timedelta

from needful.journal import schema_json as sj
from needful.llm import LLM

MAX_EPISODE_MINUTES = 16 * 60
INFERABLE = {"start", "end", "minutes", "activity", "icatus_division", "area", "feeling", "energy"}

_NUM_WORDS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}
_NUM = r"(\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten)"
_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def _num(tok: str) -> float:
    return float(_NUM_WORDS[tok]) if tok in _NUM_WORDS else float(tok)


def parse_minutes(text: str | None) -> float | None:
    """'2 hours' -> 120, 'about 45 min' -> 45, '1h 30m' -> 90, 'half an hour' -> 30. Ranges/unknown -> None."""
    if not text:
        return None
    t = text.lower()
    if re.search(r"\d\s*(-|–|to)\s*\d", t):
        return None  # a range is not a stated duration
    t = re.sub(r"\bhalf[ -]?(an? )?hour\b", "0.5 hour", t)
    t = re.sub(rf"\b{_NUM} hours? and a half\b", lambda m: f"{_num(m.group(1)) + 0.5} hours", t)
    t = re.sub(rf"\b(an?|one) hour and a half\b", "1.5 hours", t)
    total, found = 0.0, False
    for m in re.finditer(
        rf"\b{_NUM}\s*(?:(?:straight|solid|whole|full|good|long|entire)\s+)?(hours?|hrs?|h|minutes?|mins?|m)\b", t
    ):
        n, unit = _num(m.group(1)), m.group(2)
        total += n * 60 if unit.startswith("h") else n
        found = True
    return total if found and total > 0 else None


def to_dt(day: date, hhmm: str | None, day_start_hour: int = 4) -> datetime | None:
    """Clock time on a journal day. Times before the day-start hour belong to the next calendar date."""
    if not hhmm:
        return None
    m = _HHMM.match(hhmm.strip())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    d = day + timedelta(days=1) if h < day_start_hour else day
    return datetime.combine(d, time(h, mi))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def quote_ok(quote: str | None, journal_text: str) -> bool:
    return bool(quote) and _norm(quote) in _norm(journal_text)


def assign_area(division: int | None, activity: str, areas: dict, scorer=None) -> tuple[str | None, str]:
    """area = f(division, activity text). Returns (area or None, how). None means ask the user."""
    explicit = [k for k, a in areas.items() if division in (a.get("icatus_divisions") or [])]
    wild = [k for k, a in areas.items() if not (a.get("icatus_divisions") or [])]  # user-made areas: any division
    cands = explicit + wild
    if not cands:
        return None, "no_candidate"
    if len(cands) == 1:
        return cands[0], "division"
    text = (activity or "").lower()

    def hits(k: str) -> int:
        return sum(
            1 for kw in (areas[k].get("keywords") or []) if re.search(rf"(?<!\w){re.escape(kw.lower())}(?!\w)", text)
        )

    scores = {k: hits(k) for k in cands}
    best = max(scores.values())
    top = [k for k, v in scores.items() if v == best]
    if best > 0 and len(top) == 1:
        return top[0], "keyword"
    if len(explicit) == 1 and best == 0:  # no keyword favours a user-made area: the division's own area stands
        return explicit[0], "division"
    if scorer:  # embedding similarity, added at M6; margin rule from the plan
        sims = sorted(scorer(activity, cands).items(), key=lambda kv: -kv[1])
        if len(sims) > 1 and sims[0][1] - sims[1][1] >= 0.05:
            return sims[0][0], "embedding"
    return None, "ambiguous"


def _int_in(v, lo, hi):
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None


_SELF_CARE = re.compile(
    r"\b(lunch|dinner|breakfast|meal|snack|ate|eating|slept|sleep|sleeping|nap|woke|wake|waked|woken|"
    r"awake|shower|bath)\b",
    re.I,
)


def _fix_self_care(activity: str, division: int | None) -> int | None:
    """A short phrase that is only eating, sleeping or waking is ICATUS 9, whatever the small model said (laptop log
    12-06: "went for lunch" came back as division 1 and landed in Office work, "waked" as Learning)."""
    if division != 9 and activity and len(activity.split()) <= 5 and _SELF_CARE.search(activity):
        return 9
    return division


_CLAUSE = re.compile(r"[.!?;,]\s*|\b(?:and then|then|after that)\b", re.I)
_WAKE = re.compile(r"\b(woke|wake|waked|woken|slept|sleep|got up|went to bed|went to sleep)\b", re.I)


def _wake_time_borrowed(t: str | None, quote: str | None, text: str) -> bool:
    """True when a clock time comes from the clause before the episode's own words and that clause is a wake or sleep
    statement ("I woke up at 2 and then watched utube": 2 is the wake time, not when the video started; laptop log 12-06
    showed "watched utube" at 02:00). Times in the episode's own words, or in an earlier clause that is not about waking
    or sleeping ("2pm to 3pm, studied"), are kept."""
    m = re.match(r"^(\d{1,2}):\d{2}$", t or "")
    if not m or not quote:
        return False
    h = int(m.group(1))
    hours = {str(h), f"{h:02d}", str(h % 12 or 12)}
    low, q = text.lower(), quote.lower()
    i = low.find(q)
    if i < 0 or hours & set(re.findall(r"\d{1,2}", q)):
        return False
    prior = [c for c in _CLAUSE.split(low[:i]) if c and c.strip()]
    return bool(prior) and bool(_WAKE.search(prior[-1])) and bool(hours & set(re.findall(r"\d{1,2}", prior[-1])))


def validate_episode(
    raw: dict, journal_text: str, day: date, areas: dict, day_start_hour: int = 4, scorer=None
) -> dict:
    q = raw.get("evidence_quote")
    raw = {**raw, **{k: None for k in ("start", "end") if _wake_time_borrowed(raw.get(k), q, journal_text)}}
    start, end = to_dt(day, raw.get("start"), day_start_hour), to_dt(day, raw.get("end"), day_start_hour)
    if start and end and end <= start:
        end += timedelta(days=1)
    stated_text = raw.get("stated_text") or None
    if stated_text and not quote_ok(stated_text, journal_text):
        stated_text = None  # the model must quote the duration; an invented one (e.g. "120 minutes") is dropped
    stated_minutes = parse_minutes(stated_text)
    if start and end:
        minutes = (end - start).total_seconds() / 60
    else:
        minutes = stated_minutes  # None means "duration unknown": excluded from needs
    division = _int_in(raw.get("icatus_division"), 1, 9)
    activity = (raw.get("activity") or "").strip()
    division = _fix_self_care(activity, division)
    area, how = assign_area(division, activity, areas, scorer)
    q_ok = quote_ok(raw.get("evidence_quote"), journal_text)
    inferred = [f for f in (raw.get("inferred_fields") or []) if f in INFERABLE]
    too_long = minutes is not None and minutes > MAX_EPISODE_MINUTES
    auto = q_ok and division is not None and area is not None and bool(activity) and not too_long
    return {
        "date": day.isoformat(),
        "start": start.isoformat(timespec="minutes") if start else None,
        "end": end.isoformat(timespec="minutes") if end else None,
        "stated_text": stated_text,
        "stated_minutes": stated_minutes,
        "minutes": minutes,
        "activity": activity,
        "icatus_division": division,
        "area": area,
        "feeling": _int_in(raw.get("feeling"), -2, 2),
        "energy": _int_in(raw.get("energy"), 1, 5),
        "source": "journal",
        "inferred_fields": inferred,
        "evidence_quote": raw.get("evidence_quote") or None,
        "confidence": 0.9 if auto and how in ("keyword", "division", "embedding") else 0.5,
        "status": "auto" if auto else "needs_review",
    }


_FUTURE = re.compile(
    r"\b(tomorrow|next week|next month|i will|i'll|i plan to|i am going to|i'm going to|"
    r"going to start|will start|planning to)\b",
    re.I,
)


def _plan_clause(fragment: str, journal_text: str) -> str:
    """The fragment plus the words before it in the same clause ('' if the fragment is not in the journal).
    A clause ends at a sentence end, comma, semicolon or "then"; words AFTER the fragment never count."""
    q = _norm(fragment or "").replace("\u2019", "'")
    if not q:
        return ""
    flat = _norm(journal_text).replace("\u2019", "'")
    pos = flat.find(q)
    if pos < 0:
        return ""
    return re.split(r"[.!?;,]\s*|\bthen\b", flat[:pos])[-1] + " " + q


def is_future_plan(raw: dict, journal_text: str) -> bool:
    """True when the quote itself, or the words before it in the same clause, mark it as later ("Tomorrow, I will ...").
    Words AFTER the quote never count, so a run-on journal with no punctuation
    ("... slept at 2.30 tomorrow i will do dsa") keeps its real episodes."""
    return bool(_FUTURE.search(_plan_clause(raw.get("evidence_quote") or "", journal_text)))


_CUE = re.compile(
    r"\b(must|need to|needs to|have to|has to|should|will|i'll|plan|planning|going to|promise|promised|"
    r"tomorrow|tonight|next|want to|wanna|supposed to|remember to|gotta|to do|deadline|due|by )\b",
    re.I,
)


def _is_past_activity(commitment: str, journal_text: str) -> bool:
    """A commitment must look like an obligation or plan. If its words are in the journal and no obligation/plan cue
    sits in the same clause, it is something already done, not a commitment. Text not found in the journal is kept."""
    c = _plan_clause(commitment, journal_text)
    return bool(c) and not _CUE.search(c.replace("’", "'"))


def plan_due(fragment: str, journal_text: str, day: date) -> str | None:
    """Due date from the plan's own words: 'tomorrow' is the next day, 'tonight'/'today' is the journal day.
    Anything else stays undated (never guessed)."""
    c = _plan_clause(fragment, journal_text)
    if re.search(r"\btomorrow\b", c):
        return (day + timedelta(days=1)).isoformat()
    if re.search(r"\b(tonight|today|this evening|later today)\b", c):
        return day.isoformat()
    return None


def extract_journal(llm: LLM, text: str, day: date, areas: dict, day_start_hour: int = 4, scorer=None) -> dict:
    raw = llm.chat_json(sj.SYSTEM, sj.user_prompt(day.isoformat(), text), sj.EXTRACT_SCHEMA, "journal_extract")
    d = raw.get("day") or {}
    day_fields = {
        "wake": _iso(to_dt(day, d.get("wake"), day_start_hour)),
        "sleep": _iso(to_dt(day, d.get("sleep"), day_start_hour)),
        "energy": _int_in(d.get("energy"), 1, 5),
        "mood": _int_in(d.get("mood"), 1, 5),
        "note": (d.get("note") or None),
    }
    raw_eps = [e for e in raw.get("episodes") or [] if isinstance(e, dict)]
    plans = [e for e in raw_eps if is_future_plan(e, text)]  # plans for later are commitments, never episodes
    episodes = [validate_episode(e, text, day, areas, day_start_hour, scorer) for e in raw_eps if e not in plans]
    commitments = []
    for c in raw.get("commitments") or []:
        t = (c.get("text") or "").strip() if isinstance(c, dict) else ""
        if t and not _is_past_activity(t, text):  # the model sometimes lists things it already did ("Eating lunch")
            commitments.append({"text": t, "due_date": _valid_date(c.get("due_date")) or plan_due(t, text, day)})
    seen = {c["text"].lower() for c in commitments}
    for e in plans:
        t = (e.get("activity") or "").strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            commitments.append({"text": t, "due_date": plan_due(e.get("evidence_quote") or "", text, day)})
    return {"day": day_fields, "episodes": episodes, "commitments": commitments}


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="minutes") if dt else None


def _valid_date(s) -> str | None:
    try:
        return date.fromisoformat(s).isoformat() if s else None
    except ValueError:
        return None
