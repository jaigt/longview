"""`tracker set`: one name written to the levels file and its prose section together."""
import datetime as dt
import os
from pathlib import Path

import pytest
import yaml

from longview.cli import main

ARM = ("GOOG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--sleeves", "main",
       "--fair", "260", "--tier", "starter=260", "--tier", "fat pitch=235",
       "--anchor", "24.0x (5-year median trailing P/E) × $10.81 (FY2025 diluted EPS).")
PEND = ("V", "--name", "Visa", "--bucket", "Compounder", "--type", "ADD", "--pending",
        "--reason", "no EPS in the EDGAR output. Needs a single-name pass.")


@pytest.fixture
def fresh(tmp_path, capsys):
    ws = tmp_path / "ws"
    assert main(["init", str(ws)]) == 0
    capsys.readouterr()
    return ws


@pytest.fixture
def lv(capsys):
    def _run(*args):
        code = main([str(a) for a in args])
        cap = capsys.readouterr()
        return code, cap.out + cap.err
    return _run


def set_name(lv, ws, *args):
    return lv("tracker", "--workspace", ws, "set", *args)


def files(ws):
    return (ws / "context/levels.yaml").read_text(), (ws / "context/watch-config.md").read_text()


def names(ws):
    return yaml.safe_load((ws / "context/levels.yaml").read_text())["names"]


def section(ws, h2, sym, prose="context/watch-config.md"):
    """The `### SYM` section, which must sit under `## h2`."""
    block = (ws / prose).read_text().split(f"\n## {h2}\n", 1)[1].split("\n## ", 1)[0]
    assert f"\n### {sym} — " in block, f"{sym} is not under ## {h2}"
    return block.split(f"\n### {sym} — ", 1)[1].split("\n### ", 1)[0]


def assert_clean(lv, ws):
    assert lv("tracker", "--workspace", ws, "check")[0] == 0
    code, out = lv("validate", "--workspace", ws)
    assert code == 0, out


def test_arm_a_new_name_in_a_fresh_workspace(fresh, lv):
    comments = [l for l in files(fresh)[0].splitlines() if l.startswith("#")]
    code, out = set_name(lv, fresh, *ARM, "--note", "thesis in [[watchlist]]")
    assert code == 0, out
    assert out.splitlines()[0].startswith("GOOG: added as active · Compounder · ADD · fair ~$260 · starter ≤ $260 (at fair) · fat pitch ≤ $235")
    assert "agree on every level" in out
    assert names(fresh) == {"GOOG": {"name": "Alphabet", "type": "ADD", "bucket": "Compounder", "sleeves": ["main"],
                                     "status": "active", "fair": 260, "fair_label": "~$260",
                                     "tiers": [{"name": "starter", "level": 260}, {"name": "fat pitch", "level": 235}]}}
    levels, _ = files(fresh)
    assert [l for l in levels.splitlines() if l.startswith("#")] == comments
    assert 'names:\n  GOOG:\n    name: Alphabet\n' in levels and '    fair_label: "~$260"\n    tiers:\n      - {name: starter, level: 260}\n' in levels
    assert section(fresh, "Active", "GOOG").splitlines() == [
        "Alphabet",
        "- **Status:** ACTIVE",
        "- **Bucket / type:** Compounder · ADD",
        "- **Tiers:** starter ≤ $260 (at fair) · fat pitch ≤ $235",
        "- **Anchor:** fair ~$260: 24.0x (5-year median trailing P/E) × $10.81 (FY2025 diluted EPS).",
        "- **On trip — check:** is the drop sentiment or the thesis breaking? Any filing, rating change or "
        "earnings date inside 5 trading days? Sizing headroom from the tracker.",
        "- **Note:** thesis in [[watchlist]]",
    ]
    assert_clean(lv, fresh)
    before = files(fresh)
    code, out = set_name(lv, fresh, *ARM)
    assert code == 0 and "GOOG: no change" in out and files(fresh) == before


def test_whole_fractional_and_thousands_levels_pass_the_check(fresh, lv):
    code, out = set_name(lv, fresh, "AAA", "--name", "Example", "--bucket", "Value", "--type", "entry",
                         "--fair", "1250.5", "--tier", "starter=1,100", "--tier", "deep=52.5", "--anchor", "1.4x book")
    assert code == 0, out
    n = names(fresh)["AAA"]
    assert (n["fair"], n["fair_label"], n["type"]) == (1250.5, "~$1,250.50", "ENTRY")
    assert n["tiers"] == [{"name": "starter", "level": 1100}, {"name": "deep", "level": 52.5}]
    sec = section(fresh, "Active", "AAA")
    assert "starter ≤ $1,100 · deep ≤ $52.50" in sec and "fair ~$1,250.50: 1.4x book" in sec
    assert_clean(lv, fresh)


