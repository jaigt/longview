"""`longview` console entry point.

    daily      the day's deterministic run and the brief's working record (see daily.py)
    tracker    margin-of-safety tracker (reads saved quotes; never fetches)
    quotes     fetch regular-session closes into a dated quotes file the tracker reads
    edgar      SEC EDGAR annual fundamentals and recent material filings
    valuation  trailing P/E as of past dates and its percentile in the symbol's own history

Exit codes: 0 ok · 1 a data failure (or, for `edgar filings`, something was filed) ·
2 configuration or usage error · 3 `edgar filings` found nothing but could not check every symbol.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import tracker as T
from .config import ConfigError, find_workspace, load_config
from .daily import add_commands as add_daily_commands
from .store import Workspace
from .unattended import refusal
from .workspace_cli import add_commands as add_workspace_commands


def _positions(path: Optional[str], cfg, quotes: dict):
    """Return (positions, warnings)."""
    if not path:
        if cfg.holdings_path and cfg.holdings_path.exists():
            path = str(cfg.holdings_path)
        else:
            return {}, []
    if path.lower().endswith(".json"):
        from .adapters.broker_json import load_broker_json  # optional adapter, imported lazily
        return load_broker_json(path, cfg)
    from .holdings import load_holdings
    warnings: List[str] = []
    return load_holdings(Path(path), cfg, quotes, warnings), warnings


def _quote_extras(paths: List[str]) -> tuple:
    """Home-listing closes and FX rates saved by `quotes fetch` ({"home": {...}, "fx": {...}})."""
    home: dict = {}
    fx: dict = {}
    for p in paths or []:
        data = T.load_json(p)
        if isinstance(data, dict):
            home.update({str(k).upper(): float(v) for k, v in (data.get("home") or {}).items()})
            fx.update({str(k).upper(): float(v) for k, v in (data.get("fx") or {}).items()})
    return home, fx


WS_HELP = "workspace root containing longview.yaml (default: search upward from cwd)"


def _session(args) -> Optional[str]:
    """The quotes files' session date, unless a price on the command line replaces one of theirs."""
    if args.quote or args.home or args.fx:
        return None
    return T.quotes_session(args.quotes)


