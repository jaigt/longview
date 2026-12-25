"""`longview schedule`: unattended runs on the person's own machine.

    schedule run JOB      run one job now, the way a timer would: a per-workspace lock, a dated log
                          under <state_dir>/logs/, a line in runs.jsonl and a desktop notice on failure
    schedule install      render launchd, systemd or cron files from adapters/schedule/ and print the
                          commands that load them; it writes files only with --write and loads them
                          only with --load (launchd and systemd; never cron, whose crontab is the
                          person's own)

Jobs:
    daily   `longview daily` (model-free)
    brief   `longview daily`, then a headless agent run of the morning-brief skill, then a model-free
            `longview validate --brief` on the result
    watch   `longview watch` (model-free)

The lock is one per workspace (<state_dir>/schedule.lock, an flock): daily, brief and watch write
the same quotes and state files, so no two run at once. A job that cannot take the lock within
LOCK_WAIT seconds fails and says so.

The agent run never bypasses permission checks. It runs in `dontAsk` mode with the rules from
agent_settings(): the longview commands the morning brief uses, edits only to the briefs, research and
journal folders and the two context files the brief keeps (research queue, known data gaps), never to
the files that hold the numbers or the rules later sessions read, and WebSearch plus WebFetch of sec.gov
pages only when `schedule run` is given --web (install writes --web or --no-web into every job).
The agent step also gets LONGVIEW_UNATTENDED in its environment, and the CLI itself then refuses the
operations listed in unattended.py.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from .config import Config, ConfigError, find_workspace, load_config, load_notes_config
from .unattended import ENV as UNATTENDED_ENV

JOBS = ("daily", "brief", "watch")
LOCK_WAIT = 900                      # seconds a job waits for another run in the same workspace
STEP_TIMEOUT = {"daily": 1800, "watch": 900, "agent": 2700, "check": 300}
LOG_KEEP_DAYS = 60
MARKET_TZ = "America/New_York"
AGENT_PROMPT = ("/longview:morning-brief This is an unattended scheduled run. `longview daily` already ran "
                "for today and wrote the brief; do not run it again unless the brief is missing. Never ask "
                "and never invent a value. Run longview commands as written, without redirecting their output.")

# The narrowest rules the morning brief needs. `dontAsk` denies anything not allowed here (or by the
# person's own settings); deny rules win over any allow, so the denials below also hold against a broad
# allow rule in the person's own settings.
AGENT_ALLOW_BASH = [
    "Bash(longview daily *)", "Bash(longview validate *)", "Bash(longview status *)",
    "Bash(longview journal due *)", "Bash(longview tracker check *)", "Bash(longview tracker symbols *)",
    "Bash(longview tracker render *)", "Bash(longview tracker reset-clock *)", "Bash(longview edgar *)",
    "Bash(longview valuation *)", "Bash(longview screen *)", "Bash(longview quotes fetch *)",
    "Bash(longview snapshot diff *)",
]
AGENT_DENY_BASH = [
    "Bash(longview * --accept-alerts-log*)", "Bash(longview tracker clock *)", "Bash(longview init *)",
    "Bash(longview tracker render * --commit*)", "Bash(longview schedule *)",
    "Bash(longview tracker set *)", "Bash(longview tracker * set *)",
    # Option names anywhere in the command, whatever comes before them.
    "Bash(longview *--commit*)", "Bash(longview *--accept*)", "Bash(longview tracker *--json*)",
    "Bash(longview daily *--offline-quotes*)",
    # A redirect would write a file the Edit denies cover; clearing the variable would drop the CLI's guard.
    "Bash(longview *>*)", f"Bash(*{UNATTENDED_ENV}*)", "Bash(env *)", "Bash(unset *)",
]
# Edits the brief's bookkeeping makes outside its own folders: queue ages and items, and logged data gaps.
CONTEXT_EDITS = ["context/research-queue.md", "context/known-data-gaps.md"]
# Files later sessions load as instructions or configuration, at any depth (Claude Code reads nested ones).
INSTRUCTION_FILES = ["CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"]
WEB_TOOLS = ["WebSearch", "WebFetch"]
# Fetching any page would let a planted page send workspace data out in a URL; dontAsk denies the rest.
WEB_ALLOW = ["WebSearch", "WebFetch(domain:sec.gov)", "WebFetch(domain:www.sec.gov)"]
# Used by `schedule permissions` outside a workspace: the paths `longview init` writes.
DEFAULT_PATHS = {"briefs": "briefs", "research": "research", "journal": "journal", "state": "state",
                 "alerts_log": "alerts-log.md", "levels": "context/levels.yaml",
                 "prose": "context/watch-config.md", "holdings": "holdings.yaml", "bench": "context/bench.md"}


def _edit_rule(root: Path, path: Path, tree: bool = False) -> List[str]:
    """Edit rules for a workspace file (or a folder with tree=True). Claude Code applies an Edit rule to
    every tool that writes files; `./x` is relative to the run's working directory (the workspace) and
    `//x` is an absolute path. A symlinked file also gets a rule for its target."""
    out = []
    for p in dict.fromkeys([Path(os.path.normpath(root / path)), (root / path).resolve()]):
        try:
            spec = "./" + p.relative_to(root).as_posix()
        except ValueError:
            spec = "/" + p.as_posix()
        out.append(f"Edit({spec.rstrip('/') + '/**' if tree else spec})")
    return out


def record_paths(cfg: Optional[Config]) -> Dict[str, Optional[Path]]:
    """The workspace paths the agent rules name, from longview.yaml; the init defaults without a workspace."""
    if cfg is None:
        return {k: Path(v) for k, v in DEFAULT_PATHS.items()}
    import yaml
    notes = load_notes_config(cfg)
    raw = (yaml.safe_load((cfg.root / "longview.yaml").read_text()) or {}).get("paths") or {}
    return {"briefs": notes.briefs_dir, "research": notes.research_dir, "journal": notes.journal_dir,
            "state": cfg.state_dir, "alerts_log": cfg.alerts_log, "levels": cfg.levels_path,
            "prose": cfg.prose_path, "holdings": cfg.holdings_path,
            "bench": cfg.root / str(raw.get("bench") or DEFAULT_PATHS["bench"])}


def agent_settings(cfg: Optional[Config] = None, web: bool = True) -> dict:
    root = cfg.root if cfg else Path.cwd()
    paths = record_paths(cfg)
    allow = list(AGENT_ALLOW_BASH)
    for key in ("briefs", "research", "journal"):
        allow += _edit_rule(root, paths[key], tree=True)
    for name in CONTEXT_EDITS:
        allow += _edit_rule(root, Path(name))
    deny = list(AGENT_DENY_BASH)
    for name in ("longview.yaml", "AGENTS.md", "conventions.md", ".mcp.json"):
        deny += _edit_rule(root, Path(name))
    deny += [f"Edit(./**/{name})" for name in INSTRUCTION_FILES] + ["Edit(./**/.claude/**)"]
    for key in ("briefs", "research", "journal"):   # a notes folder outside the workspace needs its own
        for rule in _edit_rule(root, paths[key], tree=True):
            if not rule.startswith("Edit(./"):
                base = rule[:-len("/**)")]
                deny += [f"{base}/**/{name})" for name in INSTRUCTION_FILES] + [f"{base}/**/.claude/**)"]
    deny += _edit_rule(root, paths["state"], tree=True)
    # The files that hold the numbers: changing them is confirm-first, and with web lookups on, a page
    # carrying planted instructions must not be able to reach them.
    for key in ("alerts_log", "levels", "prose", "holdings", "bench"):
        if paths[key] is not None:
            deny += _edit_rule(root, paths[key])
    deny = list(dict.fromkeys(deny + ([] if web else WEB_TOOLS)))
    allow = [r for r in dict.fromkeys(allow + (WEB_ALLOW if web else [])) if r not in deny]
    return {"permissions": {"allow": allow, "deny": deny}}


def agent_command(claude: str, web: bool = True, cfg: Optional[Config] = None) -> List[str]:
    # Said outright: a run that assumes it has no web skips the "why" behind a move without trying.
    reach = (" Web search and sec.gov pages are allowed in this run: use them for why a name moved."
             if web else " Web search is off in this run: where a move has no filing behind it, say so in one line.")
    return [claude, "-p", AGENT_PROMPT + reach, "--permission-mode", "dontAsk",
            "--settings", json.dumps(agent_settings(cfg, web), separators=(",", ":")),
            "--output-format", "text", "--max-turns", "80", "--no-session-persistence"]


# ----------------------------------------------------------------------------- run
class Lock:
    """An exclusive flock on a file; released when the process exits, even on a crash."""

    def __init__(self, path: Path):
        self.path = path
        self.fh = None

    def acquire(self, wait: float, poll: float = 5.0) -> bool:
        import fcntl
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a+")
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.fh.seek(0)
                self.fh.truncate()
                self.fh.write(f"{os.getpid()} {dt.datetime.now().isoformat(timespec='seconds')}\n")
                self.fh.flush()
                return True
            except OSError:
                if time.monotonic() >= deadline:
                    return False
                time.sleep(min(poll, max(0.0, deadline - time.monotonic())))

    def release(self) -> None:
        if self.fh:
            import fcntl
            fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
            self.fh.close()
            self.fh = None


def notify(title: str, message: str) -> None:
    """Best effort desktop notice; the runs log and the session-start status carry it regardless."""
    try:
        if sys.platform == "darwin" and shutil.which("osascript"):
            script = f"display notification {json.dumps(message)} with title {json.dumps(title)}"
            subprocess.run(["osascript", "-e", script], timeout=10, capture_output=True)
        elif shutil.which("notify-send"):
            subprocess.run(["notify-send", "--urgency=critical", title, message], timeout=10, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        pass


def _longview_cmd(*args: str) -> List[str]:
    return [sys.executable, "-m", "longview.cli", *args]


def _prune_logs(logs: Path, today: dt.date) -> None:
    cutoff = (today - dt.timedelta(days=LOG_KEEP_DAYS)).isoformat()
    for p in logs.glob("????-??-??-*.log"):
        if p.name[:10] < cutoff:
            p.unlink(missing_ok=True)


class Runner:
    def __init__(self, root: Path, job: str, *, agent: Optional[str] = None, web: bool = True,
                 today: Optional[dt.date] = None, lock_wait: float = LOCK_WAIT, notifier=notify, runner=None):
        self.cfg = load_config(root)
        assert self.cfg.state_dir is not None
        self.root, self.job, self.agent, self.web = self.cfg.root, job, agent, web
        self.today = today or dt.date.today()
        self.lock_wait, self.notify = lock_wait, notifier
        self.run_cmd = runner or self._subprocess
        self.logs = self.cfg.state_dir / "logs"
        self.log_path = self.logs / f"{self.today.isoformat()}-{job}.log"
        self.steps: Dict[str, str] = {}

    def _write(self, text: str) -> None:
        self.logs.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "a") as f:
            f.write(text)

    def _subprocess(self, cmd: List[str], timeout: int, env: Optional[Dict[str, str]] = None) -> int:
        self.logs.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "a") as f:
            try:
                return subprocess.run(cmd, cwd=self.root, stdout=f, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, timeout=timeout,
                                      env={**os.environ, **env} if env else None).returncode
            except subprocess.TimeoutExpired:
                f.write(f"\n[timed out after {timeout}s]\n")
                return 124
            except OSError as e:
                f.write(f"\n[could not start: {e}]\n")
                return 127

    def step(self, name: str, cmd: List[str], timeout: int, env: Optional[Dict[str, str]] = None) -> bool:
        stamp = dt.datetime.now().isoformat(timespec="seconds")
        shown = [c if len(c) < 200 else c[:60] + "…" for c in cmd]
        self._write(f"\n== {stamp} {name}: {shlex.join(shown)}\n")
        code = self.run_cmd(cmd, timeout, env) if env else self.run_cmd(cmd, timeout)
        self.steps[name] = "ok" if code == 0 else f"failed: exit {code}"
        self._write(f"== {name} exit {code}\n")
        return code == 0

    def run(self) -> int:
        start = dt.datetime.now(dt.timezone.utc)
        lock = Lock(self.cfg.state_dir / "schedule.lock")
        if not lock.acquire(self.lock_wait):
            self.steps["lock"] = f"failed: another longview run held the workspace lock for {int(self.lock_wait)}s"
            self._write(f"\n== {self.steps['lock']}\n")
        else:
            try:
                _prune_logs(self.logs, self.today)
                self._steps()
            finally:
                lock.release()
        failed = [k for k, v in self.steps.items() if v.startswith("failed")]
        code = 1 if failed else 0
        line = {"job": f"scheduled-{self.job}", "date": self.today.isoformat(), "mode": "commit",
                "start": start.isoformat(timespec="seconds"),
                "end": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "stages": self.steps, "log": str(self.log_path.relative_to(self.root))
                if self.log_path.is_relative_to(self.root) else str(self.log_path), "exit": code}
        runs = self.cfg.state_dir / "runs.jsonl"
        runs.parent.mkdir(parents=True, exist_ok=True)
        with open(runs, "a") as f:
            f.write(json.dumps(line) + "\n")
        if failed:
            self.notify(f"longview {self.job} failed",
                        f"{', '.join(failed)} failed for {self.root.name}; log: {line['log']}")
        return code

    def _steps(self) -> None:
        ws = ["--workspace", str(self.root)]
        if self.job == "watch":
            self.step("watch", _longview_cmd("watch", *ws), STEP_TIMEOUT["watch"])
            return
        ok = self.step("daily", _longview_cmd("daily", *ws), STEP_TIMEOUT["daily"])
        if self.job != "brief":
            return
        from .daily import last_run_idle
        idle = ok and last_run_idle(self.cfg.state_dir)
        if idle:
            self.steps["agent"] = f"not run: {idle}"
            return
        brief = self._brief_path()
        if not ok and not (brief and brief.exists()):
            self.steps["agent"] = "not run: no brief"
            return
        if not self.agent:
            self.steps["agent"] = "failed: no agent command configured"
            return
        self.step("agent", agent_command(self.agent, self.web, self.cfg), STEP_TIMEOUT["agent"],
                  env={UNATTENDED_ENV: str(self.root)})
        if brief and brief.exists():
            self.step("check", _longview_cmd("validate", *ws, "--brief", str(brief)), STEP_TIMEOUT["check"])
        else:
            self.steps["check"] = "failed: brief not found after the agent run"

    def _brief_path(self) -> Optional[Path]:
        notes = load_notes_config(self.cfg)
        return notes.briefs_dir / f"brief-{self.today.isoformat()}.md"


# ----------------------------------------------------------------------------- install
def templates_dir() -> Path:
    here = Path(__file__).resolve().parent
    for cand in (here / "_bundled" / "schedule", here.parents[1] / "adapters" / "schedule"):
        if cand.is_dir():
            return cand
    raise ConfigError("cannot find the bundled schedule templates; is longview installed correctly?")


def _render(template: str, values: Dict[str, str]) -> str:
    for k, v in values.items():
        template = template.replace("{{" + k + "}}", v)
    return template


def _hhmm(s: str) -> Tuple[int, int]:
    try:
        h, m = (int(x) for x in s.split(":"))
        if 0 <= h < 24 and 0 <= m < 60:
            return h, m
    except ValueError:
        pass
    raise ConfigError(f"time must be HH:MM (24-hour), got {s!r}")


def market_to_local(hhmm: str, market_tz: str, local_tz=None, on: Optional[dt.date] = None) -> Tuple[int, int, int]:
    """(hour, minute, day shift) in local time for a weekday time in the market's zone, as of `on`."""
    from zoneinfo import ZoneInfo
    h, m = _hhmm(hhmm)
    on = on or dt.date.today()
    at = dt.datetime(on.year, on.month, on.day, h, m, tzinfo=ZoneInfo(market_tz))
    local = at.astimezone(local_tz) if local_tz else at.astimezone()
    return local.hour, local.minute, (local.date() - at.date()).days


