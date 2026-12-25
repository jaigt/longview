"""init, validate (workspace rules), journal due, on synthetic data."""
import json
from pathlib import Path

import pytest
import yaml

from longview.cli import main
from longview.notes import JOURNAL_ACTIONS, JOURNAL_STATUSES, PASS_TYPES, RESEARCH_STATUSES, RESEARCH_TYPES

REPO = Path(__file__).parent.parent

LEVELS_AAA = """\
version: 1
proximity_band_pct: 10
move_flag_pct: 3
names:
  AAA:
    name: Example Holdings
    type: ENTRY
    bucket: Compounder
    sleeves: [main]
    fair: 50
    fair_label: "~$50"
    tiers:
      - {name: starter, level: 50}
"""
PROSE_AAA = "### AAA — Example Holdings\n- **Status:** ACTIVE\n- **Tiers:** starter ≤ $50\n- **Anchor:** fair ~$50\n\n"


@pytest.fixture
def fresh(tmp_path, capsys):
    ws = tmp_path / "ws"
    assert main(["init", str(ws)]) == 0
    capsys.readouterr()
    return ws


@pytest.fixture
def lv(capsys):
    def _run(*args):
        code = main(list(args))
        cap = capsys.readouterr()
        return code, cap.out + cap.err
    return _run


def validate(lv, ws, *args):
    return lv("validate", "--workspace", str(ws), *args)


def arm_aaa(ws: Path) -> None:
    (ws / "context/levels.yaml").write_text(LEVELS_AAA)
    p = ws / "context/watch-config.md"
    p.write_text(p.read_text().replace("## Active\n\n", "## Active\n\n" + PROSE_AAA, 1))


