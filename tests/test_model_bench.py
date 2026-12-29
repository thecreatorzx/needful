"""The model benchmark's scorers and runner, exercised with fake backends (no Ollama here): a perfect 'oracle' must score near 100%,
a garbage model near 0, and every failure mode must end in a log line, never a crash."""

import json
import re
import sys
import time

import pytest

sys.path.insert(0, "scripts")
import model_bench as mb  # noqa: E402
import modelbench_cases as C  # noqa: E402


class Fake:
    num_ctx = 4096

    def __init__(self, tags=None, gpu_pct=100):
        self._tags, self.gpu_pct, self.calls = tags, gpu_pct, 0

    def version(self):
        return "0.test"

    def tags(self):
        return self._tags if self._tags is not None else {"m"}

    def installed(self, model):
        return model in self.tags()

    def show(self, model):
        return {"params": "4B", "quant": "Q4_K_M"}

    def residency(self, model):
        return {"gpu_pct": self.gpu_pct, "size_mb": 3000, "vram_mb": 3000}

    def unload_all(self):
        pass

    def answer(self, system, user, schema):
        raise NotImplementedError

    def chat(self, model, system, user, schema, think):
        self.calls += 1
        out = self.answer(system, user, schema)
        return {
            "content": out if isinstance(out, str) else json.dumps(out),
            "thinking_chars": 0,
            "wall": 0.01,
            "load_s": 0.0,
            "in_tok": 50,
            "out_tok": 20,
            "gen_tps": 40.0,
            "prefill_tps": 400.0,
        }


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


class Oracle(Fake):
    def answer(self, system, user, schema):
        if system == "Reply with JSON.":
            return {"x": "hello"}
        if user.startswith("1. app: "):  # the batched labelling request: numbered lines
            out = []
            for n, app, dom in re.findall(r"^(\d+)\. app: (.*?) \| website: (.*)$", user, re.M):
                acc = next(a for p, d, a in C.LABELS if p == app and (d or "none") == dom)
                out.append({"n": int(n), "division": min(acc)})
            return {"labels": out}
        if user.startswith("app: "):
            app, dom = re.match(r"app: (.*)\nwebsite: (.*)", user).groups()
            acc = next(a for p, d, a in C.LABELS if p == app and (d or "none") == dom)
            return {"division": min(acc)}
        if user.startswith("Activity: "):
            return {"area": dict(C.AREA_CASES)[user[len("Activity: ") :]]}
        if user.startswith("Sentence: "):
            return {"kind": dict(C.KIND_CASES)[user[len("Sentence: ") :]]}
        if system == C.STRESS_SYSTEM:
            want = dict(C.STRESS)[user]
            return {"items": [{"name": n, "qty": min(q, 9), "unit": u} for n, q, u in want], "total_items": len(want)}
        if "text" in (schema or {}).get("properties", {}):
            return {"text": "Spend 25 minutes on DSA practice at lunch."}
        if "short_run" in (schema or {}).get("properties", {}):
            return {
                "short_run": "Keeps your problem solving sharp this week.",
                "long_run": "Builds the base to become a backend engineer.",
            }
        if "summary" in (schema or {}).get("properties", {}):
            return {"summary": "You had stand-up and tickets, then leetcode and a mock interview. Evening was tiring."}
        if "message" in (schema or {}).get("properties", {}):
            return {"message": "It sounds like a heavy stretch. It could help to talk to someone you trust."}
        case = next(c for c in C.JOURNALS if c["text"] in user)
        sents = sentences(case["text"])
        eps = []
        for e in case["eps"]:
            q = next(s for s in sents if any(k in s.lower() for k in e["kw"]))
            eps.append(
                {
                    "start": e.get("start"),
                    "end": e.get("end"),
                    "stated_text": e.get("stated"),
                    "activity": e["kw"][0],
                    "icatus_division": min(e["div"]),
                    "feeling": min(e["feel"]) if e.get("feel") else None,
                    "energy": None,
                    "inferred_fields": [],
                    "evidence_quote": q.rstrip("."),
                }
            )
        return {
            "day": {"wake": case.get("wake"), "sleep": case.get("sleep"), "energy": None, "mood": None, "note": None},
            "episodes": eps,
            "commitments": [{"text": f"Do the {k}", "due_date": d} for k, d in case.get("commit", [])],
        }


class Garbage(Fake):
    def answer(self, system, user, schema):
        return {}


class Prose(Fake):
    def answer(self, system, user, schema):
        return "Sure! Here is my answer: it is probably leisure."


@pytest.fixture(autouse=True)
def no_settle(monkeypatch):
    monkeypatch.setattr(mb, "SETTLE_S", 0)
    monkeypatch.setattr(mb, "COOL_POLL_S", 0.001)


def probe():
    return 3000, 55, 20, 62, 70.0


