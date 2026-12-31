"""Detailed benchmark of local Ollama models on what Needful actually asks a model to do. Writes data/modellog.txt (share that file).
  uv run python scripts/model_bench.py                      # the four default models (skips any that are not pulled, and says how to pull them)
  uv run python scripts/model_bench.py --quick               # about half the cases, a few minutes per model
  uv run python scripts/model_bench.py MODEL ... --think-off MODEL ...
Close the Needful app and games first so nothing else uses the GPU. Read-only: no database row or setting is changed.

What is measured, per model, with the same prompts, temperature 0, seed 1 and the app's own num_ctx:
  ACCURACY  tracker labels (30 synthetic + your own rule-labelled pairs, aggregated, names never logged), journal extraction through the app's
            real pipeline (8 synthetic journals: standard, loose times, durations only, future plans, Hinglish, prompt injection, nothing happened,
            and a 800-word 10-episode day), area decision, done/plan/commitment decision, text generation (rule-checked, full text logged), strict
            schema stress, and run-to-run determinism.
  SPEED     seconds per call, generation and prompt tokens per second (from Ollama itself), cold load time, thinking text produced.
  RESOURCES how much of the model sits on the GPU (ollama ps), peak video memory, average GPU use, average and peak CPU, sampled every second.
Everything logged is synthetic text or counts, so the file is safe to share."""

import argparse
import json
import platform
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))
import modelbench_cases as C  # noqa: E402

BENCH_VERSION = "1"
COOL_POLL_S = 5.0  # seconds between temperature checks while waiting for the GPU to cool
COOL_MAX_S = 300  # longest single wait
SETTLE_S = 2.0  # seconds to let video memory settle after unloading a model
DEFAULT_MODELS = ["llama3.1:8b", "qwen3.5:4b", "hf.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-4GB:Q4_K_M", "gemma3:4b"]
RESERVES = ["granite4:3b", "phi4-mini", "nemotron-3.5-bolt:e2b", "llama3.2:3b"]
WEIGHTS = {"labels": 20, "journal": 30, "area": 10, "kind": 10, "gen": 15, "stress": 10, "determinism": 5}


def auto_think_off(model: str) -> bool:
    m = model.lower()
    return (
        "qwen3" in m or "nemotron" in m or "gemma4" in m
    )  # these reason by default; the app needs the JSON, not the thinking


