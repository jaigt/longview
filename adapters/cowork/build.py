"""Build the Cowork plugin file: dist/longview.plugin (a zip).

    uv run python adapters/cowork/build.py [--out DIR]

It combines adapters/cowork/plugin/ (manifest, the longview-cli skill, the environment check) with the
shared skills/ folder and a wheel of the CLI built by `uv build`. There is no bin/ folder: Claude's
plugin validator says claude.ai and Cowork refuse a plugin that has one, so the CLI ships as a wheel
that the longview-cli skill installs inside the session.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "adapters" / "cowork" / "plugin"
SKIP = {".DS_Store", "__pycache__"}


def version() -> str:
    import tomllib
    return tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["version"]


def build(out_dir: Path) -> Path:
    manifest = json.loads((SOURCE / ".claude-plugin" / "plugin.json").read_text())
    if manifest["version"] != version():
        sys.exit(f"adapters/cowork/plugin/.claude-plugin/plugin.json version {manifest['version']} "
                 f"differs from pyproject.toml {version()}; make them equal")
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "plugin"
        shutil.copytree(SOURCE, stage, ignore=shutil.ignore_patterns(*SKIP))
        for skill in sorted((REPO / "skills").iterdir()):
            if (skill / "SKILL.md").is_file():
                if (stage / "skills" / skill.name).exists():
                    sys.exit(f"skill {skill.name} exists in both skills/ and the Cowork plugin source")
                shutil.copytree(skill, stage / "skills" / skill.name, ignore=shutil.ignore_patterns(*SKIP))
        (stage / "vendor").mkdir()
        subprocess.run(["uv", "build", "--wheel", "--out-dir", str(stage / "vendor"), str(REPO)],
                       check=True, stdout=subprocess.DEVNULL)
        wheels = list((stage / "vendor").glob("longview-*.whl"))
        if len(wheels) != 1:
            sys.exit(f"expected one wheel, found {[w.name for w in wheels]}")
        for extra in (stage / "vendor").iterdir():
            if extra.suffix != ".whl":
                extra.unlink()
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / f"{manifest['name']}.plugin"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(stage.rglob("*")):
                if p.is_file():
                    info = zipfile.ZipInfo.from_file(p, p.relative_to(stage).as_posix())
                    if p.suffix == ".sh":
                        info.external_attr = 0o100755 << 16
                    z.writestr(info, p.read_bytes(), zipfile.ZIP_DEFLATED)
        return target


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(REPO / "dist"), help="output folder (default: dist/)")
    target = build(Path(ap.parse_args().out))
    with zipfile.ZipFile(target) as z:
        names = z.namelist()
    print(f"{target} ({len(names)} files, {target.stat().st_size // 1024} KiB)")
    for n in names:
        if n.endswith(("SKILL.md", "plugin.json", ".whl")):
            print(f"  {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
