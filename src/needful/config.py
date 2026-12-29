"""Loads config.yaml and areas.yaml from the project root (or NEEDFUL_HOME)."""

import os
from dataclasses import dataclass
from pathlib import Path

import yaml


def project_root() -> Path:
    env = os.environ.get("NEEDFUL_HOME")
    return Path(env) if env else Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    root: Path
    cfg: dict
    areas: dict

    @property
    def db_path(self) -> Path:
        return self.root / "data" / "needful.db"


def _merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        base[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return base


def load(root: Path | None = None) -> Settings:
    root = root or project_root()
    cfg = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8")) or {}
    local = root / "config.local.yaml"  # this machine's overrides; never shipped in the zip
    if local.exists():
        cfg = _merge(cfg, yaml.safe_load(local.read_text(encoding="utf-8")) or {})
    areas = (yaml.safe_load((root / "areas.yaml").read_text(encoding="utf-8")) or {}).get("areas", {})
    if cfg.get("server", {}).get("host") != "127.0.0.1":
        raise ValueError("server.host must be 127.0.0.1 (privacy rule)")
    return Settings(root=root, cfg=cfg, areas=areas)
