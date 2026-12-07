"""`longview init`: a new workspace from templates/workspace/ plus a method preset.

A preset is a folder under presets/ with a `preset.yaml` that maps its files onto workspace paths::

    description: one line
    files:
      longview.example.yaml: longview.yaml
      philosophy.md: context/philosophy.md

Preset files win over template files at the same path. `init` never overwrites: it refuses when the
target already holds a longview.yaml or any file it would write.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Dict, List

import yaml

from .config import CONFIG_NAME, ConfigError, load_config, load_notes_config

SKIP_NAMES = {"__pycache__", ".DS_Store"}


def resource_dir(name: str) -> Path:
    """templates/ or presets/: bundled into the wheel under longview/_bundled, else the source checkout."""
    here = Path(__file__).resolve().parent
    for cand in (here / "_bundled" / name, here.parents[1] / name):
        if cand.is_dir():
            return cand
    raise ConfigError(f"cannot find the bundled {name}/ folder; is longview installed correctly?")


def available_presets() -> List[str]:
    return sorted(p.name for p in resource_dir("presets").iterdir() if (p / "preset.yaml").exists())


def plan(preset: str) -> Dict[str, Path]:
    """Workspace-relative path -> source file."""
    tmpl = resource_dir("templates") / "workspace"
    out: Dict[str, Path] = {}
    for src in sorted(tmpl.rglob("*")):
        if src.is_file() and not (set(src.relative_to(tmpl).parts) & SKIP_NAMES):
            out[src.relative_to(tmpl).as_posix()] = src
    own = Path(preset).expanduser()
    pdir = own if (own / "preset.yaml").is_file() else resource_dir("presets") / preset  # a folder, or a bundled name
    manifest = pdir / "preset.yaml"
    if not manifest.exists():
        raise ConfigError(f"unknown preset '{preset}' (available: {', '.join(available_presets())}, or a folder "
                          "holding a preset.yaml)")
    files = (yaml.safe_load(manifest.read_text()) or {}).get("files") or {}
    for src, dest in files.items():
        if not (pdir / src).is_file():
            raise ConfigError(f"preset {preset}: {src} is listed in preset.yaml but missing")
        out[str(dest)] = pdir / src
    if CONFIG_NAME not in out:
        raise ConfigError(f"preset {preset}: no file maps to {CONFIG_NAME}")
    return out


def init_workspace(target: Path, preset: str = "quality-mos") -> List[str]:
    target = Path(target).expanduser().resolve()
    if (target / CONFIG_NAME).exists():
        raise ConfigError(f"{target} is already a longview workspace ({CONFIG_NAME} exists); refusing to overwrite")
    files = plan(preset)
    clashes = sorted(rel for rel in files if (target / rel).exists())
    if clashes:
        raise ConfigError(f"{target} already has files init would write: {', '.join(clashes)}; refusing to overwrite")
    for rel, src in files.items():
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    cfg = load_config(target)
    notes = load_notes_config(cfg)
    from .validate import tracker_dir
    for d in (cfg.state_dir, tracker_dir(cfg), notes.research_dir, notes.journal_dir, notes.briefs_dir):
        if d is not None:
            d.mkdir(parents=True, exist_ok=True)
    return sorted(files)
