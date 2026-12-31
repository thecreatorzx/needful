"""Local LLM adapter. All Ollama calls go through here; tests use FakeLLM.

Uses urllib (stdlib) on purpose: only egress.py and fetch.py may import httpx.
"""

import hashlib
import json
import logging
import re
import time
import urllib.request
from pathlib import Path
from typing import Protocol

from needful import claude_log
from needful.logs import describe

log = logging.getLogger("needful.llm")


class LLM(Protocol):
    def chat_json(self, system: str, user: str, schema: dict, purpose: str) -> dict: ...


def request_key(system: str, user: str, purpose: str) -> str:
    return hashlib.sha256(f"{purpose}\n{system}\n{user}".encode()).hexdigest()[:16]


def model_tag(name: str) -> str:
    """A model name as a log value: the log keeps only [a-z][a-z0-9_]{0,31}, so 'qwen3.5:4b' becomes 'qwen3_5_4b'."""
    return re.sub(r"[^a-z0-9_]", "_", str(name).rsplit("/", 1)[-1].lower()).lstrip("_0123456789")[:32] or "model"


class OllamaLLM:
    def __init__(
        self,
        url: str,
        model: str,
        keep_alive: str = "2m",
        num_ctx: int = 4096,
        num_thread: int | None = None,
        think: bool | None = None,
    ):
        self.url, self.model, self.keep_alive, self.num_ctx = url.rstrip("/"), model, keep_alive, num_ctx
        self.think = think  # False turns a reasoning model's thinking off (faster, no thinking text before the JSON); None sends nothing
        self.num_thread = num_thread  # optional cap on CPU threads (less heat when part of the model runs on the CPU)

    def chat_json(self, system: str, user: str, schema: dict, purpose: str) -> dict:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "format": schema,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": 0,
                "num_ctx": self.num_ctx,
                **({"num_thread": self.num_thread} if self.num_thread else {}),
            },
            **({"think": self.think} if self.think is not None else {}),
        }
        req = urllib.request.Request(
            f"{self.url}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
        )
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=300) as r:  # localhost only
                data = json.loads(r.read())
                out = json.loads(data["message"]["content"])
        except Exception as e:  # noqa: BLE001 - logged, then re-raised for the caller to handle
            log.warning("ollama %s failed after %.1fs: %s", purpose, time.time() - t0, describe(e))
            claude_log.note("ollama_failed", purpose=purpose, seconds=time.time() - t0)
            claude_log.error("ollama_failed", e)
            raise
        share = self._gpu_share()
        log.info("ollama %s ok in %.1fs, model on gpu=%s, num_ctx=%d", purpose, time.time() - t0, share, self.num_ctx)
        ns = lambda k: int(data.get(k) or 0) if isinstance(data.get(k), (int, float)) else 0  # noqa: E731  Ollama's own timings and token counts
        claude_log.note(
            "ollama_ok",
            purpose=purpose,
            model=model_tag(self.model),
            seconds=time.time() - t0,
            num_ctx=self.num_ctx,
            load_ms=ns("load_duration") // 1_000_000,
            prompt_tok=ns("prompt_eval_count"),
            out_tok=ns("eval_count"),
            thinking=bool((data.get("message") or {}).get("thinking")),
            gpu_pct=int(share[:-1]) if share.endswith("%") else None,
        )
        return out

    def _gpu_share(self) -> str:
        """How much of the loaded model sits in GPU memory (Ollama /api/ps); the rest runs on the CPU."""
        try:
            with urllib.request.urlopen(f"{self.url}/api/ps", timeout=3) as r:
                for m in json.loads(r.read()).get("models", []):
                    names = {m.get("name"), m.get("model")}
                    if self.model in names or (":" not in self.model and f"{self.model}:latest" in names):
                        return f"{round(100 * m['size_vram'] / m['size'])}%"
        except Exception:  # noqa: BLE001
            pass
        return "unknown"


class FakeLLM:
    """Replays recorded JSON replies from fixtures_dir/<purpose>/<key>.json, else a named default."""

    def __init__(self, fixtures_dir: Path, defaults: dict[str, dict] | None = None):
        self.dir, self.defaults, self.calls = Path(fixtures_dir), defaults or {}, []

    def chat_json(self, system: str, user: str, schema: dict, purpose: str) -> dict:
        key = request_key(system, user, purpose)
        self.calls.append((purpose, key))
        f = self.dir / purpose / f"{key}.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
        if purpose in self.defaults:
            return self.defaults[purpose]
        raise KeyError(f"no recorded reply for purpose={purpose} key={key}")
