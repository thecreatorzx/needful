"""Commands from the phone, run on the laptop. A FIXED allowlist: no shell, no file paths, no addresses, no config-file changes
(profile answers are allowed: they go through the same step savers as the laptop's Setup page, and only if the phone saw the current data).
Every argument is checked here, because the command came through the cloud. (It is also encrypted and authenticated with
your passphrase key, so a stolen cloud token alone cannot forge one.) Returns (status, code): done, failed or rejected."""

import re
from datetime import date, datetime, timedelta

MAX_TEXT = 20000  # a hard stop before the journal's own, smaller limits apply
DONE_CODES = {"ok", "replaced", "unchanged", "nothing_found"}


def _day(v, now: datetime, back: int, ahead: int):
    try:
        d = date.fromisoformat(v) if isinstance(v, str) else None
    except ValueError:
        return None
    if d is None or d < now.date() - timedelta(days=back) or d > now.date() + timedelta(days=ahead):
        return None
    return d


def _journal_submit(ctx, args, now):
    d = _day(args.get("date"), now, 400, 1)
    text = args.get("text")
    if d is None or not isinstance(text, str) or len(text) > MAX_TEXT:
        return "rejected", "bad_args"
    code = ctx["actions"]["submit_journal"](d, text, now)
    if code in DONE_CODES:
        return "done", code
    return (
        ("rejected", code) if code in ("empty", "too_long") else ("failed", code)
    )  # busy or failed: the phone may retry


def _do_feedback(ctx, args, now):
    d = _day(args.get("date"), now, 30, 1)  # a phone that was offline for a while still gets its answers recorded
    key, ans = args.get("action_key"), args.get("answer")
    if d is None or not isinstance(key, str) or not isinstance(ans, str):
        return "rejected", "bad_args"
    ok = ctx["actions"]["do_feedback"](d.isoformat(), key, ans)
    return ("done", "ok") if ok else ("rejected", "bad_feedback")


def _learn_quiz(ctx, args, now):
    pid, qid, chosen = args.get("pick_id"), args.get("question_id"), args.get("chosen")
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (pid, qid, chosen)):
        return "rejected", "bad_args"
    return ("done", "ok") if ctx["actions"]["learn_quiz"](pid, qid, chosen) else ("rejected", "bad_answer")


def _learn_feedback(ctx, args, now):
    pid, ans = args.get("pick_id"), args.get("answer")
    if not isinstance(pid, int) or isinstance(pid, bool) or not isinstance(ans, str):
        return "rejected", "bad_args"
    return ("done", "ok") if ctx["actions"]["learn_feedback"](pid, ans) else ("rejected", "bad_feedback")


def _learn_state(ctx, args, now):
    pid, state = args.get("pick_id"), args.get("state")
    if not isinstance(pid, int) or isinstance(pid, bool) or not isinstance(state, str):
        return "rejected", "bad_args"
    return ("done", "ok") if ctx["actions"]["learn_state"](pid, state) else ("rejected", "bad_state")


def _learn_recall(ctx, args, now):
    rid, qid, chosen = args.get("recall_id"), args.get("question_id"), args.get("chosen")
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (rid, qid, chosen)):
        return "rejected", "bad_args"
    return ("done", "ok") if ctx["actions"]["learn_recall"](rid, qid, chosen) else ("rejected", "bad_answer")


def _learn_more(ctx, args, now):
    through, day = (
        args.get("through"),
        args.get("date"),
    )  # through: the highest queue card the phone showed (a repeat adds nothing); date: the phone's day
    if through is not None and (not isinstance(through, int) or isinstance(through, bool) or through < 0):
        return "rejected", "bad_args"
    if day is not None and _day(day, now, 30, 1) is None:
        return "rejected", "bad_args"
    more = ctx["actions"]["learn_more"]
    more() if through is None and day is None else more(through, day)  # the next snapshot carries the cards
    return "done", "ok"


def _learn_direct(ctx, args, now):
    """A random library card the phone showed with no ranked card left: shown / quiz answer / feedback / state, found by its link."""
    url, action, qi, chosen, ans, state = (args.get(k) for k in ("url", "action", "qi", "chosen", "answer", "state"))
    day = _day(args.get("date"), now, 30, 1)
    qtext = args.get("qtext")
    isint = lambda v: isinstance(v, int) and not isinstance(v, bool)  # noqa: E731
    if (
        not isinstance(url, str)
        or not url.startswith(("https://", "http://"))
        or len(url) > 2000
        or day is None
        or action not in ("shown", "quiz", "feedback", "state")
        or (qtext is not None and (not isinstance(qtext, str) or len(qtext) > 400))
        or (qi is not None and not (isint(qi) and qi >= 0))
        or (action == "quiz" and not (isint(chosen) and (qi is not None or qtext)))
        or (action == "feedback" and not isinstance(ans, str))
        or (action == "state" and not isinstance(state, str))
    ):
        return "rejected", "bad_args"
    extra = () if qtext is None else (qtext,)  # an older wiring of the action has no qtext parameter
    code = ctx["actions"]["learn_direct"](url, day.isoformat(), action, qi, chosen, ans, state, *extra)
    return (
        ("done", "ok") if code == "ok" else ("failed", code) if code == "item_not_here" else ("rejected", code)
    )  # not pulled yet: the phone retries


