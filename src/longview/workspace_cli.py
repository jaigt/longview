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
    ip.add_argument("--preset", default="quality-mos", help="method preset: a bundled name, or a folder holding a preset.yaml (default: quality-mos)")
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

    sp = top.add_parser("status", help="one line: the last daily run and its result, reviews due, alerts-log "
                        "lines not yet in a brief")
    sp.add_argument("--workspace", help=ws_help)
    sp.add_argument("--date", help="today, for reviews due (default: today)")
    sp.set_defaults(run=run_status)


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
    print("next: the setup skill fills the workspace by interview: in Claude Code type /longview:setup;")
    print("in another agent ask it to \"set up longview\". You can also edit the files by hand.")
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


def _last_runs(state_dir: Path) -> dict:
    """{job: last committed line} from the runs log; a line without `job` is a daily run, and a daily
    run that found no new session after the last one that did run is kept apart as "daily-idle"."""
    last: dict = {}
    p = state_dir / "runs.jsonl"
    if not p.is_file():
        return last
    for raw in p.read_text().splitlines():
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if isinstance(line, dict) and line.get("mode", "commit") == "commit":
            job = line.get("job", "daily")
            if job == "daily" and line.get("status") == "no-session":
                job = "daily-idle"
            elif job == "daily":
                last.pop("daily-idle", None)
            last[job] = line
    return last


def _failed(line: dict) -> list:
    return [k for k, v in (line.get("stages") or {}).items() if str(v).startswith("failed")]


def run_status(args) -> int:
    from .notes import journal_entries, reviews_due
    from .store import Workspace
    from .validate import SETUP_HINT, template_state
    cfg, notes = _workspace(args)
    day = _date(args.date)
    assert cfg.state_dir is not None
    runs = _last_runs(cfg.state_dir)
    parts = []
    d = runs.get("daily")
    if template_state(cfg):
        parts.append(SETUP_HINT)
    elif d is None:
        parts.append("no daily run yet")
    elif d.get("exit") == 0:
        parts.append(f"daily {d.get('date')} ok" + (f" → {d['output']}" if d.get("output") else ""))
    else:
        parts.append(f"daily {d.get('date')} FAILED at {', '.join(_failed(d)) or 'unknown stage'}")
    idle = runs.pop("daily-idle", None)
    if idle:
        parts.append(f"{idle.get('date')}: {idle.get('note')}")
    for job, line in runs.items():   # watch and scheduled-* jobs: shown only when their last run failed
        if job != "daily" and line.get("exit") != 0:
            log = f" (log {line['log']})" if line.get("log") else ""
            parts.append(f"{job} {line.get('date')} FAILED at {', '.join(_failed(line)) or 'unknown stage'}{log}")
    entries, _ = journal_entries(notes.journal_dir, notes.journal_index)
    due = reviews_due(entries, day)
    parts.append(f"reviews due: {len(due)}" + (f" ({', '.join(str(e.fm.get('ticker')) for e in due)})" if due else ""))
    if d is not None:
        new = [a for a in Workspace(cfg).parse_alerts() if a["date"] >= str(d.get("date"))]
        parts.append(f"new alerts since {d.get('date')}: {len(new)}"
                     + (f" ({', '.join(sorted({a['symbol'] for a in new}))})" if new else ""))
    waiting = _waiting(cfg, notes)
    if waiting:
        parts.append(waiting)
    print("longview · " + " · ".join(parts))
    return 0


def _waiting(cfg, notes) -> str:
    """`read pending` and `calls: N (SYM, ...)` for the latest brief; "" when absent or unreadable."""
    try:
        from .notes import placeholders
        from .validate import tracker_dir, tracker_files
        briefs = sorted(notes.briefs_dir.glob("brief-????-??-??.md")) if notes.briefs_dir.is_dir() else []
        if not briefs:
            return ""
        latest = briefs[-1]
        out = []
        from .briefcheck import parse_brief
        from .daily import GEN_CLOSE
        b = parse_brief(latest.read_text())
        read = b.read.split(GEN_CLOSE, 1)[-1]
        if b.fm.get("model_free") is not True and placeholders(read):
            out.append("read pending")
        try:
            day = latest.stem[len("brief-"):]
            res = json.loads(tracker_files(tracker_dir(cfg), day)[0].read_text())
            from .notes import journal_entries
            # a decision logged since that tracker run answers the call before the next run clears it
            decided = {str(e.fm.get("ticker")) for e in journal_entries(notes.journal_dir, notes.journal_index)[0]
                       if str(e.fm.get("decided")) >= day}
            syms = sorted(sym for sym, r in res["rows"].items() if sym not in decided
                          and any((t["tripped"] or t["logged_trip"]) and not t.get("resolved") for t in r["tiers"]))
        except Exception:
            syms = []
        if syms:
            out.append(f"calls: {len(syms)} ({', '.join(syms)})")
        return " · ".join(out)
    except Exception:   # a hook line: a missing or malformed file must never break it
        return ""


def run_journal(args) -> int:
    from .notes import journal_entries, reviews_due
    cfg, notes = _workspace(args)
    day = _date(args.date)
    entries, errors = journal_entries(notes.journal_dir, notes.journal_index)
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