class Parser(argparse.ArgumentParser):
    """No abbreviated options: the unattended run's deny rules match options as written, so `--comm`
    must not mean `--commit`. add_subparsers() builds every subparser with this class too."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)


def build_parser() -> argparse.ArgumentParser:
    ap = Parser(prog="longview")
    top = ap.add_subparsers(dest="group", required=True)
    add_workspace_commands(top, WS_HELP)  # init, validate, journal (they set args.run)
    add_daily_commands(top, WS_HELP)      # daily
    from .watch import add_commands as add_watch_commands
    add_watch_commands(top, WS_HELP)      # watch
    from .schedule import add_commands as add_schedule_commands
    add_schedule_commands(top, WS_HELP)   # schedule run|install|permissions
    tp = top.add_parser("tracker", help="margin-of-safety tracker")
    tp.add_argument("--workspace", help=WS_HELP)
    sub = tp.add_subparsers(dest="cmd", required=True)

    sub.add_parser("symbols", help="print the symbols to quote")
    sub.add_parser("check", help="diff the levels file against the prose file")

    def common(p):
        p.add_argument("--quotes", action="append", default=[], help="quotes JSON file (repeatable)")
        p.add_argument("--quote", action="append", default=[], help="override SYM=price (repeatable)")
        p.add_argument("--home", action="append", default=[], help="home-market close SYM=price, e.g. ABC.TO=2827.94")
        p.add_argument("--fx", action="append", default=[], help="FX rate PAIR=rate, e.g. USDCAD=1.3917")
        p.add_argument("--positions", help="holdings YAML, or a broker positions .json (adapter)")
        p.add_argument("--date", help="run date YYYY-MM-DD (default today)")
        p.add_argument("--json", help="also write the full result as JSON to this path")

    pr = sub.add_parser("render", help="working-record tables as markdown")
    common(pr)
    pr.add_argument("--commit", action="store_true", help="persist state (one caller per day should do this)")
    pw = sub.add_parser("watch", help="after-close trip check")
    common(pw)
    pw.add_argument("--append-alerts", action="store_true", help="append new trips to the alerts log")
    pc = sub.add_parser("clock", help="show or set a trip clock (manual correction / seeding)")
    pc.add_argument("key", nargs="?", help='clock key "SYM|tier name"')
    pc.add_argument("--set", type=int, help="set the count")
    pc.add_argument("--since", help="count_since date YYYY-MM-DD")
    pc.add_argument("--dates", help="comma-separated session dates already counted")
    from .watchset import add_command as add_set_command
    add_set_command(sub)                  # tracker set
    from .watchset import add_reset_clock
    add_reset_clock(sub)                  # tracker reset-clock

    qp = top.add_parser("quotes", help="fetch closes for the tracker")
    qp.add_argument("--workspace", help=WS_HELP)
    qs = qp.add_subparsers(dest="cmd", required=True)
    qf = qs.add_parser("fetch", help="last regular-session daily close for every symbol the tracker needs, "
                       "or for the symbols named (recorded as evidence only)")
    qf.add_argument("symbols", nargs="*", help="any symbols, tracked or not: print and record their closes in the "
                    "evidence log without writing the tracker's quotes file")
    qf.add_argument("--date", help="session date YYYY-MM-DD (default: the latest completed session)")
    qf.add_argument("--json", action="store_true", help="with symbols: print the result as JSON")

    ep = top.add_parser("edgar", help="SEC EDGAR fundamentals and filings")
    ep.add_argument("--workspace", help=WS_HELP)
    ep.add_argument("--refresh", action="store_true", help="ignore the response cache")
    es = ep.add_subparsers(dest="cmd", required=True)
    ef = es.add_parser("fundamentals", help="annual series: revenue, margins, EPS, FCF, ROIC")
    ef.add_argument("symbol")
    ef.add_argument("--years", type=int, default=15)
    ef.add_argument("--json", action="store_true", help="print JSON instead of the table")
    eg = es.add_parser("filings", help="recent material filings; exit 1 if anything was filed")
    eg.add_argument("symbols", nargs="*", help="default: the workspace's levels and holdings symbols")
    eg.add_argument("--days", type=int, default=90)
    eg.add_argument("--date", help="window end YYYY-MM-DD (default today)")
    eg.add_argument("--forms", nargs="+", help="only these forms (default: material forms)")
    eg.add_argument("--all-forms", action="store_true", help="include Form 4, 144, 424B2 and the rest")
    eg.add_argument("--json", action="store_true")

    vp = top.add_parser("valuation", help="trailing P/E with the EPS known at each date")
    vp.add_argument("--workspace", help=WS_HELP)
    vp.add_argument("--refresh", action="store_true", help="ignore the EDGAR response cache")
    vs = vp.add_subparsers(dest="cmd", required=True)
    va = vs.add_parser("pe-at", help="P/E as of past date(s)")
    va.add_argument("symbol")
    va.add_argument("--date", action="append", required=True, help="YYYY-MM-DD (repeatable)")
    va.add_argument("--json", action="store_true")
    vh = vs.add_parser("history", help="current P/E and its percentile in the symbol's own history")
    vh.add_argument("symbol")
    vh.add_argument("--since", help="start the history here instead of at the first available TTM")
    vh.add_argument("--json", action="store_true")

    sn = top.add_parser("snapshot", help="write the day's snapshot (from the saved tracker output unless --quotes is "
                        "given); `snapshot diff` reports what changed")
    sn.add_argument("--workspace", help=WS_HELP)
    sn.add_argument("--quotes", action="append", default=[], help="quotes JSON file (repeatable)")
    sn.add_argument("--quote", action="append", default=[], help="override SYM=price (repeatable)")
    sn.add_argument("--home", action="append", default=[], help="home-market close SYM=price")
    sn.add_argument("--fx", action="append", default=[], help="FX rate PAIR=rate")
    sn.add_argument("--positions", help="holdings YAML, or a broker positions .json (adapter)")
    sn.add_argument("--date", help="snapshot date YYYY-MM-DD (default today)")
    sns = sn.add_subparsers(dest="cmd")
    sd = sns.add_parser("diff", help="what changed against the previous (or a named) snapshot")
    sd.add_argument("--date", default=argparse.SUPPRESS, help="YYYY-MM-DD (default today)")
    sd.add_argument("--workspace", default=argparse.SUPPRESS, help=WS_HELP)
    sd.add_argument("--against", help="earlier snapshot date to compare with (default: the previous one)")
    sd.add_argument("--json", action="store_true")

    cp = top.add_parser("charts", help="SVG charts, an HTML page and a markdown fragment from a snapshot")
    cp.add_argument("--workspace", help=WS_HELP)
    cp.add_argument("--date", help="snapshot date YYYY-MM-DD (default today)")
    cp.add_argument("--out", help="output directory (default: <state_dir>/charts/<date>)")
    cp.add_argument("--valuation", action="append", default=[],
                    help="saved `valuation history --json` result file (repeatable); *.json in <state_dir>/valuation/ are read too")
    cp.add_argument("--theme", choices=["auto", "light", "dark"], default="auto",
                    help="auto follows the viewer's colour scheme (default)")
    from .screen_cli import add_commands as add_screen_commands
    add_screen_commands(top, WS_HELP)  # screen divergence (sets args.run)
    return ap


def _load(args):
    root = Path(args.workspace).expanduser() if args.workspace else find_workspace(Path.cwd())
    return load_config(root)


def _evidence(cfg):
    from .evidence import EvidenceLog, evidence_path
    return EvidenceLog(evidence_path(cfg.state_dir))


def run_quotes(args) -> int:
    from .data import quotes as Q
    from .data.prices import get_provider
    cfg = _load(args)
    if args.symbols:
        log = _evidence(cfg)
        try:
            res = Q.fetch_symbols(args.symbols, get_provider(cfg.price_provider), log,
                                  date=T.parse_date(args.date) if args.date else None)
        finally:
            log.flush()
        sys.stdout.write(json.dumps(res, indent=1) + "\n" if args.json else Q.render_symbols(res))
        return 1 if res["failures"] else 0
    levels = Workspace(cfg).load_levels()
    log = _evidence(cfg)
    try:
        res = Q.fetch_quotes(cfg, levels, get_provider(cfg.price_provider), log,
                             date=T.parse_date(args.date) if args.date else None)
        path = Q.write_quotes_file(cfg.state_dir, res)
    finally:
        log.flush()
    sys.stdout.write(Q.render_quotes(res, path, cfg.root))
    return 1 if res["failures"] else 0


def _splits_or_note(symbol: str, cfg):
    from .data.prices import ProviderError, ProviderUnavailable, get_provider
    try:
        return get_provider(cfg.price_provider).splits(symbol), None
    except (ProviderError, ProviderUnavailable) as e:
        return None, f"per-share values and share counts are as filed, not split-adjusted ({e})"


def run_edgar(args) -> int:
    from .data import filings as F
    from .data import fundamentals as FU
    from .data import classfacts
    from .data.edgar import (COMPANYFACTS_URL, FOREIGN_MSG, NOT_MAPPED_MSG, PREDECESSOR_NOTE, SUCCESSOR_MSG,
                             EdgarClient, EdgarError, is_foreign_filer, successor_filing)
    cfg = _load(args)
    client = EdgarClient.from_config(cfg, refresh=args.refresh)
    log = _evidence(cfg)
    try:
        if args.cmd == "filings":
            syms = args.symbols or F.workspace_symbols(cfg, Workspace(cfg).load_levels())
            if not syms:
                raise ConfigError("no symbols: pass some, or add names to the levels file")
            forms = set(args.forms) if args.forms else (None if args.all_forms else F.MATERIAL)
            res = F.recent_filings(client, syms, args.days, forms, T.parse_date(args.date), log)
            sys.stdout.write(json.dumps(res, indent=1) + "\n" if args.json else F.render(res, args.days))
            return F.exit_code(res)
        sym = args.symbol.upper()
        try:
            cik = client.cik(sym)
            if not cik:
                print(NOT_MAPPED_MSG.format(sym=sym), file=sys.stderr)
                return 1
            cf = client.companyfacts(cik)
            pred = client.predecessor(sym)
            if not pred and not cf.get("facts", {}).get("us-gaap"):
                _, filings = client.submissions(cik)
                msg = FOREIGN_MSG.format(sym=sym) if is_foreign_filer(filings) else f"{sym}: no us-gaap facts in EDGAR"
                print(msg, file=sys.stderr)
                return 1
            if pred:
                cf = FU.merge_facts(cf, client.companyfacts(pred), COMPANYFACTS_URL.format(cik=pred))
            splits, note = _splits_or_note(sym, cfg)
            rows, used, facts = FU.build_series(cf, max_years=args.years, splits=splits)
            notes = [PREDECESSOR_NOTE.format(pred=pred)] if pred else []
            if not rows:
                meta, filings = client.submissions(cik)
                succ = None if pred else successor_filing(filings)
                why = SUCCESSOR_MSG.format(sym=sym, name=meta.get("name", sym), cik=cik, date=succ["filed"],
                                           form=succ["form"]) if succ else None
                print(f"{sym}: no annual 10-K data extracted" + (f"\nnote: {why}" if why else ""), file=sys.stderr)
                return 1
            if rows[-1]["diluted_eps"] is None:
                cls = classfacts.load(client, cik, sym, client.submissions(cik)[1], FU.ANNUAL_FORMS)
                if cls and cls.eps:
                    extra, class_note = FU.class_series(cf, sym, cls)
                    notes.append(class_note)
                    rows, used, facts = FU.build_series(cf, max_years=args.years, splits=splits, extra=extra)
                else:
                    notes.append(FU.OMITTED_NOTE.format(sym=sym))
            eps_note = "\n".join(notes) or None
        except EdgarError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        url = COMPANYFACTS_URL.format(cik=cik)
        FU.record_evidence(log, sym, url, rows, facts)
        if splits:
            applied = [s for s in splits if s.date.year >= rows[0]["year"] - 1]
            note = ("per-share values and share counts put in today's share units using split events: "
                    + ", ".join(f"{s.date} {s.ratio:g}:1" for s in applied)) if applied else None
        if args.json:
            print(json.dumps({"symbol": sym, "cik": cik, "entity": cf.get("entityName"), "rows": rows,
                              "tags_used": used, "split_note": note, "eps_note": eps_note}, indent=1))
        else:
            sys.stdout.write(FU.render(sym, cf.get("entityName", sym), cik, rows, used, note, eps_note))
        return 0
    finally:
        log.flush()


def run_valuation(args) -> int:
    from .data import valuation as V
    from .data.edgar import EdgarClient, EdgarError
    from .data.prices import ProviderError, get_provider
    cfg = _load(args)
    client = EdgarClient.from_config(cfg, refresh=args.refresh)
    provider = get_provider(cfg.price_provider)
    log = _evidence(cfg)
    try:
        try:
            inp = V.load_inputs(client, provider, args.symbol, log)
            if args.cmd == "pe-at":
                res = V.pe_at(inp, provider, [T.parse_date(d) for d in args.date], log)
                sys.stdout.write(json.dumps(res, indent=1, default=str) + "\n" if args.json
                                 else V.render_pe_at(inp, provider, res))
                return 1 if any(r.get("error") for r in res) else 0
            h = V.history(inp, provider, log, start=T.parse_date(args.since) if args.since else None)
            sys.stdout.write(json.dumps(h, indent=1, default=str) + "\n" if args.json else V.render_history(h, provider))
            return 1 if h.get("error") else 0
        except V.Unsupported as e:
            print(f"{e}\ncoverage: {V.COVERAGE_NOTE}", file=sys.stderr)
            return 1
        except (EdgarError, ProviderError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    finally:
        log.flush()


def run_tracker(args) -> int:
    root = Path(args.workspace).expanduser() if args.workspace else find_workspace(Path.cwd())
    cfg = load_config(root)
    if args.cmd == "set":  # reads the levels file itself: it must work before the file loads cleanly
        from .watchset import run_set
        return run_set(cfg, args)
    if args.cmd == "reset-clock":
        from .watchset import run_reset_clock
        return run_reset_clock(cfg, args)
    ws = Workspace(cfg)
    levels = ws.load_levels()

    if args.cmd == "clock":
        state = ws.load_state()
        if args.key and args.set is not None:
            clk = state["clocks"].get(args.key, {"count": 0, "count_since": None, "dates": []})
            clk["count"] = args.set
            if args.since:
                clk["count_since"] = args.since
            if args.dates:
                clk["dates"] = [d for d in args.dates.split(",") if d]
            state["clocks"][args.key] = clk
            ws.save_state(state)
        for k, v in sorted(state["clocks"].items()):
            if not args.key or k == args.key:
                print(f"{k}: trip {v['count']}/3 since {v.get('count_since')} · counted {v.get('dates')}")
        return 0

    if args.cmd == "symbols":
        syms = [s for s, n in levels["names"].items() if n.get("status", "active") == "active"]
        print("symbols to quote: " + ", ".join(syms))
        for s, n in levels["names"].items():
            if n.get("spot_from"):
                f = n["spot_from"]
                print(f"also needed: {f['home']} close and {f['fx']} rate → pass as --home {f['home']}=<close> --fx {f['fx']}=<rate>")
        return 0

    if args.cmd == "check":
        problems = T.check_config(ws, levels)
        if problems:
            print(f"{ws.levels_path.name} vs {ws.prose_path.name if ws.prose_path else 'prose'} — DIVERGENCE:")
            for p in problems:
                print(f"- {p}")
            return 1
        print(f"{ws.levels_path.name} and {ws.prose_path.name if ws.prose_path else 'prose'} agree on every level, fair label and status.")
        return 0

    quotes = T.load_quotes(args.quotes, args.quote)
    home, fx = _quote_extras(args.quotes)
    home.update(T.kv_list(args.home))  # command-line values win over the quotes files
    fx.update(T.kv_list(args.fx))
    today = T.parse_date(args.date)
    state = ws.load_state()
    positions, pos_warnings = _positions(args.positions, cfg, T.position_quotes(levels, quotes, home, fx, state))
    prior = [d for d in state.get("runs", {}) if d < today.isoformat()]
    alerts = ws.alerts_since(max(prior) if prior else None, today) if args.cmd == "render" else []
    res = T.compute(cfg, levels, quotes, home, fx, state, today, positions, alerts, session=_session(args))
    res["warnings"] = pos_warnings + res["warnings"]
    if args.cmd == "render":
        res["warnings"] = T.check_config(ws, levels) + res["warnings"]

    if args.json:
        with open(args.json, "w") as f:
            json.dump(res, f, indent=1, default=str)

    if args.cmd == "render":
        sys.stdout.write(T.render_markdown(res, cfg))
        if args.commit:
            T.commit_state(ws, state, res)
            day = (f"clocks counted the {res['session']} session" if res["session"] else
                   "the quotes carry no session date, so clocks counted the run date")
            sys.stdout.write(f"\n<!-- state committed for {res['date']} ({day}) → {ws.state_path.relative_to(ws.root)} -->\n")
        return 0
    sys.stdout.write(T.run_watch(ws, res, args.append_alerts))
    return 0


def run_snapshot(args) -> int:
    from . import snapshot as SN
    cfg = _load(args)
    if args.cmd == "diff":
        date = T.parse_date(getattr(args, "date", None)).isoformat()
        cur = SN.load(cfg, date)
        against = args.against or SN.previous_date(cfg, date)
        if not against:
            msg = f"no earlier snapshot than {date}; nothing to compare against"
            sys.stdout.write(json.dumps({"date": date, "against": None, "message": msg}, indent=1) + "\n" if args.json else msg + "\n")
            return 0
        d = SN.diff(SN.load(cfg, against), cur)
        sys.stdout.write(json.dumps(d, indent=1) + "\n" if args.json else SN.render_diff(d))
        return 0
    ws = Workspace(cfg)
    levels = ws.load_levels()
    if not (args.quotes or args.quote):  # the day's saved tracker output is the source
        path = SN.write(cfg, SN.from_tracker_output(cfg, levels, T.parse_date(args.date).isoformat()))
        print(f"snapshot {path.stem} (from the saved tracker output) → {path}")
        return 0
    quotes = T.load_quotes(args.quotes, args.quote)
    home, fx = _quote_extras(args.quotes)
    home.update(T.kv_list(args.home))
    fx.update(T.kv_list(args.fx))
    today = T.parse_date(args.date)
    state = ws.load_state()  # read only: a snapshot never advances clocks or writes state
    positions, pos_warnings = _positions(args.positions, cfg, T.position_quotes(levels, quotes, home, fx, state))
    prior = [d for d in state.get("runs", {}) if d < today.isoformat()]
    alerts = ws.alerts_since(max(prior) if prior else None, today)
    res = T.compute(cfg, levels, quotes, home, fx, state, today, positions, alerts, session=_session(args))
    res["warnings"] = pos_warnings + res["warnings"]
    path = SN.write(cfg, SN.build(cfg, levels, res, positions))
    print(f"snapshot {res['date']} → {path}")
    for w in res["warnings"]:
        print(f"warning: {w}", file=sys.stderr)
    return 0


def run_charts(args) -> int:
    from . import charts as C
    from . import snapshot as SN
    cfg = _load(args)
    date = T.parse_date(args.date).isoformat()
    snap = SN.load(cfg, date)
    assert cfg.state_dir is not None
    vpaths = [Path(p).expanduser() for p in args.valuation] + sorted((cfg.state_dir / "valuation").glob("*.json"))
    vals = C.load_valuation(vpaths, set(snap["names"]))
    charts = C.build_all(snap, C.history_for(cfg, date), vals, args.theme)
    out = Path(args.out).expanduser() if args.out else cfg.state_dir / "charts" / date
    for p in C.write(out, snap, charts):
        print(p)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    run = getattr(args, "run", None) or {"tracker": run_tracker, "quotes": run_quotes, "edgar": run_edgar,
                                         "valuation": run_valuation, "snapshot": run_snapshot,
                                         "charts": run_charts}[args.group]
    try:
        refused = refusal(args)
        if refused:
            print(f"error: {refused}", file=sys.stderr)
            return 2
        return run(args)
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
