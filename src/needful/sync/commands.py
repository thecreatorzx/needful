"""Commands from the phone, run on the laptop. A FIXED allowlist: no shell, no file paths, no addresses, no config changes.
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
    return ("rejected", code) if code in ("empty", "too_long") else ("failed", code)  # busy or failed: the phone may retry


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


def _learn_more(ctx, args, now):
    ctx["actions"]["learn_more"]()   # makes another batch from the library; the next snapshot carries it
    return "done", "ok"


def _week_rate(ctx, args, now):
    week, area, rating = args.get("week"), args.get("area"), args.get("rating")
    if not isinstance(week, str) or not isinstance(area, str) or not isinstance(rating, int) or isinstance(rating, bool):
        return "rejected", "bad_args"
    return ("done", "ok") if ctx["actions"]["rate_week"](week, area, rating) else ("rejected", "bad_rating")


def _episode_assign(ctx, args, now):
    eid, area = args.get("episode_id"), args.get("area")
    if not isinstance(eid, int) or isinstance(eid, bool) or not isinstance(area, str):
        return "rejected", "bad_args"
    code = ctx["actions"]["assign_episode"](eid, area)
    return ("done", "ok") if code == "ok" else ("done", code) if code in ("area_already_set", "not_needs_review", "unknown_id") else ("rejected", code)


def _status_check(ctx, args, now):
    return ("done", "ok") if ctx["actions"]["status_check"]() else ("failed", "error")


def _phone_log(ctx, args, now):
    from needful import claude_log
    entries = args.get("entries")
    if not isinstance(entries, list) or len(entries) > 100:
        return "rejected", "bad_args"
    claude_log.phone(entries)
    return "done", "ok"


ALLOWED = {"phone.log": _phone_log, "journal.submit": _journal_submit, "learn.more": _learn_more, "week.rate": _week_rate, "episode.assign": _episode_assign,
           "status.check": _status_check, "do.feedback": _do_feedback,
           "learn.quiz": _learn_quiz, "learn.feedback": _learn_feedback, "learn.state": _learn_state}


def run(ctx: dict, payload) -> tuple[str, str]:
    cfg = (ctx["cfg"].get("sync") or {})
    if not isinstance(payload, dict) or not isinstance(payload.get("type"), str) or not isinstance(payload.get("args"), dict):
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
