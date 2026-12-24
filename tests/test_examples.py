"""The sample workspace the README links to stays valid and free of personal details."""
import re
import shutil
from pathlib import Path

from longview.cli import main

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "sample-workspace"


def test_sample_workspace_and_its_brief_validate(tmp_path, capsys):
    ws = tmp_path / "ws"
    shutil.copytree(SAMPLE, ws)
    assert main(["tracker", "--workspace", str(ws), "check"]) == 0
    for brief in sorted((ws / "briefs").glob("brief-*.md")):
        code = main(["validate", "--workspace", str(ws), "--brief", str(brief)])
        assert code == 0, capsys.readouterr().out


def test_sample_workspace_has_no_contact_or_local_paths():
    for p in SAMPLE.rglob("*"):
        if p.is_file():
            text = p.read_text(errors="ignore")
            assert not re.search(r"^\s*sec_contact:|/Users/|/private/|@gmail\.", text, re.M), p
