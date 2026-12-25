"""`longview schedule`: the timer files it renders, and the runner's lock, log, runs line and failure notice."""
import datetime as dt
import json
import plistlib
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

from longview import schedule as S
from longview.cli import main
from longview.config import ConfigError, load_config
from longview.scaffold import init_workspace

MONDAY = dt.date(2026, 3, 2)
CLAUDE = "/opt/cc/bin/claude"


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "ws"
    init_workspace(root)
    return root


@pytest.fixture(autouse=True)
def claude_on_path(monkeypatch):
    """`install --agent auto` looks for claude on PATH; no test depends on this machine's. Set
    `found["claude"]` to put one there."""
    real, found = S.shutil.which, {"claude": None}

    def which(name, *a, **kw):
        if Path(name).name == "claude":
            return found["claude"] if name in ("claude", found["claude"]) else None
        return real(name, *a, **kw)
    monkeypatch.setattr(S.shutil, "which", which)
    return found


def _plan(ws, platform, tmp_path, **kw):
    kw.setdefault("morning", "07:00")
    kw.setdefault("watch", "16:30")
    return S.plan(ws, platform, longview="/opt/lv/bin/longview", dest=tmp_path / "units",
                  path_env="/opt/lv/bin:/usr/bin:/bin", local_tz=ZoneInfo("America/New_York"), on=MONDAY, **kw)


def test_launchd_plist_parses_and_calls_the_runner_on_weekdays(ws, tmp_path):
    p = _plan(ws, "launchd", tmp_path, agent="claude")
    plists = {path.name: plistlib.loads(text.encode()) for path, text in p["files"].items()}
    brief = next(v for k, v in plists.items() if ".brief." in k)
    assert brief["ProgramArguments"] == ["/opt/lv/bin/longview", "schedule", "run", "brief", "--workspace",
                                         str(ws.resolve()), "--agent", "claude", "--web"]
    assert [(c["Weekday"], c["Hour"], c["Minute"]) for c in brief["StartCalendarInterval"]] == \
        [(d, 7, 0) for d in range(1, 6)]
    assert brief["WorkingDirectory"] == str(ws.resolve()) and brief["RunAtLoad"] is False
    watch = next(v for k, v in plists.items() if ".watch." in k)
    assert watch["ProgramArguments"][3] == "watch" and "--agent" not in watch["ProgramArguments"]
    assert all(c["Hour"] == 16 and c["Minute"] == 30 for c in watch["StartCalendarInterval"])
    assert all(c.startswith("launchctl bootstrap gui/$(id -u) ") for c in p["load"])


def test_without_an_agent_the_morning_job_is_the_model_free_daily(ws, tmp_path):
    p = _plan(ws, "launchd", tmp_path, watch=None)
    (only,) = p["files"].values()
    assert "<string>daily</string>" in only and "claude" not in only


def test_watch_time_follows_the_market_zone_across_midnight(ws, tmp_path):
    # 16:30 in New York is 06:30 the next morning in Tokyo (standard time), so Tue..Sat locally
    p = S.plan(ws, "cron", longview="/opt/lv/bin/longview", morning=None, watch="16:30", dest=tmp_path,
               path_env="/usr/bin", local_tz=ZoneInfo("Asia/Tokyo"), on=dt.date(2026, 1, 5))
    text = next(iter(p["files"].values()))
    assert "30 6 * * 2,3,4,5,6 cd " in text
    assert any("next calendar day" in n for n in p["notes"])


def test_systemd_units(ws, tmp_path):
    p = _plan(ws, "systemd", tmp_path)
    names = sorted(x.name for x in p["files"])
    assert len(names) == 4 and all(n.startswith("longview-") for n in names)
    timer = next(t for f, t in p["files"].items() if f.name.endswith(".timer") and "-watch-" in f.name)
    assert "OnCalendar=Mon,Tue,Wed,Thu,Fri *-*-* 16:30:00" in timer and "Persistent=true" in timer
    svc = next(t for f, t in p["files"].items() if f.name.endswith(".service") and "-daily-" in f.name)
    assert f"ExecStart=/opt/lv/bin/longview schedule run daily --workspace {ws.resolve()}" in svc