def _weekdays(shift: int) -> List[int]:
    """Mon..Fri (ISO 1..5) shifted by whole days, as ISO weekdays 1..7."""
    return sorted(((d - 1 + shift) % 7) + 1 for d in range(1, 6))


DAY_NAMES = {1: "Mon", 2: "Tue", 3: "Wed", 4: "Thu", 5: "Fri", 6: "Sat", 7: "Sun"}


def _label(root: Path, job: str) -> str:
    return f"longview.{job}.{hashlib.sha256(str(root).encode()).hexdigest()[:8]}"


def minimal_path(executables: List[str]) -> str:
    """The folders of the executables a job calls, plus the system folders; not the whole login PATH."""
    dirs: List[str] = []
    for exe in executables:
        if exe:
            d = str(Path(exe).parent)
            if d not in dirs:
                dirs.append(d)
    for d in ("/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"):
        if d not in dirs:
            dirs.append(d)
    return ":".join(dirs)


def stable_longview(explicit: Optional[str]) -> str:
    """An absolute longview executable that will still exist after a plugin update."""
    running = sys.argv[0] if Path(sys.argv[0]).name == "longview" and Path(sys.argv[0]).is_file() else None
    path = explicit or running or shutil.which("longview") or ""
    if not path:
        raise ConfigError("no `longview` on PATH: install it with `uv tool install` (see the README), "
                          "or pass --longview PATH")
    path = str(Path(path).expanduser().absolute())
    if not explicit and ("/plugins/cache/" in path or "/.venv/" in path):
        raise ConfigError(f"{path} lives in a plugin or project folder that changes on update; install a stable "
                          "copy with `uv tool install` (see the README) or pass --longview PATH")
    return path