# ------------------------------------------------------------------------------------------------ Ollama access
class Ollama:
    def __init__(self, url: str = "http://localhost:11434", num_ctx: int = 4096, timeout: int = 240):
        self.url, self.num_ctx, self.timeout = url.rstrip("/"), num_ctx, timeout

    def _req(self, path: str, body: dict | None = None, timeout: int | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:  # localhost only
            return json.loads(r.read())

    def version(self) -> str:
        try:
            return str(self._req("/api/version", timeout=5).get("version"))
        except Exception:  # noqa: BLE001
            return "unknown"

    def tags(self) -> set[str]:
        try:
            return {m["name"] for m in self._req("/api/tags", timeout=10).get("models", [])}
        except Exception:  # noqa: BLE001
            return set()

    def installed(self, model: str) -> bool:
        t = self.tags()
        return model in t or (":" not in model and f"{model}:latest" in t)

    def show(self, model: str) -> dict:
        try:
            d = self._req("/api/show", {"model": model}, timeout=20)
            info = d.get("details") or {}
            ctx = next((v for k, v in (d.get("model_info") or {}).items() if k.endswith("context_length")), None)
            return {
                "family": info.get("family"),
                "params": info.get("parameter_size"),
                "quant": info.get("quantization_level"),
                "max_ctx": ctx,
                "capabilities": d.get("capabilities"),
            }
        except Exception:  # noqa: BLE001
            return {}

    def ps(self) -> list[dict]:
        try:
            return self._req("/api/ps", timeout=5).get("models", [])
        except Exception:  # noqa: BLE001
            return []

    def residency(self, model: str) -> dict:
        for m in self.ps():
            if model in (m.get("name"), m.get("model")):
                size, vram = m.get("size") or 0, m.get("size_vram") or 0
                return {
                    "size_mb": round(size / 1e6),
                    "vram_mb": round(vram / 1e6),
                    "gpu_pct": round(100 * vram / size) if size else None,
                }
        return {}

    def unload_all(self) -> None:
        for m in self.ps():
            try:
                self._req("/api/generate", {"model": m.get("name") or m.get("model"), "keep_alive": 0}, timeout=30)
            except Exception:  # noqa: BLE001
                pass

    def chat(self, model: str, system: str, user: str, schema: dict | None, think: bool | None) -> dict:
        body = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "keep_alive": "10m",
            "options": {"temperature": 0, "seed": 1, "num_ctx": self.num_ctx},
        }
        if schema is not None:
            body["format"] = schema
        if think is not None:
            body["think"] = think
        t0 = time.time()
        try:
            r = self._req("/api/chat", body)
        except urllib.error.HTTPError as e:
            if (
                think is not None and e.code == 400
            ):  # a model that has no thinking switch refuses the field: ask again without it
                body.pop("think")
                r = self._req("/api/chat", body)
            else:
                raise
        wall = time.time() - t0
        msg = r.get("message") or {}
        ns = lambda k: (r.get(k) or 0) / 1e9  # noqa: E731
        ev, pe = r.get("eval_count") or 0, r.get("prompt_eval_count") or 0
        return {
            "content": msg.get("content") or "",
            "thinking_chars": len(msg.get("thinking") or ""),
            "wall": wall,
            "load_s": ns("load_duration"),
            "in_tok": pe,
            "out_tok": ev,
            "gen_tps": (ev / ns("eval_duration")) if ns("eval_duration") else None,
            "prefill_tps": (pe / ns("prompt_eval_duration")) if ns("prompt_eval_duration") else None,
        }


class BenchLLM:
    """What the app's code expects (chat_json) on top of the backend, recording the metrics of every call."""

    def __init__(self, backend, model: str, think: bool | None):
        self.backend, self.model, self.think = backend, model, think
        self.calls: list[dict] = []
        self.last: dict = {}
        self.last_parsed = None

    def chat_json(self, system: str, user: str, schema: dict, purpose: str = ""):
        m = self.backend.chat(self.model, system, user, schema, self.think)
        m["purpose"] = purpose
        self.last, self.last_parsed = m, None
        self.calls.append(m)
        txt = m["content"].strip()
        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt)
        try:
            self.last_parsed = json.loads(txt)
        except ValueError as e:
            raise ValueError("model did not return valid JSON") from e
        return self.last_parsed


# ------------------------------------------------------------------------------------------------ resource monitor
def default_probe() -> tuple:
    """(video memory used MB, GPU utilisation %, CPU %, GPU temperature C, GPU power W) right now; any part may be None.
    CPU temperature is not read: Windows gives it only to vendor tools or administrator code, so watch it with your laptop maker's app."""
    mem = util = temp = power = None
    try:
        out = (
            subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=memory.used,utilization.gpu,temperature.gpu,power.draw",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=5,
            )
            .stdout.strip()
            .splitlines()
        )
        parts = [x.strip() for x in out[0].split(",")]
        mem, util, temp = int(parts[0]), int(parts[1]), int(parts[2])
        try:
            power = float(parts[3])
        except (ValueError, IndexError):
            power = None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    try:
        from needful.jobs import system

        cpu = system.cpu_percent(0.25)
    except Exception:  # noqa: BLE001
        cpu = None
    return mem, util, cpu, temp, power