def test_install_refuses_a_longview_that_moves_on_update(monkeypatch):
    monkeypatch.setattr(S.shutil, "which", lambda _: "/home/u/.claude/plugins/cache/x/longview/0.1.0/.venv/bin/longview")
    with pytest.raises(ConfigError, match="uv tool install"):
        S.stable_longview(None)
    assert S.stable_longview("/opt/lv/bin/longview") == "/opt/lv/bin/longview"


def test_install_prints_and_writes_nothing_without_write(ws, tmp_path, capsys):
    dest = tmp_path / "units"
    code = main(["schedule", "install", "--workspace", str(ws), "--platform", "launchd", "--dest", str(dest),
                 "--longview", "/opt/lv/bin/longview"])
    out = capsys.readouterr().out
    assert code == 0 and not dest.exists()
    assert "not written; add --write" in out and "nothing is loaded until you run, yourself" in out


def _settings(cmd):
    return json.loads(cmd[cmd.index("--settings") + 1])["permissions"]


def test_agent_command_never_bypasses_permissions(ws):
    cmd = S.agent_command("/usr/local/bin/claude", cfg=load_config(ws))
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    assert not any("bypass" in c.lower() or "skip-permissions" in c for c in cmd)
    rules = _settings(cmd)
    # web search, and fetches from sec.gov only: bare WebFetch is neither allowed nor denied (dontAsk denies it)
    assert [r for r in rules["allow"] if r.startswith("Web")] == ["WebSearch", "WebFetch(domain:sec.gov)", "WebFetch(domain:www.sec.gov)"]
    assert not [r for r in rules["deny"] if r.startswith("Web")]
    assert "Edit(./alerts-log.md)" in rules["deny"]
    off = S.agent_settings(load_config(ws), web=False)["permissions"]
    assert {"WebSearch", "WebFetch"} <= set(off["deny"]) and not [r for r in off["allow"] if r.startswith("Web")]


def _matches(rule, command):
    """Claude Code's Bash rule wildcard, approximately: `*` matches any run of characters."""
    pattern = rule[len("Bash("):-1]
    return re.fullmatch(".*".join(map(re.escape, pattern.split("*"))), command) is not None


def test_reset_clock_is_allowed_and_tracker_set_is_denied(ws):
    rules = S.agent_settings(load_config(ws))["permissions"]
    assert "Bash(longview tracker reset-clock *)" in rules["allow"]
    denies = [r for r in rules["deny"] if r.startswith("Bash(")]
    for cmd in ('longview tracker reset-clock ABC "Tier 1" --on 2026-03-02',
                'longview tracker --workspace . reset-clock ABC "Tier 1"'):
        assert not [r for r in denies if _matches(r, cmd)], cmd
    for cmd in ("longview tracker set ABC --fair 100", "longview tracker --workspace . set ABC --fair 100"):
        assert [r for r in denies if _matches(r, cmd)], cmd


def test_agent_rules_parse_and_no_rule_is_both_allowed_and_denied(ws):
    cfg = load_config(ws)
    for cfg_, web in ((cfg, True), (cfg, False), (None, True), (None, False)):
        rules = _settings(S.agent_command(CLAUDE, web, cfg_))
        assert rules["allow"] and rules["deny"] and not set(rules["allow"]) & set(rules["deny"])
        assert "Bash(longview tracker set *)" in rules["deny"]
    rules = S.agent_settings(cfg)["permissions"]
    for f in ("context/levels.yaml", "context/watch-config.md", "holdings.yaml", "context/bench.md"):
        assert f"Edit(./{f})" in rules["deny"], f
    assert "Edit(./briefs/**)" in rules["allow"]


def test_context_edits_are_the_two_bookkeeping_files_and_instruction_files_are_denied(ws):
    rules = S.agent_settings(load_config(ws))["permissions"]
    edits = [r for r in rules["allow"] if r.startswith("Edit(./context")]
    assert edits == ["Edit(./context/research-queue.md)", "Edit(./context/known-data-gaps.md)"]
    assert not [r for r in rules["allow"] if "context/**" in r or r == "Edit(./**)"]
    for rule in ("Edit(./**/CLAUDE.md)", "Edit(./**/CLAUDE.local.md)", "Edit(./**/AGENTS.md)",
                 "Edit(./**/.claude/**)", "Edit(./AGENTS.md)", "Edit(./.mcp.json)"):
        assert rule in rules["deny"], rule