def test_pend_a_name(fresh, lv):
    code, out = set_name(lv, fresh, *PEND)
    assert code == 0, out
    assert names(fresh)["V"] == {"name": "Visa", "type": "ADD", "bucket": "Compounder", "sleeves": ["main"], "status": "pending"}
    assert section(fresh, "Pending", "V").splitlines() == [
        "Visa", "- **Status:** PENDING", "- **Bucket / type:** Compounder · ADD",
        "- **Tiers:** none yet: no EPS in the EDGAR output. Needs a single-name pass."]
    assert_clean(lv, fresh)
    assert lv("tracker", "--workspace", fresh, "symbols")[1].strip() == "symbols to quote:"


def test_a_qualified_section_heading_is_still_the_section(fresh, lv):
    prose = fresh / "context/watch-config.md"
    text = prose.read_text()
    assert "\n## Pending\n" in text
    prose.write_text(text.replace("\n## Pending\n", "\n## Pending (armed later)\n"))
    assert set_name(lv, fresh, *PEND)[0] == 0
    assert prose.read_text().count("\n## Pending") == 1
    section(fresh, "Pending (armed later)", "V")
    assert_clean(lv, fresh)


def test_pending_to_active_moves_the_section_and_back(fresh, lv):
    set_name(lv, fresh, *ARM)
    set_name(lv, fresh, *PEND)
    p = fresh / "context/watch-config.md"
    p.write_text(p.read_text().replace("- **Tiers:** none yet", "- **Seen in:** the 2026 payments screen\n- **Tiers:** none yet"))
    code, out = set_name(lv, fresh, "V", "--fair", "300", "--tier", "starter=280", "--anchor", "25x × $12 EPS")
    assert code == 0 and "V: moved pending → active" in out, out
    assert names(fresh)["V"] == {"name": "Visa", "type": "ADD", "bucket": "Compounder", "sleeves": ["main"], "status": "active",
                                 "fair": 300, "fair_label": "~$300", "tiers": [{"name": "starter", "level": 280}]}
    sec = section(fresh, "Active", "V")
    assert "- **Status:** ACTIVE" in sec and "- **Tiers:** starter ≤ $280" in sec and "none yet" not in sec
    assert "- **Anchor:** fair ~$300: 25x × $12 EPS" in sec and "- **On trip — check:**" in sec
    assert "- **Seen in:** the 2026 payments screen" in sec
    assert "### V — " not in files(fresh)[1].split("\n## Pending\n")[1]
    assert_clean(lv, fresh)

    code, out = set_name(lv, fresh, "GOOG", "--pending", "--reason", "re-underwriting after the print")
    assert code == 0 and "GOOG: moved active → pending" in out, out
    assert {"fair", "fair_label", "tiers"}.isdisjoint(names(fresh)["GOOG"])
    sec = section(fresh, "Pending", "GOOG")
    assert "- **Tiers:** none yet: re-underwriting after the print" in sec and "Anchor" not in sec
    assert_clean(lv, fresh)


