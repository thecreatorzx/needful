"""One-time clean-out of the Learn library: backs up the laptop database, deletes every library article from the CLOUD, then from
this laptop (with all its slides, quiz questions, your quiz answers and helped/meh/no marks). It does NOT touch the cloud's counter
(so new articles keep numbering upward), your phone-sync data, your journals, the tracker, or anything else.

Run on the laptop (the app can be closed):  uv run python scripts\\reset_library.py
It shows the counts and waits for you to type DELETE. The cloud step needs wrangler and cloud\\worker\\wrangler.toml
(deploy_worker.ps1 makes it)."""

import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from needful.content import purge  # noqa: E402


def backup(db_path: Path, now: datetime) -> Path:
    out = db_path.parent / "backups" / f"needful-before-library-reset-{now:%Y%m%d-%H%M%S}.db"
    out.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(out)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    return out


def cloud_delete(root: Path) -> None:
    wr = shutil.which("wrangler")
    cmd = (
        [wr] if wr else ([shutil.which("npx"), "wrangler"] if shutil.which("npx") else None)
    )  # same program the deploy script runs
    worker = root / "cloud" / "worker"
    if not cmd:
        raise SystemExit("Could not find wrangler (the same program deploy_worker.ps1 uses). Nothing was deleted.")
    if not (worker / "wrangler.toml").exists():
        raise SystemExit(
            "cloud\\worker\\wrangler.toml is missing: run scripts\\windows\\deploy_worker.ps1 first. Nothing was deleted."
        )
    print("wrangler may ask you to confirm the remote change: answer y.")
    r = subprocess.run(
        [*cmd, "d1", "execute", "needful", "--remote", "--command", "DELETE FROM library_item"], cwd=worker
    )
    if r.returncode != 0:
        raise SystemExit("The cloud delete failed, so nothing was deleted on this laptop either.")


def reset(
    conn, db_path: Path, root: Path, now: datetime, *, confirm=input, cloud=cloud_delete, say=print
) -> dict | None:
    ids = purge.library_item_ids(conn)
    say(
        f"This will delete {len(ids)} library articles from this laptop and EVERY library article from your cloud. It cannot be undone."
    )
    say("Your journals, tracker data, profile and phone-sync data are not touched.")
    if confirm("Type DELETE to continue, anything else cancels: ").strip() != "DELETE":
        say("Cancelled. Nothing was deleted.")
        return None
    say(f"Backup written to {backup(db_path, now)}")
    cloud(root)
    say("Cloud library emptied.")
    counts = purge.remove_items(conn, ids)
    say("Laptop library emptied: " + ", ".join(f"{k} {v}" for k, v in counts.items() if v))
    return counts


def main() -> None:
    from needful import db

    db_path = ROOT / "data" / "needful.db"
    if not db_path.exists():
        raise SystemExit("No database at data\\needful.db")
    conn = db.connect(db_path)
    reset(conn, db_path, ROOT, datetime.now())


if __name__ == "__main__":
    main()
