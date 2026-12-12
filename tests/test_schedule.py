"""`longview schedule`: the timer files it renders, and the runner's lock, log, runs line and failure notice."""
import datetime as dt
import json
import plistlib
from zoneinfo import ZoneInfo

import pytest

from longview import schedule as S
from longview.cli import main
from longview.config import ConfigError
from longview.scaffold import init_workspace

MONDAY = dt.date(2026, 3, 2)


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "ws"
    init_workspace(root)
    return root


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
                                         str(ws.resolve()), "--agent", "claude"]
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


def test_agent_command_never_bypasses_permissions():
    cmd = S.agent_command("/usr/local/bin/claude")
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    assert not any("bypass" in c.lower() or "skip-permissions" in c for c in cmd)
    settings = json.loads(cmd[cmd.index("--settings") + 1])
    assert "WebFetch" in settings["permissions"]["deny"] and "WebFetch" not in settings["permissions"]["allow"]
    assert "Edit(./alerts-log.md)" in settings["permissions"]["deny"]
    web = S.agent_settings(web=True)["permissions"]
    assert "WebSearch" in web["allow"] and "WebSearch" not in web["deny"]


# ---------------------------------------------------------------- runner
class FakeSteps:
    def __init__(self, codes=None, on_call=None):
        self.codes, self.calls, self.on_call = codes or {}, [], on_call

    def __call__(self, cmd, timeout):
        name = "agent" if cmd[1] == "-p" else cmd[3]
        self.calls.append(name)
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