def test_update_one_tier_keeps_hand_edits_in_both_files(fresh, lv):
    set_name(lv, fresh, *ARM)
    set_name(lv, fresh, *PEND)
    lp, pp = fresh / "context/levels.yaml", fresh / "context/watch-config.md"
    lp.write_text(lp.read_text()
                  .replace("{name: starter, level: 260}", "{name: starter, level: 260, clock_reset: 2026-03-02}  # re-tiered")
                  .replace("      - {name: fat pitch, level: 235}\n",
                           "      - {name: fat pitch, level: 235, resolved_by: \"[[2026-03-02-GOOG-pass]]\", reopen_below: 220}\n"
                           "    # prior cycle low\n"
                           "    markers:\n      - {name: prior low, level: 180}\n"
                           "    no_add: [main]\n"
                           "    note: \"cloud margin is the swing factor\"   # shown with the alert\n"))
    pp.write_text(pp.read_text().replace("\n- **On trip — check:**", "\n- **History:** first tranche bought 2026-01-15,\n"
                                         "  second on the April print.\n- **On trip — check:**", 1))
    assert_clean(lv, fresh)
    v_before = lp.read_text().split("  V:\n")[1]

    code, out = set_name(lv, fresh, "GOOG", "--tier", "fat pitch=230.5")
    assert code == 0 and "GOOG: updated (active)" in out, out
    n = names(fresh)["GOOG"]
    assert n["tiers"] == [{"name": "starter", "level": 260, "clock_reset": dt.date(2026, 3, 2)},
                          {"name": "fat pitch", "level": 230.5}]
    assert n["markers"] == [{"name": "prior low", "level": 180}] and n["no_add"] == ["main"]
    assert n["note"] == "cloud margin is the swing factor" and (n["fair"], n["fair_label"]) == (260, "~$260")
    levels = lp.read_text()
    assert "    # prior cycle low\n    markers:\n" in levels and "# shown with the alert" in levels
    assert levels.split("  V:\n")[1] == v_before
    assert list(n) == ["name", "type", "bucket", "sleeves", "status", "fair", "fair_label", "tiers", "markers", "no_add", "note"]
    sec = section(fresh, "Active", "GOOG")
    assert "- **Tiers:** starter ≤ $260 (at fair) · fat pitch ≤ $230.50" in sec and "$235" not in sec
    assert "- **History:** first tranche bought 2026-01-15,\n  second on the April print.\n" in sec
    assert "- **Anchor:** fair ~$260: 24.0x" in sec
    assert_clean(lv, fresh)

    code, out = set_name(lv, fresh, "GOOG", "--type", "ENTRY", "--remove-tier", "fat pitch", "--note", "see [[GOOG]]")
    assert code == 0, out
    assert "clock_reset: 2026-03-02}  # re-tiered" in lp.read_text()  # an unchanged tier keeps its line comment
    assert names(fresh)["GOOG"]["tiers"] == [{"name": "starter", "level": 260, "clock_reset": dt.date(2026, 3, 2)}]
    code, out = set_name(lv, fresh, "V", "--name", "Visa Inc.")
    assert code == 0 and "### V — Visa Inc.\n" in pp.read_text() and names(fresh)["V"]["name"] == "Visa Inc."
    assert "- **Tiers:** none yet: no EPS in the EDGAR output." in section(fresh, "Pending", "V")
    assert "- **Bucket / type:** Compounder · ENTRY" in section(fresh, "Active", "GOOG")
    assert "- **Note:** see [[GOOG]]" in section(fresh, "Active", "GOOG")
    assert_clean(lv, fresh)


def test_unchanged_tiers_keep_their_line_comments(fresh, lv):
    set_name(lv, fresh, *ARM)
    lp = fresh / "context/levels.yaml"
    lp.write_text(lp.read_text().replace("{name: starter, level: 260}", "{name: starter, level: 260}  # at fair by design"))
    code, out = set_name(lv, fresh, "GOOG", "--bucket", "Value", "--tier", "starter=260")
    assert code == 0, out
    assert "{name: starter, level: 260}  # at fair by design" in lp.read_text() and names(fresh)["GOOG"]["bucket"] == "Value"


@pytest.mark.parametrize("args, text", [
    (("GOOG", "--name", "Alphabet", "--bucket", "Moonshot", "--type", "ADD", "--fair", "260", "--tier", "s=250", "--anchor", "x"),
     "bucket 'Moonshot' is not defined"),
    (("GOOG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--sleeves", "main,other", "--fair", "260",
      "--tier", "s=250", "--anchor", "x"), "sleeve 'other' is not defined"),
    (("GOOG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--fair", "260", "--tier", "s=cheap", "--anchor", "x"),
     "--tier s: 'cheap' is not a number"),
    (("GOOG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--fair", "260", "--tier", "250", "--anchor", "x"),
     "must be NAME=LEVEL"),
    (("GOOG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--fair", "lots", "--tier", "s=250", "--anchor", "x"),
     "--fair: 'lots' is not a number"),
    (("GOOG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--tier", "s=250", "--anchor", "x"),
     "arming needs --fair and at least one --tier"),
    (("GOOG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--fair", "260", "--anchor", "x"),
     "arming needs --fair and at least one --tier"),
    (("GOOG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--fair", "260", "--tier", "s=250"),
     "--anchor is needed"),
    (("GOOG", "--bucket", "Compounder", "--fair", "260", "--tier", "s=250", "--anchor", "x"), "a new name needs --name, --type"),
    (("GOOG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--pending"), "--pending needs --reason"),
    (("GOOG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--pending", "--reason", "r", "--fair", "9"),
     "--pending takes --reason"),
    (("GO_OG", "--name", "Alphabet", "--bucket", "Compounder", "--type", "ADD", "--fair", "260", "--tier", "s=250", "--anchor", "x"),
     "is not a symbol"),
    (("V", "--fair", "310"), "arming needs --fair and at least one --tier"),
    (("MA", "--fair", "500", "--anchor", "x"), "--anchor is needed"),
])
def test_bad_input_writes_nothing(fresh, lv, args, text):
    set_name(lv, fresh, *PEND)
    set_name(lv, fresh, "MA", "--name", "Mastercard", "--bucket", "Compounder", "--type", "ADD", "--fair", "480",
             "--tier", "starter=480", "--anchor", "28x")
    if args[0] == "MA":
        args = ("MA", "--fair", "500")
    before = files(fresh)
    code, out = set_name(lv, fresh, *args)
    assert code == 2 and out.startswith("error: ") and len(out.splitlines()) == 1 and text in out, out
    assert files(fresh) == before


