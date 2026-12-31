"""Optional second opinion on a claim: MiniCheck-Flan-T5-Large (MIT licence, ~0.8B parameters, runs on the laptop, never sends text anywhere).

Why it exists: the rule check in claims.py proves the cited page contains the FIGURE near some of the claim's WORDS. It cannot tell
"latency fell 35%" from "35% of users complained about latency". MiniCheck reads the passage around the figure and says how likely the
claim is supported by it.

What it may and may not do (code decides, the model only advises):
  * it can NEVER confirm a claim whose figure is absent from the cited page (the rules still run first and still need the figure);
  * a rule-"confirmed" claim whose best passage scores below `low` is downgraded to "inconclusive" (not counted as good);
  * a rule-"inconclusive" claim (figure present, words not near) whose best passage scores at or above `high` becomes "confirmed";
  * anything else, or any failure (not installed, not downloaded, error), leaves the rule result exactly as it was.
Off by default (config `claims.minicheck.enabled`). Where it runs: the job only starts when the machine is idle (not on battery, GPU
and CPU below their busy thresholds: jobs/runner.py). Then it uses the GPU when at least `min_vram_mb` of video memory is free (that is
NOT the case while Ollama still holds its model: it then waits for the model to leave), else 2 CPU threads at low priority. The model
lives in its own process (minicheck_worker.py) that exits when the job ends, so the video memory is released at once.
Passages are public cited-page text and public claim text only: nothing from the journal or profile ever reaches this module."""

import json
import os
import queue
import subprocess
import sys
import threading

from needful import claude_log
from needful.jobs import system

REPO = (
    "https://github.com/Liyan06/MiniCheck"  # installed by scripts/windows/install_minicheck.ps1 at one reviewed commit
)
MODEL = "flan-t5-large"
WINDOW = 700  # characters kept on each side of a place where the figure appears
MAX_PASSAGES = 3  # per claim: the model is slow on a CPU, and the first matches are enough
MAX_PASSAGE = 1800


def passages(text: str, figure: str, norm, fig_re) -> list[str]:
    """Up to MAX_PASSAGES windows of the page around each place the figure appears (overlapping windows merged)."""
    t = norm(text)
    spans: list[list[int]] = []
    for m in fig_re(figure).finditer(t):
        lo, hi = max(0, m.start() - WINDOW), min(len(t), m.end() + WINDOW)
        if spans and lo <= spans[-1][1]:
            spans[-1][1] = hi
        else:
            spans.append([lo, hi])
    return [t[a:b][:MAX_PASSAGE] for a, b in spans[:MAX_PASSAGES]]


DEFER = (
    object()
)  # best() answer: "not now" (it would have to use a busy CPU); the claim is left unchecked and tried again next run


class _Fail(Exception):
    pass


class _Proc:
    """The worker process and its answers. A reader thread lets every wait have a time limit."""

    def __init__(self, command: list[str], env: dict):
        flags = (0x08000000 | 0x00004000) if os.name == "nt" else 0  # no console window, below-normal priority
        self.p = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env=env,
            creationflags=flags,
        )
        self.q: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        for line in self.p.stdout:
            if line.startswith("@@"):
                try:
                    self.q.put(json.loads(line[2:]))
                except ValueError:
                    pass
        self.q.put({"error": "exited"})

    def ask(self, obj: dict, timeout: float) -> dict:
        try:
            self.p.stdin.write(json.dumps(obj) + "\n")
            self.p.stdin.flush()
        except OSError:
            return {"error": "exited"}
        return self.wait(timeout)

    def wait(self, timeout: float) -> dict:
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return {"error": "timeout"}

    def close(self, kill: bool = False) -> None:
        try:
            if kill:
                self.p.kill()
            self.p.stdin.close()
            self.p.wait(timeout=8)
        except (OSError, subprocess.SubprocessError):
            self.p.kill()


