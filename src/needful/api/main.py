"""FastAPI app: localhost only, Host allowlist, Origin check on POSTs, docs routes off."""

import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import threading
from contextlib import nullcontext
from datetime import date, datetime, timedelta

from fastapi import FastAPI, Form, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from needful import __version__, blocklist, claude_log, config, connections, db, logs, status
from needful.jobs import registry, runner, system
from needful.journal import extract, fuse, store
from needful.needs import calc, ledger, weekview
from needful import profile
from needful import mymodel, privacy, review
from needful.do import adapter as do_adapter, rules as do_rules
from needful.content import learn, quiz, recall
from needful.llm import OllamaLLM

MESSAGES = {
    "ok": "Saved and extracted.",
    "failed": "Saved, but extraction failed (is Ollama running?). Save again to retry.",
    "empty": "Nothing to save.",
    "nothing_found": "The analysis found no activities in this entry, so the earlier analysis was kept. Press Replace and re-analyse to try again.",
    "replaced": "Replaced the earlier entry for this day and re-analysed it.",
    "busy": "This day is already being analysed. Wait for it to finish; nothing was changed.",
    "unchanged": "Nothing changed: this exact text was analysed a moment ago. Wait a couple of minutes or edit it to run it again.",
    "assign_failed": "That episode changed since the page loaded (a re-analysis replaces episodes). Pick again from the list below.",
}

