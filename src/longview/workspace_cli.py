"""CLI commands for the workspace itself: `init`, `validate`, `journal due`.

    init      create a workspace from the template and a preset (never overwrites)
    validate  check config, holdings, levels vs prose, note frontmatter, the alerts log and (--brief) a brief;
              exit 0 clean · 1 problems · 2 config or usage error
    journal   `journal due`: open reviews due on or before a date
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from .config import ConfigError, find_workspace, load_config, load_notes_config


def add_commands(top, ws_help: str) -> None:
    ip = top.add_parser("init", help="create a new workspace from the template and a preset")
    ip.add_argument("dir", nargs="?", default=".", help="folder to create the workspace in (default: cwd)")
    ip.add_argument("--preset", default="quality-mos", help="method preset (default: quality-mos)")
    ip.set_defaults(run=run_init)

    vp = top.add_parser("validate", help="check the workspace (and optionally a brief); exit 1 on problems")
    vp.add_argument("--workspace", help=ws_help)
    vp.add_argument("--brief", help="also check this brief: budgets, placeholders, numbers vs evidence")
    vp.add_argument("--tracker", action="append", default=[],
                    help="tracker output (.json or .md) to match the brief's numbers against "
                         "(default: state/tracker/tracker-<brief date>.json and .md)")
    vp.add_argument("--date", help="today, for overdue reviews (default: today)")
    vp.add_argument("--json", action="store_true", help="print the result as JSON")
    vp.add_argument("--accept-alerts-log", action="store_true",
                    help="record the alerts log as it is now as the new baseline (after a confirmed correction)")
    vp.set_defaults(run=run_validate)

    jp = top.add_parser("journal", help="decision journal")
    jp.add_argument("--workspace", help=ws_help)
    js = jp.add_subparsers(dest="cmd", required=True)
    jd = js.add_parser("due", help="open reviews due on or before a date")
    jd.add_argument("--date", help="YYYY-MM-DD (default: today)")
    jd.add_argument("--json", action="store_true")
    jp.set_defaults(run=run_journal)


def _date(s):
    try:
        return dt.date.fromisoformat(s) if s else dt.date.today()
    except ValueError:
        raise ConfigError(f"--date must be YYYY-MM-DD, got {s!r}")


def _workspace(args):
    root = Path(args.workspace).expanduser() if args.workspace else find_workspace(Path.cwd())
    cfg = load_config(root)
    return cfg, load_notes_config(cfg)


def run_init(args) -> int:
    from .scaffold import init_workspace
    target = Path(args.dir).expanduser().resolve()
    files = init_workspace(target, args.preset)
    print(f"created a longview workspace in {target} ({len(files)} files, preset {args.preset})")
    print("next: read AGENTS.md, set your sleeves in longview.yaml, then run `longview validate`")
    return 0


def run_validate(args) -> int:
    from .validate import report, run_validate as run
    cfg, notes = _workspace(args)
    brief = None
    if args.brief:
        brief = Path(args.brief).expanduser()
        if not brief.is_file():
            raise ConfigError(f"--brief: {brief} not found")
    trackers = [Path(t).expanduser() for t in args.tracker]
    for t in trackers:
        if not t.is_file():
            raise ConfigError(f"--tracker: {t} not found")
    findings = run(cfg, notes, today=_date(args.date), brief=brief, tracker_paths=trackers,
                   accept_alerts=args.accept_alerts_log)
    sys.stdout.write(report(findings, args.json))
    return 1 if any(f.level == "error" for f in findings) else 0


def run_journal(args) -> int:
    from .notes import journal_entries, reviews_due
    cfg, notes = _workspace(args)
    day = _date(args.date)
    entries, errors = journal_entries(notes.journal_dir)
    for p, err in errors:
        print(f"skipped {p.relative_to(cfg.root)}: {err} (run `longview validate`)", file=sys.stderr)
    due = reviews_due(entries, day)
    rows = [{"review": str(e.review), "ticker": e.fm.get("ticker"), "action": e.fm.get("action"),
             "status": e.fm.get("status"), "sleeve": e.fm.get("sleeve"), "days_overdue": (day - e.review).days,
             "path": str(e.path.relative_to(cfg.root))} for e in due]
    if args.json:
        print(json.dumps({"date": str(day), "due": rows}, indent=1))
        return 0
    if not rows:
        print(f"No reviews due on or before {day}.")
        return 0
    print(f"Reviews due on or before {day}:")
    for r in rows:
        late = f" · {r['days_overdue']} days overdue" if r["days_overdue"] > 0 else " · due today" if r["days_overdue"] == 0 else ""
        print(f"- {r['review']} · {r['ticker']} {r['action']} ({r['status']}){late} · {r['path']}")
    return 0