class Scorer:
    """Starts the worker on the first use and stops it in close(). `best` never raises; after one failure it returns None for the rest of the run."""

    def __init__(
        self,
        low: float = 0.35,
        high: float = 0.8,
        device: str = "auto",
        cache_dir: str | None = None,
        threads: int = 2,
        min_vram_mb: int = 2500,
        command: list[str] | None = None,
        free_vram=None,
        ready_timeout: float = 1800,
        reply_timeout: float = 180,
        cpu_busy_pct: int = 75,
        cpu_busy=None,
    ):
        self.low, self.high, self.device, self.cache_dir, self.threads, self.min_vram_mb = (
            low,
            high,
            device,
            cache_dir,
            threads,
            min_vram_mb,
        )
        self.command, self.free_vram = command, free_vram or system.gpu_free_mb
        self.cpu_busy = cpu_busy or (lambda: system.cpu_busy(cpu_busy_pct))
        self.deferred = False  # sticky for the run: the CPU was busy and there was no room on the GPU
        self.ready_timeout, self.reply_timeout = ready_timeout, reply_timeout
        self._proc: _Proc | None = None
        self.device_used: str | None = None
        self.failed: str | None = None  # a short code once something failed; the rule results stand

    def _pick(self) -> str:
        if self.device == "cpu":
            return "cpu"
        free = self.free_vram()
        return "cuda" if free is not None and free >= self.min_vram_mb else "cpu"

    def _start(self, dev: str) -> None:
        env = dict(os.environ, HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
        if dev == "cpu":
            env["CUDA_VISIBLE_DEVICES"] = (
                "-1"  # the library picks a GPU on its own ("auto"); this hides it before torch starts
            )
            env["OMP_NUM_THREADS"] = str(self.threads)  # a few cores only, so the laptop stays usable while it works
        command = self.command or [sys.executable, "-m", "needful.content.minicheck_worker", self.cache_dir or ""]
        self._proc = _Proc(command, env)
        r = self._proc.wait(self.ready_timeout)  # the first ever start also downloads the model
        if not r.get("ready"):
            code = str(r.get("error") or "start_failed")
            self._stop(kill=True)
            raise _Fail(code)
        self.device_used = str(r.get("device") or dev)
        claude_log.note("minicheck_loaded", device=self.device_used, asked=dev)

    def _stop(self, kill: bool = False) -> None:
        if self._proc is not None:
            self._proc.close(kill)
            self._proc = None

    def best(self, passage_list: list[str], claim: str):
        """The highest 'supported' probability over the passages; None when nothing could be scored; DEFER when it must wait for an idle CPU."""
        if self.deferred:
            return DEFER
        if self.failed or not passage_list or not claim:
            return None
        try:
            for attempt in (0, 1):
                if self._proc is None:
                    dev = self._pick() if attempt == 0 else "cpu"
                    if (
                        dev == "cpu" and self.cpu_busy()
                    ):  # the GPU has no room and the CPU is in use: wait, do not slow the user down
                        self.deferred = True
                        claude_log.note("minicheck_deferred", reason="cpu_busy")
                        return DEFER
                    self._start(dev)
                r = self._proc.ask(
                    {"docs": list(passage_list), "claims": [claim] * len(passage_list)}, self.reply_timeout
                )
                if "probs" in r:
                    probs = [float(p) for p in r["probs"]]
                    return max(probs) if probs else None
                if (
                    r.get("error") == "oom" and attempt == 0
                ):  # Ollama (or the user's own work) took the video memory meanwhile: try the CPU
                    claude_log.note("minicheck_fallback", reason="gpu_out_of_memory")
                    self._stop()
                    continue
                raise _Fail(str(r.get("error") or "bad_reply"))
        except _Fail as e:
            self.failed = str(e)[:30] or "failed"
        except OSError:
            self.failed = "spawn_failed"
        self._stop(kill=True)  # a worker that failed or went silent is not waited for
        claude_log.note("minicheck_unavailable", code=self.failed)
        return None

    def close(self) -> None:
        """Ends the worker, which gives its video memory back."""
        self._stop()


def load(cfg: dict, root=None):
    """A Scorer when `claims.minicheck.enabled` is true, else None (nothing is started, imported or downloaded)."""
    mc = ((cfg or {}).get("claims") or {}).get("minicheck") or {}
    if not mc.get("enabled"):
        return None
    cache = mc.get("cache_dir") or (str(root / "data" / "models" / "minicheck") if root else None)
    return Scorer(
        low=float(mc.get("low", 0.35)),
        high=float(mc.get("high", 0.8)),
        device=str(mc.get("device", "auto")),
        cache_dir=cache,
        threads=int(mc.get("threads", 2)),
        min_vram_mb=int(mc.get("min_vram_mb", 2500)),
        cpu_busy_pct=int(((cfg or {}).get("cpu") or {}).get("busy_threshold_pct", 75)),
    )
