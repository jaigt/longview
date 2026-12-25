"""Deterministic margin-of-safety tracker: distance-to-trip, trip clocks, change since the last run,
proximity/move flags, sizing headroom, alerts-log read/write, and a levels-vs-prose consistency check.

Inputs are files the caller saves; nothing here fetches a price. State is written only by
`render --commit`. Sleeve names, sizing limits, cash symbols and aliases come from longview.yaml.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from typing import Any, Dict, List, Optional

from .config import Config
from .store import Workspace


# ----------------------------------------------------------------------------- helpers
def fmt_money(x: Optional[float], nd: int = 2) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    sign = "−" if x < 0 else ""
    return f"{sign}${abs(x):,.{nd}f}"


def fmt_pct(x: Optional[float], nd: int = 1, sign: bool = True) -> str:
    if x is None:
        return "n/a"
    return f"{x*100:+.{nd}f}%" if sign else f"{x*100:.{nd}f}%"


def fmt_level(level: float) -> str:
    if float(level).is_integer():
        return f"${int(level):,}"
    return f"${level:,.2f}"


def fmt_k(x: float) -> str:
    """$10000 -> "$10k"; non-round amounts fall back to full dollars."""
    if x >= 1000 and float(x) % 1000 == 0:
        return f"${int(x // 1000)}k"
    return fmt_money(x, 0)


def parse_date(s: Optional[str]) -> dt.date:
    return dt.date.fromisoformat(s) if s else dt.date.today()


def load_json(path: str) -> Any:
    with open(path) as f:
        return json.load(f)


_QFIELDS = ("last", "prev_close", "bid", "ask", "volume", "week52_low", "week52_high")


def load_quotes(paths: List[str], overrides: List[str]) -> Dict[str, Dict[str, Optional[float]]]:
    """Return {SYM: {"last": x, "prev_close": y, ...}}.

    A quotes file is {"quotes":[{"symbol","last","prev_close",...}]} or a flat {"SYM": price} /
    {"SYM": {"last": price}} mapping. Several files merge in order; `SYM=price` overrides win."""
    out: Dict[str, Dict[str, Optional[float]]] = {}
    for p in paths or []:
        data = load_json(p)
        items = data.get("quotes", data) if isinstance(data, dict) else data
        if isinstance(items, list):
            for q in items:
                sym = str(q.get("symbol", "")).upper().replace("/", ".")
                if sym:
                    out[sym] = {k: q.get(k) for k in _QFIELDS}
        elif isinstance(items, dict):
            for sym, v in items.items():
                sym = sym.upper().replace("/", ".")
                if isinstance(v, (int, float)):
                    out[sym] = {"last": float(v), "prev_close": None}
                elif isinstance(v, dict):
                    out[sym] = {k: v.get(k) for k in _QFIELDS}
        if isinstance(data, dict) and isinstance(data.get("prev_close"), dict):  # `quotes fetch` files
            for sym, v in data["prev_close"].items():
                sym = sym.upper().replace("/", ".")
                if sym in out and isinstance(v, (int, float)):
                    out[sym]["prev_close"] = float(v)
    for o in overrides or []:
        sym, _, price = o.partition("=")
        out.setdefault(sym.upper().replace("/", "."), {})["last"] = float(price)
    return out


def quotes_session(paths: List[str]) -> Optional[str]:
    """The session date the quotes files carry (`quotes fetch` files have one), or None when a file
    has none or the files disagree: the caller then counts clocks by the run date."""
    dates = set()
    for p in paths or []:
        data = load_json(p)
        try:
            dates.add(dt.date.fromisoformat(str(data["date"])).isoformat())
        except (TypeError, KeyError, ValueError):
            return None
    return dates.pop() if len(dates) == 1 else None


def kv_list(items: List[str]) -> Dict[str, float]:
    d = {}
    for it in items or []:
        k, _, v = it.partition("=")
        d[k.upper()] = float(v)
    return d


# ----------------------------------------------------------------------------- core computation
def add_reason(cfg: Config, r: dict, key: str) -> str:
    """Why a name is an add candidate in sleeve `key` ("" if it is not)."""
    if key not in r["sleeves"] or key in r.get("no_add", []):
        return ""  # no_add: a logged decision closed further adds in this sleeve
    if any(t["tripped"] or t["logged_trip"] for t in r["tiers"]):
        return "tripped"
    zone = cfg.buckets[r["bucket"]].add_zone_vs_fair
    if zone is not None and r["vs_fair"] is not None and r["vs_fair"] <= zone:
        return "inside add zone vs fair"
    return ""


def compute_portfolios(cfg: Config, positions: dict) -> Dict[str, dict]:
    """One entry per portfolio that has positions: totals, shares, and per-symbol aggregates across its sleeves."""
    out: Dict[str, dict] = {}
    for key, sl in cfg.sleeves.items():
        pos = positions.get(key)
        if not pos:
            continue
        pf = out.setdefault(sl.portfolio, {"sleeves": [], "active": 0.0, "core": 0.0, "cash": 0.0,
                                           "active_positions": {}, "core_positions": {}})
        pf["sleeves"].append(key)
        pf["cash"] += pos["cash"]
        for sym, h in pos["names"].items():
            kind = "core" if h.get("role", "active") == "core" else "active"
            pf[kind] += h["mv"]
            e = pf[kind + "_positions"].setdefault(sym, {"mv": 0.0, "sleeves": {}})
            e["mv"] += h["mv"]
            e["sleeves"][key] = e["sleeves"].get(key, 0.0) + h["mv"]
    for name, pf in out.items():
        settings = cfg.portfolios.get(name)
        level = settings.concentration_level if settings else 0.10
        target = settings.active_target if settings else None
        total = pf["active"] + pf["core"] + pf["cash"]
        share = (lambda x: x / total if total else None)
        pf.update(total=total, active_share=share(pf["active"]), core_share=share(pf["core"]),
                  cash_share=share(pf["cash"]), active_target=target, concentration_level=level,
                  over_target=(target is not None and total > 0 and pf["active"] / total > target))
        for e in pf["active_positions"].values():
            e["pct_of_portfolio"] = share(e["mv"])
            e["concentrated"] = e["pct_of_portfolio"] is not None and e["pct_of_portfolio"] >= level - 1e-12
        for e in pf["core_positions"].values():
            e["pct_of_portfolio"] = share(e["mv"])
    return out


def position_quotes(levels: dict, quotes: dict, home: Dict[str, float], fx: Dict[str, float], state: dict) -> dict:
    """Quotes for valuing holdings: a `spot_from` name gets the spot its tracker row uses. No previous
    close comes with it, so its day P&L stays unknown."""
    rates = {**state.get("fx", {}), **fx}
    out = dict(quotes)
    for sym, n in levels["names"].items():
        src = n.get("spot_from")
        if src and src["home"].upper() in home and rates.get(src["fx"].upper()):
            out[sym] = {"last": home[src["home"].upper()] / rates[src["fx"].upper()]}
    return out


def compute(cfg: Config, levels: dict, quotes: dict, home: Dict[str, float], fx: Dict[str, float],
            state: dict, today: dt.date, positions: dict, alerts: List[dict],
            session: Optional[str] = None) -> dict:
    """`session` is the date of the price bars the spots come from. A clock counts sessions, so it is
    the clock day when known; without it (overrides, a file with no date) the run date is."""
    day = session or today.isoformat()
    band = levels.get("proximity_band_pct", 10) / 100
    move_flag = levels.get("move_flag_pct", 3) / 100
    prior = [d for d in state.get("runs", {}) if d < today.isoformat()]
    last_date = max(prior) if prior else None
    last_run = state["runs"].get(last_date, {}) if last_date else {}
    fx_used = dict(state.get("fx", {}))
    fx_used.update(fx)
    alerts_by_sym: Dict[str, List[dict]] = {}
    for a in alerts:
        alerts_by_sym.setdefault(a["symbol"], []).append(a)

    rows, warnings = {}, []
    for sym, n in levels["names"].items():
        if n.get("status", "active") != "active":
            continue
        q = quotes.get(sym, {})
        has_last = bool(q.get("last"))
        us_last = q.get("last") or q.get("prev_close")
        spot, spot_src = us_last, "quote"
        rate = None
        if n.get("spot_from"):
            h, pair = n["spot_from"]["home"].upper(), n["spot_from"]["fx"].upper()
            rate = fx_used.get(pair)
            if h in home and rate:
                spot, spot_src = home[h] / rate, f"{h}-implied @ {rate:.4f}"
            else:
                if rate is None:
                    warnings.append(f"{sym}: no {pair} rate supplied and none in state — fair/levels in CAD can't be translated")
                if h not in home:
                    warnings.append(f"{sym}: no {h} close supplied — using the thin US line as spot; Δ vs last suppressed (baseline is {h}-implied)")
        if spot is None:
            warnings.append(f"{sym}: no quote supplied — row skipped")
            continue
        fair = n.get("fair")
        if fair is None and n.get("fair_cad") and rate:
            fair = n["fair_cad"] / rate
        vs_fair = (spot / fair - 1) if fair else None
        prev = q.get("prev_close")
        day_pct = (us_last / prev - 1) if (has_last and prev) else None
        if n.get("spot_from"):
            day_pct = None  # the thin US line's day move is not the tracked spot's

        tiers = []
        for t in n["tiers"]:
            lvl = float(t["level"])
            dist = spot / lvl - 1
            tripped = spot <= lvl
            key = f"{sym}|{t['name']}"
            clk = dict(state["clocks"].get(key, {"count": 0, "count_since": None, "dates": []}))
            reset = str(t.get("clock_reset")) if t.get("clock_reset") else None
            if reset and (clk.get("count_since") is None or reset > str(clk["count_since"])):
                clk = {"count": 0, "count_since": reset, "dates": []}
            # a logged trip belongs to exactly the tier whose level it names
            logged_trip = any(abs(a["level"] - lvl) < 1e-6 and (clk.get("count_since") is None or a["date"] >= str(clk["count_since"]))
                              for a in alerts_by_sym.get(sym, []))
            # resolved_by + reopen_below: a logged pass suspends the tier (no trip, no clock) until a
            # close <= reopen_below.
            reopen = t.get("reopen_below")
            resolved = bool(t.get("resolved_by")) and reopen is not None and spot > float(reopen) and not any(
                a["level"] <= float(reopen) + 1e-6 and (clk.get("count_since") is None or a["date"] >= str(clk["count_since"]))
                for a in alerts_by_sym.get(sym, []))
            touched = tripped or logged_trip
            if resolved:
                tripped, logged_trip = False, False
            counts_today = tripped or logged_trip
            since = clk.get("count_since")
            advances = counts_today and day not in clk["dates"] and (since is None or day >= str(since))
            count_after = clk["count"] + (1 if advances else 0)
            tiers.append({"name": t["name"], "level": lvl, "dist": dist, "tripped": tripped,
                          "logged_trip": logged_trip, "clock_key": key, "clock_before": clk,
                          "clock_after": count_after, "counts_today": counts_today,
                          "clock_day": day, "advances": advances,
                          "resolved": resolved, "resolved_by": t.get("resolved_by"), "reopen_below": reopen,
                          "touched": touched})
        # nearest = closest tier from above; if any tripped, the deepest tripped
        tripped_tiers = [t for t in tiers if t["tripped"] or t["logged_trip"]]
        if tripped_tiers:
            nearest = min(tripped_tiers, key=lambda t: t["level"])
        else:
            above = [t for t in tiers if t["dist"] > 0]
            nearest = min(above, key=lambda t: t["dist"]) if above else (tiers[0] if tiers else None)
        markers = []
        for m in n.get("markers", []):
            lvl = m.get("level")
            if lvl is None and m.get("level_cad") and rate:
                lvl = m["level_cad"] / rate
            if lvl:
                markers.append({"name": m["name"], "level": float(lvl), "dist": spot / float(lvl) - 1})

        prev_row = last_run.get(sym, {})
        same_src = (prev_row.get("spot_src", "quote").split(" @")[0] == spot_src.split(" @")[0])
        d_nearest = None
        if nearest and same_src and prev_row.get("nearest_dist") is not None and prev_row.get("nearest_name") == nearest["name"]:
            d_nearest = nearest["dist"] - prev_row["nearest_dist"]
        d_spot = (spot / prev_row["spot"] - 1) if (same_src and prev_row.get("spot")) else None

        flags = []
        if tripped_tiers:
            flags.append("TRIPPED")
        elif nearest and 0 < nearest["dist"] <= band:
            flags.append("near")
        if (d_spot is not None and abs(d_spot) >= move_flag) or (day_pct is not None and abs(day_pct) >= move_flag):
            flags.append("moved")
        if not flags:
            flags.append("quiet")

        rows[sym] = {"symbol": sym, "name": n.get("name", sym), "type": n["type"], "bucket": n["bucket"],
                     "sleeves": n["sleeves"], "no_add": n.get("no_add", []), "spot": spot, "spot_src": spot_src, "us_last": us_last,
                     "prev_close": prev, "day_pct": day_pct, "fair": fair, "fair_label": n.get("fair_label"),
                     "vs_fair": vs_fair, "tiers": tiers, "nearest": nearest, "markers": markers,
                     "d_nearest": d_nearest, "d_spot": d_spot, "flags": flags, "note": n.get("note"),
                     "alerts": alerts_by_sym.get(sym, []), "bid": q.get("bid"), "ask": q.get("ask"),
                     "volume": q.get("volume")}

    # a pending name has a bucket, so it has ceilings even though it has no row, trip or levels
    sized = {sym: r["bucket"] for sym, r in rows.items()}
    sized.update({sym: n["bucket"] for sym, n in levels["names"].items() if n.get("status") == "pending"})
    sizing: Dict[str, dict] = {key: {} for key in cfg.sleeves}
    for key, sl in cfg.sleeves.items():
        pos = positions.get(key)
        if not pos:
            continue
        total = pos["total"]
        active_mv = sum(h["mv"] for h in pos["names"].values() if h.get("role", "active") != "core")
        core_mv = sum(h["mv"] for h in pos["names"].values() if h.get("role", "active") == "core")
        base = active_mv + pos["cash"]  # ceiling base: active positions + cash; core is excluded
        weights: Dict[str, dict] = {}
        for sym, bucket in sized.items():
            held = pos["names"].get(sym)
            if not held or held.get("role", "active") == "core":
                continue  # core positions get no ceilings
            bk = cfg.buckets[bucket]
            c = sl.ceilings.get(bucket) or {"normal": bk.normal, "hard": bk.hard}
            w = held["mv"] / base if base else None
            weights[sym] = {"weight": w, "pct_of_sleeve_active": w, "mv": held["mv"], "qty": held["qty"], "avg": held["avg"],
                            "headroom_normal": max(0.0, c["normal"] * base - held["mv"]),
                            "headroom_hard": max(0.0, c["hard"] * base - held["mv"]),
                            "ceiling_normal": c["normal"], "ceiling_hard": c["hard"],
                            "over_hard": (w is not None and w > c["hard"]),
                            "day_pnl": held.get("day_pnl"), "open_pnl": held.get("open_pnl")}
        adds: Dict[str, dict] = {}
        if sl.add_size:
            for sym, r in rows.items():
                reason = add_reason(cfg, r, key)
                if not reason or pos["names"].get(sym, {}).get("role") == "core":
                    continue
                held = pos["names"].get(sym, {"mv": 0.0})
                shares = math.ceil(sl.add_size / r["spot"])
                cost = shares * r["spot"]
                post_mv = held["mv"] + cost
                adds[sym] = {"reason": reason, "shares": shares, "cost": cost, "held_mv": held["mv"],
                             "post_weight": post_mv / base if base else None,
                             "cash_left": pos["cash"] - cost,
                             "over_cap": sl.name_cap is not None and post_mv > sl.name_cap,
                             "below_floor": sl.cash_floor is not None and (pos["cash"] - cost) < sl.cash_floor,
                             "cash_sufficient": pos["cash"] >= cost}
        sizing[key] = {"weights": weights, "adds": adds,
                       "sleeve": {"invested": pos["invested"], "cash": pos["cash"], "total": total},
                       "base": {"active": active_mv, "core": core_mv, "cash": pos["cash"], "ceiling_base": base}}

    portfolios = compute_portfolios(cfg, positions)
    for key, sz in sizing.items():
        for sym, w in sz.get("weights", {}).items():
            pp = portfolios[cfg.sleeves[key].portfolio]["active_positions"][sym]
            w["pct_of_portfolio"], w["concentrated"] = pp["pct_of_portfolio"], pp["concentrated"]

    return {"date": today.isoformat(), "session": session, "last_commit": last_date, "rows": rows, "sizing": sizing,
            "portfolios": portfolios, "positions": positions,
            "fx": fx_used, "warnings": warnings, "alerts_since_last": alerts}


# ----------------------------------------------------------------------------- rendering
def dist_cell(t: dict) -> str:
    if t["tripped"]:
        return f"**{fmt_pct(t['dist'])} (≤ {fmt_level(t['level'])} hit)**"
    return f"{fmt_pct(t['dist'])}"


def delta_cell(r: dict) -> str:
    if r["d_nearest"] is None:
        if r["d_spot"] is not None:
            return f"spot {fmt_pct(r['d_spot'])} vs last (tier changed)"
        return "— (no baseline)"
    pts = r["d_nearest"] * 100
    word = "converged" if pts < 0 else "diverged" if pts > 0 else "flat"
    return f"{word} {abs(pts):.2f} pts"


def clock_cell(r: dict) -> str:
    """Show every tier with a live count; bold the ones tripped today."""
    parts = []
    for t in r["tiers"]:
        live = t["tripped"] or t["logged_trip"]
        if t.get("resolved"):
            parts.append(f"resolved ({t['name']} → reopen ≤ {fmt_level(float(t['reopen_below']))})")
        elif live:
            parts.append(f"**`trip {t['clock_after']}/3`** ({t['name']})")
        elif t["clock_after"] > 0:
            parts.append(f"`trip {t['clock_after']}/3` ({t['name']}, not today)")
    return " · ".join(parts) if parts else "—"


def _spot_cell(r: dict) -> str:
    return fmt_money(r["spot"]) + ("" if r["spot_src"] == "quote" else f" ({r['spot_src']})")


def empty_note(res: dict) -> str:
    """One plain line for a run with no rows: either nothing is tracked yet, or nothing was quoted."""
    if any(w.endswith("no quote supplied — row skipped") for w in res["warnings"]):
        return ("No rows: no quote was supplied for any active name in the levels file. "
                "Fetch closes with `longview quotes fetch` and pass the file with --quotes.")
    return "No rows: the levels file has no active names yet, so there is nothing to track."


def render_markdown(res: dict, cfg: Config) -> str:
    rows = res["rows"]
    out: List[str] = []
    out.append(f"<!-- mos_tracker {res['date']} · baseline {res['last_commit'] or 'none'} · fx {res['fx']} -->")
    if res["warnings"]:
        out.append("")
        out.append("> [!warning] Tracker warnings")
        for w in res["warnings"]:
            out.append(f"> - {w}")
    if not rows:
        out.append("")
        out.append(empty_note(res))
    if not any(res["sizing"].values()):
        out.append("")
        out.append("No positions: the holdings file is empty or absent and none were passed, so there are no sizing tables.")

    out.append("")
    out.append("#### Call candidates (mechanical — the read decides what is actually a call)")
    cands = []
    for sym, r in sorted(rows.items()):
        for t in r["tiers"]:
            if t["tripped"] or t["logged_trip"]:
                src = "spot ≤ level" if t["tripped"] else "alerts-log trip since last brief"
                resolve = " — **AT 3: log the pass, reset the clock**" if t["clock_after"] >= 3 else ""
                cands.append(f"- **{sym}** {t['name']} ≤ {fmt_level(t['level'])} — spot {fmt_money(r['spot'])} ({src}) · `trip {t['clock_after']}/3`{resolve} · sleeves: {', '.join(r['sleeves'])}")
    resolved = [(sym, t) for sym, r in sorted(rows.items()) for t in r["tiers"] if t.get("resolved")]
    if resolved:
        cands.append("- Resolved tiers (clock suspended by a logged pass): " + " · ".join(
            f"**{sym}** {t['name']} ≤ {fmt_level(t['level'])}{' (spot through it today)' if t.get('touched') else ''} → reopens on a close ≤ {fmt_level(float(t['reopen_below']))} {t['resolved_by']}"
            for sym, t in resolved))
    for key, sl in cfg.sleeves.items():
        if not sl.add_size:
            continue
        adds = res["sizing"].get(key, {}).get("adds")
        if adds is None:  # no positions supplied: still surface add candidates, without the add math
            for sym, r in sorted(rows.items()):
                reason = add_reason(cfg, r, key)
                if reason:
                    cands.append(f"- **[{sl.label}] {sym}** {reason} ({fmt_pct(r['vs_fair'])} vs fair) — no positions supplied, so no add math; pass --positions")
            continue
        for sym, s in sorted(adds.items()):
            cap = f" · **would exceed the {fmt_k(sl.name_cap)} name cap**" if s["over_cap"] and sl.name_cap else ""
            floor = f" · **cash after < {fmt_k(sl.cash_floor)} floor**" if s["below_floor"] and sl.cash_floor else ""
            cashok = "" if s["cash_sufficient"] else f" · **cash insufficient for a {fmt_k(sl.add_size or 0)} add**"
            cands.append(f"- **[{sl.label}] {sym}** {s['reason']} — {s['shares']} sh ≈ {fmt_money(s['cost'],0)} → post-add {fmt_pct(s['post_weight'],1,False)} of sleeve ceiling base · cash left {fmt_money(s['cash_left'],0)}{cap}{floor}{cashok}")
    out.extend(cands if cands else ["- none"])

    for key, sl in cfg.sleeves.items():
        sz = res["sizing"].get(key, {})
        weights = sz.get("weights", {})
        mine = {s: r for s, r in rows.items() if key in r["sleeves"]}
        if not mine and not weights:
            if sz:
                s = sz["sleeve"]
                kind = " (all core)" if sz["base"]["core"] and not sz["base"]["active"] else ""
                out.append("")
                out.append(f"Sleeve {sl.label}: positions {fmt_money(s['invested'],0)}{kind}, cash {fmt_money(s['cash'],0)}")
            continue  # nothing to tabulate for this sleeve; empty_note above says why
        if mine:
            out.append("")
            out.append(f"#### Distance-to-trip — {sl.label}")
            out.append("| Name | Type | Bucket | Spot | Δ day | Fair | vs fair | Nearest tier | Dist | Δ vs last | trip N/3 | Flag | Checklist |")
            out.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for sym, r in sorted(mine.items(), key=lambda kv: (0 if "TRIPPED" in kv[1]["flags"] else 1, kv[1]["nearest"]["dist"] if kv[1]["nearest"] else 9)):
            n = r["nearest"]
            near = f"{n['name']} ≤ {fmt_level(n['level'])}" if n else "—"
            dist = dist_cell(n) if n else "—"
            if "TRIPPED" in r["flags"]:
                checklist = "**⚠︎ WORK THE ON-TRIP CHECKLIST**"
            elif key in r.get("no_add", []):
                checklist = "adds closed by a logged decision (no_add)"
            else:
                checklist = "—"
            flag = ", ".join(r["flags"])
            w = weights.get(sym)
            if w and w.get("weight") is not None:
                flag += f" · {fmt_pct(w['weight'],1,False)} held"
            out.append(f"| **{sym}** | {r['type']} | {r['bucket']} | {_spot_cell(r)} | {fmt_pct(r['day_pct'])} | {r['fair_label'] or fmt_money(r['fair'])} | {fmt_pct(r['vs_fair'])} | {near} | {dist} | {delta_cell(r)} | {clock_cell(r)} | {flag} | {checklist} |")
        mk = [(sym, m) for sym, r in sorted(mine.items()) for m in r["markers"]]
        if mk:
            out.append("")
            out.append("Markers (informational, never trip): " + " · ".join(f"{sym} {m['name']}: {fmt_pct(m['dist'])} away" for sym, m in mk))
        if not sz:
            continue
        s = sz["sleeve"]
        out.append("")
        b = sz["base"]
        out.append(f"Sleeve {sl.label}: positions {fmt_money(s['invested'],0)}, cash {fmt_money(s['cash'],0)}" + (" — **$0 cash: any add needs a sale (construction constraint, not a price judgement)**" if s["cash"] < 1 else ""))
        out.append("")
        out.append(f"Ceiling base {fmt_money(b['ceiling_base'],0)} = active {fmt_money(b['active'],0)} + cash {fmt_money(b['cash'],0)}; core {fmt_money(b['core'],0)} is excluded. Weight = % of the ceiling base.")
        if weights:
            out.append("")  # a Markdown table cannot start mid-paragraph
            out.append("| Held | Weight | % of portfolio | Ceiling (normal / hard) | $ headroom to normal | Day P&L | Open P&L |")
            out.append("|---|---|---|---|---|---|---|")
        for sym, w in sorted(weights.items(), key=lambda kv: -(kv[1].get("weight") or 0)):
            over = " **over hard ceiling — no adds, not a trim trigger**" if w["over_hard"] else ""
            conc = " **concentrated**" if w["concentrated"] else ""
            out.append(f"| {sym} | {fmt_pct(w['weight'],1,False)}{over} | {fmt_pct(w['pct_of_portfolio'],1,False)}{conc} | {fmt_pct(w['ceiling_normal'],0,False)} / {fmt_pct(w['ceiling_hard'],0,False)} | {fmt_money(w['headroom_normal'],0)} | {fmt_money(w['day_pnl'])} | {fmt_money(w['open_pnl'])} |")
        if sl.add_size:
            floor = f" · cash floor {fmt_k(sl.cash_floor)}" if sl.cash_floor is not None else ""
            out.append("")
            out.append(f"Adds available: {int(s['cash'] // sl.add_size)} × {fmt_k(sl.add_size)} (cash {fmt_money(s['cash'],0)}{floor})")

    for name, pf in res["portfolios"].items():
        out.append("")
        out.append(f"#### Portfolio {name} — sleeves: {', '.join(cfg.sleeves[k].label for k in pf['sleeves'])}")
        tgt = ""
        if pf["active_target"] is not None:
            tgt = f" (target {fmt_pct(pf['active_target'],1,False)}" + (": **above target**)" if pf["over_target"] else ")")
        out.append(f"Active {fmt_pct(pf['active_share'],1,False)} of portfolio{tgt} · core {fmt_pct(pf['core_share'],1,False)} · cash {fmt_pct(pf['cash_share'],1,False)} · total {fmt_money(pf['total'],0)}")
        if pf["active_positions"]:
            out.append("")
            out.append(f"| Active position | Value | % of portfolio (flag at {fmt_pct(pf['concentration_level'],0,False)}) | Sleeves |")
            out.append("|---|---|---|---|")
            for sym, e in sorted(pf["active_positions"].items(), key=lambda kv: -kv[1]["mv"]):
                flag = " **concentrated**" if e["concentrated"] else ""
                out.append(f"| {sym} | {fmt_money(e['mv'],0)} | {fmt_pct(e['pct_of_portfolio'],1,False)}{flag} | {', '.join(cfg.sleeves[k].label for k in e['sleeves'])} |")
        if pf["core_positions"]:
            out.append("")
            out.append("Core (no ceilings): " + " · ".join(
                f"{sym} {fmt_money(e['mv'],0)} ({fmt_pct(e['pct_of_portfolio'],1,False)})"
                for sym, e in sorted(pf["core_positions"].items(), key=lambda kv: -kv[1]["mv"])))

    quiet = [sym for sym, r in sorted(rows.items()) if r["flags"] == ["quiet"]]
    out.append("")
    out.append("Quiet (no flag): " + (", ".join(quiet) if quiet else "none"))
    if res["alerts_since_last"]:
        out.append("")
        out.append("Alerts-log entries since the last brief:")
        for a in res["alerts_since_last"]:
            out.append(f"- {a['line'][2:]}")
    else:
        out.append(f"Alerts-log: no entries since {res['last_commit'] or 'the log began'}.")
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------------- state commit
def commit_state(ws: Workspace, state: dict, res: dict) -> None:
    today = res["date"]
    snap = {}
    for sym, r in res["rows"].items():
        n = r["nearest"]
        snap[sym] = {"spot": r["spot"], "spot_src": r["spot_src"], "vs_fair": r["vs_fair"],
                     "nearest_name": n["name"] if n else None, "nearest_dist": n["dist"] if n else None,
                     "flags": r["flags"]}
        for t in r["tiers"]:
            clk = dict(t["clock_before"])
            dates = list(clk.get("dates", []))
            if t["advances"]:
                dates.append(t["clock_day"])
            # `count` is authoritative (it may have been seeded above len(dates))
            state["clocks"][t["clock_key"]] = {"count": t["clock_after"], "count_since": clk.get("count_since"),
                                               "dates": dates}
    state["runs"][today] = snap
    if res.get("session"):
        state.setdefault("sessions", {})[today] = res["session"]
    state["last_commit"] = today
    state["fx"].update(res["fx"])
    ws.save_state(state)



# ----------------------------------------------------------------------------- check
def check_config(ws: Workspace, levels: dict) -> List[str]:
    """Every level/fair in the levels file must appear in that ticker's section of the prose file.

    Prose convention: `## Active` contains one `### SYM — title` section per name; each active
    name's section contains the whole word ACTIVE, each tier level as a dollar amount, and the fair label."""
    if ws.prose_path is None:
        return []
    pname, lname = ws.prose_path.name, ws.levels_path.name
    if not ws.prose_path.exists():
        return [f"{pname}: prose file not found"]
    md = ws.prose_path.read_text()
    problems: List[str] = []
    sections: Dict[str, str] = {}
    for m in re.finditer(r"^### ([A-Z0-9][A-Z0-9.\-]*)\b[^\n]*\n(.*?)(?=^### |^## |\Z)", md, re.S | re.M):
        sections[m.group(1)] = m.group(2)
    alias: Dict[str, str] = ws.cfg.aliases
    for sym, n in levels["names"].items():
        heading: str = alias.get(str(sym), str(sym))
        sec = sections.get(heading)
        if sec is None:
            problems.append(f"{sym}: no '### {heading} —' section in {pname}")
            continue
        for t in n.get("tiers", []):
            lvl = fmt_level(float(t["level"]))[1:]
            if not re.search(r"\$\s*\**" + re.escape(lvl) + r"(?!\d|[.,]\d)", sec):
                problems.append(f"{sym}: tier '{t['name']}' level ${lvl} not found as a level in its {pname} section")
        if (n.get("fair") or n.get("fair_cad")) and n.get("fair_label"):
            lbl = n["fair_label"].lstrip("~").split()[0]
            if lbl and lbl not in sec:
                problems.append(f"{sym}: fair label '{n['fair_label']}' not found in its section")
        if n.get("status") == "active" and not re.search(r"\bACTIVE\b", sec):
            problems.append(f"{sym}: YAML says active but the section does not say ACTIVE")
    yaml_syms = {alias.get(str(s), str(s)) for s in levels["names"]}
    active_md = re.search(r"^## Active\b[^\n]*\n(.*?)^## ", md, re.S | re.M)
    if active_md:
        for m in re.finditer(r"^### ([A-Z0-9][A-Z0-9.\-]*)\b", active_md.group(1), re.M):
            if m.group(1) not in yaml_syms:
                problems.append(f"{m.group(1)}: in {pname} Active but missing from {lname}")
    return problems