def plan(root: Path, platform: str, *, longview: str, morning: Optional[str], watch: Optional[str],
         market_tz: str = MARKET_TZ, agent: Optional[str] = None, web: bool = True,
         dest: Optional[Path] = None, path_env: Optional[str] = None, local_tz=None,
         on: Optional[dt.date] = None) -> dict:
    """{files, load: [commands], unload: [commands], notes: [lines], steps: [(name, [(argv, tolerate)])]}
    for one workspace; `steps` is what --load runs, per job (empty for cron)."""
    cfg = load_config(root)
    assert cfg.state_dir is not None
    root = cfg.root
    logs = cfg.state_dir / "logs"
    tdir = templates_dir()
    # uv: the plugin's bin/longview shim, which the headless agent's Bash calls resolve to, runs through it
    path_env = path_env or minimal_path([longview] + [shutil.which(x) or "" for x in ((agent, "uv") if agent else ())])
    jobs: List[Tuple[str, List[Tuple[int, int, int]]]] = []   # (job, [(iso weekday, hour, minute)])
    notes: List[str] = []
    if morning:
        h, m = _hhmm(morning)
        jobs.append(("brief" if agent else "daily", [(d, h, m) for d in range(1, 6)]))
    if watch:
        h, m, shift = market_to_local(watch, market_tz, local_tz, on)
        jobs.append(("watch", [(d, h, m) for d in _weekdays(shift)]))
        notes.append(f"the watch runs at {watch} {market_tz} = {h:02d}:{m:02d} local"
                     + (f" ({'next' if shift > 0 else 'previous'} calendar day)" if shift else "")
                     + "; re-run install if your zone's daylight-saving dates differ from the market's")
    if not jobs:
        raise ConfigError("nothing to schedule: give --morning and/or --watch")

    def args_for(job: str) -> List[str]:
        a = [longview, "schedule", "run", job, "--workspace", str(root)]
        if job == "brief":
            a += ["--agent", agent or "claude", "--web" if web else "--no-web"]
        return a

    files: Dict[Path, str] = {}
    load: List[str] = []
    unload: List[str] = []
    steps: List[Tuple[str, List[Tuple[List[str], bool]]]] = []
    if platform == "launchd":
        dest = dest or Path.home() / "Library" / "LaunchAgents"
        tpl = (tdir / "launchd" / "job.plist").read_text()
        for job, times in jobs:
            label = _label(root, job)
            unit = dest / f"{label}.plist"
            cal = "\n".join(f"    <dict><key>Weekday</key><integer>{d % 7}</integer><key>Hour</key><integer>{h}"
                            f"</integer><key>Minute</key><integer>{m}</integer></dict>" for d, h, m in times)
            files[unit] = _render(tpl, {
                "JOB": job, "LABEL": label, "WORKSPACE": escape(str(root)), "UNIT_PATH": escape(str(unit)),
                "PROGRAM_ARGUMENTS": "\n".join(f"    <string>{escape(a)}</string>" for a in args_for(job)),
                "PATH": escape(path_env), "CALENDAR": cal, "LOG_DIR": escape(str(logs))})
            load.append(f"launchctl bootstrap gui/$(id -u) {shlex.quote(str(unit))}")
            domain = f"gui/{os.getuid()}"
            steps.append((label, [(["launchctl", "bootout", f"{domain}/{label}"], True),
                                  (["launchctl", "bootstrap", domain, str(unit)], False)]))
            unload.append(f"launchctl bootout gui/$(id -u)/{label} && rm {shlex.quote(str(unit))}")
        notes.append(f"launchd's own output goes to {logs}/launchd-JOB.log; each run's log is {logs}/DATE-JOB.log")
    elif platform == "systemd":
        dest = dest or Path.home() / ".config" / "systemd" / "user"
        svc, tmr = ((tdir / "systemd" / f"job.{x}").read_text() for x in ("service", "timer"))
        for job, times in jobs:
            name = _label(root, job).replace(".", "-")
            by_time: Dict[Tuple[int, int], List[int]] = {}
            for d, h, m in times:
                by_time.setdefault((h, m), []).append(d)
            cal = "\n".join(f"OnCalendar={','.join(DAY_NAMES[d] for d in ds)} *-*-* {h:02d}:{m:02d}:00"
                            for (h, m), ds in sorted(by_time.items()))
            vals = {"JOB": job, "NAME": name, "WORKSPACE": str(root), "PATH": path_env,
                    "EXEC_START": " ".join(_systemd_quote(a) for a in args_for(job)), "ON_CALENDAR": cal}
            files[dest / f"{name}.service"] = _render(svc, vals)
            files[dest / f"{name}.timer"] = _render(tmr, vals)
            load.append(f"systemctl --user daemon-reload && systemctl --user enable --now {name}.timer")
            steps.append((f"{name}.timer", [(["systemctl", "--user", "daemon-reload"], False),
                                            (["systemctl", "--user", "enable", "--now", f"{name}.timer"], False)]))
            unload.append(f"systemctl --user disable --now {name}.timer && rm {shlex.quote(str(dest / name))}.service "
                          f"{shlex.quote(str(dest / name))}.timer")
        notes.append("user timers run only while you are logged in unless you run `loginctl enable-linger` once")
    elif platform == "cron":
        dest = dest or root
        lines = []
        for job, times in jobs:
            by_time: Dict[Tuple[int, int], List[int]] = {}
            for d, h, m in times:
                by_time.setdefault((h, m), []).append(d % 7)
            for (h, m), ds in sorted(by_time.items()):
                cmd = " ".join(shlex.quote(a) for a in args_for(job))
                lines.append(f"{m} {h} * * {','.join(str(d) for d in sorted(ds))} cd {shlex.quote(str(root))} && "
                             f"mkdir -p {shlex.quote(str(logs))} && "
                             f"PATH={shlex.quote(path_env)} {cmd} >> {shlex.quote(str(logs))}/cron-{job}.log 2>&1")
        unit = dest / "longview.crontab"
        files[unit] = _render((tdir / "cron" / "crontab").read_text(), {"WORKSPACE": str(root),
                                                                       "CRON_LINES": "\n".join(lines)})
        load.append(f"crontab -e   # then paste the lines from {unit}")
        unload.append("crontab -e   # then delete the longview lines")
    else:
        raise ConfigError(f"unknown platform {platform!r} (launchd, systemd or cron)")
    if agent and morning:
        notes.append("the morning agent run uses `dontAsk` mode with the allow and deny rules printed by "
                     "`longview schedule permissions`; your own Claude Code allow rules apply to it too")
    return {"files": files, "load": load, "unload": unload, "notes": notes, "steps": steps}