def test_a_notes_folder_outside_the_workspace_gets_its_own_instruction_file_denies(ws, tmp_path):
    raw = yaml.safe_load((ws / "longview.yaml").read_text())
    raw["paths"]["research"] = "../shared/research"
    (ws / "longview.yaml").write_text(yaml.safe_dump(raw))
    rules = S.agent_settings(load_config(ws))["permissions"]
    shared = (tmp_path / "shared" / "research").resolve()
    assert f"Edit(/{shared}/**)" in rules["allow"]
    assert f"Edit(/{shared}/**/CLAUDE.md)" in rules["deny"] and f"Edit(/{shared}/**/AGENTS.md)" in rules["deny"]


@pytest.mark.parametrize("cmd", [
    "longview tracker render --json context/levels.yaml", "longview tracker --workspace . render --commit",
    "longview tracker render --commit", "longview validate --accept-alerts", "longview daily --offline-quotes x.json",
    "longview status > context/philosophy.md", "longview status >> context/watchlist.md",
    "LONGVIEW_UNATTENDED= longview daily", "env -u LONGVIEW_UNATTENDED longview daily",
    "env -i longview daily", "unset LONGVIEW_UNATTENDED", "longview schedule run brief",
])
def test_bash_denies_cover_the_obvious_forms(ws, cmd):
    denies = [r for r in S.agent_settings(load_config(ws))["permissions"]["deny"] if r.startswith("Bash(")]
    assert [r for r in denies if _matches(r, cmd)], cmd


@pytest.mark.parametrize("cmd", [
    "longview daily", "longview daily --no-commit", "longview tracker render",
    "longview validate --brief briefs/brief-2026-03-02.md", "longview quotes fetch ABC --json",
    "longview tracker reset-clock ABC t1", "longview snapshot diff --json",
])
def test_bash_denies_leave_the_brief_commands_alone(ws, cmd):
    denies = [r for r in S.agent_settings(load_config(ws))["permissions"]["deny"] if r.startswith("Bash(")]
    assert not [r for r in denies if _matches(r, cmd)], cmd


@pytest.mark.parametrize("platform", ["launchd", "systemd", "cron"])
@pytest.mark.parametrize("web", [True, False])
def test_install_writes_an_explicit_web_flag_into_every_brief_job(ws, tmp_path, platform, web):
    p = _plan(ws, platform, tmp_path, agent="claude", web=web)
    brief = [t for f, t in p["files"].items() if platform == "cron" or ("brief" in f.name and f.suffix != ".timer")]
    assert brief and all(("--web" in t) is web and ("--no-web" in t) is not web for t in brief)


def test_agent_rules_follow_the_workspace_paths(ws, tmp_path):
    raw = yaml.safe_load((ws / "longview.yaml").read_text())
    raw["paths"].update({"levels": "numbers/lv.yaml", "prose": "notes/why.md", "briefs": "daily",
                         "holdings": "../shared/positions.yaml"})
    (ws / "longview.yaml").write_text(yaml.safe_dump(raw))
    rules = S.agent_settings(load_config(ws))["permissions"]
    shared = (tmp_path / "shared" / "positions.yaml").resolve()
    for rule in ("Edit(./numbers/lv.yaml)", "Edit(./notes/why.md)", f"Edit(/{shared})"):
        assert rule in rules["deny"], rule
    assert "Edit(./context/levels.yaml)" not in rules["deny"] and "Edit(./holdings.yaml)" not in rules["deny"]
    assert "Edit(./daily/**)" in rules["allow"] and "Edit(./briefs/**)" not in rules["allow"]
    assert not set(rules["allow"]) & set(rules["deny"])