def _week_rate(ctx, args, now):
    week, area, rating = args.get("week"), args.get("area"), args.get("rating")
    if (
        not isinstance(week, str)
        or not isinstance(area, str)
        or not isinstance(rating, int)
        or isinstance(rating, bool)
    ):
        return "rejected", "bad_args"
    return ("done", "ok") if ctx["actions"]["rate_week"](week, area, rating) else ("rejected", "bad_rating")


def _episode_assign(ctx, args, now):
    eid, area = args.get("episode_id"), args.get("area")
    if not isinstance(eid, int) or isinstance(eid, bool) or not isinstance(area, str):
        return "rejected", "bad_args"
    code = ctx["actions"]["assign_episode"](eid, area)
    return (
        ("done", "ok")
        if code == "ok"
        else ("done", code)
        if code in ("area_already_set", "not_needs_review", "unknown_id")
        else ("rejected", code)
    )


def _status_check(ctx, args, now):
    return ("done", "ok") if ctx["actions"]["status_check"]() else ("failed", "error")


def _phonedata_sync(ctx, args, now):
    """The phone asked for its newest ActivityWatch data to be imported: the next job run does it with a forced re-read (the same as the laptop Status button)."""
    return ("done", "ok") if ctx["actions"]["phone_data_sync"]() else ("failed", "error")


def _profile_save(ctx, args, now):
    step, base, form = args.get("step"), args.get("base"), args.get("form")
    code = ctx["actions"]["profile_save"](step, base, form)
    return ("done", "ok") if code == "ok" else ("rejected", code)  # stale: the phone redraws from the next snapshot


def _appclass_set(ctx, args, now):
    code = ctx["actions"]["appclass_set"](args.get("device"), args.get("app"), args.get("cls"))
    return ("done", "ok") if code == "ok" else ("rejected", code)


def _phone_log(ctx, args, now):
    from needful import claude_log

    entries = args.get("entries")
    if not isinstance(entries, list) or len(entries) > 100:
        return "rejected", "bad_args"
    claude_log.phone(entries)
    return "done", "ok"


ALLOWED = {
    "phone.log": _phone_log,
    "journal.submit": _journal_submit,
    "learn.more": _learn_more,
    "week.rate": _week_rate,
    "episode.assign": _episode_assign,
    "status.check": _status_check,
    "phonedata.sync": _phonedata_sync,
    "profile.save": _profile_save,
    "appclass.set": _appclass_set,
    "do.feedback": _do_feedback,
    "learn.quiz": _learn_quiz,
    "learn.feedback": _learn_feedback,
    "learn.state": _learn_state,
    "learn.recall": _learn_recall,
    "learn.direct": _learn_direct,
}


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)  # a bool is not a number here


def _episode_confirm(ctx, args, now):
    eid = args.get("episode_id")
    if not _is_int(eid):
        return "rejected", "bad_args"
    code = ctx["actions"]["confirm_episode"](eid)
    return (
        ("done", code) if code in ("ok", "not_needs_review", "unknown_id") else ("rejected", code)
    )  # a stale screen is harmless: done


def _episode_reject(ctx, args, now):
    eid = args.get("episode_id")
    if not _is_int(eid):
        return "rejected", "bad_args"
    code = ctx["actions"]["reject_episode"](eid)
    return ("done", code) if code in ("ok", "not_needs_review", "unknown_id") else ("rejected", code)


def _model_quotas(ctx, args, now):
    q = [args.get(k) for k in ("q1", "q2", "q3")]
    if not all(_is_int(v) for v in q) or set(args) != {"q1", "q2", "q3"}:
        return "rejected", "bad_args"
    code = ctx["actions"]["model_quotas"](*q)
    return ("done", "ok") if code == "ok" else ("rejected", code)


def _model_reset(ctx, args, now):
    if args:  # takes no arguments
        return "rejected", "bad_args"
    ctx["actions"]["model_reset"]()
    return "done", "ok"


ALLOWED.update(
    {
        "episode.confirm": _episode_confirm,
        "episode.reject": _episode_reject,
        "model.quotas": _model_quotas,
        "model.reset": _model_reset,
    }
)


def run(ctx: dict, payload) -> tuple[str, str]:
    cfg = ctx["cfg"].get("sync") or {}
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("type"), str)
        or not isinstance(payload.get("args"), dict)
    ):
        return "rejected", "bad_command"
    fn = ALLOWED.get(payload["type"])
    if fn is None:
        return "rejected", "unknown_command"
    if cfg.get("remote_commands", True) is False:  # the switch: snapshots still go out, commands are refused
        return "rejected", "commands_off"
    try:
        return fn(ctx, payload["args"], ctx["now"])
    except Exception:  # noqa: BLE001  one bad command never stops the queue
        return "failed", "error"


ID_RE = re.compile(r"cmd-[A-Za-z0-9._-]{1,58}")