log = logging.getLogger("needful.app")
WEB = Path(__file__).parent / "web"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def create_app(
    settings: config.Settings | None = None,
    conn=None,
    llm=None,
    now=None,
    run_jobs_on_start: bool = False,
    job_env: runner.Env | None = None,
) -> FastAPI:
    s = settings or config.load()
    clock = now or datetime.now
    hour = s.cfg.get("day_start_hour", 4)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = s
    app.state.conn = conn or db.connect(s.db_path)
    db.migrate(app.state.conn)
    profile.store.seed_if_empty(app.state.conn, s.areas)  # first run: the shipped list plus areas found in the data
    port = s.cfg["server"]["port"]
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", "testserver"}
    app.mount("/static", StaticFiles(directory=str(WEB / "static")), name="static")
    templates = Jinja2Templates(directory=str(WEB / "templates"))
    templates.env.globals["release"] = __version__

    app.state.lock = threading.RLock()  # one shared connection: writes take turns

    def cur_areas() -> dict:
        return profile.store.areas(app.state.conn)  # the user's own list, read per request

    PAGE_NAMES = {
        "/": "do",
        "/journal": "journal",
        "/timeline": "timeline",
        "/learn": "learn",
        "/week": "week",
        "/status": "status",
        "/about": "about",
        "/setup": "setup",
        "/review": "review",
        "/privacy": "privacy",
        "/model": "model",
        "/appearance": "appearance",
    }

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        path = repr(
            request.url.path[:80]
        )  # repr: the decoded path is attacker-controlled; no query string is ever logged
        if host not in allowed_hosts:
            log.warning("rejected bad host=%r path=%s", host[:80], path)
            return JSONResponse({"error": "bad host"}, status_code=400)
        if request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            try:
                origin_ok = origin is not None and urlparse(origin).netloc in allowed_hosts
            except ValueError:  # e.g. "http://[": malformed, so not ours
                origin_ok = False
            if not origin_ok:
                log.warning("rejected bad origin on %s %s", request.method, path)
                return JSONResponse({"error": "bad origin"}, status_code=403)
        t0 = time.time()
        try:
            resp = await call_next(request)
        except Exception as e:  # noqa: BLE001 - logged without the message, then a plain 500
            log.error("unhandled error on %s %s: %s", request.method, path, logs.describe(e))
            return JSONResponse({"error": "server error"}, status_code=500)
        name = (
            PAGE_NAMES.get(request.url.path)
            if request.method == "GET"
            and resp.status_code == 200
            and not request.headers.get("user-agent", "").startswith("needful-smoke")
            else None
        )  # the health check is not you opening pages
        if name:
            claude_log.note(
                "page", name=name
            )  # which laptop page was opened (a fixed list of names, no query, no text)
        if request.url.path.startswith("/static/"):
            resp.headers["Cache-Control"] = (
                "no-cache"  # always revalidate (cheap): new templates must never meet an old stylesheet
            )
        if not request.url.path.startswith("/static/"):
            log.info("%s %s -> %d in %dms", request.method, path, resp.status_code, (time.time() - t0) * 1000)
        return resp

    blocklist.configure(
        s.cfg
    )  # the owner's own blocked words apply from the first snapshot, whether or not ActivityWatch is on
    templates.env.globals["demo"] = bool(os.environ.get("NEEDFUL_DEMO"))
    templates.env.globals["setup_pending"] = lambda: profile.onboarding.pending(app.state.conn)  # banner on every page

    @app.get("/", response_class=HTMLResponse)
    def today(request: Request):
        c = app.state.conn
        day = store.journal_day(clock(), hour)
        ready = profile.onboarding.ready(c)
        areas = cur_areas()
        plan = do_rules.plan_day(do_adapter.build_inputs(c, day, areas, s.cfg), s.cfg.get("do")) if ready else None
        return templates.TemplateResponse(
            request,
            "today.html",
            {
                "areas": areas,
                "ready": ready,
                "missing": profile.onboarding.missing(c),
                "plan": plan,
                "day": day.isoformat(),
                "answers": do_adapter.feedback_today(c, day),
                "led": ledger.compute(c, day, areas, profile.store.values(c)) if ready else None,
                "labels": {k: a["label"] for k, a in areas.items()},
            },
        )

    def record_do_feedback(day: str, action_key: str, answer: str) -> bool:
        """Shared by the page and the cloud worker. False for junk input."""
        if answer not in ("done", "not_now", "not_relevant") or not re.fullmatch(
            r"(area|commitment):[\w.-]{1,60}", action_key
        ):
            return False
        area = action_key.split(":", 1)[1] if action_key.startswith("area:") else None
        with app.state.lock:
            c = app.state.conn
            c.execute("DELETE FROM do_feedback WHERE date=? AND action_key=?", (day, action_key))  # last answer wins
            c.execute(
                "INSERT INTO do_feedback(date, area, action_key, answer, at) VALUES (?,?,?,?,?)",
                (day, area, action_key, answer, clock().isoformat(timespec="seconds")),
            )
            c.commit()
        log.info("do feedback answer=%s", answer)  # never the action key: it can carry an area id
        return True

    @app.post("/do/feedback")
    def do_feedback(action_key: str = Form(...), answer: str = Form(...)):
        day = store.journal_day(clock(), hour).isoformat()
        if not record_do_feedback(day, action_key, answer):
            return JSONResponse({"error": "bad feedback"}, status_code=400)
        return RedirectResponse("/", status_code=303)

    async def form_dict(request: Request) -> dict:  # {field: [values]}; files are ignored
        out: dict = {}
        for k, v in (await request.form()).multi_items():
            if isinstance(v, str):
                out.setdefault(k, []).append(v)
        return out

    def setup_ctx(step: int, from_about: bool) -> dict:
        c, ob = app.state.conn, profile.onboarding
        return {
            "step": step,
            "steps": ob.STEPS,
            "last": ob.LAST,
            "from_about": from_about,
            "vals": profile.store.values(c),
            "areas": {k: a for k, a in cur_areas().items()},
            "anchors": profile.store.anchors(c),
            "topics": profile.store.topics(c),
            "archived": {
                k: a for k, a in profile.store.areas(c, include_archived=True).items() if k not in cur_areas()
            },
            "classes": ob.CLASS_HELP,
            "ex_areas": ob.EXAMPLE_AREAS,
            "ex_anchors": ob.EXAMPLE_ANCHORS,
        }

    @app.get("/setup", response_class=HTMLResponse)
    def setup_page(request: Request, step: int | None = None, about: int = 0):
        ob = profile.onboarding
        st, cur = ob.state(app.state.conn)
        if step is None:
            if st == "done":
                return RedirectResponse("/about", status_code=303)
            step = cur
        step = min(max(step, 1), ob.LAST)
        return templates.TemplateResponse(request, "setup.html", setup_ctx(step, bool(about)))

    @app.post("/setup")
    async def setup_save(request: Request):
        f = await form_dict(request)
        ob = profile.onboarding
        try:
            step = int(ob.one(f, "step"))
        except ValueError:
            step = 0
        if step not in ob.STEPS:
            return JSONResponse({"error": "bad step"}, status_code=400)
        from_about = ob.one(f, "from_about") == "1"
        with app.state.lock:
            c = app.state.conn
            if ob.one(f, "act") == "save":
                ob.save_step(c, step, f)
            nxt = None if from_about else ob.advance(c, step)
            c.commit()
        log.info("setup step=%d act=%s", step, "save" if ob.one(f, "act") == "save" else "skip")  # never the answers
        if from_about:
            return RedirectResponse("/about", status_code=303)
        return RedirectResponse(f"/setup?step={nxt}" if nxt else "/", status_code=303)

    @app.get("/about", response_class=HTMLResponse)
    def about_page(request: Request):
        c, ob = app.state.conn, profile.onboarding
        return templates.TemplateResponse(
            request,
            "about.html",
            {
                "steps": ob.STEPS,
                "areas": cur_areas(),
                "vals": profile.store.values(c),
                "anchors": profile.store.anchors(c),
                "topics": profile.store.topics(c),
                "missing": ob.missing(c),
                "state": ob.state(c)[0],
                "apps": ob.top_apps(c),
                "classes": profile.store.CLASSES,
            },
        )

    @app.post("/about/appclass")
    def about_appclass(device: str = Form(...), app_name: str = Form(..., alias="app"), cls: str = Form("")):
        with app.state.lock:
            ok = profile.onboarding.set_app_class(app.state.conn, device[:40], app_name[:120], cls)
            app.state.conn.commit()
        if not ok:
            return JSONResponse({"error": "bad class"}, status_code=400)
        return RedirectResponse("/about", status_code=303)

    def get_llm():
        if llm is not None:
            return llm
        o = s.cfg["ollama"]
        return OllamaLLM(
            o["url"], o["model"], o.get("keep_alive", "2m"), o.get("num_ctx", 4096), o.get("num_thread"), o.get("think")
        )

    def get_label_llm():
        """Tracker labelling is short, easy classification: an optional smaller model (ollama.label_model) fits fully on the GPU, so it
        neither spills to the CPU nor holds the video memory the journal model needs. Unset: the normal model."""
        o = s.cfg["ollama"]
        if llm is not None or not o.get("label_model"):
            return get_llm()
        return OllamaLLM(
            o["url"],
            o["label_model"],
            o.get("keep_alive", "2m"),
            o.get("label_num_ctx", 2048),
            o.get("num_thread"),
            o.get("think"),
        )

    def parse_day(v: str | None) -> date | None:
        try:
            return date.fromisoformat(v) if v else None
        except ValueError:
            return None

    # a journal must fit the model's context (num_ctx 4096 = about 6000 characters with the prompt and reply)
    max_chars = int(s.cfg.get("journal", {}).get("max_chars", 6000))
    max_words = int(s.cfg.get("journal", {}).get("max_words", 1000))

    inflight: set[str] = set()  # days being analysed now: a second POST for one is refused
    app.state.journal_inflight = inflight
    inflight_lock = threading.Lock()

    def saved_days() -> dict:
        """{day: saved time} for every day that already has an entry (the page asks before replacing one)."""
        return {
            r["date"]: r["saved_at"][:16].replace("T", " ")
            for r in app.state.conn.execute("SELECT date, saved_at FROM journal")
        }

    def day_strip(day) -> list[dict]:
        """The last 14 journal days, oldest first, for the Journal day strip (a dot where an entry is saved)."""
        today, saved = store.journal_day(clock(), hour), saved_days()
        days = [today - timedelta(days=i) for i in range(13, -1, -1)]
        return [
            {
                "iso": d.isoformat(),
                "dow": "MTWTFSS"[d.weekday()],
                "num": d.day,
                "label": d.strftime("%a %d %b %Y"),
                "has": d.isoformat() in saved,
                "current": d == day,
            }
            for d in days
        ]

    def journal_view(request: Request, day, message=None, draft=None, status=200):
        return templates.TemplateResponse(
            request,
            "journal.html",
            {
                "strip": day_strip(day),
                "day": day.isoformat(),
                "b": store.breakdown(app.state.conn, day),
                "message": message,
                "draft": draft,
                "saved_days": saved_days(),
                "max_chars": max_chars,
                "max_words": max_words,
                "reliability": store.reliability(day, store.journal_day(clock(), hour)),
            },
            status_code=status,
        )

    @app.get("/journal", response_class=HTMLResponse)
    def journal_page(request: Request, date: str | None = None, msg: str | None = None):
        day = parse_day(date) or store.journal_day(clock(), hour)
        return journal_view(request, day, MESSAGES.get(msg or ""))

    @app.get("/journal/texts.json")
    def journal_texts():
        """The saved journal texts (newest 400 days), for the Journal page's word suggestions. They are learned in the browser and stay on this laptop."""
        rows = app.state.conn.execute(
            "SELECT date, text FROM journal j WHERE id = (SELECT MAX(id) FROM journal WHERE date = j.date) ORDER BY date DESC LIMIT 400"
        ).fetchall()
        return JSONResponse([[r["date"], r["text"]] for r in rows])

    @app.get("/journal/status")
    def journal_status(date: str | None = None):
        day = parse_day(date) or store.journal_day(clock(), hour)
        with inflight_lock:
            return JSONResponse({"analysing": day.isoformat() in inflight})

    def submit_journal(day, raw_text: str, now) -> str:
        """Save and analyse one day's journal. Shared by the page and the cloud worker. Returns a message code:
        ok, replaced, failed, busy, unchanged, nothing_found, empty or too_long."""
        text = raw_text.replace("\r\n", "\n").strip()  # browsers send CRLF: count a line break once
        words = len(text.split())
        if (
            len(text) > max_chars or words > max_words
        ):  # nothing is saved; the text stays in the box so it can be shortened
            log.info("journal too long day=%s chars=%d words=%d", day, len(text), words)
            return "too_long"
        if not text:
            return "empty"
        with inflight_lock:  # throttle: one analysis per day at a time, and no re-run for text that is already analysed
            if day.isoformat() in inflight:
                claude_log.note("journal_save_skipped", reason="busy")
                return "busy"
            with app.state.lock:
                old = app.state.conn.execute(
                    "SELECT text, extracted_at FROM journal WHERE date=?", (day.isoformat(),)
                ).fetchone()
            recent = False  # only a double tap is skipped: a later save of the same text re-analyses (new areas, a bad first run)
            if old and old["extracted_at"]:
                try:
                    recent = (now - datetime.fromisoformat(old["extracted_at"])).total_seconds() < 120
                except (ValueError, TypeError):
                    pass
            if old and old["text"] == text and recent:
                claude_log.note("journal_save_skipped", reason="unchanged")
                return "unchanged"
            inflight.add(day.isoformat())
        try:
            return analyse_journal(day, text, words, now, replacing=old is not None)
        finally:
            with inflight_lock:
                inflight.discard(day.isoformat())

    @app.post("/journal")
    def journal_save(request: Request, date: str = Form(...), text: str = Form(...)):
        day = parse_day(date)
        if day is None:
            return JSONResponse({"error": "bad date"}, status_code=400)
        code = submit_journal(day, text, clock())
        if code == "too_long":
            t = text.replace("\r\n", "\n").strip()
            return journal_view(
                request,
                day,
                f"Too long: {len(t.split())} words (limit {max_words}), {len(t)} characters "
                f"(limit {max_chars}). Shorten it, then save.",
                t,
                400,
            )
        return RedirectResponse(f"/journal?date={day}&msg={code}", status_code=303)

    def analyse_journal(day, text: str, words: int, now, replacing: bool) -> str:
        with app.state.lock:
            jid = store.save_journal(app.state.conn, day, text, now)  # saved first: never lose the text
        log.info("journal saved day=%s chars=%d", day, len(text))
        t0 = time.time()
        claude_log.note("journal_save", chars=len(text), words=words, replacing=replacing)
        try:
            res = extract.extract_journal(get_llm(), text, day, cur_areas(), hour)
            if words >= 15 and not res.get("episodes"):
                # the small model sometimes answers "no activities" for a real entry (laptop log 12-07: episodes=0 on text that
                # gave 7 or 8 on other runs, and a plan for tomorrow still counted as a commitment). Ask once more.
                log.warning("journal analysis returned no activities day=%s words=%d: retrying once", day, words)
                claude_log.note("journal_extract_retry", words=words)
                res = extract.extract_journal(get_llm(), text, day, cur_areas(), hour)
            if words >= 15 and not res.get("episodes"):
                with app.state.lock:
                    had = app.state.conn.execute(
                        "SELECT COUNT(*) FROM episode WHERE journal_id=? AND source IN ('journal','both')", (jid,)
                    ).fetchone()[0]
                if had:  # never replace a good analysis with an empty one
                    log.warning("journal analysis returned nothing twice day=%s: kept the earlier analysis", day)
                    claude_log.note("journal_extracted_nothing", words=words)
                    return "nothing_found"
            with app.state.lock:  # the slow model call above stays outside the lock
                store.apply_extraction(
                    app.state.conn, jid, day, res, now, s.cfg["ollama"]["model"], hour, s.cfg.get("picks_enabled_from")
                )
                fuse.fuse_day(app.state.conn, day, s.cfg, hour)  # re-place minutes against tracker blocks
            msg = "replaced" if replacing else "ok"
            log.info("journal extracted day=%s in %.1fs", day, time.time() - t0)
            claude_log.note("journal_extracted", seconds=time.time() - t0, episodes=len(res.get("episodes") or []))
        except (OSError, ValueError, KeyError) as e:  # Ollama down/timeout, bad JSON, no reply
            msg = "failed"
            log.warning("journal extraction failed day=%s after %.1fs: %s", day, time.time() - t0, logs.describe(e))
            claude_log.error("journal_extract_failed", e)
        return msg

    def phone_learn_quiz(
        pick_id: int, question_id: int, chosen: int
    ) -> bool:  # same code as the Learn page routes, same lock
        with app.state.lock:
            return quiz.answer(app.state.conn, question_id, pick_id, chosen, clock()) is not None

    def phone_learn_feedback(pick_id: int, answer: str) -> bool:
        with app.state.lock:
            return learn.answer(app.state.conn, pick_id, answer, clock())

    def phone_learn_state(pick_id: int, state: str) -> bool:
        with app.state.lock:
            return quiz.set_state(app.state.conn, pick_id, state, clock())

    def phone_learn_recall(recall_id: int, question_id: int, chosen: int) -> bool:
        with app.state.lock:
            return recall.answer(app.state.conn, recall_id, question_id, chosen, clock()) is not None

    def phone_profile_save(step, base, form) -> str:
        with app.state.lock:
            c = app.state.conn
            code = profile.phone.apply(c, step, base, form)
            if code == "ok":
                c.commit()
            else:
                c.rollback()
            return code

    def phone_appclass_set(device, app_name, cls) -> str:
        with app.state.lock:
            c = app.state.conn
            code = profile.phone.set_app_class(c, device, app_name, cls)
            c.commit() if code == "ok" else c.rollback()
            return code

    def phone_actions() -> dict:
        return {
            "submit_journal": submit_journal,
            "do_feedback": record_do_feedback,
            "learn_quiz": phone_learn_quiz,
            "learn_feedback": phone_learn_feedback,
            "learn_state": phone_learn_state,
            "learn_recall": phone_learn_recall,
            "learn_direct": phone_learn_direct,
            "learn_more": more_cards,
            "rate_week": rate_week,
            "assign_episode": assign_episode,
            "status_check": phone_status_check,
            "phone_data_sync": phone_data_sync,
            "profile_save": phone_profile_save,
            "appclass_set": phone_appclass_set,
            "confirm_episode": confirm_episode,
            "reject_episode": reject_episode,
            "model_quotas": model_quotas,
            "model_reset": model_reset,
        }

    app.state.actions = phone_actions  # called later: the functions it names are defined further down

    def phone_data_sync() -> bool:
        """The phone's "Sync phone data now": the next job run imports the phone file and re-reads ActivityWatch, like the Sync and check button on the laptop."""
        app.state.force_phone_sync = True
        claude_log.note("phone_data_sync", via="phone")
        return True

    def run_jobs(force: bool = False, only: str | None = None) -> dict:
        asked = (
            getattr(app.state, "force_phone_sync", False) and only is None
        )  # asked for from the phone; taken once, and put back if this run did nothing
        if asked:
            force, app.state.force_phone_sync = True, False
        own = (
            prog["task"] is None and only is None
        )  # started by app start or the background task: show it on Status too
        if own:
            begin("jobs")
        try:
            res = _run_jobs(force, only)
            if (
                asked and res and all(v == "locked" for v in res.values())
            ):  # another run held the lock: the request is still open
                app.state.force_phone_sync = True
            return res
        except Exception:
            if asked:
                app.state.force_phone_sync = True
            raise
        finally:
            if own:
                finish()

    def _run_jobs(force: bool, only: str | None = None) -> dict:
        t_jobs = time.time()
        thr = s.cfg.get("gpu", {}).get("busy_threshold_pct", 60)
        env = job_env or runner.Env(system.on_battery, lambda: system.gpu_busy(thr))
        # Save never waits: on a file database the jobs get their OWN connection, so a slow model call in a job
        # never holds app.state.lock or an open write transaction. Jobs commit before each slow call.
        path = db.file_path(app.state.conn)
        jconn = db.connect(path) if path else app.state.conn  # an in-memory test database cannot be shared
        ctx = {
            "conn": jconn,
            "cfg": s.cfg,
            "areas": profile.store.areas(jconn),
            "now": clock(),
            "hour": hour,
            "root": s.root,
            "llm": get_llm,
            "label_llm": get_label_llm,
            "progress": lambda line: say(line),
            "actions": phone_actions(),
        }  # the same code the pages use, for the cloud worker
        # After an upgrade that changes how tracker data is read, rebuild the recent days once (a re-saved journal only
        # re-fuses; it never re-reads ActivityWatch). Days already read AFTER they ended (plus a settle time) are skipped.
        stamp = s.root / "data" / "ingest_version.txt"
        stale_build = (
            bool(path)
            and s.cfg.get("activitywatch", {}).get("enabled")
            and (force or not stamp.exists() or stamp.read_text(encoding="utf-8").strip() != registry.INGEST_VERSION)
        )
        if (
            stale_build
        ):  # force = the "Sync and check now" button: import the phone file, re-read ActivityWatch, re-fuse
            ctx["reingest_days"] = 14
            jconn.execute(
                "DELETE FROM job_state WHERE name IN ('aw_sync','ingest_tracker','fuse_recent','library_pull','fetch_content')"
            )
            jconn.commit()
        try:
            with nullcontext() if path else app.state.lock:
                jobs = [j for j in registry.build() if j.name == only] if only else registry.build()
                res = runner.run_due(
                    jconn,
                    jobs,
                    clock(),
                    env,
                    s.root / "data" / "jobs.lock",
                    ctx,
                    {**(s.cfg.get("jobs") or {}), **({only: 0} if only else {})},
                )  # only=: run that one job now, whatever its age
        finally:
            if path:
                jconn.close()
        if stale_build and res.get("ingest_tracker") == "ran":
            stamp.write_text(registry.INGEST_VERSION, encoding="utf-8")
            log.info("tracker data read for the days that needed it (ingest version %s)", registry.INGEST_VERSION)
        log.info("jobs: %s", " ".join(f"{k}={v}" for k, v in res.items()))
        if any(
            v != "fresh" for v in res.values()
        ):  # a tick where every job was still fresh says nothing new (the heartbeat covers it)
            claude_log.note("jobs_run", seconds=time.time() - t_jobs, **{f"job_{k}": v for k, v in res.items()})
        return res

    # live one-line progress for the Status buttons: the page polls /status/progress while its POST is still running
    prog = {"task": None, "line": "", "t0": 0.0}
    prog_lock = threading.Lock()

    def say(line: str) -> None:
        with prog_lock:
            prog["line"] = line
        log.info("progress: %s", line)

    def begin(task: str) -> None:
        with prog_lock:
            prog.update(task=task, line="Starting", t0=time.time())

    def finish() -> int:
        with prog_lock:
            took = round(time.time() - prog["t0"])
            prog["task"] = None
        return took

    @app.get("/status/progress")
    def status_progress():
        with prog_lock:
            return JSONResponse(
                {
                    "running": prog["task"] is not None,
                    "task": prog["task"],
                    "line": prog["line"],
                    "elapsed": round(time.time() - prog["t0"]) if prog["task"] else 0,
                }
            )

    app.state.run_jobs = run_jobs

    @app.post("/jobs/run-due")
    def jobs_run_due():
        return JSONResponse(run_jobs())

    def learn_gaps(c, today, areas) -> set:
        return {k for k, r in calc.compute(c, today, areas, s.cfg)["rows"].items() if (r.get("gap") or 0) > 0}

    def learn_size() -> int:
        return int((s.cfg.get("fetch") or {}).get("batch_size", 10))

    def tier_primary() -> list:
        return (s.cfg.get("tiers") or {}).get("primary") or []

    @app.get("/learn", response_class=HTMLResponse)
    def learn_page(request: Request):
        today, c, areas = store.journal_day(clock(), hour), app.state.conn, cur_areas()
        with app.state.lock:
            learn.ensure_today(
                c, today, clock(), areas, s.cfg
            )  # the day's first visit (or the phone sync) makes the batch
            has = bool(learn.todays(c, today))
        fc, cc = s.cfg.get("fetch") or {}, s.cfg.get("cloud") or {}
        return templates.TemplateResponse(
            request,
            "learn.html",
            {
                "has_cards": has,
                "has_contact": bool((fc.get("contact") or "").strip()),
                "has_cloud": bool(cc.get("url")),
                "items": c.execute("SELECT COUNT(*) FROM item WHERE status='new'").fetchone()[0],
            },
        )

    @app.get("/learn/feed.json")
    def learn_feed(with_recalls: bool = True):
        today, c = store.journal_day(clock(), hour), app.state.conn
        with app.state.lock:
            data = learn.posts(c, today, tier_primary(), tiers=s.cfg.get("tiers"))
            recalls = recall.due(c, today, int((s.cfg.get("learn") or {}).get("recall_max", 3))) if with_recalls else []
        return JSONResponse(
            {
                "posts": data,
                "recalls": recalls,
                "done": sum(1 for p in data if p["state"] in ("done", "skipped")),
                "total": len(data),
            }
        )

    @app.post("/learn/recall")
    def learn_recall(recall_id: int = Form(...), question_id: int = Form(...), chosen: int = Form(...)):
        with app.state.lock:
            res = recall.answer(app.state.conn, recall_id, question_id, chosen, clock())
        return JSONResponse(res) if res is not None else JSONResponse({"error": "bad answer"}, status_code=400)

    @app.post("/learn/quiz")
    def learn_quiz(pick_id: int = Form(...), question_id: int = Form(...), chosen: int = Form(...)):
        with app.state.lock:
            res = quiz.answer(app.state.conn, question_id, pick_id, chosen, clock())
        if res is None:
            return JSONResponse({"error": "bad answer"}, status_code=400)
        log.info("learn quiz correct=%s", res["correct"])
        return JSONResponse(res)

    @app.post("/learn/state")
    def learn_state(pick_id: int = Form(...), state: str = Form(...)):
        with app.state.lock:
            ok = quiz.set_state(app.state.conn, pick_id, state, clock())
        return JSONResponse({"ok": True}) if ok else JSONResponse({"error": "bad state"}, status_code=400)

    def more_cards(through=None, day=None) -> int:
        """Load more, from the laptop page or the phone: shows prepared queue cards (all up to `through`, or the next batch), refills the queue."""
        today, c, areas = store.journal_day(clock(), hour), app.state.conn, cur_areas()
        with app.state.lock:
            return learn.more(c, today, clock(), areas, learn_gaps(c, today, areas), s.cfg, through, day)

    def phone_learn_direct(url, day, action, qi, chosen, answer, state, qtext=None) -> str:
        """A random library card the phone showed on its own: record it and what was done with it (same code as the other Learn answers)."""
        with app.state.lock:
            return learn.direct(app.state.conn, url, day, action, qi, chosen, answer, state, clock(), qtext)

    @app.post("/learn/more")
    def learn_more(request: Request):
        added = more_cards()
        if (
            request.headers.get("x-requested-with") == "fetch"
        ):  # the page's own script (endless Learn): no reload, just how many cards came
            return JSONResponse({"added": added if isinstance(added, int) else 0})
        return RedirectResponse("/learn", status_code=303)

    @app.post("/learn/feedback")
    def learn_feedback(request: Request, pick_id: int = Form(...), answer: str = Form(...)):
        with app.state.lock:
            ok = learn.answer(app.state.conn, pick_id, answer, clock())
        if not ok:
            return JSONResponse({"error": "bad feedback"}, status_code=400)
        log.info("learn feedback answer=%s", answer)
        if request.headers.get("x-requested-with") == "fetch":  # the feed's own script: no page reload
            return JSONResponse({"ok": True})
        return RedirectResponse("/learn", status_code=303)

    week_id = weekview.week_id

    @app.get("/week", response_class=HTMLResponse)
    def week_page(request: Request, date: str | None = None, msg: str | None = None):
        today = parse_day(date) or store.journal_day(clock(), hour)
        w = weekview.context(app.state.conn, today, cur_areas(), s.cfg)
        return templates.TemplateResponse(
            request,
            "week.html",
            {
                **w,
                "areas": cur_areas(),
                "message": MESSAGES.get(msg or ""),
                "rate_areas": {k: a for k, a in cur_areas().items() if k != "other"},
            },
        )

    def assign_episode(episode_id: int, area: str) -> str:
        """Gives (or, for an 'area unsure' episode, changes) the area and counts it. Returns "ok" or the reason it was refused.
        Shared by the Week page, the review queue and the phone."""
        with app.state.lock:
            return review.assign(app.state.conn, episode_id, area, cur_areas())

    def confirm_episode(episode_id: int) -> str:
        with app.state.lock:
            return review.confirm(app.state.conn, episode_id, cur_areas())

    def reject_episode(episode_id: int) -> str:
        with app.state.lock:
            return review.reject(app.state.conn, episode_id)

    def model_quotas(q1, q2, q3) -> str:
        with app.state.lock:
            return mymodel.set_quotas(app.state.conn, q1, q2, q3)

    def model_reset() -> None:
        with app.state.lock:
            mymodel.reset_learned(app.state.conn)

    def rate_week(week: str, area: str, rating: int) -> bool:
        if (
            not re.fullmatch(r"\d{4}-W\d{2}", week)
            or area not in cur_areas()
            or area == "other"
            or not 1 <= rating <= 5
        ):
            return False
        with app.state.lock:
            app.state.conn.execute(
                "INSERT INTO weekly_rating(week, area, rating) VALUES (?,?,?) "
                "ON CONFLICT(week, area) DO UPDATE SET rating=excluded.rating",
                (week, area, rating),
            )
            app.state.conn.commit()
        return True

    @app.post("/review/assign")
    def review_assign(episode_id: int = Form(...), area: str = Form(...), back: str = Form("")):
        reason = assign_episode(episode_id, area)
        claude_log.note("review_assign", reason=reason)
        if back == "review":  # the review page posts here too; only this fixed value is honoured
            return RedirectResponse("/review?msg=" + ("done" if reason == "ok" else "failed"), status_code=303)
        if reason != "ok":
            log.info("review assign refused: %s", reason)
            return RedirectResponse("/week?msg=assign_failed", status_code=303)  # a friendly page, not raw JSON
        log.info("review assign ok")  # no ids, no area names
        return RedirectResponse("/week", status_code=303)

    def review_count() -> int:  # shown beside Review queue in the menu
        with app.state.lock:
            return len(review.queue(app.state.conn, store.journal_day(clock(), hour), cur_areas()))

    templates.env.globals["review_count"] = review_count

    @app.get("/appearance", response_class=HTMLResponse)
    def appearance_page(request: Request):
        return templates.TemplateResponse(request, "appearance.html", {})

    REVIEW_MESSAGES = {
        "done": "Saved.",
        "failed": "That episode changed since the page loaded (a re-analysis replaces episodes), or the choice was not allowed. Pick again from the list.",
    }

    @app.get("/review", response_class=HTMLResponse)
    def review_page(request: Request, msg: str | None = None):
        with app.state.lock:
            items = review.queue(app.state.conn, store.journal_day(clock(), hour), cur_areas())
        return templates.TemplateResponse(
            request,
            "review.html",
            {"items": items, "areas": cur_areas(), "message": REVIEW_MESSAGES.get(msg or ""), "days": review.DAYS},
        )

    @app.post("/review/confirm")
    def review_confirm(episode_id: int = Form(...)):
        code = confirm_episode(episode_id)
        claude_log.note("review_confirm", reason=code)
        return RedirectResponse("/review?msg=" + ("done" if code == "ok" else "failed"), status_code=303)

    @app.post("/review/reject")
    def review_reject(episode_id: int = Form(...)):
        code = reject_episode(episode_id)
        claude_log.note("review_reject", reason=code)
        return RedirectResponse("/review?msg=" + ("done" if code == "ok" else "failed"), status_code=303)

    @app.get("/privacy", response_class=HTMLResponse)
    def privacy_page(request: Request):
        with app.state.lock:
            led = privacy.ledger(app.state.conn, clock().date())
        return templates.TemplateResponse(request, "privacy.html", {"led": led})

    MODEL_MESSAGES = {
        "saved": "Saved. The next Learn batch uses these numbers.",
        "bad": "Not saved: three whole numbers from 0 to 10, adding up to 6 to 14, with at least 2 for 'Outside your areas'.",
        "reset": "Learned preferences forgotten.",
        "noconfirm": "Nothing was reset: tick the box to confirm.",
    }

    @app.get("/model", response_class=HTMLResponse)
    def model_page(request: Request, msg: str | None = None):
        with app.state.lock:
            m = mymodel.summary(app.state.conn, s.cfg, cur_areas())
        return templates.TemplateResponse(request, "mymodel.html", {"m": m, "message": MODEL_MESSAGES.get(msg or "")})

    @app.post("/model/quotas")
    def model_quotas_form(q1: str = Form(""), q2: str = Form(""), q3: str = Form("")):
        vals = [int(v) if re.fullmatch(r"[0-9]{1,2}", v.strip()) else None for v in (q1, q2, q3)]
        ok = None not in vals and model_quotas(*vals) == "ok"
        claude_log.note("model_quotas", ok=ok)
        return RedirectResponse("/model?msg=" + ("saved" if ok else "bad"), status_code=303)

    @app.post("/model/reset")
    def model_reset_form(confirm: str = Form("")):
        if confirm != "yes":  # the box must be ticked: checked here, not only in the browser
            return RedirectResponse("/model?msg=noconfirm", status_code=303)
        model_reset()
        claude_log.note("model_reset")
        return RedirectResponse("/model?msg=reset", status_code=303)

    @app.post("/week/rating")
    def week_rating(week: str = Form(...), area: str = Form(...), rating: int = Form(...)):
        if not rate_week(week, area, rating):
            return JSONResponse({"error": "bad rating"}, status_code=400)
        return RedirectResponse("/week", status_code=303)

    @app.get("/timeline", response_class=HTMLResponse)
    def timeline_page(request: Request, date: str | None = None):
        day = parse_day(date) or store.journal_day(clock(), hour)
        return templates.TemplateResponse(
            request,
            "timeline.html",
            {"day": day.isoformat(), "t": fuse.timeline(app.state.conn, day), "strip": day_strip(day)},
        )

    @app.get("/sw.js")
    def service_worker():  # at the root so its scope covers the whole app
        return Response(
            (WEB / "static" / "sw.js").read_text(encoding="utf-8"),
            media_type="text/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

    @app.get("/status", response_class=HTMLResponse)
    def status_page(request: Request):
        last = getattr(
            app.state, "last_status", None
        )  # the last result stays here when you leave the page and come back
        links = connections.collect(
            s.cfg, app.state.conn, clock()
        )  # cheap and cached: where the chain phone - cloud - laptop - Syncthing stops
        return templates.TemplateResponse(
            request,
            "status.html",
            {"rows": None, **(last or {}), "last": bool(last), "links": links, "where": connections.where(links)},
        )

    @app.post("/status/check", response_class=HTMLResponse)
    def status_check(request: Request):
        begin("check")
        try:
            rows = status.run_checks(s, app.state.conn, clock(), say)  # reads only; never a model call
        finally:
            took = finish()
        log.info("status check: %s in %ds", status.summary(rows), took)
        status.log_problems(rows)
        claude_log.note(
            "status_check",
            via="page",
            seconds=took,
            **{k: sum(1 for r in rows if r[0] == k.upper()) for k in ("pass", "fail", "warn", "info")},
        )
        shown = {"rows": rows, "summary": status.summary(rows), "checked": clock().strftime("%H:%M"), "took": took}
        app.state.last_status = shown
        return templates.TemplateResponse(request, "status.html", shown)

    def phone_status_check() -> bool:
        """The phone asked for a system check: same read-only checks as the Status page, saved for the next snapshot (own connection,
        so the app's lock is not held while Ollama and ActivityWatch are asked)."""
        path = db.file_path(app.state.conn)
        c = db.connect(path) if path else app.state.conn
        try:
            rows = status.run_checks(s, c, clock(), lambda line: None)
            c.execute(
                "INSERT INTO app_kv(name, value, at) VALUES ('last_check', ?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value, at=excluded.at",
                (
                    json.dumps({"summary": status.summary(rows), "rows": [list(r) for r in rows]}),
                    clock().isoformat(timespec="seconds"),
                ),
            )
            c.commit()
        finally:
            if c is not app.state.conn:
                c.close()
        app.state.last_status = {
            "rows": rows,
            "summary": status.summary(rows),
            "checked": clock().strftime("%H:%M"),
            "took": 0,
        }
        status.log_problems(rows)
        claude_log.note(
            "status_check",
            via="phone",
            **{k: sum(1 for r in rows if r[0] == k.upper()) for k in ("pass", "fail", "warn", "info")},
        )
        return True

    @app.post("/status/sync-phone", response_class=HTMLResponse)
    def status_sync_phone(request: Request):
        begin("sync")
        try:
            res = run_jobs(
                force=True
            )  # aw-sync, then a 14-day re-read of ActivityWatch, then re-fuse; may take a minute
            say("Checking the result")
            rows = status.run_checks(s, app.state.conn, clock(), say)
        finally:
            took = finish()
        log.info("phone sync forced in %ds: %s", took, " ".join(f"{k}={v}" for k, v in res.items()))
        held = runner.lock_holder(s.root / "data" / "jobs.lock") if all(v == "locked" for v in res.values()) else None
        shown = {
            "rows": rows,
            "summary": status.summary(rows),
            "checked": clock().strftime("%H:%M"),
            "synced": res,
            "took": took,
            "held": held,
        }
        app.state.last_status = shown
        return templates.TemplateResponse(request, "status.html", shown)

    @app.get("/health")
    def health():
        return {"ok": True, "tables": len(db.tables(app.state.conn))}

    if (
        run_jobs_on_start
    ):  # a job missed while the app was closed runs at the next open (after every action above exists)
        run_jobs()
    return app


def _build_stamp() -> str:
    """The zip's pack time from its BUILD file (e.g. b20261216_1930), or 'dev' when there is none: tells the log which zip ran."""
    try:
        m = re.search(
            r"packed (\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d)", (config.project_root() / "BUILD").read_text(encoding="utf-8")
        )
        return (
            f"b{m[1]}{m[2]}{m[3]}_{m[4]}{m[5]}" if m else "dev"
        )  # starts with a letter: the log keeps only [a-z][a-z0-9_]*
    except OSError:
        return "dev"


def run() -> None:
    import sys

    import uvicorn

    if "--demo" in sys.argv:  # made-up data in data-demo/, own port, no jobs: see demo.py
        from needful import demo

        print(f"Demo mode: made-up data in {demo.activate()}. Open http://127.0.0.1:{demo.PORT}  (Ctrl+C to stop)")

    logs.setup(config.project_root())  # first, so a crash while loading config or the DB still reaches the log
    logs.install_hooks()
    try:
        debug = config.load().cfg.get("debug_log", True) is not False
    except Exception:  # noqa: BLE001 - a broken config must still be logged below, so the log stays on
        debug = True
    claude_log.configure(
        config.project_root() if debug else None
    )  # data/claude_logs.txt (temporary debug file); debug_log: false turns it all off; off in tests
    claude_log.note("app_start", release=__version__)
    try:
        s = config.load()
        app = create_app(s)
    except Exception as e:  # noqa: BLE001 - logged as type + place, then re-raised so the console shows it too
        log.critical("startup failed: %s", logs.describe(e))
        claude_log.error("startup_failed", e)
        raise
    cloud_cfg = s.cfg.get("cloud") or {}
    claude_log.note(
        "app_config",
        activitywatch=bool(s.cfg.get("activitywatch", {}).get("enabled")),
        cloud_url=bool(cloud_cfg.get("url")),
        remote_commands=(s.cfg.get("sync") or {}).get("remote_commands", True) is not False,
        background_minutes=float(s.cfg.get("background_jobs_minutes", 2)),
        ingest_version=int(registry.INGEST_VERSION),
        fetch_contact=bool(((s.cfg.get("fetch") or {}).get("contact") or "").strip()),
        blocked_domains=len(blocklist.DOMAINS),
        build=_build_stamp(),
    )
    import atexit

    atexit.register(lambda: claude_log.note("app_stop"))
    log.info(
        "starting: port=%s activitywatch=%s log=data/logs/needful.log",
        s.cfg["server"]["port"],
        bool(s.cfg.get("activitywatch", {}).get("enabled")),
    )

    def startup_jobs():  # in the background: labelling with the local model can take minutes, the page must open first
        try:
            app.state.run_jobs()
        except Exception as e:  # noqa: BLE001 - a failed job must not kill the app
            log.error("startup jobs failed: %s", logs.describe(e))
            claude_log.error("startup_jobs_failed", e)

    if not os.environ.get("NEEDFUL_NO_JOBS"):  # set by scripts/smoke.py so a check never starts labelling or syncing
        threading.Thread(target=startup_jobs, daemon=True).start()
        from needful.jobs import (
            background,
        )  # keeps due jobs running while the app stays open (phone commands, cloud sync)

        background.start(app.state.run_jobs, float(s.cfg.get("background_jobs_minutes", 2)))
        poll_s = float((s.cfg.get("sync") or {}).get("poll_seconds", 15))
        db_path = db.file_path(app.state.conn)
        if (
            db_path
        ):  # an action from the phone is noticed within poll_s seconds; the full sync runs only when one is waiting
            from needful.sync import worker as sync_worker

            def _peek() -> bool:
                if runner.lock_holder(
                    s.root / "data" / "jobs.lock"
                ):  # a long job is working: its own between-jobs pass collects the action
                    return False
                c = db.connect(db_path)
                try:
                    return sync_worker.peek(s.root, s.cfg, c)
                finally:
                    c.close()

            background.start_poller(_peek, lambda: app.state.run_jobs(only="sync_cloud"), poll_s)
    uvicorn.run(app, host=s.cfg["server"]["host"], port=s.cfg["server"]["port"], log_config=None, access_log=False)
