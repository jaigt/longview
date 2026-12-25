"""The CLI's own guard for the unattended agent run.

`longview schedule run brief` sets LONGVIEW_UNATTENDED to the workspace root in the environment of the
headless agent step only. While it is set, `main()` refuses, before anything runs, the operations that
run must never perform. The permission rules in schedule.py stay as a second layer; this one is keyed on
the parsed arguments, so an option spelled differently on the command line cannot slip past it.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from .config import find_workspace, load_config

ENV = "LONGVIEW_UNATTENDED"

# Options that write to a caller-chosen path: (group, subcommand) -> (attribute, option as typed).
OUTPUT_OPTIONS = {("tracker", "render"): ("json", "--json"), ("tracker", "watch"): ("json", "--json"),
                  ("charts", None): ("out", "--out")}


def active() -> bool:
    return bool(os.environ.get(ENV))


def _refused_operation(args) -> Optional[str]:
    group, cmd = args.group, getattr(args, "cmd", None)
    if group == "init":
        return "`longview init`"
    if group == "schedule" and cmd in ("install", "run"):
        return f"`longview schedule {cmd}`"
    if group == "tracker" and cmd in ("set", "clock"):
        return f"`longview tracker {cmd}`"
    if group == "tracker" and cmd == "render" and args.commit:
        return "`tracker render --commit`"
    if group == "tracker" and cmd == "watch" and args.append_alerts:
        return "`tracker watch --append-alerts`"
    if group == "watch" and not args.dry_run:
        return "`longview watch` without --dry-run (it appends to the alerts log)"
    if group == "snapshot" and cmd != "diff":
        return "`longview snapshot` (it writes the snapshot the next diff compares against)"
    if group == "daily" and args.offline_quotes:
        return "`daily --offline-quotes` (the day's closes come from the fetch)"
    if getattr(args, "accept_alerts_log", False):
        return "`--accept-alerts-log`"
    return None


def _workspace(args) -> Path:
    ws = getattr(args, "workspace", None)
    return (Path(ws).expanduser() if ws else find_workspace(Path.cwd())).resolve()


def _output_refusal(args, root: Path) -> Optional[str]:
    attr, flag = OUTPUT_OPTIONS.get((args.group, getattr(args, "cmd", None)), (None, None))
    value = getattr(args, attr, None) if attr else None
    if not isinstance(value, str):
        return None
    from .snapshot import snapshot_dir
    from .validate import tracker_dir
    cfg = load_config(root)
    assert cfg.state_dir is not None
    state = cfg.state_dir.resolve()
    target = (Path.cwd() / (Path(value).expanduser() if attr == "out" else Path(value))).resolve()
    # Folders whose files the CLI reads back by name (tracker output, snapshots, quotes, valuation, cache).
    read_back = [p.resolve() for p in (tracker_dir(cfg), snapshot_dir(cfg), cfg.state_dir / "quotes",
                                       cfg.state_dir / "valuation", cfg.state_dir / "cache")]
    if not target.is_relative_to(state) or target == state:
        return f"{flag} {value}: outside {state}"
    if any(target.is_relative_to(p) for p in read_back):
        return f"{flag} {value}: inside a folder the CLI reads back"
    if attr == "json" and target.exists():
        return f"{flag} {value}: the file already exists"
    return None


def refusal(args) -> Optional[str]:
    """A one-line reason when the unattended run must not do what `args` asks; None otherwise."""
    if not active():
        return None
    op = _refused_operation(args)
    if op:
        return f"{op} is not allowed in an unattended run ({ENV} is set)"
    if args.group == "schedule":   # `schedule permissions` prints rules and needs no workspace
        return None
    root = _workspace(args)
    pinned = os.environ[ENV]
    if os.path.isabs(pinned) and root != Path(pinned).resolve():
        return f"this unattended run may use only the workspace at {pinned}, not {root} ({ENV} is set)"
    out = _output_refusal(args, root)
    if out:
        return f"{out}; an unattended run writes output only to a new file under the state folder ({ENV} is set)"
    return None
