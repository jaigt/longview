"""The CLI's guard for the unattended agent run (LONGVIEW_UNATTENDED) and the no-abbreviation parsers."""
import argparse
import hashlib

import pytest

from longview import unattended as U
from longview.cli import build_parser, main
from longview.scaffold import init_workspace


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = (tmp_path / "ws").resolve()
    init_workspace(root)
    (root / "state" / "state.json").write_text("{}\n")
    monkeypatch.chdir(root)          # the agent runs in the workspace; relative paths resolve from here
    monkeypatch.setenv(U.ENV, str(root))
    return root


def _fingerprint(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


REFUSED = [
    (["init", "fresh"], "`longview init`"),
    (["schedule", "install", "--write"], "`longview schedule install`"),
    (["schedule", "run", "brief"], "`longview schedule run`"),
    (["tracker", "set", "ABC", "--fair", "100"], "`longview tracker set`"),
    (["tracker", "clock"], "`longview tracker clock`"),
    (["tracker", "clock", "ABC|t1", "--set", "0"], "`longview tracker clock`"),
    (["tracker", "render", "--commit"], "`tracker render --commit`"),
    (["tracker", "watch", "--append-alerts"], "`tracker watch --append-alerts`"),
    (["watch"], "`longview watch` without --dry-run"),
    (["snapshot", "--quote", "ABC=1"], "`longview snapshot`"),
    (["daily", "--offline-quotes", "research/q.json"], "`daily --offline-quotes`"),
    (["validate", "--accept-alerts-log"], "`--accept-alerts-log`"),
    (["tracker", "render", "--json", "context/levels.yaml"], "--json context/levels.yaml: outside"),
    (["tracker", "render", "--json", "longview.yaml"], "--json longview.yaml: outside"),
    (["tracker", "render", "--json", "holdings.yaml"], "--json holdings.yaml: outside"),
    (["tracker", "render", "--json", "context/philosophy.md"], "outside"),
    (["tracker", "render", "--json", "state/../context/levels.yaml"], "outside"),
    (["tracker", "render", "--json", "state"], "outside"),
    (["tracker", "watch", "--json", "briefs/x.json"], "outside"),
    (["tracker", "render", "--json", "state/state.json"], "the file already exists"),
    (["tracker", "render", "--json", "state/tracker/tracker-2026-03-02.json"], "a folder the CLI reads back"),
    (["tracker", "render", "--json", "state/snapshots/2026-03-01.json"], "a folder the CLI reads back"),
    (["charts", "--out", "context"], "--out context: outside"),
]


@pytest.mark.parametrize("argv,why", REFUSED, ids=[" ".join(a) for a, _ in REFUSED])
def test_each_refused_operation_exits_2_with_one_line_and_changes_nothing(ws, capsys, argv, why):
    before = _fingerprint(ws)
    assert main(argv) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and err.count("\n") == 1 and why in err and U.ENV in err
    assert _fingerprint(ws) == before and not (ws / "fresh").exists()


def test_a_symlink_under_state_cannot_point_the_output_at_a_file_of_record(ws, capsys):
    (ws / "state" / "out.json").symlink_to(ws / "context" / "levels.yaml")
    before = (ws / "context" / "levels.yaml").read_text()
    assert main(["tracker", "render", "--json", "state/out.json"]) == 2
    assert "outside" in capsys.readouterr().err
    assert (ws / "context" / "levels.yaml").read_text() == before


def test_the_run_is_pinned_to_its_workspace(ws, tmp_path, capsys):
    other = tmp_path / "research-copy"
    init_workspace(other)            # e.g. a longview.yaml planted under research/ with its own paths
    for argv in (["status", "--workspace", str(other)], ["tracker", "--workspace", str(other), "render",
                                                         "--json", str(other / "state" / "x.json")]):
        assert main(argv) == 2
        assert "may use only the workspace at" in capsys.readouterr().err
    assert not (other / "state" / "x.json").exists()


def test_a_new_file_under_state_is_written(ws):
    assert main(["tracker", "render", "--json", "state/now.json"]) == 0
    assert (ws / "state" / "now.json").read_text().startswith("{")


ALLOWED = [
    ["daily"], ["daily", "--no-commit"], ["validate"], ["validate", "--brief", "briefs/_template.md"],
    ["status"], ["journal", "due"], ["tracker", "check"], ["tracker", "symbols"], ["tracker", "render"],
    ["tracker", "render", "--quotes", "state/quotes/quotes-2026-03-02.json"],
    ["tracker", "reset-clock", "ABC", "Tier 1"], ["edgar", "filings"], ["valuation", "history", "ABC"],
    ["screen", "divergence"], ["quotes", "fetch"], ["quotes", "fetch", "ABC", "--json"],
    ["snapshot", "diff", "--json"], ["watch", "--dry-run"], ["schedule", "permissions"],
    ["charts", "--out", "state/charts/scratch"], ["tracker", "--workspace", ".", "render"],
]


@pytest.mark.parametrize("argv", ALLOWED, ids=[" ".join(a) for a in ALLOWED])
def test_the_brief_commands_stay_usable(ws, argv):
    assert U.refusal(build_parser().parse_args(argv)) is None


def test_validate_and_status_run_under_the_guard(ws, capsys):
    assert main(["status"]) == 0
    assert main(["validate"]) in (0, 1)   # 1 is a finding on the template workspace, not a refusal
    assert "unattended" not in capsys.readouterr().err


def test_without_the_variable_nothing_is_refused(ws, monkeypatch):
    monkeypatch.delenv(U.ENV)
    assert main(["tracker", "render", "--json", "context/out.json"]) == 0
    assert (ws / "context" / "out.json").exists()


def test_a_bare_flag_value_guards_without_pinning(ws, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(U.ENV, "1")
    other = tmp_path / "other"
    init_workspace(other)
    assert main(["status", "--workspace", str(other)]) == 0
    assert main(["tracker", "render", "--json", "context/levels.yaml"]) == 2
    assert main(["tracker", "render", "--commit"]) == 2


# ---------------------------------------------------------------- abbreviations
def _parsers(p):
    yield p
    for action in p._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub in action.choices.values():
                yield from _parsers(sub)


def test_no_parser_accepts_an_abbreviated_option():
    parsers = list(_parsers(build_parser()))
    assert len(parsers) > 20 and all(p.allow_abbrev is False for p in parsers)


@pytest.mark.parametrize("argv", [["tracker", "render", "--comm"], ["validate", "--accept-alerts"],
                                  ["validate", "--accept"], ["daily", "--offline", "x.json"]])
def test_abbreviations_are_usage_errors_with_or_without_the_guard(ws, monkeypatch, capsys, argv):
    for guarded in (True, False):
        if not guarded:
            monkeypatch.delenv(U.ENV)
        with pytest.raises(SystemExit) as e:
            main(argv)
        assert e.value.code == 2 and "unrecognized arguments" in capsys.readouterr().err