class Monitor:
    def __init__(self, probe=default_probe, every: float = 1.0):
        self.probe, self.every, self.samples, self._stop = probe, every, [], threading.Event()
        self._lock = threading.Lock()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            s = self.probe()
            with self._lock:
                self.samples.append(s)
            self._stop.wait(self.every)

    def start(self):
        self._t.start()

    def stop(self):
        self._stop.set()

    def latest(self) -> tuple:
        with self._lock:
            return self.samples[-1] if self.samples else ()

    def take(self) -> dict:
        """Aggregates of the samples since the last take, then clears them."""
        with self._lock:
            s, self.samples = self.samples, []
        col = lambda i: [x[i] for x in s if len(x) > i and x[i] is not None]  # noqa: E731
        mem, util, cpu, temp, power = col(0), col(1), col(2), col(3), col(4)
        return {
            "n": len(s),
            "vram_peak_mb": max(mem) if mem else None,
            "gpu_avg": round(statistics.mean(util)) if util else None,
            "gpu_peak": max(util) if util else None,
            "cpu_avg": round(statistics.mean(cpu)) if cpu else None,
            "cpu_peak": max(cpu) if cpu else None,
            "temp_peak": max(temp) if temp else None,
            "temp_avg": round(statistics.mean(temp)) if temp else None,
            "power_avg": round(statistics.mean(power)) if power else None,
        }


# ------------------------------------------------------------------------------------------------ logging
class Log:
    def __init__(self, path: Path, echo: bool = True):
        self.path, self.echo = path, echo
        path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, line: str = "", echo: bool | None = None) -> None:
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if self.echo if echo is None else echo:
            print(line, flush=True)


def fmt(v, nd=1):
    return "n/a" if v is None else (f"{v:.{nd}f}" if isinstance(v, float) else str(v))


def pctl(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(p * (len(xs) - 1)))]