def test_a_read_only_prose_file_writes_nothing(fresh, lv):
    if os.geteuid() == 0:
        pytest.skip("root ignores file modes")
    before = files(fresh)
    prose = fresh / "context/watch-config.md"
    prose.chmod(0o444)
    try:
        code, out = set_name(lv, fresh, *ARM)
    finally:
        prose.chmod(0o644)
    assert code == 2 and "context/watch-config.md is not writable; nothing changed" in out
    assert files(fresh) == before


def test_a_failed_replace_of_the_prose_file_restores_levels(fresh, lv, monkeypatch):
    from longview import watchset
    before = files(fresh)
    real = os.replace

    def replace(src, dst):
        if str(dst).endswith("watch-config.md"):
            raise OSError(28, "No space left on device")
        real(src, dst)

    monkeypatch.setattr(watchset.os, "replace", replace)
    code, out = set_name(lv, fresh, *ARM)
    assert code == 2 and "context/levels.yaml restored" in out
    assert files(fresh) == before
    assert not list((fresh / "context").glob(".*.tmp"))


def test_alias_freeform_prose_and_other_names_untouched(ws, lv):
    """The tracker fixture: hand-written one-line sections, CCC headed `### CCX`, no `## Pending` heading."""
    levels, prose = ws / "levels.yaml", ws / "prose.md"
    aaa_bbb = levels.read_text().split("  CCC:\n")[0]
    code, out = set_name(lv, ws, "CCC", "--tier", "t1=44", "--tier", "t2=40")
    assert code == 0, out
    assert levels.read_text().split("  CCC:\n")[0] == aaa_bbb
    n = yaml.safe_load(levels.read_text())["names"]["CCC"]
    assert n["tiers"] == [{"name": "t1", "level": 44}, {"name": "t2", "level": 40}] and "status" not in n
    sec = section(ws, "Active", "CCX", "prose.md")
    assert "- **Tiers:** t1 ≤ $44 · t2 ≤ $40" in sec and "ACTIVE. Tier t1 at $45. Fair ~$50." in sec
    assert "### CCC" not in prose.read_text()
    assert lv("tracker", "--workspace", ws, "check")[0] == 0

    code, out = set_name(lv, ws, "BBB", "--pending", "--reason", "thesis under review")
    assert code == 0, out
    assert prose.read_text().rstrip().endswith("- **Tiers:** none yet: thesis under review\nACTIVE. Starter at $190, fat pitch at $160. Fair ~$200.")
    assert "- **Status:** PENDING" in section(ws, "Pending", "BBB", "prose.md")
    assert lv("tracker", "--workspace", ws, "check")[0] == 0


def test_a_symbol_the_heading_cannot_carry_works_through_an_alias(fresh, lv):
    cfg = fresh / "longview.yaml"
    cfg.write_text(cfg.read_text() + "aliases:\n  BRK-B: BRK.B\n")
    code, out = set_name(lv, fresh, "brk-b", "--name", "Berkshire Hathaway", "--bucket", "Value", "--type", "ENTRY",
                         "--fair", "500", "--tier", "starter=450", "--anchor", "1.4x book")
    assert code == 0, out
    assert "BRK-B" in names(fresh) and "- **Status:** ACTIVE" in section(fresh, "Active", "BRK.B")
    assert_clean(lv, fresh)


