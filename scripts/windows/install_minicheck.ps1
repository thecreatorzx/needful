# Optional: installs the MiniCheck claim checker (see src/needful/content/minicheck.py). Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File scripts\windows\install_minicheck.ps1
# What it downloads (third-party code and weights, so read this first):
#   1. torch, CUDA 12.4 build, from the official PyTorch index (about 2.5 GB), so the model can run on your NVIDIA GPU. The app starts it
#      only when the machine is idle and the GPU has room (Ollama is not holding its model), else on 2 CPU threads, and it exits when done.
#   2. the `minicheck` package from github.com/Liyan06/MiniCheck, pinned to ONE reviewed commit (not the moving main branch), plus its
#      PyPI dependencies (transformers, nltk, datasets, pandas, numpy, openai). The package is small, was read before being pinned, and
#      only makes a network call to fetch NLTK sentence data.
#   3. NLTK sentence data (punkt), once.
#   4. the model lytang/MiniCheck-Flan-T5-Large (MIT licence, 3.1 GB) from Hugging Face, into data\models\minicheck. It is a PyTorch
#      .bin file (pickle format); current transformers loads such files in the restricted weights-only mode.
# It prints counts and pass/fail only. If you ever run `uv sync`, run this script again (uv sync removes packages it does not manage).
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $root
$pin = "b58b9fa69acbd1015ec970fa65dd752413a053d2"

if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Write-Host "FAIL  git is not installed (needed to fetch the pinned MiniCheck commit)"; exit 1 }
Write-Host "[1/4] torch (CUDA 12.4 build) ..."
uv pip install "torch>=2.6" --index-url https://download.pytorch.org/whl/cu124
if ($LASTEXITCODE -ne 0) { Write-Host "FAIL  torch install"; exit 1 }
uv run --no-sync python -c "import torch; print('torch', torch.__version__, '| cuda available:', torch.cuda.is_available())"
Write-Host "[2/4] minicheck at commit $pin ..."
uv pip install "minicheck @ git+https://github.com/Liyan06/MiniCheck.git@$pin"
if ($LASTEXITCODE -ne 0) { Write-Host "FAIL  minicheck install"; exit 1 }
Write-Host "[3/4] NLTK sentence data ..."
uv run --no-sync python -c "import nltk; ok=[nltk.download(x, quiet=True) for x in ('punkt','punkt_tab')]; print('PASS  nltk data', all(ok))"
Write-Host "[4/4] model download and one test score (the first run downloads 3.1 GB, then it is cached) ..."
Write-Host "      (close games and heavy apps first so the test can use the GPU; Ollama may keep its model for 2 minutes)"
$py = @'
import time
from minicheck.minicheck import MiniCheck
t = time.time()
m = MiniCheck(model_name="flan-t5-large", cache_dir="data/models/minicheck")
doc = "The central bank said the policy rate remained at 6.5 percent for the quarter."
good = m.score(docs=[doc], claims=["The policy rate was held at 6.5 percent this quarter."])
bad = m.score(docs=[doc], claims=["The policy rate was cut to 4 percent this quarter."])
print("PASS  model loaded and scored in %.0f s on %s" % (time.time() - t, str(m.model.model.device)))
print("supported claim  probability %.2f (want high)" % float(good[1][0]))
print("unsupported claim probability %.2f (want low)" % float(bad[1][0]))
'@
$py | uv run --no-sync python -
if ($LASTEXITCODE -ne 0) { Write-Host "FAIL  model test (send me data\claude_logs.txt after the next claim check, or the lines above)"; exit 1 }
Write-Host ""
Write-Host "Done. To turn it on, add this to config.local.yaml, then restart the app:"
Write-Host "  claims: {minicheck: {enabled: true}}"