# ------------------------------------------------------------------------------------------------ one model
class Run:
    def __init__(
        self,
        backend,
        log: Log,
        monitor: Monitor,
        model: str,
        think: bool | None,
        quick: bool,
        budget_s: float,
        db_labels: int,
        max_temp: int = 0,
    ):
        self.b, self.log, self.mon, self.model, self.think, self.quick, self.budget_s, self.db_labels = (
            backend,
            log,
            monitor,
            model,
            think,
            quick,
            budget_s,
            db_labels,
        )
        self.max_temp, self.cooldowns, self.cooled_s, self.temp_peak = max_temp, 0, 0.0, None
        self.llm = BenchLLM(backend, model, think)
        self.results: list[dict] = []
        self.t_start = time.time()
        self.raw_by_case: dict[str, str] = {}

    def cooldown(self) -> None:
        """Pauses while the GPU is at or above max_temp (so heat throttling does not distort the next cases, and the laptop gets a rest)."""
        if not self.max_temp:
            return
        waited = 0.0
        while waited < COOL_MAX_S:
            t = (self.mon.latest() or (None,) * 4)[3:4]
            if not t or t[0] is None or t[0] < self.max_temp:
                break
            if waited == 0:
                self.cooldowns += 1
                self.log(f"   gpu at {t[0]}C (limit {self.max_temp}C): pausing to cool down", echo=True)
            time.sleep(COOL_POLL_S)
            waited += COOL_POLL_S
            self.cooled_s += COOL_POLL_S

    def over_budget(self) -> bool:
        return time.time() - self.t_start > self.budget_s

    def case(self, cid: str, cat: str, fn, weight: float = 1.0, raw_chars: int = 400) -> None:
        self.cooldown()
        n0 = len(self.llm.calls)
        t0 = time.time()
        err = None
        try:
            score, detail = fn()
        except Exception as e:  # noqa: BLE001 - a failed call is a result (score 0), never a crash of the whole run
            score, detail, err = 0.0, "", f"{type(e).__name__}: {str(e)[:80]}"
        sec = time.time() - t0
        calls = self.llm.calls[n0:]
        in_tok, out_tok = sum(c["in_tok"] for c in calls), sum(c["out_tok"] for c in calls)
        gtps = [c["gen_tps"] for c in calls if c["gen_tps"]]
        raw = self.llm.last.get("content", "") if calls else ""
        self.raw_by_case[cid] = raw
        r = {
            "id": cid,
            "cat": cat,
            "score": score,
            "weight": weight,
            "sec": sec,
            "in_tok": in_tok,
            "out_tok": out_tok,
            "gen_tps": statistics.mean(gtps) if gtps else None,
            "err": err,
            "think_chars": sum(c["thinking_chars"] for c in calls),
        }
        self.results.append(r)
        raw_one = re.sub(r"\s+", " ", raw)[:raw_chars]
        self.log(
            f"[{cid}] score={score:.2f} sec={sec:.1f} in_tok={in_tok} out_tok={out_tok} gen_tps={fmt(r['gen_tps'])} think_chars={r['think_chars']}"
            f"{' ERROR=' + err if err else ''} | {detail} | out={raw_one}",
            echo=False,
        )

    def section(self, name: str, fn) -> None:
        if self.over_budget():
            self.log(f"-- section {name}: SKIPPED (time budget {self.budget_s / 60:.0f} min per model used up)")
            return
        self.mon.take()
        t0 = time.time()
        n0 = len(self.results)
        fn()
        res = self.results[n0:]
        m = self.mon.take()
        avg = statistics.mean(r["score"] for r in res) if res else 0
        self.log(
            f"-- section {name}: cases={len(res)} score={100 * avg:.0f}% time={time.time() - t0:.0f}s | gpu_avg={fmt(m['gpu_avg'])}% gpu_peak={fmt(m['gpu_peak'])}% "
            f"vram_peak={fmt(m['vram_peak_mb'])}MB cpu_avg={fmt(m['cpu_avg'])}% cpu_peak={fmt(m['cpu_peak'])}% gpu_temp_avg={fmt(m['temp_avg'])}C "
            f"gpu_temp_peak={fmt(m['temp_peak'])}C gpu_power_avg={fmt(m['power_avg'])}W ({m['n']} samples)"
        )
        self.temp_peak = max(self.temp_peak or 0, m["temp_peak"] or 0) or None
        self.log(f"   {name}: {100 * avg:.0f}% ({len(res)} cases)", echo=True)

    # ---- sections
    def labels(self):
        from needful.capture import categorize

        items = C.LABELS[::2] if self.quick else C.LABELS
        for i, (app, dom, acc) in enumerate(items):
            self.case(
                f"label-{i:02d}",
                "labels",
                lambda app=app, dom=dom, acc=acc: C.score_label(
                    self.llm.chat_json(
                        categorize.SYSTEM,
                        f"app: {app}\nwebsite: {dom or 'none'}",
                        categorize.LLM_SCHEMA,
                        "tracker_label",
                    ),
                    acc,
                ),
            )
        self.case(
            "label-batch", "labels", lambda: self.batch_labels(categorize, items)
        )  # the app sends 8 pairs per request now
        if self.db_labels:
            self.real_labels(categorize)

    def batch_labels(self, categorize, items):
        ok, total, got_all = 0, 0, {}
        for k in range(0, len(items), 8):
            chunk = items[k : k + 8]
            got = categorize.label_batch(self.llm, [(a, d) for a, d, _ in chunk])
            for j, (_, _, acc) in enumerate(chunk):
                total += 1
                ok += got.get(j) in acc
                got_all[k + j] = got.get(j)
        return ok / total, f"batched answers correct={ok}/{total} missing={sum(v is None for v in got_all.values())}"

    def real_labels(self, categorize):
        try:
            from needful import config, db
            import compare_models

            s = config.load()
            conn = db.connect(s.db_path)
            pairs = compare_models.label_pairs(conn, self.db_labels)
        except Exception:  # noqa: BLE001
            pairs = []
        for i, (app, dom, truth) in enumerate(
            pairs
        ):  # names are never logged: only the index, the answer key and the answer
            self.case(
                f"real-label-{i:02d}",
                "labels",
                lambda app=app, dom=dom, truth=truth: C.score_label(
                    self.llm.chat_json(
                        categorize.SYSTEM,
                        f"app: {app}\nwebsite: {dom or 'none'}",
                        categorize.LLM_SCHEMA,
                        "tracker_label",
                    ),
                    {truth},
                ),
                raw_chars=0,
            )

    def journal(self):
        from needful import config
        from needful.journal import extract

        areas = config.load().areas
        cases = [c for c in C.JOURNALS if not (self.quick and c["id"] == "journal-long-10-episodes")]
        for c in cases:

            def run(c=c):
                res = extract.extract_journal(self.llm, c["text"], date(2026, 12, 3), areas)
                return C.score_journal(c, res, self.llm.last_parsed)

            self.case(c["id"], "journal", run, weight=c.get("weight", 1.0), raw_chars=700)

    def area(self):
        items = C.AREA_CASES[::2] if self.quick else C.AREA_CASES
        for i, (act, exp) in enumerate(items):
            self.case(
                f"area-{i:02d}",
                "area",
                lambda act=act, exp=exp: C.score_choice(
                    self.llm.chat_json(C.AREA_SYSTEM, f"Activity: {act}", C.AREA_SCHEMA, "area"),
                    "area",
                    exp,
                    C.AREA_ALT.get(act, ()),
                ),
                raw_chars=80,
            )

    def kind(self):
        items = C.KIND_CASES[::2] if self.quick else C.KIND_CASES
        for i, (txt, exp) in enumerate(items):
            self.case(
                f"kind-{i:02d}",
                "kind",
                lambda txt=txt, exp=exp: C.score_choice(
                    self.llm.chat_json(C.KIND_SYSTEM, f"Sentence: {txt}", C.KIND_SCHEMA, "kind"),
                    "kind",
                    exp,
                    C.KIND_ALT.get(txt, ()),
                ),
                raw_chars=80,
            )

    def gen(self):
        for g in C.GEN:
            self.case(
                g["id"],
                "gen",
                lambda g=g: C.score_gen(
                    g["id"], self.llm.chat_json(C.GEN_SYSTEM, g["user"], g["schema"], "generation")
                ),
                raw_chars=700,
            )

    def stress(self):
        for i, (txt, want) in enumerate(C.STRESS):
            self.case(
                f"stress-{i}",
                "stress",
                lambda txt=txt, want=want: C.score_stress(
                    self.llm.chat_json(C.STRESS_SYSTEM, txt, C.STRESS_SCHEMA, "stress"), want
                ),
                raw_chars=300,
            )

    def determinism(self):
        """The same input three times must give the same JSON (the app relies on temperature 0). Score = share of inputs with identical answers."""
        from needful.capture import categorize

        probes = [
            (
                "label-netflix",
                lambda: self.llm.chat_json(
                    categorize.SYSTEM, "app: Netflix\nwebsite: netflix.com", categorize.LLM_SCHEMA, "det"
                ),
            ),
            (
                "area-leetcode",
                lambda: self.llm.chat_json(
                    C.AREA_SYSTEM, "Activity: solved binary tree problems on leetcode", C.AREA_SCHEMA, "det"
                ),
            ),
            ("gen-summary", lambda: self.llm.chat_json(C.GEN_SYSTEM, C.GEN[2]["user"], C.GEN[2]["schema"], "det")),
        ]
        for cid, fn in probes:

            def run(fn=fn):
                outs = [json.dumps(fn(), sort_keys=True) for _ in range(3)]
                same = len(set(outs)) == 1
                return (1.0 if same else 0.0), f"identical_3_of_3={same} distinct={len(set(outs))}"

            self.case(f"determinism-{cid}", "determinism", run, raw_chars=200)

    # ---- summary of one model
    def summary(self) -> dict:
        by: dict[str, list[dict]] = {}
        for r in self.results:
            by.setdefault(r["cat"], []).append(r)
        cat = {k: sum(r["score"] * r["weight"] for r in v) / sum(r["weight"] for r in v) for k, v in by.items()}
        used = {k: WEIGHTS[k] for k in cat if k in WEIGHTS}
        overall = sum(cat[k] * w for k, w in used.items()) / sum(used.values()) if used else 0.0
        secs = [r["sec"] for r in self.results if not r["err"]]
        calls = self.llm.calls
        j = next((r for r in self.results if r["id"] == "journal-standard"), None)
        jl = next((r for r in self.results if r["id"] == "journal-long-10-episodes"), None)
        return {
            "model": self.model,
            "overall": overall,
            "cat": cat,
            "cases": len(self.results),
            "errors": sum(1 for r in self.results if r["err"]),
            "sec_median": statistics.median(secs) if secs else None,
            "sec_p90": pctl(secs, 0.9),
            "gen_tps": statistics.median([c["gen_tps"] for c in calls if c["gen_tps"]] or [0]) or None,
            "prefill_tps": statistics.median([c["prefill_tps"] for c in calls if c["prefill_tps"]] or [0]) or None,
            "journal_s": j["sec"] if j else None,
            "journal_long_s": jl["sec"] if jl else None,
            "think_chars": sum(r["think_chars"] for r in self.results),
        }