def test_another_names_divergence_is_reported_but_does_not_block(fresh, lv):
    set_name(lv, fresh, *ARM)
    lp = fresh / "context/levels.yaml"
    lp.write_text(lp.read_text().replace("level: 235}", "level: 233}"))
    code, out = set_name(lv, fresh, *PEND)
    assert code == 1 and "V: added as pending" in out and "GOOG: tier 'fat pitch' level $233 not found" in out
    assert "V" in names(fresh)
    code, out = set_name(lv, fresh, "GOOG", "--tier", "fat pitch=233")
    assert code == 0, out
    assert_clean(lv, fresh)


def test_blank_runs_around_the_touched_section_collapse_and_nothing_else_changes(fresh, lv):
    p = fresh / "context/watch-config.md"
    text = p.read_text()
    p.write_text(text.replace("-->\n\n## Pending", "-->\n\n\n\n## Pending").replace("\n\n## Changelog", "\n\n\n\n## Changelog"))
    set_name(lv, fresh, *ARM)
    set_name(lv, fresh, *PEND)
    p.write_text(p.read_text().replace("\n\n### GOOG", "\n\n\n\n### GOOG").replace("\n\n## Pending", "\n\n\n\n## Pending"))
    set_name(lv, fresh, "V", "--fair", "300", "--tier", "starter=280", "--anchor", "25x × $12 EPS")
    set_name(lv, fresh, "GOOG", "--pending", "--reason", "re-underwriting")
    out = p.read_text()
    assert "\n\n\n" not in out.split("\n\n\n\n## Changelog")[0]
    assert "\n\n\n\n## Changelog" in out
    assert out.split("<!--", 1)[1].split("### V — ", 1)[0].endswith("-->\n\n")
    assert "### V — Visa" in out.split("## Pending")[0] and "### GOOG — " in out.split("## Pending")[1]


def _tier(ws, sym, name):
    return next(t for t in names(ws)[sym]["tiers"] if t["name"] == name)


def test_reset_clock_resolve_and_unresolve_work_alone_and_keep_comments(fresh, lv):
    set_name(lv, fresh, *ARM)
    lp = fresh / "context/levels.yaml"
    lp.write_text(lp.read_text().replace("{name: starter, level: 260}", "{name: starter, level: 260}  # at fair by design"))
    before_prose = (fresh / "context/watch-config.md").read_text()
    code, out = lv("tracker", "--workspace", fresh, "reset-clock", "goog", "fat pitch", "--on", "2026-03-02")
    assert code == 0, out
    assert _tier(fresh, "GOOG", "fat pitch")["clock_reset"] == dt.date(2026, 3, 2)
    assert "{name: starter, level: 260}  # at fair by design" in lp.read_text()
    code, out = lv("tracker", "--workspace", fresh, "reset-clock", "GOOG", "starter")
    assert code == 0 and _tier(fresh, "GOOG", "starter")["clock_reset"] == dt.date.today()
    code, out = set_name(lv, fresh, "GOOG", "--resolve", "fat pitch", "--by", "[[2026-03-02-GOOG-pass.md]]", "--reopen-below", "210")
    assert code == 0, out
    t = _tier(fresh, "GOOG", "fat pitch")
    assert t["resolved_by"] == "[[2026-03-02-GOOG-pass]]" and t["reopen_below"] == 210
    code, out = set_name(lv, fresh, "GOOG", "--unresolve", "fat pitch")
    assert code == 0, out
    t = _tier(fresh, "GOOG", "fat pitch")
    assert "resolved_by" not in t and "reopen_below" not in t and "clock_reset" in t
    assert (fresh / "context/watch-config.md").read_text() == before_prose
    assert_clean(lv, fresh)


@pytest.mark.parametrize("args, text", [
    (("--resolve", "starter", "--by", "x"), "--resolve needs --by and --reopen-below together"),
    (("--by", "x", "--reopen-below", "5"), "go with --resolve"),
    (("--unresolve", "nope"), "no tier named 'nope'"),
])
def test_tier_mark_errors_write_nothing(fresh, lv, args, text):
    set_name(lv, fresh, *ARM)
    before = files(fresh)
    code, out = set_name(lv, fresh, "GOOG", *args)
    assert code == 2 and text in out and files(fresh) == before