def test_permissions_prints_the_workspace_rules(ws, tmp_path, capsys, monkeypatch):
    raw = yaml.safe_load((ws / "longview.yaml").read_text())
    raw["paths"]["levels"] = "numbers/lv.yaml"
    (ws / "longview.yaml").write_text(yaml.safe_dump(raw))
    assert main(["schedule", "permissions", "--workspace", str(ws)]) == 0
    out = capsys.readouterr().out
    rules = json.loads(out[:out.rindex("}") + 1])["permissions"]
    assert "Edit(./numbers/lv.yaml)" in rules["deny"] and "WebFetch(domain:sec.gov)" in rules["allow"]
    assert f"for {ws.resolve()}" in out
    assert main(["schedule", "permissions", "--workspace", str(ws), "--no-web"]) == 0
    out = capsys.readouterr().out
    assert "WebFetch" in json.loads(out[:out.rindex("}") + 1])["permissions"]["deny"]
    monkeypatch.chdir(tmp_path)   # no workspace: the rules for the paths `longview init` writes
    assert main(["schedule", "permissions"]) == 0
    out = capsys.readouterr().out
    assert "Edit(./context/levels.yaml)" in out and "default paths" in out


# ---------------------------------------------------------------- install --agent and --no-web
def _install_one(ws, tmp_path, *extra):
    code = main(["schedule", "install", "--workspace", str(ws), "--platform", "launchd", "--dest",
                 str(tmp_path / "units"), "--longview", "/opt/lv/bin/longview", "--watch", "off", "--write", *extra])
    (unit,) = (tmp_path / "units").glob("*.plist")
    return code, plistlib.loads(unit.read_bytes())


def test_install_auto_schedules_the_agent_when_claude_is_on_path(ws, tmp_path, claude_on_path, capsys):
    claude_on_path["claude"] = CLAUDE
    code, job = _install_one(ws, tmp_path)
    out = capsys.readouterr().out
    assert code == 0 and job["ProgramArguments"][3] == "brief"
    assert job["ProgramArguments"][-3:] == ["--agent", CLAUDE, "--web"]
    assert job["EnvironmentVariables"]["PATH"].split(":")[1] == "/opt/cc/bin"
    assert (f"morning job: longview daily, then the morning-brief skill headless with {CLAUDE} (web search on, "
            "pages fetched from sec.gov only); --agent off schedules the tables only") in out


def test_install_auto_without_claude_schedules_the_tables_only(ws, tmp_path, capsys):
    code, job = _install_one(ws, tmp_path)
    out = capsys.readouterr().out
    assert code == 0 and job["ProgramArguments"][3] == "daily" and "--agent" not in job["ProgramArguments"]
    assert ("morning job: longview daily only (no claude on PATH); the brief's read is written when you run "
            "the morning-brief skill") in out


def test_install_agent_off_ignores_claude_on_path(ws, tmp_path, claude_on_path, capsys):
    claude_on_path["claude"] = CLAUDE
    code, job = _install_one(ws, tmp_path, "--agent", "off")
    assert code == 0 and job["ProgramArguments"][3] == "daily"
    assert "morning job: longview daily only (--agent off)" in capsys.readouterr().out


def test_install_no_web_is_written_into_the_job(ws, tmp_path, claude_on_path, capsys):
    claude_on_path["claude"] = CLAUDE
    code, job = _install_one(ws, tmp_path, "--agent", "claude", "--no-web")
    assert code == 0 and job["ProgramArguments"][-3:] == ["--agent", CLAUDE, "--no-web"]
    assert "(web search off)" in capsys.readouterr().out


def test_install_explicit_claude_must_exist_and_other_agents_are_refused(ws, tmp_path, capsys):
    assert main(["schedule", "install", "--workspace", str(ws), "--agent", "claude"]) == 2
    assert "--agent off" in capsys.readouterr().err
    assert main(["schedule", "install", "--workspace", str(ws), "--agent", "codex"]) == 2
    assert "only `claude` is supported" in capsys.readouterr().err


