"""Build ~/Desktop/needful.zip for transfer to the laptop. Excludes secrets, data and caches.
The zip carries a BUILD file (pack time and file count) so a report can say which build is installed.

Usage: python scripts/pack.py   (run from anywhere)
"""

import fnmatch
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE_DIRS = {
    "data",
    "data-demo",
    "models",
    ".venv",
    "__pycache__",
    ".git",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    ".wrangler",
}
EXCLUDE_GLOBS = [
    ".env",
    ".dev.vars",
    "config.local.yaml",
    "*.db",
    "*.db-wal",
    "*.db-shm",
    "*.zip",
    "*.pyc",
    "claude_logs*",
    "BUILD",
    "wrangler.toml",
]  # wrangler.toml holds YOUR database id: made on the laptop by deploy_worker.ps1


def included(path: Path, root: Path = ROOT) -> bool:
    rel = path.relative_to(root)
    if any(part in EXCLUDE_DIRS for part in rel.parts):
        return False
    return not any(fnmatch.fnmatch(path.name, g) for g in EXCLUDE_GLOBS)


def build(out: Path, root: Path = ROOT) -> int:
    out.unlink(missing_ok=True)
    files = sorted(p for p in root.rglob("*") if p.is_file() and included(p, root))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, Path("needful") / p.relative_to(root))
        z.writestr("needful/BUILD", f"packed {datetime.now():%Y-%m-%d %H:%M}\nfiles {len(files)}\n")
    return len(files)


def main() -> None:
    out = Path.home() / "Desktop" / "needful.zip"  # fixed name and place; always overwritten
    print(f"wrote {out} ({build(out)} files)")


if __name__ == "__main__":
    main()
