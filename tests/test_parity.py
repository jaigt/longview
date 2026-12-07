"""Replays saved inputs through the original tracker and this one and compares everything they write.

Skipped unless LONGVIEW_PARITY_DIR points at a directory holding:
  old/mos_tracker.py   the original single-file tracker
  ws/                  a workspace copy: longview.yaml, levels + prose files, state, alerts log, inputs
  cases.json           [{id, date, quotes, positions|null, home[], fx[], overrides[]?}], paths relative to ws/
Everything runs on temp copies; nothing in ws/ is modified.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from longview.cli import main as new_main

PARITY = os.environ.get("LONGVIEW_PARITY_DIR")
pytestmark = pytest.mark.skipif(not PARITY, reason="LONGVIEW_PARITY_DIR not set")

if PARITY:
    ROOT = Path(PARITY)
    CASES = json.loads((ROOT / "cases.json").read_text())
else:
    CASES = []


def _args(case, cmd, extra, base):
    a = [cmd, "--quotes", str(base / case["quotes"]), "--date", case["date"]]
    for h in case.get("home", []):
        a += ["--home", h]
    for f in case.get("fx", []):
        a += ["--fx", f]
    for o in case.get("overrides", []):
        a += ["--quote", o]
    if case.get("positions"):
        a += ["--positions", str(base / case["positions"])]
    return a + extra


def run_old(base: Path, args):
    p = subprocess.run([sys.executable, str(ROOT / "old" / "mos_tracker.py"), "--vault", str(base), *args],
                       capture_output=True, text=True)
    return p.returncode, p.stdout


def run_new(base: Path, args, capsys):
    capsys.readouterr()
    code = new_main(["tracker", "--workspace", str(base), *args])
    return code, capsys.readouterr().out


@pytest.fixture
def pair(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    shutil.copytree(ROOT / "ws", old)
    shutil.copytree(ROOT / "ws", new)
    return old, new


def _same_files(old: Path, new: Path, rel: str):
    assert (old / rel).read_bytes() == (new / rel).read_bytes(), rel


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
class TestParity:
    def test_render(self, case, pair, capsys):
        old, new = pair
        co, oo = run_old(old, _args(case, "render", ["--json", str(old / "o.json")], old))
        cn, on = run_new(new, _args(case, "render", ["--json", str(new / "o.json")], new), capsys)
        assert (co, oo) == (cn, on)
        assert json.loads((old / "o.json").read_text()) == json.loads((new / "o.json").read_text())

    def test_render_commit(self, case, pair, capsys):
        old, new = pair
        co, oo = run_old(old, _args(case, "render", ["--commit"], old))
        cn, on = run_new(new, _args(case, "render", ["--commit"], new), capsys)
        assert (co, oo) == (cn, on)
        _same_files(old, new, "Briefs/.state/mos-state.json")
        # a second commit the same day must stay identical (idempotent clocks)
        run_old(old, _args(case, "render", ["--commit"], old))
        run_new(new, _args(case, "render", ["--commit"], new), capsys)
        _same_files(old, new, "Briefs/.state/mos-state.json")

    def test_watch(self, case, pair, capsys):
        old, new = pair
        assert run_old(old, _args(case, "watch", [], old)) == run_new(new, _args(case, "watch", [], new), capsys)

    def test_watch_append(self, case, pair, capsys):
        old, new = pair
        for _ in range(2):  # second pass exercises the duplicate guard
            ro = run_old(old, _args(case, "watch", ["--append-alerts"], old))
            rn = run_new(new, _args(case, "watch", ["--append-alerts"], new), capsys)
            assert ro == rn
        _same_files(old, new, "Research/alerts-log.md")


def test_check_and_clock(pair, capsys):
    old, new = pair
    key = sorted(json.loads((old / "Briefs/.state/mos-state.json").read_text())["clocks"])[0]
    for args in (["check"], ["clock"], ["clock", key, "--set", "2", "--since", "2026-09-20"]):
        assert run_old(old, args) == run_new(new, args, capsys)
    _same_files(old, new, "Briefs/.state/mos-state.json")
