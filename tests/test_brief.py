"""validate --brief: budgets, placeholders, the rule, and the number check against evidence and tracker output."""
import shutil

import pytest

from conftest import write_quotes
from longview.briefcheck import count_words, data_numbers
from longview.cli import main
from longview.evidence import append_evidence, make_entry

DATE = "2026-03-02"
QUOTES = {"AAA": 95.0, "BBB": 200.0, "CCC": 49.0}

READ = """\
# Brief — 2026-03-02

*Ran at 09:15 on prior-close marks from the 2026-02-27 session.*

## Your calls today

**No calls today.**

## What moved

1. **AAA** closed at $95.00, +5.6% above its $90 starter and 5.0% below its ~$100 fair value ([[2026-03-01-AAA-anchor|AAA anchor]]). Trailing P/E is 24.4× on FY25 EPS from the 10-K; Q3 FY26 guidance is unchanged.
2. **CCC** sits 8.9% above its $45 tier after 3 quiet sessions; the S&P 500 backdrop persisted and nothing printed a 52-week low.

Queue item #2 is at age 2/3, so its kill window closes in 1 more brief. Quiet: BBB.
"""


def brief_text(read=READ, day="quiet", below="", rule="---"):
    return (f"---\ntype: brief\ndate: {DATE}\nday: {day}\n---\n\n{read}\n{rule}\n\n## Working record\n\n"
            f"**Filings:** no new filings (verified).\n{below}")


@pytest.fixture
def bws(ws, capsys):
    """The tracker test workspace with that day's tracker output and one evidence entry saved."""
    (ws / "holdings.yaml").write_text("sleeves:\n  core:\n    - {symbol: AAA, shares: 1, cost_basis: 80}\n"
                                      "    - {symbol: MMF, shares: 50}\n")
    tdir = ws / "state" / "tracker"
    tdir.mkdir(parents=True)
    q = write_quotes(ws, "q.json", QUOTES)
    assert main(["tracker", "--workspace", str(ws), "render", "--quotes", q, "--date", DATE,
                 "--json", str(tdir / f"tracker-{DATE}.json")]) == 0
    (tdir / f"tracker-{DATE}.md").write_text(capsys.readouterr().out)
    append_evidence(ws / "state" / "evidence.jsonl",
                    [make_entry("longview", "AAA", "pe_ttm", 24.3712, key={"date": "2026-02-27"})])
    return ws


@pytest.fixture
def check(bws, capsys):
    def _check(text, *extra):
        p = bws / "briefs" / f"brief-{DATE}.md"
        p.parent.mkdir(exist_ok=True)
        p.write_text(text)
        code = main(["validate", "--workspace", str(bws), "--brief", str(p), *extra])
        return code, capsys.readouterr().out
    return _check


def brief_lines(out):
    return [l for l in out.splitlines() if ": brief." in l]


def test_good_brief_passes(check):
    code, out = check(brief_text())
    assert code == 0, out
    assert out.strip() == "workspace is valid"


def test_number_not_in_any_source_is_reported_with_its_line(check):
    code, out = check(brief_text(READ.replace("$95.00", "$97.40")))
    assert code == 1
    assert brief_lines(out) == [
        "briefs/brief-2026-03-02.md:17: brief.number: '$97.40' is not in the evidence log or the tracker "
        "output within rounding (±0.005)"]


def test_rounding_follows_the_displayed_precision(check):
    assert check(brief_text(READ.replace("+5.6%", "+5.56%")))[0] == 0      # 5.5556 shown to 2 places
    assert check(brief_text(READ.replace("+5.6%", "+5.5%")))[0] == 1       # outside half a unit
    assert check(brief_text(READ.replace("24.4×", "24×")))[0] == 0         # 24.37 rounds to 24
    assert check(brief_text(READ.replace("24.4×", "24.3×")))[0] == 1


def test_bare_numbers_of_ten_or_more_are_data(check):
    assert check(brief_text(READ.replace("$95.00", "95")))[0] == 0
    code, out = check(brief_text(READ.replace("$95.00", "97")))
    assert code == 1 and "'97' is not in the evidence log" in out


def test_read_over_the_quiet_budget_fails_but_fits_a_signal_day(check):
    long_read = READ + "\n" + " ".join(["word"] * 700) + "\n"
    code, out = check(brief_text(long_read))
    assert code == 1
    assert [l.split(": ", 1)[1] for l in brief_lines(out)] == [
        f"brief.read-words: the read is {count_words(long_read)} words; the quiet-day budget is 700"]
    assert check(brief_text(long_read, day="signal"))[0] == 0