@pytest.mark.parametrize("flags,web", [([], False), (["--web"], True), (["--no-web"], False)])
def test_run_brief_web_is_off_unless_the_job_passes_web(ws, monkeypatch, flags, web):
    seen = {}

    def fake(self, cmd, timeout, env=None):
        if cmd[1] == "-p":
            seen["rules"] = _settings(cmd)
        elif cmd[3] == "daily":
            (ws / "briefs" / f"brief-{dt.date.today().isoformat()}.md").write_text("x")
        return 0
    monkeypatch.setattr(S.Runner, "_subprocess", fake)
    # what a job file written by 0.2.x calls: --agent claude, and --web only if it was given at install
    assert main(["schedule", "run", "brief", "--workspace", str(ws), "--agent", "/bin/claude", *flags]) == 0
    assert ("WebSearch" in seen["rules"]["allow"]) is web and ("WebFetch" in seen["rules"]["deny"]) is not web
    assert ("WebFetch(domain:sec.gov)" in seen["rules"]["allow"]) is web and "WebFetch" not in seen["rules"]["allow"]
    assert "Edit(./context/levels.yaml)" in seen["rules"]["deny"]


# ---------------------------------------------------------------- runner
class FakeSteps:
    def __init__(self, codes=None, on_call=None):
        self.codes, self.calls, self.on_call, self.envs = codes or {}, [], on_call, {}

    def __call__(self, cmd, timeout, env=None):
        name = "agent" if cmd[1] == "-p" else cmd[3]
        self.calls.append(name)
        self.envs[name] = env
        if self.on_call:
            self.on_call(name)
        return self.codes.get(name, 0)


def _runs(ws):
    return [json.loads(l) for l in (ws / "state" / "runs.jsonl").read_text().splitlines()]


def test_runner_brief_runs_daily_then_agent_then_the_check(ws):
    def make_brief(name):
        if name == "daily":
            (ws / "briefs" / "brief-2026-03-02.md").write_text("x")
    steps, notices = FakeSteps(on_call=make_brief), []
    code = S.Runner(ws, "brief", agent="/bin/claude", today=MONDAY, runner=steps,
                    notifier=lambda t, m: notices.append(t)).run()
    assert code == 0 and steps.calls == ["daily", "agent", "validate"] and not notices
    line = _runs(ws)[-1]
    assert line["job"] == "scheduled-brief" and line["exit"] == 0
    assert line["stages"] == {"daily": "ok", "agent": "ok", "check": "ok"}
    assert (ws / "state" / "logs" / "2026-03-02-brief.log").exists()
    # only the agent step carries the CLI's unattended guard, pinned to this workspace
    assert steps.envs == {"daily": None, "agent": {"LONGVIEW_UNATTENDED": str(ws.resolve())}, "validate": None}


def test_the_agent_step_environment_adds_to_the_inherited_one(ws, monkeypatch):
    monkeypatch.delenv("LONGVIEW_UNATTENDED", raising=False)
    probe = [S.sys.executable, "-c", "import os, sys; sys.exit(0 if os.environ.get('LONGVIEW_UNATTENDED') == 'x' "
             "and os.environ.get('PATH') else 3)"]
    runner = S.Runner(ws, "watch", today=MONDAY, notifier=lambda t, m: None)
    assert runner._subprocess(probe, 30, {"LONGVIEW_UNATTENDED": "x"}) == 0
    assert runner._subprocess(probe, 30) == 3


def test_runner_failure_is_logged_and_noticed(ws):
    notices = []
    code = S.Runner(ws, "brief", agent="/bin/claude", today=MONDAY, runner=FakeSteps({"daily": 1}),
                    notifier=lambda t, m: notices.append((t, m))).run()
    assert code == 1
    line = _runs(ws)[-1]
    assert line["stages"]["daily"] == "failed: exit 1" and line["stages"]["agent"] == "not run: no brief"
    assert notices and notices[0][0] == "longview brief failed" and "daily" in notices[0][1]
    main(["status", "--workspace", str(ws), "--date", "2026-03-02"])


def test_runner_waits_for_the_lock_and_fails_when_it_cannot_get_it(ws):
    held = S.Lock(ws / "state" / "schedule.lock")
    assert held.acquire(0)
    notices, steps = [], FakeSteps()
    try:
        code = S.Runner(ws, "watch", today=MONDAY, runner=steps, lock_wait=0.2,
                        notifier=lambda t, m: notices.append(t)).run()
    finally:
        held.release()
    assert code == 1 and steps.calls == [] and notices
    assert "held the workspace lock" in _runs(ws)[-1]["stages"]["lock"]
    assert S.Runner(ws, "watch", today=MONDAY, runner=steps, notifier=lambda t, m: None).run() == 0


