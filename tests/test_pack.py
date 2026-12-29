"""The transfer zip must never carry personal data, secrets or local config."""

import importlib.util
import sqlite3
import zipfile
from pathlib import Path

import pytest

SECRET = "SECRET journal words"
PACK = Path(__file__).resolve().parents[1] / "scripts" / "pack.py"


def _pack():
    spec = importlib.util.spec_from_file_location("pack", PACK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _all_bytes(z):
    return b"".join(z.read(n) for n in z.namelist())


def test_zip_leaves_out_data_secrets_and_profile_values(tmp_path):
    root = tmp_path / "proj"
    (root / "data" / "profile").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "spike/s0/.wrangler/state").mkdir(parents=True)
    (root / "spike/s0/node_modules/x").mkdir(parents=True)
    (root / "src/a.py").write_text("print(1)")
    (root / "spike/s0/index.js").write_text("export default {}")
    c = sqlite3.connect(root / "data" / "needful.db")  # a real profile value inside a real db file
    c.execute("CREATE TABLE profile_value(key TEXT, value TEXT)")
    c.execute("INSERT INTO profile_value VALUES ('goal.sentence', ?)", (SECRET,))
    c.commit()
    c.close()
    (root / "data/profile/export.yaml").write_text(SECRET)
    (root / ".env").write_text(SECRET)
    (root / "config.local.yaml").write_text(SECRET)
    (root / "spike/s0/.dev.vars").write_text("TOKEN=" + SECRET)
    (root / "spike/s0/.wrangler/state/d1.sqlite").write_text(SECRET)
    (root / "spike/s0/node_modules/x/i.js").write_text(SECRET)
    (root / "backup.db-wal").write_text(SECRET)
    (root / "data/claude_logs.txt").write_text(SECRET)
    (root / "claude_logs_old.txt").write_text(SECRET)  # excluded by name even outside data/
    (root / "BUILD").write_text("stale")  # a leftover on disk is replaced by the fresh stamp, never copied
    out = tmp_path / "out.zip"
    assert _pack().build(out, root) == 2
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == ["needful/BUILD", "needful/spike/s0/index.js", "needful/src/a.py"]
        assert SECRET.encode() not in _all_bytes(z)
        build = z.read("needful/BUILD").decode()
        assert build.startswith("packed 20") and "files 2" in build and "stale" not in build


def test_real_project_zip_has_no_data_or_db_files(tmp_path):
    p = _pack()
    out = tmp_path / "real.zip"
    p.build(out)
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
    assert names and not [
        n for n in names if "/data/" in n or n.endswith((".db", ".db-wal", ".db-shm", ".env", ".dev.vars"))
    ]
    assert "needful/config.local.yaml" not in names
    assert "needful/cloud/worker/index.js" in names and "needful/cloud/core.js" in names


def test_wrangler_toml_stays_on_the_laptop_but_the_template_and_deploy_script_ship(tmp_path):
    root = tmp_path / "proj"
    (root / "cloud/worker").mkdir(parents=True)
    (root / "scripts/windows").mkdir(parents=True)
    (root / "cloud/worker/wrangler.toml").write_text('database_id = "REAL-ID-123"')
    (root / "cloud/worker/wrangler.template.toml").write_text('database_id = "PASTE_ID_FROM_WRANGLER_D1_CREATE"')
    (root / "scripts/windows/deploy_worker.ps1").write_text("x")
    out = tmp_path / "o.zip"
    _pack().build(out, root)
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        assert (
            "needful/cloud/worker/wrangler.template.toml" in names
            and "needful/scripts/windows/deploy_worker.ps1" in names
        )
        assert not any(n.endswith("/wrangler.toml") for n in names) and b"REAL-ID-123" not in _all_bytes(z)


def test_the_real_template_has_the_placeholder_and_the_deploy_script_reads_the_env_line():
    here = Path(__file__).resolve().parents[1]
    assert "PASTE_ID_FROM_WRANGLER_D1_CREATE" in (here / "cloud/worker/wrangler.template.toml").read_text()
    assert (
        "cloud/worker/wrangler.toml" in (here / ".gitignore").read_text()
    )  # the deploy script writes the real id here: never committed
    ps = (here / "scripts/windows/deploy_worker.ps1").read_text()
    assert (
        "CLOUDFLARE_D1_ID" in ps and "wrangler.template.toml" in ps and "schema.sql" in ps and "wrangler deploy" in ps
    )
