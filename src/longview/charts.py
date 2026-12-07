"""Charts drawn from a daily snapshot (see snapshot.py): SVG files, one self-contained HTML page and a
markdown fragment. Standard library only; nothing here fetches data.

Every SVG paints its own opaque card, so it reads the same on a white or a near-black page; the card
follows `prefers-color-scheme` (or `theme` forces light/dark). Marks never rely on colour alone: held
vs watch-only is filled vs hollow, and a tripped name gets a square marker plus a TRIPPED badge.
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import snapshot as S
from .config import Config

W = 820
FONT = 'system-ui, -apple-system, "Segoe UI", Helvetica, Arial, sans-serif'
LIGHT = {"bg": "#ffffff", "t1": "#191919", "t2": "#666666", "grid": "#e7e7e7", "axis": "#c2c2c2",
         "blue": "#257de0", "violet": "#6a4ce2", "gray": "#8a8a8a", "crit": "#dc3c3d", "warn": "#fbb315"}
DARK = {"bg": "#191919", "t1": "#efefef", "t2": "#9c9c9c", "grid": "#303030", "axis": "#474747",
        "blue": "#338ced", "violet": "#9887ef", "gray": "#9c9c9c", "crit": "#dc3c3d", "warn": "#fbb315"}
FILE_NAMES = ("trip-ladder.svg", "allocation.svg", "valuation.svg", "since-last.svg")


def _css(theme: str) -> str:
    def rules(p: Dict[str, str]) -> str:
        return (f".lv-bg{{fill:{p['bg']}}}.lv-t1{{fill:{p['t1']}}}.lv-t2{{fill:{p['t2']}}}"
                f".lv-ink-s{{stroke:{p['t1']}}}.lv-t2-s{{stroke:{p['t2']}}}.lv-grid{{stroke:{p['grid']}}}"
                f".lv-axis{{stroke:{p['axis']}}}.lv-blue{{fill:{p['blue']}}}.lv-blue-s{{stroke:{p['blue']}}}"
                f".lv-violet{{fill:{p['violet']}}}.lv-gray{{fill:{p['gray']}}}.lv-crit{{fill:{p['crit']}}}"
                f".lv-crit-s{{stroke:{p['crit']}}}.lv-warn{{fill:{p['warn']}}}")
    fixed = (f"text{{font-family:{FONT};font-size:12px}}.lv-b{{font-weight:600}}.lv-s{{font-size:10.5px}}"
             ".lv-h{font-size:15px;font-weight:700}.lv-wt{fill:#ffffff}.lv-dk{fill:#0b0b0b}")
    if theme == "dark":
        return fixed + rules(DARK)
    if theme == "light":
        return fixed + rules(LIGHT)
    return fixed + rules(LIGHT) + "@media (prefers-color-scheme: dark){" + rules(DARK) + "}"


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def tw(text: str, size: float = 12, bold: bool = False) -> float:
    return len(text) * size * (0.68 if bold else 0.58)


def money(x: Optional[float]) -> str:
    return "n/a" if x is None else (f"${x:,.2f}" if abs(x) < 1000 else f"${x:,.0f}")


def level_s(x: float) -> str:
    return f"${x:,.0f}" if float(x).is_integer() else f"${x:,.2f}"


def pct(x: Optional[float], nd: int = 1, sign: bool = True) -> str:
    if x is None:
        return "n/a"
    s = f"{x*100:+.{nd}f}%" if sign else f"{x*100:.{nd}f}%"
    return s.replace("-", "−")


class Svg:
    def __init__(self, uid: str, title: str, desc: str, theme: str):
        self.uid, self.title, self.desc, self.theme = uid, title, desc, theme
        self.parts: List[str] = []

    def add(self, s: str) -> None:
        self.parts.append(s)

    def text(self, x, y, s, cls="lv-t1", anchor="start", extra="") -> None:
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" class="{cls}" text-anchor="{anchor}" {extra}>{esc(s)}</text>')

    def line(self, x1, y1, x2, y2, cls="lv-grid", w=1, extra="") -> None:
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" class="{cls}" stroke-width="{w}" {extra}/>')

    def rect(self, x, y, w, h, cls, rx=0, extra="") -> None:
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{h:.1f}" rx="{rx}" class="{cls}" {extra}/>')

    def badge(self, x, y, label, kind) -> float:
        """Small filled label with its own contrasting text; returns its width."""
        w = tw(label, 10, True) + 10
        self.rect(x, y - 10, w, 15, "lv-crit" if kind == "crit" else "lv-warn", rx=3)
        self.text(x + 5, y + 1, label, "lv-wt lv-s lv-b" if kind == "crit" else "lv-dk lv-s lv-b")
        return w

    def tag(self, x, y, label) -> float:
        """Outlined label (no fill colour) for states that are not a warning level."""
        w = tw(label, 10, True) + 10
        self.add(f'<rect x="{x:.1f}" y="{y-10:.1f}" width="{w:.1f}" height="15" rx="3" class="lv-bg lv-ink-s" stroke-width="1"/>')
        self.text(x + 5, y + 1, label, "lv-t1 lv-s lv-b")
        return w

    def render(self, height: float) -> str:
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height:.0f}" width="{W}" height="{height:.0f}" '
                f'role="img" aria-labelledby="{self.uid}-t {self.uid}-d">'
                f'<title id="{self.uid}-t">{esc(self.title)}</title><desc id="{self.uid}-d">{esc(self.desc)}</desc>'
                f'<style>{_css(self.theme)}</style>'
                f'<rect width="{W}" height="{height:.0f}" rx="8" class="lv-bg"/>' + "".join(self.parts) + "</svg>\n")


def marker(svg: Svg, cx, cy, held: bool, tripped: bool, state: str, r=5.5) -> None:
    """Held = filled (state colour), watch-only = hollow; tripped = square, otherwise circle."""
    fill = {"crit": "lv-crit", "warn": "lv-warn"}.get(state, "lv-t1") if held else "lv-bg"
    sw = 1.5 if held else 2.2
    if tripped:
        svg.add(f'<rect x="{cx-r:.1f}" y="{cy-r:.1f}" width="{2*r}" height="{2*r}" class="{fill} lv-ink-s" stroke-width="{sw}"/>')
    else:
        svg.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" class="{fill} lv-ink-s" stroke-width="{sw}"/>')


def diamond(svg: Svg, cx, cy, filled: bool, cls="lv-crit", r=4.5) -> None:
    pts = f"{cx:.1f},{cy-r:.1f} {cx+r:.1f},{cy:.1f} {cx:.1f},{cy+r:.1f} {cx-r:.1f},{cy:.1f}"
    svg.add(f'<polygon points="{pts}" class="{cls if filled else "lv-bg"} lv-ink-s" stroke-width="1.5"/>')


# ----------------------------------------------------------------------------- trip ladder
def _ref(n: dict) -> Optional[float]:
    if n.get("fair"):
        return n["fair"]
    return n["tiers"][0]["level"] if n["tiers"] else None


def ladder_order(names: dict) -> List[dict]:
    def key(n):
        d = n["nearest"]["dist"] if n["nearest"] else None
        return (d is None, d if d is not None else 0, n["symbol"])
    return sorted(names.values(), key=key)


def _state(n: dict) -> str:
    return "crit" if "TRIPPED" in n["flags"] else "warn" if "near" in n["flags"] else "none"


def trip_ladder(snap: dict, theme: str) -> Tuple[str, str]:
    rows = ladder_order(snap["names"])
    n_tr = sum(1 for n in rows if "TRIPPED" in n["flags"])
    n_nr = sum(1 for n in rows if "near" in n["flags"])
    desc = f"Trip ladder for {snap['date']}: {len(rows)} names, {n_tr} tripped, {n_nr} near a trip. " + "; ".join(
        f"{n['symbol']} {money(n['spot'])}" + (f", {pct(n['nearest']['dist'])} vs {level_s(n['nearest']['level'])} {n['nearest']['name']}" if n["nearest"] else "")
        for n in rows)
    svg = Svg("lv-ladder", f"Trip ladder {snap['date']}", desc, theme)
    x0, x1, rx = 150.0, 580.0, 596.0
    rels = []
    for n in rows:
        ref = _ref(n)
        if not ref:
            continue
        rels.append(n["spot"] / ref - 1)
        rels.extend(t["level"] / ref - 1 for t in n["tiers"])
    lo = min([-0.2] + [r for r in rels if r > -0.6] + ([-0.6] if any(r <= -0.6 for r in rels) else [])) - 0.04
    hi = max([0.1] + [min(r, 0.5) for r in rels]) + 0.04
    sx = lambda r: x0 + (min(max(r, lo), hi) - lo) / (hi - lo) * (x1 - x0)

    svg.text(16, 24, "Trip ladder", "lv-t1 lv-h")
    svg.text(16, 42, f"{snap['date']} · price against fair value (0%) and each trip tier · nearest to a trip first", "lv-t2")
    # legend
    lx, ly = 16.0, 62.0
    marker(svg, lx + 5, ly - 4, True, False, "none", 4.5); svg.text(lx + 14, ly, "held", "lv-t2 lv-s")
    marker(svg, lx + 58, ly - 4, False, False, "none", 4.5); svg.text(lx + 67, ly, "watch-only", "lv-t2 lv-s")
    marker(svg, lx + 140, ly - 4, True, True, "crit", 4.5); svg.text(lx + 149, ly, "tripped", "lv-t2 lv-s")
    diamond(svg, lx + 208, ly - 4, True); svg.text(lx + 217, ly, "tier passed", "lv-t2 lv-s")
    diamond(svg, lx + 290, ly - 4, False); svg.text(lx + 299, ly, "tier ahead", "lv-t2 lv-s")
    top = 80.0
    rh = 44.0
    height = top + 22 + rh * len(rows) + 16
    # axis ticks
    step = 0.1 if hi - lo <= 0.9 else 0.2
    k = int(lo / step) - 1
    while k * step <= hi:
        r = k * step
        if lo <= r <= hi:
            xx = sx(r)
            svg.line(xx, top + 14, xx, height - 12, "lv-axis" if abs(r) < 1e-9 else "lv-grid", 1.5 if abs(r) < 1e-9 else 1)
            svg.text(xx, top + 10, "fair" if abs(r) < 1e-9 else pct(r, 0), "lv-t1 lv-s lv-b" if abs(r) < 1e-9 else "lv-t2 lv-s", "middle")
        k += 1
    for i, n in enumerate(rows):
        y = top + 22 + i * rh
        cy = y + 16
        held, state = n["held"], _state(n)
        if i:
            svg.line(16, y, W - 16, y, "lv-grid", 1)
        svg.text(16, cy + 4, n["symbol"], "lv-t1 lv-b")
        svg.text(16 + tw(n["symbol"], 12, True) + 6, cy + 4, "held" if held else "watch", "lv-t2 lv-s")
        ref = _ref(n)
        label_end: List[float] = []
        if ref:
            svg.line(x0, cy, x1, cy, "lv-axis", 1)
            for j, t in enumerate(n["tiers"]):
                tx = sx(t["level"] / ref - 1)
                diamond(svg, tx, cy, t["tripped"], "lv-crit")
                lab = level_s(t["level"])
                w = tw(lab, 10.5)
                up = any(tx - w / 2 < e + 3 for e in label_end)
                if not up:
                    label_end.append(tx + w / 2)
                svg.text(tx, cy - 9 if up else cy + 18, lab, "lv-t2 lv-s", "middle")
            px = sx(n["spot"] / ref - 1)
            marker(svg, px, cy, held, "TRIPPED" in n["flags"], state)
            if n["spot"] / ref - 1 < lo or n["spot"] / ref - 1 > hi:
                svg.text(px, cy - 9, "off scale", "lv-t2 lv-s", "middle")
        else:
            svg.text(x0, cy + 4, "no fair value or tiers", "lv-t2 lv-s")
        # right column: price, badge, relation to the nearest tier
        bx = rx
        svg.text(bx, cy - 2, money(n["spot"]), "lv-t1 lv-b")
        bx += tw(money(n["spot"]), 12, True) + 8
        if "TRIPPED" in n["flags"]:
            bx += svg.badge(bx, cy - 2, "TRIPPED", "crit") + 6
        elif "near" in n["flags"]:
            bx += svg.badge(bx, cy - 2, "NEAR", "warn") + 6
        if "moved" in n["flags"]:
            svg.tag(bx, cy - 2, "MOVED")
        if n["nearest"]:
            nr = n["nearest"]
            nm = nr["name"] if len(nr["name"]) <= 14 else nr["name"][:13] + "…"
            svg.text(rx, cy + 14, f"{pct(nr['dist'])} vs {level_s(nr['level'])} {nm}", "lv-t2 lv-s")
    if not rows:
        svg.text(16, top + 30, "No tracked names in this snapshot.", "lv-t2")
    return svg.render(height), desc.split(":")[0] + f": {len(rows)} names, {n_tr} tripped, {n_nr} near"


# ----------------------------------------------------------------------------- allocation
def allocation(snap: dict, theme: str) -> Optional[Tuple[str, str]]:
    pfs = snap["portfolios"]
    if not pfs:
        return None
    desc = f"Allocation for {snap['date']}: " + "; ".join(
        f"{pn} active {pct(p['active_share'], 1, False)}, core {pct(p['core_share'], 1, False)}, cash {pct(p['cash_share'], 1, False)}"
        for pn, p in pfs.items())
    svg = Svg("lv-alloc", f"Allocation {snap['date']}", desc, theme)
    svg.add('<defs><pattern id="lv-alloc-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            '<rect width="6" height="6" class="lv-violet"/><rect width="2" height="6" class="lv-bg" opacity="0.55"/></pattern>'
            '<pattern id="lv-alloc-dots" width="6" height="6" patternUnits="userSpaceOnUse">'
            '<rect width="6" height="6" class="lv-gray"/><circle cx="3" cy="3" r="1.3" class="lv-bg" opacity="0.7"/></pattern></defs>')
    svg.text(16, 24, "Allocation", "lv-t1 lv-h")
    svg.text(16, 42, f"{snap['date']} · active / core / cash per portfolio, active names against their ceilings", "lv-t2")
    y = 62.0
    bx0, bx1 = 16.0, W - 16.0
    multi_sleeve = {pn: len(p["sleeves"]) > 1 for pn, p in pfs.items()}
    for pn, p in sorted(pfs.items()):
        total = p["total"] or 0
        svg.text(16, y + 12, pn, "lv-t1 lv-b")
        svg.text(16 + tw(pn, 12, True) + 10, y + 12, f"{money(total)} total · concentration flag at {pct(p['concentration_level'], 0, False)} of portfolio", "lv-t2 lv-s")
        y += 24
        segs = [("Active", p["active_share"], "lv-blue", ""),
                ("Core", p["core_share"], "lv-violet", 'style="fill:url(#lv-alloc-hatch)"'),
                ("Cash", p["cash_share"], "lv-gray", 'style="fill:url(#lv-alloc-dots)"')]
        x = bx0
        bw = bx1 - bx0
        for label, share, cls, fillx in segs:
            if not share:
                continue
            w = share * bw - 2
            svg.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="26" rx="3" class="{cls}" {fillx}/>')
            txt = f"{label} {pct(share, 1, False)}"
            if w > tw(txt, 12, True) + 24:
                tx = x + w / 2
                svg.add(f'<rect x="{tx - tw(txt, 12, True)/2 - 5:.1f}" y="{y+5:.1f}" width="{tw(txt, 12, True)+10:.1f}" height="16" rx="3" class="lv-bg"/>')
                svg.text(tx, y + 17, txt, "lv-t1 lv-b", "middle")
            x += share * bw
        if p["active_target"] is not None:
            tx = bx0 + p["active_target"] * bw
            svg.line(tx, y - 6, tx, y + 32, "lv-ink-s", 2)
            svg.text(tx, y - 9, f"active target {pct(p['active_target'], 0, False)}" + (" – above target" if p["over_target"] else ""),
                     "lv-t1 lv-s lv-b", "middle")
        y += 32
        lx = 16.0
        for label, share, cls, fillx in segs:
            svg.add(f'<rect x="{lx:.1f}" y="{y:.1f}" width="12" height="12" rx="2" class="{cls}" {fillx}/>')
            txt = f"{label} {pct(share, 1, False) if share is not None else 'n/a'}"
            svg.text(lx + 17, y + 10, txt, "lv-t2")
            lx += 17 + tw(txt) + 22
        y += 28
        rows = []
        omitted = 0
        for sym, e in sorted(p["active"].items(), key=lambda kv: -kv[1]["mv"]):
            if not e["sleeves"]:
                omitted += 1
            for key, w in sorted(e["sleeves"].items()):
                rows.append((sym, key, e, w))
        if rows:
            px0, px1 = 170.0, 560.0
            top = max(max(w["ceiling_hard"], w["weight"]) for _, _, _, w in rows) * 1.12
            sx = lambda v: px0 + v / top * (px1 - px0)
            svg.text(16, y + 8, "Active name", "lv-t2 lv-s lv-b")
            svg.text(px0, y + 8, "weight of the sleeve's ceiling base (active + cash)", "lv-t2 lv-s lv-b")
            svg.text(580, y + 8, "weight · share of portfolio", "lv-t2 lv-s lv-b")
            y += 14
            for sym, key, e, w in rows:
                cy = y + 14
                svg.line(16, y, W - 16, y, "lv-grid", 1)
                lab = sym + (f" · {snap['sleeves'].get(key, key)}" if multi_sleeve[pn] else "")
                svg.text(16, cy + 4, lab, "lv-t1 lv-b" if not multi_sleeve[pn] else "lv-t1")
                over_h, over_n = w["over_hard"], w["over_normal"]
                cls = "lv-crit" if over_h else "lv-warn" if over_n else "lv-blue"
                svg.rect(px0, cy - 7, sx(w["weight"]) - px0, 14, cls, rx=2)
                for lvl, lab2, wd, anc, dx in ((w["ceiling_normal"], "normal", 2, "end", -3), (w["ceiling_hard"], "hard", 3, "start", 3)):
                    xx = sx(lvl)
                    svg.line(xx, cy - 11, xx, cy + 11, "lv-ink-s", wd)
                    svg.text(xx + dx, cy + 22, f"{lab2} {pct(lvl, 0, False)}", "lv-t2 lv-s", anc)
                bxp = 580.0
                t1 = pct(w["weight"], 1, False)
                svg.text(bxp, cy - 1, t1, "lv-t1 lv-b")
                bxp += tw(t1, 12, True) + 8
                if over_h:
                    bxp += svg.badge(bxp, cy - 1, "OVER HARD", "crit") + 4
                elif over_n:
                    bxp += svg.badge(bxp, cy - 1, "OVER NORMAL", "warn") + 4
                t2 = f"{pct(e['pct_of_portfolio'], 1, False)} of portfolio"
                svg.text(580, cy + 14, t2, "lv-t2 lv-s")
                if e["concentrated"]:
                    svg.tag(580 + tw(t2, 10.5) + 8, cy + 15, "CONCENTRATED")
                y += 42
        if omitted:
            svg.text(16, y + 8, f"{omitted} active position(s) without a bucket ceiling are not drawn.", "lv-t2 lv-s")
            y += 18
        y += 22
    return svg.render(y - 4), desc


# ----------------------------------------------------------------------------- valuation
def _window(h: dict) -> Optional[dict]:
    ws = [w for w in h.get("windows", []) if "min" in w]
    if not ws:
        return None
    for w in ws:
        if w["window"] == "all":
            return w
    return ws[-1]


def load_valuation(paths: List[Path], symbols) -> Dict[str, dict]:
    """Collect `valuation history --json` results from files: one result, a list, or {SYM: result}."""
    out: Dict[str, dict] = {}
    for p in paths:
        try:
            data = json.loads(Path(p).read_text())
        except (OSError, ValueError):
            continue
        items = data if isinstance(data, list) else list(data.values()) if (isinstance(data, dict) and "symbol" not in data) else [data]
        for h in items:
            if isinstance(h, dict) and h.get("symbol") and not h.get("error") and h["symbol"].upper() in symbols:
                out[h["symbol"].upper()] = h
    return out


def valuation(snap: dict, vals: Dict[str, dict], theme: str) -> Optional[Tuple[str, str]]:
    items = []
    for sym in sorted(vals):
        h = vals[sym]
        w = _window(h)
        cur = (h.get("current") or {}).get("pe")
        if w and (cur is not None):
            items.append((sym, h, w, cur))
    if not items:
        return None
    desc = f"Valuation strip {snap['date']}: " + "; ".join(
        f"{s} P/E {c:.1f}x vs range {w['min']:.1f}x to {w['max']:.1f}x" if c != "n/m" else f"{s} P/E not meaningful"
        for s, _, w, c in items)
    svg = Svg("lv-val", f"Valuation {snap['date']}", desc, theme)
    svg.text(16, 24, "Valuation", "lv-t1 lv-h")
    svg.text(16, 42, "today's trailing P/E in its own history · bar = min to max, box = middle half, tick = median", "lv-t2")
    px0, px1 = 130.0, 560.0
    y = 58.0
    for sym, h, w, cur in items:
        cy = y + 28
        svg.line(16, y, W - 16, y, "lv-grid", 1)
        svg.text(16, cy + 4, sym, "lv-t1 lv-b")
        lo, hi = w["min"], w["max"]
        span = (hi - lo) or 1.0
        sx = lambda v: px0 + (v - lo) / span * (px1 - px0)
        svg.line(px0, cy, px1, cy, "lv-axis", 2)
        svg.rect(sx(w["p25"]), cy - 7, max(sx(w["p75"]) - sx(w["p25"]), 2), 14, "lv-blue", rx=2, extra='opacity="0.35"')
        svg.line(sx(w["median"]), cy - 9, sx(w["median"]), cy + 9, "lv-ink-s", 2)
        svg.text(px0, cy + 22, f"min {lo:.1f}x", "lv-t2 lv-s")
        svg.text(px1, cy + 22, f"max {hi:.1f}x", "lv-t2 lv-s", "end")
        svg.text(sx(w["median"]), cy + 22, f"median {w['median']:.1f}x", "lv-t2 lv-s", "middle")
        if cur == "n/m":
            svg.text(580, cy - 1, "P/E n/m (EPS ≤ 0)", "lv-t1 lv-b")
        else:
            cx = sx(cur)
            svg.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" class="lv-blue lv-ink-s" stroke-width="2"/>')
            anchor = "start" if cx < px0 + 60 else "end" if cx > px1 - 60 else "middle"
            svg.text(cx, cy - 12, f"{cur:.1f}x", "lv-t1 lv-b", anchor)
            p = w.get("current_percentile")
            svg.text(580, cy - 1, f"P/E {cur:.1f}x · percentile {p:.0f}" if p is not None else f"P/E {cur:.1f}x", "lv-t1 lv-b")
        svg.text(580, cy + 14, f"{w['window']} range, as of {(h.get('current') or {}).get('date', '?')}", "lv-t2 lv-s")
        y += 62
    return svg.render(y + 6), desc


# ----------------------------------------------------------------------------- since last snapshot
def since_last(snap: dict, history: List[dict], theme: str) -> Optional[Tuple[str, str]]:
    moved = [n for n in snap["names"].values() if "moved" in n["flags"]]
    if not moved:
        return None

    def series(sym):
        return [(s["date"], s["names"][sym]["spot"]) for s in history if sym in s["names"]]

    def mv(n):
        pts = series(n["symbol"])
        first_last = (pts[-1][1] / pts[-2][1] - 1) if len(pts) > 1 else (n.get("day_pct") or 0)
        return -abs(first_last), n["symbol"]
    moved.sort(key=mv)
    cols = 3
    cw, ch = (W - 32 - 8 * (cols - 1)) / cols, 124.0
    desc = f"Closes across stored snapshots up to {snap['date']} for {len(moved)} moved names: " + ", ".join(n["symbol"] for n in moved)
    svg = Svg("lv-since", f"Since last snapshot {snap['date']}", desc, theme)
    svg.text(16, 24, "Moved since the last snapshot", "lv-t1 lv-h")
    svg.text(16, 42, "closes across stored snapshots · dashed line = nearest trip level", "lv-t2")
    top = 56.0
    for i, n in enumerate(moved):
        cx0 = 16 + (i % cols) * (cw + 8)
        cy0 = top + (i // cols) * (ch + 8)
        svg.add(f'<rect x="{cx0:.1f}" y="{cy0:.1f}" width="{cw}" height="{ch}" rx="6" fill="none" class="lv-axis" stroke-width="1"/>')
        pts = series(n["symbol"])[-30:]
        since = (pts[-1][1] / pts[-2][1] - 1) if len(pts) > 1 else None
        day = n.get("day_pct")
        use_day = day is not None and (since is None or abs(day) > abs(since))
        chg = day if use_day else since
        svg.text(cx0 + 10, cy0 + 20, n["symbol"], "lv-t1 lv-b")
        svg.text(cx0 + cw - 10, cy0 + 20, (pct(chg) + (" day" if use_day else " vs prior")) if chg is not None else "", "lv-t1 lv-b", "end")
        lvl = n["nearest"]["level"] if n["nearest"] else None
        vals = [p[1] for p in pts] + ([lvl] if lvl else [])
        lo, hi = min(vals), max(vals)
        pad = (hi - lo) * 0.12 or hi * 0.02 or 1
        lo, hi = lo - pad, hi + pad
        ax0, ax1, ay0, ay1 = cx0 + 12, cx0 + cw - 12, cy0 + 40, cy0 + ch - 26
        sy = lambda v: ay1 - (v - lo) / (hi - lo) * (ay1 - ay0)
        if lvl:
            svg.line(ax0, sy(lvl), ax1, sy(lvl), "lv-crit-s", 1.5, 'stroke-dasharray="5 3"')
            svg.text(ax0, sy(lvl) - 4, f"{n['nearest']['name'][:16]} {level_s(lvl)}", "lv-t2 lv-s")
        if len(pts) > 1:
            xs = [ax0 + (ax1 - ax0) * k / (len(pts) - 1) for k in range(len(pts))]
            d = " ".join(f"{x:.1f},{sy(p[1]):.1f}" for x, p in zip(xs, pts))
            svg.add(f'<polyline points="{d}" fill="none" class="lv-blue-s" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
            ex, ey = xs[-1], sy(pts[-1][1])
        else:
            ex, ey = ax1, sy(pts[-1][1])
        svg.add(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="4" class="lv-blue lv-ink-s" stroke-width="1.5"/>')
        svg.text(ex - 7, ey - 8 if ey > ay0 + 8 else ey + 15, money(pts[-1][1]), "lv-t1 lv-s lv-b", "end")
        if len(pts) > 1:
            svg.text(ax0, cy0 + ch - 9, pts[0][0], "lv-t2 lv-s")
            svg.text(ax1, cy0 + ch - 9, pts[-1][0], "lv-t2 lv-s", "end")
        else:
            svg.text(ax0, cy0 + ch - 9, f"{pts[0][0]} · only one snapshot so far", "lv-t2 lv-s")
    rows = (len(moved) + cols - 1) // cols
    return svg.render(top + rows * (ch + 8) + 8), desc


# ----------------------------------------------------------------------------- output
def history_for(cfg: Config, date: str) -> List[dict]:
    return [S.load(cfg, d) for d in S.list_dates(cfg) if d <= date]


def build_all(snap: dict, history: List[dict], vals: Dict[str, dict], theme: str = "auto") -> Dict[str, Tuple[str, str]]:
    """{file name: (svg text, alt text)} for the strips that have data."""
    out: Dict[str, Tuple[str, str]] = {}
    svg, alt = trip_ladder(snap, theme)
    out["trip-ladder.svg"] = (svg, alt)
    for name, res in (("allocation.svg", allocation(snap, theme)), ("valuation.svg", valuation(snap, vals, theme)),
                      ("since-last.svg", since_last(snap, history, theme))):
        if res:
            out[name] = res
    return out


TITLES = {"trip-ladder.svg": "Trip ladder", "allocation.svg": "Allocation", "valuation.svg": "Valuation",
          "since-last.svg": "Moved since the last snapshot"}


def html_page(snap: dict, charts: Dict[str, Tuple[str, str]]) -> str:
    sections = []
    for fn in FILE_NAMES:
        if fn not in charts:
            continue
        svg = charts[fn][0].replace(f'width="{W}" height=', 'style="max-width:100%;height:auto" height=', 1)
        sections.append(f'<section><h2>{esc(TITLES[fn])}</h2>\n{svg}</section>')
    rows = "".join(
        f"<tr><td>{esc(n['symbol'])}</td><td>{'held' if n['held'] else 'watch'}</td><td>{esc(money(n['spot']))}</td>"
        f"<td>{esc(money(n['fair']) if n['fair'] else 'n/a')}</td>"
        f"<td>{esc(level_s(n['nearest']['level']) + ' ' + n['nearest']['name'] + ' (' + pct(n['nearest']['dist']) + ')') if n['nearest'] else 'n/a'}</td>"
        f"<td>{esc(', '.join(n['flags']))}</td></tr>" for n in ladder_order(snap["names"]))
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<meta name=\"color-scheme\" content=\"light dark\">"
            f"<title>longview charts {esc(snap['date'])}</title><style>"
            f"body{{font-family:{FONT};margin:24px auto;max-width:800px;padding:0 12px;background:#f9f9f9;color:#191919}}"
            "h1{font-size:20px}h2{font-size:14px;margin:24px 0 8px}table{border-collapse:collapse;font-size:12px}"
            "td,th{border-bottom:1px solid #8884;padding:4px 10px;text-align:left}summary{cursor:pointer;margin-top:24px}"
            "@media (prefers-color-scheme: dark){body{background:#0b0b0b;color:#efefef}}</style></head><body>"
            f"<h1>longview · {esc(snap['date'])}</h1>\n" + "\n".join(sections) +
            f"\n<details><summary>Trip ladder as a table</summary><table><tr><th>Name</th><th>Status</th><th>Price</th><th>Fair</th><th>Nearest tier</th><th>Flags</th></tr>{rows}</table></details>\n"
            "</body></html>\n")


def markdown_fragment(charts: Dict[str, Tuple[str, str]]) -> str:
    lines = []
    for fn in FILE_NAMES:
        if fn in charts:
            alt = charts[fn][1].replace("[", "(").replace("]", ")").replace("\n", " ")
            lines.append(f"![{alt}]({fn})")
    return "\n\n".join(lines) + "\n"


def write(out: Path, snap: dict, charts: Dict[str, Tuple[str, str]]) -> List[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for fn in FILE_NAMES:
        p = out / fn
        if fn in charts:
            p.write_text(charts[fn][0])
            written.append(p)
        elif p.exists():
            p.unlink()  # a strip with no data this run must not linger from an earlier one
    for name, text in (("charts.html", html_page(snap, charts)), ("charts.md", markdown_fragment(charts))):
        (out / name).write_text(text)
        written.append(out / name)
    return written
