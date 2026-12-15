"""Compare a report with a baseline (the ``--json`` output of an earlier run).

Mutant ids such as ``pkg.mod.x_f__mutmut_3`` are not stable: the number
shifts when code is added to the function. Mutants are therefore matched on
what they change (file, function, original and replacement code), and only
fall back to the id when that is unknown (reports built from ``mutmut results``).
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .model import DETECTED, UNDETECTED, Mutant, Report

Identity = tuple


@dataclass
class BaselineMutant:
    id: str
    path: str
    function: str
    status: str
    original: str | None
    replacement: str | None
    line: int | None


@dataclass
class Comparison:
    label: str
    baseline_score: float | None
    baseline_total: int
    # Mutants that are undetected now but were detected, or did not exist, in the baseline.
    new_undetected: list[Mutant] = field(default_factory=list)
    # Mutants undetected in the baseline that are now detected ("killed") or gone ("removed").
    fixed: list[tuple[BaselineMutant, str]] = field(default_factory=list)
    file_scores: dict[str, float | None] = field(default_factory=dict)

    def score_delta(self, score: float | None) -> float | None:
        if score is None or self.baseline_score is None:
            return None
        return round(score - self.baseline_score, 2)

    def to_dict(self, score: float | None) -> dict[str, Any]:
        return {
            "label": self.label,
            "baselineScore": self.baseline_score,
            "baselineTotal": self.baseline_total,
            "scoreDelta": self.score_delta(score),
            "newUndetected": [m.id for m in self.new_undetected],
            "fixed": [
                {
                    "id": b.id,
                    "path": b.path,
                    "function": b.function,
                    "statusBefore": b.status,
                    "now": now,
                    "original": b.original,
                    "replacement": b.replacement,
                    "line": b.line,
                }
                for b, now in self.fixed
            ],
            "fileScores": self.file_scores,
        }


def _with_occurrence(keys: Iterable[Identity]) -> list[Identity]:
    """Make identical identities unique by numbering repeats in order."""
    seen: dict[Identity, int] = defaultdict(int)
    out = []
    for k in keys:
        out.append(k + (seen[k],))
        seen[k] += 1
    return out


def _identity(path: str, function: str, mutant_id: str, original: str | None, replacement: str | None) -> Identity:
    if original is None and replacement is None:
        return ("id", mutant_id)
    return ("code", path, function, original, replacement)


def load_baseline(path: Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not str(data.get("schema", "")).startswith("mutmut-dashboard/"):
        raise ValueError(f"{path} is not a mutmut-dashboard JSON report (create one with --json)")
    return data


def compare(report: Report, baseline: dict[str, Any], label: str = "baseline") -> Comparison:
    base_mutants: list[BaselineMutant] = []
    for f in baseline.get("files", []):
        for m in f.get("mutants", []):
            span = m.get("span")
            base_mutants.append(
                BaselineMutant(
                    id=m["id"],
                    path=f["path"],
                    function=m.get("function", ""),
                    status=m.get("status", ""),
                    original=m.get("original"),
                    replacement=m.get("replacement"),
                    line=span[0] if span else None,
                )
            )

    base_keys = _with_occurrence(
        _identity(b.path, b.function, b.id, b.original, b.replacement) for b in base_mutants
    )
    base_by_key = dict(zip(base_keys, base_mutants))

    current = report.mutants
    current_paths = {m.id: f.path for f in report.files for m in f.mutants}
    cur_keys = _with_occurrence(
        _identity(current_paths[m.id], m.function, m.id, m.original, m.replacement) for m in current
    )
    cur_by_key = dict(zip(cur_keys, current))

    summary = baseline.get("summary", {})
    comp = Comparison(
        label=label,
        baseline_score=summary.get("score"),
        baseline_total=summary.get("total", len(base_mutants)),
    )
    for key, m in cur_by_key.items():
        if m.status not in UNDETECTED:
            continue
        before = base_by_key.get(key)
        if before is None or before.status not in UNDETECTED:
            comp.new_undetected.append(m)
    for key, b in base_by_key.items():
        if b.status not in UNDETECTED:
            continue
        now = cur_by_key.get(key)
        if now is None:
            comp.fixed.append((b, "removed"))
        elif now.status in DETECTED:
            comp.fixed.append((b, "killed"))

    comp.file_scores = {f["path"]: (f.get("summary") or {}).get("score") for f in baseline.get("files", [])}
    return comp