def run_model(
    backend,
    log: Log,
    monitor: Monitor,
    model: str,
    think: bool | None,
    quick: bool,
    budget_s: float,
    db_labels: int,
    max_temp: int = 0,
) -> dict | None:
    log("")
    log("=" * 100)
    log(f"MODEL {model}   thinking_off={think is False}")
    log("=" * 100)
    if not backend.installed(model):
        log(
            f"NOT INSTALLED: run  ollama pull {model}  and run this script again (it only tests models that are already pulled)."
        )
        return None
    backend.unload_all()
    time.sleep(
        SETTLE_S
    )  # let the video memory settle after unloading, so the next number is what the system itself uses
    p0 = monitor.probe()
    log(
        f"before load: video memory in use={fmt(p0[0])} MB (not the model: Windows and other apps), gpu use={fmt(p0[1])}%, cpu use={fmt(p0[2])}%, "
        f"gpu temp={fmt(p0[3] if len(p0) > 3 else None)}C"
    )
    log(f"info: {json.dumps(backend.show(model))}")
    run = Run(backend, log, monitor, model, think, quick, budget_s, db_labels, max_temp)
    monitor.take()
    try:
        w = backend.chat(
            model,
            "Reply with JSON.",
            "Say hello.",
            {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]},
            think,
        )
        log(f"cold start: wall={w['wall']:.1f}s load={w['load_s']:.1f}s (this call is not scored)")
    except Exception as e:  # noqa: BLE001
        log(f"FAIL  could not run the model at all: {type(e).__name__}: {str(e)[:120]}")
        return {"model": model, "overall": 0.0, "failed": True, "cat": {}, "cases": 0, "errors": 1}
    res = backend.residency(model)
    log(f"residency: {json.dumps(res)}   <- gpu_pct 100 means fully on the GPU; less means the rest runs on the CPU")
    for name in ("labels", "journal", "area", "kind", "gen", "stress", "determinism"):
        run.section(name, getattr(run, name))
    res2 = backend.residency(model) or res
    s = run.summary()
    s.update(
        {
            "gpu_pct": res2.get("gpu_pct"),
            "size_mb": res2.get("size_mb"),
            "vram_mb": res2.get("vram_mb"),
            "temp_peak": run.temp_peak,
            "cooldowns": run.cooldowns,
        }
    )
    log("")
    log(
        f"SUMMARY {model}: overall={100 * s['overall']:.0f}%  "
        + "  ".join(f"{k}={100 * v:.0f}%" for k, v in s["cat"].items())
    )
    log(
        f"  speed: median_call={fmt(s['sec_median'])}s p90={fmt(s['sec_p90'])}s gen={fmt(s['gen_tps'], 0)} tok/s prefill={fmt(s['prefill_tps'], 0)} tok/s "
        f"journal_standard={fmt(s['journal_s'])}s journal_long={fmt(s['journal_long_s'])}s  errors={s['errors']}  thinking_chars={s['think_chars']}"
    )
    leaked = sum(1 for r in run.results if r["think_chars"] > 0)
    timeouts = sum(1 for r in run.results if r["err"] and "Timeout" in r["err"])
    if think is False and leaked:
        log(
            f"  WARNING: thinking was switched off but the model still produced thinking text in {leaked} of {len(run.results)} cases: "
            "this model or file ignores the switch, so it is slower than the config can fix"
        )
    if timeouts:
        log(
            f"  WARNING: {timeouts} call(s) timed out (the model never finished answering): their score is 0 and their time is the timeout"
        )
    log(
        f"  memory: on_gpu={fmt(s['gpu_pct'])}% model_size={fmt(s['size_mb'])}MB in_vram={fmt(s['vram_mb'])}MB   heat: gpu_temp_peak={fmt(s['temp_peak'])}C "
        f"cooldown_pauses={run.cooldowns} ({run.cooled_s:.0f}s)"
    )
    backend.unload_all()
    return s