def _run_tool(argv: List[str]) -> Tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        return r.returncode, r.stderr.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)


def load_jobs(steps) -> bool:
    """Run each job's load commands; print one line per job and any stderr. True when every job loaded."""
    ok = True
    for name, cmds in steps:
        for argv, tolerate in cmds:
            code, err = _run_tool(argv)
            if code != 0 and not tolerate:
                print(f"NOT loaded: {name}: {shlex.join(argv)} exited {code}", file=sys.stderr)
                if err:
                    print(err, file=sys.stderr)
                ok = False
                break
        else:
            print(f"loaded {name}")
    return ok


def _systemd_quote(a: str) -> str:
    if a and all(c.isalnum() or c in "/._-:=+,@" for c in a):
        return a
    return '"' + a.replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$").replace("%", "%%") + '"'


def detect_platform() -> str:
    if sys.platform == "darwin":
        return "launchd"
    if shutil.which("systemctl"):
        return "systemd"
    return "cron"


# ----------------------------------------------------------------------------- CLI
def add_commands(top, ws_help: str) -> None:
    sp = top.add_parser("schedule", help="unattended runs: `schedule install` writes timer files (--load "
                        "also loads them); `schedule run` is what they call")
    sp.add_argument("--workspace", help=ws_help)
    sub = sp.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run one job now with the workspace lock, a log and a failure notice")
    r.add_argument("job", choices=JOBS)
    r.add_argument("--workspace", default=argparse_suppress(), help=ws_help)
    r.add_argument("--agent", help="brief: the agent command to run headless (default: claude)")
    # Off unless asked for: a job file written when web was opt-in passes neither flag and stays off.
    r.add_argument("--web", dest="web", action="store_true", help="brief: allow WebSearch, and WebFetch of "
                   "sec.gov only, in the agent run (default: off; install writes --web or --no-web)")
    r.add_argument("--no-web", dest="web", action="store_false", help="brief: deny WebSearch and WebFetch")
    r.set_defaults(web=False)
    i = sub.add_parser("install", help="render launchd, systemd or cron files and print how to load them; "
                       "writes only with --write, loads only with --load")
    i.add_argument("--workspace", default=argparse_suppress(), help=ws_help)
    i.add_argument("--platform", choices=["auto", "launchd", "systemd", "cron"], default="auto")
    i.add_argument("--morning", default="07:00", help="local time for the morning run, HH:MM (default 07:00); "
                   "'off' to skip")
    i.add_argument("--watch", default="16:30", help=f"after-close watch, HH:MM in --market-tz (default 16:30); "
                   "'off' to skip")
    i.add_argument("--market-tz", default=MARKET_TZ, help=f"time zone of --watch (default {MARKET_TZ})")
    i.add_argument("--agent", default="auto", help="the agent that writes the brief's read after the morning "
                   "daily: auto (default: claude when it is on PATH), off (tables only), or claude or a path to "
                   "it (only Claude Code is supported)")
    i.add_argument("--no-web", dest="web", action="store_false", help="deny WebSearch and WebFetch to the "
                   "headless agent run (default: WebSearch, and WebFetch of sec.gov only, so the brief can say "
                   "why a name moved)")
    i.add_argument("--web", dest="web", action="store_true", help=argparse_suppress())
    i.set_defaults(web=True)
    i.add_argument("--longview", help="absolute path of the longview executable the timers call "
                   "(default: the one on PATH, if it is a stable install)")
    i.add_argument("--dest", help="write the files here instead of the platform's folder")
    i.add_argument("--write", action="store_true", help="write the files (default: print them only)")
    i.add_argument("--load", action="store_true", help="write the files, then load them with launchctl or "
                   "systemctl --user, replacing a job already loaded (implies --write; not for cron)")
    pp = sub.add_parser("permissions", help="print the permission rules the headless agent run uses")
    pp.add_argument("--workspace", default=argparse_suppress(), help=ws_help)
    pp.add_argument("--no-web", dest="web", action="store_false", help="show the rules for a --no-web install")
    sp.set_defaults(run=run_schedule)