# ----------------------------------------------------------------------------- watch
def run_watch(ws: Workspace, res: dict, append: bool) -> str:
    """Report trips; with `append`, write one log line per tripped tier (skipping any already logged)."""
    out: List[str] = []
    trips: List[str] = []
    terse: List[str] = []
    for sym, r in sorted(res["rows"].items()):
        hit = sorted((t for t in r["tiers"] if t["tripped"]), key=lambda t: -t["level"])
        if hit:
            deepest = hit[-1]
            on_trip = ws.cfg.buckets[r["bucket"]].on_trip
            head = f"⚠️ {sym} (`{r['type']}` · {r['bucket']}) reached its **{deepest['name']}** trip — {fmt_money(r['spot'])} (≤ {fmt_level(deepest['level'])})."
            trips.append(" ".join(x for x in (head, on_trip, r["note"]) if x))
            for t in hit:
                line = f"- {res['date']} — {sym} {fmt_money(r['spot'])} reached ≤{fmt_level(t['level'])[1:]} trip ({r['bucket']} / {r['type']} · {t['name']})"
                if append:
                    if ws.alert_exists(res["date"], sym, t["level"]):
                        trips.append(f"  (alerts-log already has the {t['name']} trip for {res['date']} — not re-appended)")
                    else:
                        ws.append_alert(line)
                        trips.append(f"  → appended to alerts-log: `{line[2:]}`")
                else:
                    trips.append(f"  (dry run — would append: `{line[2:]}`)")
        else:
            n = r["nearest"]
            terse.append(f"No action — {sym} {fmt_money(r['spot'])}, {fmt_pct(n['dist'])} above the {fmt_level(n['level'])} {n['name']} trip." if n else f"No action — {sym} {fmt_money(r['spot'])}.")
    out.extend(trips)
    out.extend(terse)
    if not res["rows"]:
        out.append(empty_note(res))
    if res["warnings"]:
        out.append("")
        out.extend(f"warning: {w}" for w in res["warnings"])
    return "\n".join(out) + "\n"
