"""Evidence log: one JSON line per value the data layer fetched or derived, under the state directory.

Each line: {id, ts, source, request, symbol, field, key, value, [unit, inputs, note]}.

The id is a hash of (source, symbol, field, key, value), so the same datum always gets the same
id however often it is fetched; a later step can cite `ev-…` ids in a brief and check them here.
`key` says which datum it is (a bar date, a reporting period and accession, a run date).
`append_evidence` is the only function that writes the file. It opens it in append mode and skips
entries whose id is already present, so the file only grows and a datum is recorded once, with the
time it was first seen. Derived values (TTM EPS, P/E) carry `inputs`: the ids they were computed from.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

EVIDENCE_FILE = "evidence.jsonl"


def _canon(x: Any) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), default=str)


def evidence_id(source: str, symbol: Optional[str], field: str, key: Any, value: Any) -> str:
    h = hashlib.sha256(_canon([source, symbol, field, key, value]).encode()).hexdigest()
    return "ev-" + h[:16]


def make_entry(source: str, symbol: Optional[str], field: str, value: Any, *, key: Any = None,
               request: Optional[dict] = None, unit: Optional[str] = None,
               inputs: Optional[List[str]] = None, note: Optional[str] = None,
               now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    ts = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    e: Dict[str, Any] = {"id": evidence_id(source, symbol, field, key, value), "ts": ts, "source": source,
                         "request": request or {}, "symbol": symbol, "field": field, "key": key, "value": value}
    if unit:
        e["unit"] = unit
    if inputs:
        e["inputs"] = list(inputs)
    if note:
        e["note"] = note
    return e


def read_evidence(path: Path) -> List[Dict[str, Any]]:
    if not Path(path).exists():
        return []
    out = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def _known_ids(path: Path) -> Set[str]:
    return {e["id"] for e in read_evidence(path)}


def append_evidence(path: Path, entries: Iterable[Dict[str, Any]]) -> int:
    """The single writer. Appends entries whose id is not yet in the file; returns how many it wrote."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    seen = _known_ids(path)
    lines = []
    for e in entries:
        if e["id"] in seen:
            continue
        seen.add(e["id"])
        lines.append(_canon(e) + "\n")
    if not lines:
        return 0
    needs_nl = False
    if path.exists() and path.stat().st_size:
        with open(path, "rb") as f:
            f.seek(-1, 2)
            needs_nl = f.read(1) != b"\n"
    with open(path, "a") as f:
        f.write(("\n" if needs_nl else "") + "".join(lines))
    return len(lines)


class EvidenceLog:
    """Collects entries during a command and writes them through `append_evidence` on flush."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.pending: List[Dict[str, Any]] = []

    def add(self, source: str, symbol: Optional[str], field: str, value: Any, **kw) -> str:
        e = make_entry(source, symbol, field, value, **kw)
        self.pending.append(e)
        return e["id"]

    def flush(self) -> int:
        n = append_evidence(self.path, self.pending)
        self.pending = []
        return n


def evidence_path(state_dir: Path) -> Path:
    return Path(state_dir) / EVIDENCE_FILE