def argparse_suppress():
    import argparse
    return argparse.SUPPRESS


def _root(args) -> Path:
    ws = getattr(args, "workspace", None)
    return Path(ws).expanduser().resolve() if ws else find_workspace(Path.cwd())


def resolve_agent(choice: Optional[str]) -> Tuple[Optional[str], str]:
    """(absolute agent path or None, why) for `install --agent`."""
    choice = (choice or "auto").strip()
    if choice.lower() in ("off", "none"):
        return None, "--agent off"
    if choice.lower() == "auto":
        found = shutil.which("claude")
        return (str(Path(found).absolute()), "") if found else (None, "no claude on PATH")
    if Path(choice).name != "claude":
        raise ConfigError("--agent: only `claude` is supported for the headless morning brief")
    found = shutil.which(str(Path(choice).expanduser()))
    if not found:
        raise ConfigError(f"--agent {choice}: not found or not executable. Give the full path to claude, "
                          "or --agent off to schedule the tables only")
    return str(Path(found).absolute()), ""


def run_schedule(args) -> int:
    if args.cmd == "permissions":
        try:
            root = _root(args)
        except ConfigError:   # no workspace here: show the rules for the paths `longview init` writes
            root = None
        cfg = load_config(root) if root else None
        print(json.dumps(agent_settings(cfg, args.web), indent=1))
        where = (f"for {cfg.root}" if cfg else "for a workspace with the default paths (no longview.yaml "
                 "here; run it inside your workspace to see yours)")
        print(f"These are the rules {where}. Mode: dontAsk (anything not allowed is denied, never "
              "prompted); deny rules win over any allow, including your own. "
              + ("WebSearch is allowed and WebFetch only for sec.gov; `install --no-web` denies both."
                 if args.web else "WebSearch and WebFetch are denied (--no-web)."))
        print(f"The run also sets {UNATTENDED_ENV}, and the CLI then refuses init, schedule install|run, tracker "
              "set|clock, tracker render --commit, --accept-alerts-log, a non-dry-run watch, snapshot writes, "
              "daily --offline-quotes, another workspace, and any --json or --out path that is not a new file "
              "under the state folder.")
        return 0
    root = _root(args)
    if args.cmd == "run":
        agent = args.agent or ("claude" if args.job == "brief" else None)
        agent = (shutil.which(agent) or agent) if agent else None   # not found: the step fails with exit 127
        code = Runner(root, args.job, agent=agent, web=args.web).run()
        print(f"longview schedule run {args.job}: {'ok' if code == 0 else 'FAILED'} (log under state/logs/)")
        return code
    platform = detect_platform() if args.platform == "auto" else args.platform
    if args.load and platform == "cron":
        raise ConfigError("--load does not edit your crontab. Run `longview schedule install --write`, then "
                          "`crontab -e` and paste the lines from the longview.crontab it wrote")
    if args.load and platform == "systemd" and args.dest:
        raise ConfigError("--load with --dest: systemctl --user only finds units in its own folders. "
                          "Drop --dest, or use --write and load them yourself")
    args.write = args.write or args.load
    off = lambda v: None if (v or "").lower() in ("off", "none", "") else v  # noqa: E731
    morning = off(args.morning)
    agent, why = resolve_agent(args.agent) if morning else (None, "")
    p = plan(root, platform, longview=stable_longview(args.longview), morning=morning,
             watch=off(args.watch), market_tz=args.market_tz, agent=agent, web=args.web,
             dest=Path(args.dest).expanduser() if args.dest else None)
    for path, text in p["files"].items():
        if args.write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            print(f"wrote {path}")
        else:
            print(f"--- {path} (not written; add --write)\n{text}")
    loaded = True
    if args.load:
        print(f"\n{platform}: loading")
        loaded = load_jobs(p["steps"])
    else:
        print(f"\n{platform}: nothing is loaded until you run, yourself (or re-run with --load):")
        for c in p["load"]:
            print(f"  {c}")
    print("to remove it later:")
    for c in p["unload"]:
        print(f"  {c}")
    for n in p["notes"]:
        print(f"note: {n}")
    if morning and agent:
        web = "web search on, pages fetched from sec.gov only" if args.web else "web search off"
        print(f"morning job: longview daily, then the morning-brief skill headless with {agent} ({web}); "
              "--agent off schedules the tables only")
    elif morning:
        print(f"morning job: longview daily only ({why}); the brief's read is written when you run the "
              "morning-brief skill")
    return 0 if loaded else 1