def test_status_shows_a_failed_scheduled_job(ws, capsys):
    S.Runner(ws, "watch", today=MONDAY, runner=FakeSteps({"watch": 1}), notifier=lambda t, m: None).run()
    main(["status", "--workspace", str(ws), "--date", "2026-03-02"])
    out = capsys.readouterr().out
    assert "scheduled-watch 2026-03-02 FAILED at watch (log state/logs/2026-03-02-watch.log)" in out


# ---------------------------------------------------------------- install --load
@pytest.fixture
def tools(monkeypatch):
    calls, codes = [], {}

    def fake(argv):
        calls.append(argv)
        for key, (code, err) in codes.items():
            if key in argv:
                return code, err
        return 0, ""
    monkeypatch.setattr(S, "_run_tool", fake)
    return calls, codes


def _install(ws, tmp_path, platform, *extra):
    return main(["schedule", "install", "--workspace", str(ws), "--platform", platform, "--dest",
                 str(tmp_path / "units"), "--longview", "/opt/lv/bin/longview", "--load", *extra])


def test_load_launchd_boots_out_then_bootstraps_each_job(ws, tmp_path, tools, capsys):
    calls, _ = tools
    assert _install(ws, tmp_path, "launchd") == 0
    out = capsys.readouterr().out
    uid = f"gui/{S.os.getuid()}"
    units = sorted((tmp_path / "units").glob("*.plist"))
    assert len(units) == 2
    expected = []
    for u in units:
        label = u.stem
        expected += [["launchctl", "bootout", f"{uid}/{label}"], ["launchctl", "bootstrap", uid, str(u)]]
    assert calls == expected
    assert out.count("loaded longview.") == 2 and "run, yourself" not in out and "to remove it later" in out


def test_load_launchd_rerun_ignores_a_job_that_is_not_loaded(ws, tmp_path, tools, capsys):
    calls, codes = tools
    codes["bootout"] = (3, "Boot-out failed: 3: No such process")
    assert _install(ws, tmp_path, "launchd") == 0
    assert [c[1] for c in calls] == ["bootout", "bootstrap"] * 2


def test_load_failure_prints_stderr_exits_nonzero_and_keeps_the_files(ws, tmp_path, tools, capsys):
    calls, codes = tools
    codes["bootstrap"] = (5, "Bootstrap failed: 5: Input/output error")
    assert _install(ws, tmp_path, "launchd") == 1
    cap = capsys.readouterr()
    assert "Bootstrap failed: 5: Input/output error" in cap.err and "NOT loaded" in cap.err
    assert len(list((tmp_path / "units").glob("*.plist"))) == 2


def test_load_systemd_reloads_and_enables_the_timers(ws, tmp_path, tools, capsys, monkeypatch):
    calls, _ = tools
    monkeypatch.setenv("HOME", str(tmp_path))
    assert main(["schedule", "--workspace", str(ws), "install", "--platform", "systemd",
                 "--longview", "/usr/local/bin/longview", "--load"]) == 0
    timers = sorted(p.name for p in (tmp_path / ".config/systemd/user").glob("*.timer"))
    assert len(timers) == 2
    assert calls == [c for t in timers for c in (["systemctl", "--user", "daemon-reload"],
                                                 ["systemctl", "--user", "enable", "--now", t])]


def test_load_refuses_cron_and_touches_nothing(ws, tmp_path, tools, capsys):
    calls, _ = tools
    assert _install(ws, tmp_path, "cron") != 0
    assert "crontab -e" in capsys.readouterr().err
    assert calls == [] and not (tmp_path / "units").exists()


def test_load_refuses_a_systemd_folder_systemctl_will_not_search(ws, tmp_path, tools, capsys):
    calls, _ = tools
    assert _install(ws, tmp_path, "systemd") == 2
    assert "--load with --dest" in capsys.readouterr().err
    assert calls == [] and not (tmp_path / "units").exists()


def test_the_agent_prompt_says_whether_web_is_on():
    assert "Web search and sec.gov pages are allowed" in S.agent_command("claude", web=True)[2]
    assert "Web search is off" in S.agent_command("claude", web=False)[2]
