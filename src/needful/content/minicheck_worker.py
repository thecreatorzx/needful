"""The MiniCheck model, in its OWN short-lived process (started and stopped by minicheck.Scorer; never imported by the app).
Why a separate process: the video memory is given back the moment it exits (Ollama needs it), a model crash or out-of-memory cannot
take the app down, the 3 GB of third-party model code and weights stay out of the app's memory, and the device is fixed by the
environment it is started with (CUDA_VISIBLE_DEVICES, OMP_NUM_THREADS) before torch ever loads.
Protocol: one JSON object per line on stdin ({"docs": [...], "claims": [...]}); each answer is one line on stdout starting with '@@'
({"ready": true, "device": "cuda"} once, then {"probs": [...]} or {"error": "<code>"}). Anything the libraries print goes to stderr."""

import json
import os
import sys


def main(argv: list[str]) -> int:
    out = sys.stdout
    sys.stdout = sys.stderr  # a stray print from a library must never corrupt the protocol

    def say(obj) -> None:
        out.write("@@" + json.dumps(obj) + "\n")
        out.flush()

    try:
        os.nice(10) if hasattr(
            os, "nice"
        ) else None  # polite to the user's own work (Windows: set by the parent at start)
    except OSError:
        pass
    try:
        from minicheck.minicheck import MiniCheck  # noqa: PLC0415

        model = MiniCheck(model_name="flan-t5-large", cache_dir=(argv[1] if len(argv) > 1 and argv[1] else None))
        device = str(getattr(getattr(model.model, "model", None), "device", "unknown")).split(":")[0]
    except ImportError:
        say({"error": "not_installed"})
        return 1
    except Exception as e:  # noqa: BLE001
        say({"error": ("load_" + type(e).__name__.lower())[:30]})
        return 1
    say({"ready": True, "device": device})
    for line in sys.stdin:
        try:
            req = json.loads(line)
            res = model.score(
                docs=req["docs"], claims=req["claims"]
            )  # (labels, support probabilities, chunks, per-chunk probabilities)
            say({"probs": [float(x) for x in res[1]]})
        except Exception as e:  # noqa: BLE001
            say({"error": "oom" if "out of memory" in str(e).lower() else ("score_" + type(e).__name__.lower())[:30]})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