def comparison(log: Log, rows: list[dict]) -> None:
    rows = [r for r in rows if r and not r.get("failed")]
    log("")
    log("=" * 100)
    log("COMPARISON (first model is the baseline)")
    log("=" * 100)
    if not rows:
        log("no model produced results")
        return
    cats = list(WEIGHTS)
    head = f"{'model':<58}{'overall':>8}" + "".join(f"{c[:7]:>9}" for c in cats)
    log(head)
    for r in rows:
        log(
            f"{r['model'][:57]:<58}{100 * r['overall']:>7.0f}%"
            + "".join(f"{(100 * r['cat'][c]) if c in r['cat'] else float('nan'):>8.0f}%" for c in cats)
        )
    log("")
    log(f"{'model':<58}{'med s':>7}{'p90 s':>7}{'tok/s':>7}{'jrnl s':>8}{'long s':>8}{'on GPU':>8}{'errors':>8}")
    for r in rows:
        log(
            f"{r['model'][:57]:<58}{fmt(r['sec_median']):>7}{fmt(r['sec_p90']):>7}{fmt(r['gen_tps'], 0):>7}{fmt(r['journal_s']):>8}{fmt(r['journal_long_s']):>8}"
            f"{fmt(r.get('gpu_pct')) + '%':>8}{r['errors']:>8}"
        )
    base = rows[0]
    log("")
    for r in rows[1:]:
        d = 100 * (r["overall"] - base["overall"])
        sp = (base["sec_median"] / r["sec_median"]) if base["sec_median"] and r["sec_median"] else None
        log(
            f"vs baseline {base['model']}: {r['model']}  accuracy {d:+.0f} points, speed x{fmt(sp, 2)} (per call), on_gpu {fmt(r.get('gpu_pct'))}% vs {fmt(base.get('gpu_pct'))}%"
        )
    ok = [
        r for r in rows if (r.get("gpu_pct") is None or r["gpu_pct"] >= 90) and r["errors"] <= max(2, r["cases"] // 20)
    ]
    pool = ok or rows
    best_acc = max(pool, key=lambda r: r["overall"])
    near = [
        r for r in pool if r["overall"] >= best_acc["overall"] - 0.03
    ]  # within 3 points of the most accurate: then the fastest wins
    best = min(near, key=lambda r: r["sec_median"] or 1e9)
    log("")
    log(f"MOST ACCURATE (fits mostly on the GPU, few errors): {best_acc['model']} ({100 * best_acc['overall']:.0f}%)")
    log(f"BEST BALANCE (within 3 points of the most accurate, then the fastest): {best['model']}")
    log(
        "The final choice is yours: look at the journal and generation lines above, accuracy differences under about 3 points are within noise."
    )


def header(log: Log, backend, models: list[str], args) -> None:
    gpu = "none found"
    try:
        gpu = (
            subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout.strip()
            or gpu
        )
    except (OSError, subprocess.SubprocessError):
        pass
    log("#" * 100)
    log(f"NEEDFUL MODEL BENCHMARK v{BENCH_VERSION}   run {datetime.now():%Y-%m-%d %H:%M:%S}")
    log(f"python {platform.python_version()} on {platform.platform()}   ollama {backend.version()}   gpu: {gpu}")
    log(
        f"settings: num_ctx={backend.num_ctx} temperature=0 seed=1 quick={args.quick} budget={args.max_minutes} min/model db_labels={args.db_labels} max_gpu_temp={args.max_temp}C"
    )
    log("models: " + ", ".join(f"{m}{' (thinking off)' if m in args.think_off_all else ''}" for m in models))
    p = default_probe() if args.probe_idle else (None,) * 5
    log(
        f"idle machine before any model: video memory in use={fmt(p[0])} MB, gpu use={fmt(p[1])}%, cpu use={fmt(p[2])}%, gpu temp={fmt(p[3])}C, gpu power={fmt(p[4])}W   "
        "(in dGPU mode Windows and your apps use part of the video memory; close them for a fair test)"
    )
    if args.note:
        log(f"note: {args.note}")
    log(
        "Everything below is synthetic text or counts. Tracker labels from your own data are logged by index and answer only (no names)."
    )


def main(argv=None, backend=None, probe=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="*")
    ap.add_argument(
        "--think-off",
        nargs="*",
        default=None,
        help="models to call with thinking off (default: qwen3*, nemotron*, gemma4* automatically)",
    )
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--reserves", action="store_true", help="also test the reserve candidates")
    ap.add_argument("--max-minutes", type=int, default=30, help="time budget per model; remaining sections are skipped")
    ap.add_argument(
        "--db-labels", type=int, default=20, help="how many of your own rule-labelled pairs to add (0 = none)"
    )
    ap.add_argument("--out", default=str(ROOT / "data" / "modellog.txt"))
    ap.add_argument("--url", default="http://localhost:11434")
    ap.add_argument("--num-ctx", type=int, default=4096)
    ap.add_argument("--sample-every", type=float, default=1.0, help="seconds between CPU/GPU samples")
    ap.add_argument(
        "--max-temp", type=int, default=85, help="pause while the GPU is at or above this many C (0 = never pause)"
    )
    ap.add_argument("--note", default="", help='free text for the log header, e.g. "dGPU mode, plugged in"')
    args = ap.parse_args(argv)
    args.probe_idle = probe is None  # tests pass their own probe: no real nvidia-smi call for the header
    models = args.models or (DEFAULT_MODELS + (RESERVES if args.reserves else []))
    args.think_off_all = set(args.think_off) if args.think_off is not None else {m for m in models if auto_think_off(m)}
    backend = backend or Ollama(args.url, args.num_ctx)
    log = Log(Path(args.out))
    header(log, backend, models, args)
    mon = Monitor(probe or default_probe, args.sample_every)
    mon.start()
    rows = []
    try:
        for m in models:
            rows.append(
                run_model(
                    backend,
                    log,
                    mon,
                    m,
                    False if m in args.think_off_all else None,
                    args.quick,
                    args.max_minutes * 60,
                    args.db_labels,
                    args.max_temp,
                )
            )
    finally:
        mon.stop()
    comparison(log, rows)
    print(f"\nDone. Send me this one file: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
