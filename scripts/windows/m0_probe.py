"""M0 probes: Ollama JSON-schema answer and FastEmbed on CPU. Prints PASS/FAIL lines only."""

import json
import sys
import urllib.request


def show(status: str, name: str, detail: str = "") -> None:
    print(f"{status:<5} {name:<28} {detail}", flush=True)


def probe_ollama() -> None:
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}, "n": {"type": "integer"}},
        "required": ["ok", "n"],
    }
    body = {
        "model": "llama3.1:8b",
        "stream": False,
        "format": schema,
        "keep_alive": "30s",
        "messages": [{"role": "user", "content": "Reply with ok=true and n=7."}],
        "options": {"temperature": 0},
    }
    try:
        req = urllib.request.Request(
            "http://localhost:11434/api/chat",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=300) as r:
            out = json.loads(json.loads(r.read())["message"]["content"])
        good = isinstance(out.get("ok"), bool) and isinstance(out.get("n"), int)
        show("PASS" if good else "FAIL", "ollama_json_schema", f"keys={sorted(out)}")
    except Exception as e:  # noqa: BLE001
        show("FAIL", "ollama_json_schema", type(e).__name__)


def probe_fastembed() -> None:
    """CPU embedding is the decision (GPU stays free for the 8B model), so this tests CPU only."""
    try:
        from fastembed import TextEmbedding

        m = TextEmbedding("BAAI/bge-small-en-v1.5", providers=["CPUExecutionProvider"])
        vec = next(iter(m.embed(["hello needful"])))
        show("PASS" if len(vec) == 384 else "FAIL", "fastembed_cpu", f"dim={len(vec)}")
    except Exception as e:  # noqa: BLE001
        show("FAIL", "fastembed_cpu", type(e).__name__)


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("ollama", "all"):
        probe_ollama()
    if which in ("fastembed", "all"):
        probe_fastembed()
    sys.exit(0)