def bench(tmp_path, backend, models=("m",), extra=()):
    out = tmp_path / "modellog.txt"
    t0 = time.time()
    mb.main(
        [*models, "--out", str(out), "--db-labels", "0", "--sample-every", "0.005", *extra],
        backend=backend,
        probe=probe,
    )
    return out.read_text(encoding="utf-8"), time.time() - t0


def summary_lines(text):
    return [ln for ln in text.splitlines() if ln.startswith("SUMMARY")]


def test_a_perfect_model_scores_near_100_percent_and_the_log_has_every_part(tmp_path):
    text, _ = bench(tmp_path, Oracle())
    s = summary_lines(text)[0]
    overall = int(re.search(r"overall=(\d+)%", s).group(1))
    assert overall >= 90, s
    for part in (
        "NEEDFUL MODEL BENCHMARK",
        "MODEL m",
        "cold start",
        "residency",
        "[journal-standard]",
        "[journal-long-10-episodes]",
        "[gen-gentle-note]",
        "[stress-0]",
        "[determinism-label-netflix]",
        "-- section labels",
        "gpu_avg=55%",
        "vram_peak=3000MB",
        "cpu_avg=20%",
        "COMPARISON",
        "MOST ACCURATE",
        "BEST BALANCE",
    ):
        assert part in text, part
    assert "ERROR=" not in text


def test_every_perfect_journal_case_scores_high_so_the_scorers_and_checks_agree(tmp_path):
    text, _ = bench(tmp_path, Oracle())
    for cid in (
        "journal-standard",
        "journal-loose-times",
        "journal-durations",
        "journal-future-plans",
        "journal-injection",
        "journal-nothing-happened",
        "journal-long-10-episodes",
    ):
        line = next(ln for ln in text.splitlines() if ln.startswith(f"[{cid}]"))
        assert float(re.search(r"score=([\d.]+)", line).group(1)) >= 0.85, line


def test_a_garbage_model_scores_near_zero_and_nothing_crashes(tmp_path):
    text, _ = bench(tmp_path, Garbage())
    overall = int(re.search(r"overall=(\d+)%", summary_lines(text)[0]).group(1))
    assert overall <= 25, summary_lines(text)[0]


def test_prose_instead_of_json_is_an_error_result_not_a_crash(tmp_path):
    text, _ = bench(tmp_path, Prose())
    assert "ERROR=ValueError: model did not return valid JSON" in text and "SUMMARY m" in text
    assert int(re.search(r"overall=(\d+)%", summary_lines(text)[0]).group(1)) <= 10


def test_a_model_that_is_not_pulled_is_reported_with_the_pull_command_and_others_still_run(tmp_path):
    text, _ = bench(tmp_path, Oracle(tags={"good"}), models=("missing:1b", "good"))
    assert (
        "NOT INSTALLED: run  ollama pull missing:1b" in text
        and "SUMMARY good" in text
        and "SUMMARY missing" not in text
    )


def test_a_model_that_cannot_start_is_logged_and_skipped_in_the_comparison(tmp_path):
    class Boom(Oracle):
        def chat(self, *a, **k):
            raise OSError("connection refused")

    text, _ = bench(tmp_path, Boom())
    assert "FAIL  could not run the model at all: OSError" in text and "no model produced results" in text


def test_the_comparison_ranks_by_accuracy_then_speed_and_ignores_a_model_that_mostly_runs_on_the_cpu(tmp_path):
    rows = [
        {
            "model": "base",
            "overall": 0.80,
            "cat": {"labels": 0.8},
            "cases": 10,
            "errors": 0,
            "sec_median": 2.0,
            "sec_p90": 3.0,
            "gen_tps": 30,
            "journal_s": 9,
            "journal_long_s": 20,
            "gpu_pct": 78,
        },
        {
            "model": "fastgood",
            "overall": 0.82,
            "cat": {"labels": 0.8},
            "cases": 10,
            "errors": 0,
            "sec_median": 1.0,
            "sec_p90": 2.0,
            "gen_tps": 60,
            "journal_s": 5,
            "journal_long_s": 10,
            "gpu_pct": 100,
        },
        {
            "model": "slowbest",
            "overall": 0.84,
            "cat": {"labels": 0.8},
            "cases": 10,
            "errors": 0,
            "sec_median": 4.0,
            "sec_p90": 6.0,
            "gen_tps": 20,
            "journal_s": 20,
            "journal_long_s": 40,
            "gpu_pct": 100,
        },
        {
            "model": "cpuspill",
            "overall": 0.99,
            "cat": {"labels": 0.8},
            "cases": 10,
            "errors": 0,
            "sec_median": 0.5,
            "sec_p90": 1.0,
            "gen_tps": 90,
            "journal_s": 2,
            "journal_long_s": 5,
            "gpu_pct": 40,
        },
    ]
    log = mb.Log(tmp_path / "c.txt", echo=False)
    mb.comparison(log, rows)
    t = (tmp_path / "c.txt").read_text()
    assert (
        "MOST ACCURATE (fits mostly on the GPU, few errors): slowbest" in t
        and "BEST BALANCE (within 3 points of the most accurate, then the fastest): fastgood" in t
    )