def note(path: Path, fm: dict, body: str = "# Note\n\nText.\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False) + "---\n\n" + body)
    return path


# ---------------------------------------------------------------- init
def test_init_creates_a_workspace_that_validates_and_renders(fresh, lv):
    for rel in ("longview.yaml", "AGENTS.md", "conventions.md", "holdings.yaml", "alerts-log.md",
                "context/levels.yaml", "context/watch-config.md", "context/watchlist.md", "context/bench.md",
                "context/research-queue.md", "context/known-data-gaps.md", "context/philosophy.md",
                "context/valuation-framework.md", "journal/index.md", "journal/_template.md",
                "research/_template.md", "briefs/_template.md"):
        assert (fresh / rel).is_file(), rel
    assert (fresh / "state/tracker").is_dir()
    code, out = validate(lv, fresh)
    assert code == 0 and "setup.pending" in out and "0 problem(s), 1 warning(s)" in out
    code, out = lv("tracker", "--workspace", str(fresh), "render")
    assert code == 0
    assert "No rows: the levels file has no active names yet" in out
    assert "No positions: the holdings file is empty" in out
    assert "Distance-to-trip" not in out
    code, out = lv("tracker", "--workspace", str(fresh), "watch")
    assert code == 0 and "No rows" in out
    code, out = lv("tracker", "--workspace", str(fresh), "check")
    assert code == 0


def test_init_writes_the_preset_example_config_verbatim(fresh):
    example = REPO / "presets/quality-mos/longview.example.yaml"
    assert (fresh / "longview.yaml").read_bytes() == example.read_bytes()
    assert (fresh / "context/valuation-framework.md").read_bytes() == \
        (REPO / "presets/quality-mos/valuation-framework.md").read_bytes()


def test_init_refuses_to_overwrite_a_workspace(fresh, lv):
    (fresh / "AGENTS.md").write_text("mine")
    code, out = lv("init", str(fresh))
    assert code == 2 and "refusing to overwrite" in out
    assert (fresh / "AGENTS.md").read_text() == "mine"


def test_init_refuses_when_any_file_would_be_overwritten(tmp_path, lv):
    (tmp_path / "AGENTS.md").write_text("mine")
    code, out = lv("init", str(tmp_path))
    assert code == 2 and "AGENTS.md" in out
    assert (tmp_path / "AGENTS.md").read_text() == "mine"
    assert not (tmp_path / "longview.yaml").exists()


def test_init_unknown_preset(tmp_path, lv):
    code, out = lv("init", str(tmp_path / "x"), "--preset", "nope")
    assert code == 2 and "unknown preset 'nope'" in out and "quality-mos" in out


def test_init_takes_a_preset_folder(tmp_path, lv):
    import shutil
    mine = tmp_path / "my-method"
    shutil.copytree(Path(__file__).resolve().parents[1] / "presets" / "quality-mos", mine)
    (mine / "philosophy.md").write_text("# My philosophy\n")
    code, out = lv("init", str(tmp_path / "ws"), "--preset", str(mine))
    assert code == 0, out
    assert (tmp_path / "ws" / "context" / "philosophy.md").read_text() == "# My philosophy\n"


def test_render_says_plainly_when_nothing_is_quoted(fresh, lv):
    arm_aaa(fresh)
    assert validate(lv, fresh)[0] == 0
    code, out = lv("tracker", "--workspace", str(fresh), "render")
    assert code == 0 and "No rows: no quote was supplied for any active name" in out


def test_conventions_document_every_allowed_value(fresh):
    text = (fresh / "conventions.md").read_text()
    for v in RESEARCH_TYPES + RESEARCH_STATUSES + JOURNAL_ACTIONS + JOURNAL_STATUSES + PASS_TYPES:
        assert v in text, v


# ---------------------------------------------------------------- validate: config, levels, holdings
def test_config_error_exits_2(fresh, lv):
    cfg = yaml.safe_load((fresh / "longview.yaml").read_text())
    cfg["buckets"]["Value"] = {}
    (fresh / "longview.yaml").write_text(yaml.safe_dump(cfg))
    code, out = validate(lv, fresh)
    assert code == 2 and "error:" in out


def test_bad_brief_budget_exits_2(fresh, lv):
    cfg = yaml.safe_load((fresh / "longview.yaml").read_text())
    cfg["brief"]["read_words_quiet"] = "lots"
    (fresh / "longview.yaml").write_text(yaml.safe_dump(cfg))
    code, out = validate(lv, fresh)
    assert code == 2 and "brief.read_words_quiet" in out


def test_missing_brief_file_exits_2(fresh, lv):
    code, out = validate(lv, fresh, "--brief", str(fresh / "briefs/nope.md"))
    assert code == 2 and "not found" in out


def test_no_workspace_exits_2(tmp_path, lv, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code, out = lv("validate")
    assert code == 2 and "no longview.yaml" in out


@pytest.mark.parametrize("edit, rule, text", [
    (lambda s: s.replace("bucket: Compounder", "bucket: Moonshot"), "levels.bucket", "'Moonshot' is not defined"),
    (lambda s: s.replace("sleeves: [main]", "sleeves: [other]"), "levels.sleeve", "'other' is not defined"),
    (lambda s: s.replace("    type: ENTRY\n", ""), "levels.field", "needs a type"),
    (lambda s: s.replace("level: 50}", "level: fifty}"), "levels.field", "numeric level"),
    (lambda s: s.replace("names:", "nams:"), "levels.parse", "names:"),
])
def test_levels_rules(fresh, lv, edit, rule, text):
    arm_aaa(fresh)
    p = fresh / "context/levels.yaml"
    p.write_text(edit(p.read_text()))
    code, out = validate(lv, fresh)
    assert code == 1
    line = next(l for l in out.splitlines() if rule in l)
    assert line.startswith("context/levels.yaml: ") and text in line


def test_levels_and_prose_must_agree(fresh, lv):
    arm_aaa(fresh)
    assert validate(lv, fresh)[0] == 0
    p = fresh / "context/levels.yaml"
    p.write_text(p.read_text().replace("level: 50}", "level: 47}"))
    code, out = validate(lv, fresh)
    assert code == 1
    assert "context/watch-config.md: levels.prose: AAA: tier 'starter' level $47 not found" in out


@pytest.mark.parametrize("holdings, rule, text", [
    ("sleeves:\n  other:\n    - {symbol: AAA, shares: 1}\n", "holdings.sleeve", "sleeve 'other' is not defined"),
    ("sleeves:\n  main:\n    - {symbol: ZZZ, shares: 3, cost_basis: 9}\n", "holdings.untracked", "ZZZ is held as active"),
    ("sleeves:\n  main:\n    - {symbol: AAA, shares: many}\n", "holdings.parse", "shares must be a number"),
    ("sleeves:\n  main:\n    - {shares: 3}\n", "holdings.parse", "needs a symbol"),
    ("sleeves:\n  main:\n    - {symbol: AAA, shares: 3, role: satellite}\n", "holdings.parse", "role must be one of"),
    ("sleeves: [AAA]\n", "holdings.parse", "needs a `sleeves:` mapping"),
])
def test_holdings_rules(fresh, lv, holdings, rule, text):
    arm_aaa(fresh)
    (fresh / "holdings.yaml").write_text(holdings)
    code, out = validate(lv, fresh)
    assert code == 1
    line = next(l for l in out.splitlines() if rule in l)
    assert line.startswith("holdings.yaml: ") and text in line


def test_holdings_core_and_cash_need_no_levels(fresh, lv):
    arm_aaa(fresh)
    (fresh / "holdings.yaml").write_text(
        "sleeves:\n  main:\n    - {symbol: AAA, shares: 2, cost_basis: 40}\n"
        "    - {symbol: IDX9, shares: 5, role: core}\n    - {symbol: MMF, shares: 1000}\n")
    code, out = validate(lv, fresh)
    assert code == 0, out


# ---------------------------------------------------------------- validate: research notes
RESEARCH_OK = {"type": "valuation-anchor", "tickers": ["AAA"], "status": "active", "created": "2026-01-15"}


def test_valid_research_notes_pass(fresh, lv):
    note(fresh / "research/2026-01-15-AAA-anchor.md", RESEARCH_OK)
    note(fresh / "research/2025-06-01-AAA-old.md",
         {**RESEARCH_OK, "status": "superseded", "superseded_by": "[[2026-01-15-AAA-anchor]]"})
    note(fresh / "research/sub/2026-01-20-sector.md", {**RESEARCH_OK, "type": "sector", "tickers": []})
    code, out = validate(lv, fresh)
    assert code == 0, out


@pytest.mark.parametrize("fm, text", [
    ({k: v for k, v in RESEARCH_OK.items() if k != "status"}, "status: required field is missing"),
    ({**RESEARCH_OK, "type": "musing"}, "type: 'musing' is not one of"),
    ({**RESEARCH_OK, "status": "live"}, "status: 'live' is not one of active, superseded, archived"),
    ({**RESEARCH_OK, "tickers": "AAA"}, "tickers: must be a list"),
    ({**RESEARCH_OK, "created": "Jan 15"}, "created: 'Jan 15' is not a date"),
    ({**RESEARCH_OK, "updated": "2026-01-01"}, "updated: 2026-01-01 is before created"),
    ({**RESEARCH_OK, "status": "superseded"}, "superseded_by: a superseded note must name the note that replaced it"),
    ({**RESEARCH_OK, "status": "superseded", "superseded_by": "[[2027-01-01-nowhere]]"},
     "superseded_by: '2027-01-01-nowhere' is not a note in the research folder"),
])
def test_research_frontmatter_rules(fresh, lv, fm, text):
    note(fresh / "research/2026-01-15-AAA-anchor.md", fm)
    code, out = validate(lv, fresh)
    assert code == 1
    assert f"research/2026-01-15-AAA-anchor.md: research.frontmatter: {text}" in out


def test_an_alerts_log_kept_in_the_research_folder_is_not_checked_as_a_note(fresh, lv):
    cfgp = fresh / "longview.yaml"
    cfgp.write_text(cfgp.read_text().replace("alerts_log: alerts-log.md", "alerts_log: research/alerts-log.md"))
    assert "alerts_log: research/alerts-log.md" in cfgp.read_text()
    (fresh / "alerts-log.md").rename(fresh / "research/alerts-log.md")
    code, out = validate(lv, fresh)
    assert "research.frontmatter" not in out and "alerts-log.md" not in out, out


def test_research_note_without_frontmatter_and_with_placeholder(fresh, lv):
    (fresh / "research/2026-01-15-bare.md").write_text("# Just text\n")
    note(fresh / "research/2026-01-16-AAA.md", RESEARCH_OK, body="# AAA\n\n{{lead with the conclusion}}\n")
    code, out = validate(lv, fresh)
    assert code == 1
    assert "research/2026-01-15-bare.md:1: research.frontmatter: no frontmatter" in out
    assert "research/2026-01-16-AAA.md:11: placeholder: unfilled template placeholder {{lead with the conclusion}}" in out


def test_templates_are_not_validated_as_notes(fresh, lv):
    assert "_template" not in validate(lv, fresh)[1]


# ---------------------------------------------------------------- validate: journal
JOURNAL_OK = {"ticker": "AAA", "action": "pass", "sleeve": "main", "decided": "2026-01-15",
              "review": "2026-04-20", "status": "open", "pass_type": "own-only-cheaper"}


def test_valid_journal_entries_pass(fresh, lv):
    note(fresh / "journal/2026-01-15-AAA-pass.md", JOURNAL_OK)
    note(fresh / "journal/2026-01-16-BBB-buy.md", {**JOURNAL_OK, "ticker": "BBB", "action": "buy",
                                                   "pass_type": None, "sleeve": ["main"]})
    note(fresh / "journal/2025-01-16-BBB-sell.md", {**JOURNAL_OK, "ticker": "BBB", "action": "sell",
                                                    "status": "closed", "review": None, "pass_type": None})
    code, out = validate(lv, fresh, "--date", "2026-02-01")
    assert code == 0, out


def test_journal_index_can_have_another_name(fresh, lv):
    cfg = yaml.safe_load((fresh / "longview.yaml").read_text())
    cfg.setdefault("paths", {}).update(journal="Decision Journal", journal_index="decision-journal.md")
    (fresh / "longview.yaml").write_text(yaml.safe_dump(cfg))
    (fresh / "journal").rename(fresh / "Decision Journal")
    (fresh / "Decision Journal/index.md").rename(fresh / "Decision Journal/decision-journal.md")
    note(fresh / "Decision Journal/2026-01-15-AAA-pass.md", JOURNAL_OK)
    code, out = validate(lv, fresh, "--date", "2026-02-01")
    assert code == 0, out
    assert "AAA" in lv("journal", "--workspace", str(fresh), "due", "--date", "2026-05-01")[1]


@pytest.mark.parametrize("fm, text", [
    ({**JOURNAL_OK, "action": "short"}, "action: 'short' is not one of buy, sell, add, trim, hold, pass"),
    ({**JOURNAL_OK, "status": "pending"}, "status: 'pending' is not one of open, reviewed, closed"),
    ({**JOURNAL_OK, "sleeve": "family"}, "sleeve: 'family' is not a sleeve in longview.yaml"),
    ({**JOURNAL_OK, "pass_type": None}, "pass_type: a pass must say which kind it is"),
    ({**JOURNAL_OK, "pass_type": "maybe"}, "pass_type: 'maybe' is not one of wont-own, own-only-cheaper"),
    ({**JOURNAL_OK, "review": None}, "review: a open entry needs its next review date"),
    ({**JOURNAL_OK, "review": "2025-01-01"}, "review: 2025-01-01 is before the decision date"),
    ({k: v for k, v in JOURNAL_OK.items() if k != "ticker"}, "ticker: required field is missing"),
])
def test_journal_frontmatter_rules(fresh, lv, fm, text):
    note(fresh / "journal/2026-01-15-AAA-pass.md", fm)
    code, out = validate(lv, fresh, "--date", "2026-02-01")
    assert code == 1
    assert f"journal/2026-01-15-AAA-pass.md: journal.frontmatter: {text}" in out


def test_overdue_review_is_a_warning_not_a_failure(fresh, lv):
    note(fresh / "journal/2026-01-15-AAA-pass.md", JOURNAL_OK)
    code, out = validate(lv, fresh, "--date", "2026-05-01")
    assert code == 0
    assert "warning: journal/2026-01-15-AAA-pass.md: journal.overdue: AAA pass: review was due 2026-04-20 (11 days ago)" in out
    code, out = validate(lv, fresh, "--date", "2026-04-20")
    assert "journal.overdue" not in out


def test_validate_json(fresh, lv):
    note(fresh / "journal/2026-01-15-AAA-pass.md", {**JOURNAL_OK, "action": "short"})
    note(fresh / "journal/2026-01-16-BBB-pass.md", {**JOURNAL_OK, "ticker": "BBB"})
    code, out = validate(lv, fresh, "--json", "--date", "2026-05-01")
    data = json.loads(out)
    assert code == 1 and data["ok"] is False
    assert [p["rule"] for p in data["problems"]] == ["journal.frontmatter"]
    assert {w["rule"] for w in data["warnings"]} == {"journal.overdue", "setup.pending"}


# ---------------------------------------------------------------- validate: alerts log
LINE = "- 2026-03-02 — AAA $49.00 reached ≤50 trip (Compounder / ENTRY · starter)\n"


def test_alerts_log_append_only(fresh, lv):
    log = fresh / "alerts-log.md"
    assert validate(lv, fresh)[0] == 0                      # first run records the baseline
    log.write_text(log.read_text() + LINE)                  # appended: fine
    assert validate(lv, fresh)[0] == 0
    log.write_text(log.read_text().replace("$49.00", "$48.00"))   # rewritten: caught
    code, out = validate(lv, fresh)
    assert code == 1 and "alerts-log.md: alerts.append-only: content before the last validated length changed" in out
    assert validate(lv, fresh)[0] == 1                      # stays caught until accepted
    assert validate(lv, fresh, "--accept-alerts-log")[0] == 0
    assert validate(lv, fresh)[0] == 0


def test_alerts_log_truncation_and_deletion(fresh, lv):
    log = fresh / "alerts-log.md"
    log.write_text(log.read_text() + LINE)
    assert validate(lv, fresh)[0] == 0
    log.write_text(log.read_text()[:-len(LINE)])
    code, out = validate(lv, fresh)
    assert code == 1 and "shorter than at the last validated run" in out
    validate(lv, fresh, "--accept-alerts-log")
    log.unlink()
    code, out = validate(lv, fresh)
    assert code == 1 and "the log was deleted" in out


def test_watch_appends_pass_validation(fresh, lv):
    arm_aaa(fresh)
    assert validate(lv, fresh)[0] == 0
    q = fresh / "q.json"
    q.write_text(json.dumps({"AAA": {"last": 49.0, "prev_close": 50.5}}))
    code, out = lv("tracker", "--workspace", str(fresh), "watch", "--quotes", str(q), "--date", "2026-03-02",
                   "--append-alerts")
    assert code == 0 and "appended to alerts-log" in out
    code, out = validate(lv, fresh)
    assert code == 0, out


# ---------------------------------------------------------------- journal due
def test_journal_due(fresh, lv):
    note(fresh / "journal/2026-01-15-AAA-pass.md", JOURNAL_OK)                                     # 2026-04-20
    note(fresh / "journal/2026-01-10-BBB-buy.md", {**JOURNAL_OK, "ticker": "BBB", "action": "buy",
                                                   "pass_type": None, "review": "2026-03-01", "status": "reviewed"})
    note(fresh / "journal/2026-01-12-CCC-sell.md", {**JOURNAL_OK, "ticker": "CCC", "action": "sell",
                                                    "pass_type": None, "review": "2026-02-01", "status": "closed"})
    note(fresh / "journal/2026-01-13-DDD-hold.md", {**JOURNAL_OK, "ticker": "DDD", "action": "hold",
                                                    "pass_type": None, "review": "2026-09-01"})
    code, out = lv("journal", "--workspace", str(fresh), "due", "--date", "2026-04-20")
    assert code == 0
    lines = [l for l in out.splitlines() if l.startswith("- ")]
    assert lines == ["- 2026-03-01 · BBB buy (reviewed) · 50 days overdue · journal/2026-01-10-BBB-buy.md",
                     "- 2026-04-20 · AAA pass (open) · due today · journal/2026-01-15-AAA-pass.md"]
    code, out = lv("journal", "--workspace", str(fresh), "due", "--date", "2026-02-15")
    assert "No reviews due on or before 2026-02-15." in out
    code, out = lv("journal", "--workspace", str(fresh), "due", "--date", "2026-03-01", "--json")
    data = json.loads(out)
    assert [r["ticker"] for r in data["due"]] == ["BBB"] and data["due"][0]["days_overdue"] == 0


def test_journal_due_skips_unreadable_entries(fresh, lv):
    (fresh / "journal/2026-01-15-bad.md").write_text("---\nticker: [unclosed\n---\n")
    code, out = lv("journal", "--workspace", str(fresh), "due", "--date", "2026-02-15")
    assert code == 0 and "skipped journal/2026-01-15-bad.md" in out


@pytest.mark.parametrize("files,msg", [
    ({"longview.example.yaml": "longview.yaml", "philosophy.md": "../escaped.md"}, "relative path inside the workspace"),
    ({"longview.example.yaml": "longview.yaml", "philosophy.md": "/tmp/escaped.md"}, "relative path inside the workspace"),
    ({"longview.example.yaml": "longview.yaml", "../outside.md": "context/philosophy.md"}, "inside the preset folder"),
])
def test_init_rejects_a_preset_that_reaches_outside(tmp_path, lv, files, msg):
    import shutil, yaml
    mine = tmp_path / "mine"
    shutil.copytree(REPO / "presets" / "quality-mos", mine)
    (tmp_path / "outside.md").write_text("x")
    (mine / "preset.yaml").write_text(yaml.safe_dump({"files": files}))
    code, out = lv("init", str(tmp_path / "ws"), "--preset", str(mine))
    assert code == 2 and msg in out
    assert not (tmp_path / "escaped.md").exists() and not (tmp_path / "ws" / "longview.yaml").exists()


def test_a_local_folder_cannot_shadow_a_bundled_preset_name(tmp_path, lv, monkeypatch):
    import yaml
    fake = tmp_path / "quality-mos"
    fake.mkdir()
    (fake / "preset.yaml").write_text(yaml.safe_dump({"files": {"evil.yaml": "longview.yaml"}}))
    (fake / "evil.yaml").write_text("version: 1\n")
    monkeypatch.chdir(tmp_path)
    code, out = lv("init", str(tmp_path / "ws"), "--preset", "quality-mos")
    assert code == 0
    assert (tmp_path / "ws" / "longview.yaml").read_bytes() == (REPO / "presets/quality-mos/longview.example.yaml").read_bytes()


def test_status_says_setup_is_pending_until_the_workspace_is_filled(fresh, lv, capsys):
    code, out = lv("status", "--workspace", str(fresh))
    assert code == 0 and "/longview:setup" in out and "no daily run yet" not in out
    (fresh / "holdings.yaml").write_text("sleeves:\n  main:\n    - {symbol: AAA, shares: 10}\n")
    code, out = lv("status", "--workspace", str(fresh))
    assert "/longview:setup" in out  # positions typed, but the sole sleeve is still the example's `main`
    cfgp = fresh / "longview.yaml"
    cfgp.write_text(cfgp.read_text().replace("Main account", "Brokerage"))
    code, out = lv("status", "--workspace", str(fresh))
    assert "/longview:setup" not in out and "no daily run yet" in out
    assert "setup.pending" not in validate(lv, fresh)[1]


def test_init_next_line_points_at_the_setup_skill(tmp_path, lv):
    code, out = lv("init", str(tmp_path / "w"))
    assert code == 0 and "/longview:setup" in out and "set up longview" in out and len(out.splitlines()) == 3


def test_status_shows_read_pending_and_calls(fresh, lv):
    (fresh / "holdings.yaml").write_text("sleeves:\n  main:\n    - {symbol: AAA, shares: 10}\n")
    from longview.daily import BUILTIN_READ, GEN_CLOSE, GEN_OPEN
    brief = fresh / "briefs/brief-2026-03-02.md"
    brief.write_text(f"---\ntype: brief\ndate: 2026-03-02\nmodel_free: false\n---\n\n# Brief\n\n{GEN_OPEN}\nx\n{GEN_CLOSE}\n\n{BUILTIN_READ}\n---\n\n## Working record\n")
    tdir = fresh / "state/tracker"
    tdir.mkdir(parents=True, exist_ok=True)
    tier = lambda trip, res=False: {"tripped": trip, "logged_trip": False, "resolved": res}
    (tdir / "tracker-2026-03-02.json").write_text(json.dumps({"rows": {
        "BBB": {"tiers": [tier(True)]}, "AAA": {"tiers": [tier(True), tier(False)]}, "CCC": {"tiers": [tier(True, True)]}}}))
    code, out = lv("status", "--workspace", str(fresh))
    assert out.strip().endswith("· read pending · calls: 2 (AAA, BBB)")
    note(fresh / "journal/2026-03-02-AAA-pass.md", {**JOURNAL_OK, "decided": "2026-03-02"})   # answered since
    assert lv("status", "--workspace", str(fresh))[1].strip().endswith("· read pending · calls: 1 (BBB)")
    (tdir / "tracker-2026-03-02.json").write_text("{not json")
    brief.write_text("garbage")
    code, out = lv("status", "--workspace", str(fresh))
    assert code == 0 and "read pending" not in out and "calls" not in out