def test_whole_file_over_budget_fails(check):
    code, out = check(brief_text(below=" ".join(["cell"] * 2600) + "\n"))
    assert code == 1
    assert any("brief.total-words: the file is" in l and "the budget is 2500" in l for l in brief_lines(out))


def test_budgets_come_from_config(check, bws):
    import yaml
    cfg = yaml.safe_load((bws / "longview.yaml").read_text())
    cfg["brief"] = {"read_words_quiet": 40}
    (bws / "longview.yaml").write_text(yaml.safe_dump(cfg))
    code, out = check(brief_text())
    assert code == 1 and "the quiet-day budget is 40" in out


def test_unfilled_placeholder_fails(check):
    code, out = check(brief_text(READ.replace("**No calls today.**", "{{numbered list of calls}}")))
    assert code == 1
    assert "briefs/brief-2026-03-02.md:13: brief.placeholder: unfilled template placeholder {{numbered list of calls}}" in out


def test_missing_rule_fails(check):
    code, out = check(brief_text(rule=""))
    assert code == 1 and "brief.rule: no horizontal rule" in out


def test_table_separator_is_not_the_rule(check):
    code, out = check(brief_text(READ + "\n| a | b |\n|---|---|\n| x | y |\n"))
    assert code == 0, out


def test_bad_frontmatter_fails(check):
    code, out = check(brief_text(day="busy"))
    assert code == 1 and "brief.frontmatter: day: must be quiet or signal, got 'busy'" in out
    code, out = check(brief_text().replace("type: brief", "type: note"))
    assert code == 1 and "brief.frontmatter: type: must be 'brief'" in out
    code, out = check(READ)
    assert code == 1 and "brief.frontmatter: no frontmatter" in out


def test_no_tracker_output_for_the_day(check, bws):
    shutil.rmtree(bws / "state" / "tracker")
    code, out = check(brief_text())
    assert code == 1
    assert "brief.sources: no tracker output was found" in out
    assert "'$95.00' is not in the evidence log" in out
    assert "'24.4×'" not in out          # still found in the evidence log


def test_explicit_tracker_file(check, bws, tmp_path):
    moved = tmp_path / "t.json"
    shutil.move(bws / "state" / "tracker" / f"tracker-{DATE}.json", moved)
    (bws / "state" / "tracker" / f"tracker-{DATE}.md").unlink()
    assert check(brief_text())[0] == 1
    assert check(brief_text(), "--tracker", str(moved))[0] == 0


def test_numbers_below_the_rule_are_not_checked(check):
    assert check(brief_text(below="| AAA | $123.45 | 77.7% |\n"))[0] == 0


def test_template_brief_fails_on_placeholders(bws, capsys):
    from longview.scaffold import resource_dir
    tmpl = resource_dir("templates") / "workspace" / "briefs" / "_template.md"
    code = main(["validate", "--workspace", str(bws), "--brief", str(tmpl)])
    out = capsys.readouterr().out
    assert code == 1 and "brief.placeholder" in out and "brief.number" not in out


# ---------------------------------------------------------------- the data-number rule, unit level
def values(text, **kw):
    return [(t.text, t.value) for t in data_numbers(text, **kw)]


def test_what_counts_as_data():
    text = ("1. On 2026-03-02 at 09:15, Q3 FY26 sales rose 12.5% to $1.2B; 3 calls; trip 2/3; the 52-week low; "
            "S&P 500 flat; per the 10-K; item #4; [[2025-01-01-AAA-note|note 77]]; 6th percentile; 24x; 15 bps; "
            "up 40; in 2025; 7 names; 30 days; Dec 7, 2026; 1,250 shares; the 3rd tranche; C$2,410.50; Q3'26")
    assert values(text) == [("12.5%", 12.5), ("$1.2B", 1.2e9), ("77", 77.0), ("6", 6.0), ("24x", 24.0),
                            ("15 bps", 15.0), ("40", 40.0), ("1,250", 1250.0), ("C$2,410.50", 2410.5)]


def test_line_numbers_and_ignore_terms():
    toks = data_numbers("first line\nthe Fund 100 rose 12.5%\n", first_line=10, ignore_terms=["Fund 100"])
    assert [(t.line, t.text) for t in toks] == [(11, "12.5%")]


def test_list_numbering_and_markdown_link_targets():
    assert values("12. Item\n   3) item\n[up 4.5%](https://example.com/a/2026/99)\n") == [("4.5%", 4.5)]


def test_word_count_ignores_pipes_rules_and_comments():
    assert count_words("| a | b |\n|---|---|\n<!-- not counted here -->\nthree more words") == 5
