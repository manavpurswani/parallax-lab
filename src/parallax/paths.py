"""Where the lab keeps local data. Everything here is gitignored (see .gitignore: data/)."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    """Root of the local store. Override with PARALLAX_DATA (tests use a temp dir)."""
    root = Path(os.environ.get("PARALLAX_DATA", REPO_ROOT / "data")).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def sub(*parts: str) -> Path:
    p = data_dir().joinpath(*parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


def videos_dir() -> Path:
    return sub("store", "videos")


def runs_dir() -> Path:
    return sub("runs")


def labels_dir() -> Path:
    return sub("labels")


def exports_dir() -> Path:
    return sub("exports")


def datasets_dir() -> Path:
    return sub("datasets")


def cache_dir() -> Path:
    return sub("cache")


def cards_dir() -> Path:
    return REPO_ROOT / "models" / "cards"


def schemas_dir() -> Path:
    return REPO_ROOT / "schemas"