def test_reset_clock_errors_and_set_has_no_such_flag(fresh, lv):
    set_name(lv, fresh, *ARM)
    before = files(fresh)
    rc = lambda *a: lv("tracker", "--workspace", fresh, "reset-clock", *a)
    code, out = rc("GOOG", "nope")
    assert code == 2 and "GOOG has no tier named 'nope' (tiers: starter, fat pitch)" in out
    code, out = rc("ZZZ", "starter")
    assert code == 2 and "ZZZ is not in levels.yaml" in out
    code, out = rc("GOOG", "starter", "--on", "soon")
    assert code == 2 and "not a date" in out
    code, out = rc("GOOG", "starter", "--on", "2999-01-01")
    assert code == 2 and "in the future" in out
    assert files(fresh) == before
    with pytest.raises(SystemExit):
        set_name(lv, fresh, "GOOG", "--reset-clock", "starter")


# ----------------------------------------------------------------------------- tier marks edit in place
BRK = (("BRK.B", "--name", "Berkshire B", "--bucket", "Value", "--type", "ENTRY", "--fair", "8.50",
        "--tier", "starter=8.50", "--tier", "fat pitch (1/3)=7", "--anchor", "1.4x book"),
       ("BRK-B", "--name", "Berkshire dash", "--bucket", "Value", "--type", "ENTRY", "--fair", "500",
        "--tier", "starter=450", "--tier", "deep value=400", "--anchor", "1.3x book"))
# hand-written levels for the three names: comments above, between and after items, trailing comments,
# block-mapping items, a flow sequence, a value written `8.50`, and one key the command never writes
HAND = '''\
  GOOG:   # Alphabet
    name: Alphabet
    type: ADD
    bucket: Compounder
    sleeves: [main]
    status: active
    fair: 260
    fair_label: "~$260"
    tiers:
      # Alphabet tiers
      - {name: starter, level: 260}   # at fair
      # between
      - { name: fat pitch, level: 235 }  # deep
      # after the list
    no_add: []
  BRK.B:
    name: Berkshire B
    type: ENTRY
    bucket: Value
    sleeves: [main]
    status: active
    fair: 8.50
    fair_label: "~$8.50"
    tiers:
    # Berkshire tiers
    - name: starter
      level: 8.50   # half
      clock_reset: 2026-07-20
    # between
    - name: fat pitch (1/3)
      level: 7    # deep
  BRK-B:
    name: Berkshire dash
    type: ENTRY
    bucket: Value
    sleeves: [main]
    status: active
    fair: 500
    fair_label: "~$500"
    tiers: [{name: starter, level: 450, clock_reset: 2026-07-20}, {name: deep value, level: 400}]  # flow
'''
HAND_PROSE = {
    "GOOG": ("- **Status:** ACTIVE since 2026-03 (core compounder)\n"
             "- **Tiers:** starter $260 (at fair; scale in 1/3) · fat pitch $235, clock reset 2026-07-20 after the pass\n"),
    "BRK.B": "- **Status:** ACTIVE (hand)\n- **Tiers:** starter $8.50 · fat pitch (1/3) $7 · by hand\n",
    "BRK-B": "- **Status:** ACTIVE (hand)\n- **Tiers:** starter $450 · deep value $400 · by hand\n",
}


@pytest.fixture
def hand(fresh, lv):
    """GOOG, BRK.B and BRK-B with hand-written levels (HAND) and hand-written Status and Tiers lines."""
    for args in (ARM,) + BRK:
        assert set_name(lv, fresh, *args)[0] == 0
    lp, pp = fresh / "context/levels.yaml", fresh / "context/watch-config.md"
    text = lp.read_text()
    lp.write_text(text[:text.index("  GOOG:\n")] + HAND + text[text.index("# Example (invented"):])
    prose = pp.read_text()
    for sym, lines in HAND_PROSE.items():
        sec = prose.split(f"### {sym} — ", 1)[1].split("\n### ", 1)[0].split("\n## ", 1)[0]
        body = [ln for ln in sec.split("\n") if not ln.startswith(("- **Status:**", "- **Tiers:**"))]
        prose = prose.replace(sec, body[0] + "\n" + lines + "\n".join(body[1:]))
    pp.write_text(prose)
    assert_clean(lv, fresh)
    return fresh


def rc(lv, ws, *args):
    return lv("tracker", "--workspace", ws, "reset-clock", *args)