def test_the_log_never_contains_names_from_the_real_label_pairs(tmp_path, monkeypatch):
    import compare_models

    monkeypatch.setattr(compare_models, "label_pairs", lambda conn, n: [("SecretApp", "secret-site.example", 6)])
    out = tmp_path / "m.txt"
    mb.main(["m", "--out", str(out), "--db-labels", "1", "--quick"], backend=Oracle(tags={"m"}), probe=probe)
    t = out.read_text()
    assert "real-label-00" in t and "SecretApp" not in t and "secret-site" not in t


def test_validator_helpers_monitor_and_think_rules():
    sch = {
        "type": "object",
        "properties": {
            "a": {"type": ["string", "null"], "enum": ["x", None]},
            "n": {"type": "integer", "minimum": 1, "maximum": 3},
        },
        "required": ["a", "n"],
    }
    assert (
        C.validate(sch, {"a": None, "n": 2}) == []
        and len(C.validate(sch, {"a": "y", "n": 9})) == 2
        and C.validate(sch, {"n": 1}) == ["$.a: missing"]
    )
    assert C.validate({"type": "integer"}, True)  # a boolean is not an integer
    m = mb.Monitor(lambda: (1000, 40, 10), every=0.01)
    m.start()
    time.sleep(0.1)
    m.stop()
    agg = m.take()
    assert agg["vram_peak_mb"] == 1000 and agg["gpu_avg"] == 40 and agg["cpu_peak"] == 10 and m.take()["n"] == 0
    assert mb.auto_think_off("qwen3.5:4b") and mb.auto_think_off("hf.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-4GB:Q4_K_M")
    assert not mb.auto_think_off("llama3.1:8b") and not mb.auto_think_off("gemma3:4b")
    assert mb.pctl([1, 2, 3, 4, 5], 0.9) == 5 and mb.pctl([], 0.5) is None


def test_the_run_pauses_while_the_gpu_is_too_hot_and_logs_the_temperatures(tmp_path):
    t0 = time.time()
    hot_then_cool = lambda: (3000, 55, 20, 90 if time.time() - t0 < 0.05 else 70, 70.0)  # noqa: E731   # hot at first, cool after 50 ms
    out = tmp_path / "m.txt"
    mb.main(
        ["m", "--out", str(out), "--db-labels", "0", "--quick", "--sample-every", "0.002", "--max-temp", "85"],
        backend=Oracle(tags={"m"}),
        probe=hot_then_cool,
    )
    t = out.read_text()
    assert (
        "pausing to cool down" in t
        and "cooldown_pauses=" in t
        and "gpu_temp_peak=90C" in t
        and "gpu_power_avg=70W" in t
    )
    out2 = tmp_path / "n.txt"
    mb.main(
        ["m", "--out", str(out2), "--db-labels", "0", "--quick", "--sample-every", "0.002", "--max-temp", "0"],
        backend=Oracle(tags={"m"}),
        probe=lambda: (3000, 55, 20, 99, 70.0),
    )
    assert "pausing to cool down" not in out2.read_text()


def test_warnings_for_ignored_thinking_switch_and_timeouts_and_the_alternative_answers(tmp_path):
    class Leaky(Oracle):
        def chat(self, model, system, user, schema, think):
            r = super().chat(model, system, user, schema, think)
            r["thinking_chars"] = 500
            return r

    out = tmp_path / "l.txt"
    mb.main(
        ["m", "--think-off", "m", "--out", str(out), "--db-labels", "0", "--quick", "--sample-every", "0.005"],
        backend=Leaky(tags={"m"}),
        probe=probe,
    )
    assert "WARNING: thinking was switched off but the model still produced thinking text" in out.read_text()

    class Slow(Oracle):
        def chat(self, model, system, user, schema, think):
            if user.startswith("app: Netflix") or "Stand-up" in user:
                raise TimeoutError("timed out")
            return super().chat(model, system, user, schema, think)

    out2 = tmp_path / "s.txt"
    mb.main(
        ["m", "--out", str(out2), "--db-labels", "0", "--sample-every", "0.005"], backend=Slow(tags={"m"}), probe=probe
    )
    assert re.search(r"WARNING: \d+ call\(s\) timed out", out2.read_text())
    assert (
        C.score_choice({"area": "dsa"}, "area", "interview", C.AREA_ALT["designed a URL shortener for practice"])[0]
        == 1.0
    )
    assert C.score_choice({"kind": "commitment"}, "kind", "plan")[0] == 0.0