@pytest.mark.parametrize("sym, tier, old, new", [
    ("GOOG", "fat pitch", "      - { name: fat pitch, level: 235 }  # deep\n",
     "      - { name: fat pitch, level: 235, clock_reset: 2026-03-02 }  # deep\n"),
    ("GOOG", "starter", "      - {name: starter, level: 260}   # at fair\n",
     "      - {name: starter, level: 260, clock_reset: 2026-03-02}   # at fair\n"),
    ("BRK.B", "starter", "      clock_reset: 2026-07-20\n", "      clock_reset: 2026-03-02\n"),
    ("BRK.B", "fat pitch (1/3)", "      level: 7    # deep\n", "      level: 7    # deep\n      clock_reset: 2026-03-02\n"),
    ("brk-b", "starter", "level: 450, clock_reset: 2026-07-20}", "level: 450, clock_reset: 2026-03-02}"),
    ("BRK-B", "deep value", "{name: deep value, level: 400}]", "{name: deep value, level: 400, clock_reset: 2026-03-02}]"),
])
def test_reset_clock_changes_one_tier_in_place(hand, lv, sym, tier, old, new):
    levels, prose = files(hand)
    assert levels.count(old) == 1
    code, out = rc(lv, hand, sym, tier, "--on", "2026-03-02")
    assert code == 0, out
    assert files(hand) == (levels.replace(old, new), prose)
    assert_clean(lv, hand)
    code, out = rc(lv, hand, sym, tier, "--on", "2026-03-02")
    assert code == 0 and "no change" in out and files(hand) == (levels.replace(old, new), prose)


@pytest.mark.parametrize("sym, tier, old, new", [
    ("GOOG", "fat pitch", "level: 235 }  # deep", "level: 235, resolved_by: '[[2026-03-02-GOOG-pass]]', reopen_below: 210 }  # deep"),
    ("BRK.B", "starter", "      clock_reset: 2026-07-20\n",
     "      clock_reset: 2026-07-20\n      resolved_by: '[[2026-03-02-GOOG-pass]]'\n      reopen_below: 210\n"),
    ("BRK-B", "starter", "clock_reset: 2026-07-20}",
     "clock_reset: 2026-07-20, resolved_by: '[[2026-03-02-GOOG-pass]]', reopen_below: 210}"),
])
def test_resolve_then_unresolve_edits_one_tier_and_round_trips(hand, lv, sym, tier, old, new):
    before = files(hand)
    code, out = set_name(lv, hand, sym, "--resolve", tier, "--by", "2026-03-02-GOOG-pass", "--reopen-below", "210")
    assert code == 0, out
    assert files(hand) == (before[0].replace(old, new), before[1])
    assert_clean(lv, hand)
    code, out = set_name(lv, hand, sym, "--unresolve", tier)
    assert code == 0, out
    assert files(hand) == before


def test_a_mark_does_not_write_the_prose_file(hand, lv):
    """The unattended run may reset a clock but may not edit the prose file."""
    if os.geteuid() == 0:
        pytest.skip("root ignores file modes")
    pp = hand / "context/watch-config.md"
    pp.chmod(0o444)
    try:
        code, out = rc(lv, hand, "GOOG", "starter")
    finally:
        pp.chmod(0o644)
    assert code == 0, out
    assert "context/watch-config.md" not in out.splitlines()[0]
    assert _tier(hand, "GOOG", "starter")["clock_reset"] == dt.date.today()
    before = files(hand)
    code, out = rc(lv, hand, "GOOG", "starter")
    assert code == 0 and "GOOG: no change" in out and files(hand) == before


def test_resolve_then_unresolve_on_generated_files_round_trips(fresh, lv):
    set_name(lv, fresh, *ARM)
    before = files(fresh)
    assert set_name(lv, fresh, "GOOG", "--resolve", "fat pitch", "--by", "x", "--reopen-below", "210")[0] == 0
    assert set_name(lv, fresh, "GOOG", "--unresolve", "fat pitch")[0] == 0
    assert files(fresh) == before


def test_mark_errors_name_the_command_typed(fresh, lv):
    set_name(lv, fresh, *ARM)
    code, out = rc(lv, fresh, "GOOG", "nope")
    assert code == 2 and "reset-clock: GOOG has no tier named 'nope'" in out and "--reset-clock" not in out
    code, out = set_name(lv, fresh, "GOOG", "--resolve", "nope", "--by", "x", "--reopen-below", "5")
    assert code == 2 and "--resolve: GOOG has no tier named 'nope'" in out
