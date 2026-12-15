"""Data model for a mutation-testing report."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .compare import Comparison

# Mirrors ``mutmut.stats.status_by_exit_code`` (mutmut 3.x). Anything not listed
# is reported by mutmut as "suspicious".
STATUS_BY_EXIT_CODE: dict[int | None, str] = {
    1: "killed",
    3: "killed",
    0: "survived",
    5: "no tests",
    2: "interrupted",
    None: "not checked",
    33: "no tests",
    34: "skipped",
    35: "suspicious",
    36: "timeout",
    37: "type check",
    -24: "timeout",
    24: "timeout",
    152: "timeout",
    255: "timeout",
    -11: "segfault",
    -9: "segfault",
}

# Statuses that count as "the test suite noticed the mutant".
DETECTED = ("killed", "timeout", "type check", "segfault")
# Statuses that count as "the test suite did not notice the mutant".
UNDETECTED = ("survived", "no tests")
# Everything else is left out of the score.
IGNORED = ("skipped", "suspicious", "not checked", "interrupted")

ALL_STATUSES = DETECTED + UNDETECTED + IGNORED


def status_for_exit_code(exit_code: int | None) -> str:
    return STATUS_BY_EXIT_CODE.get(exit_code, "suspicious")


@dataclass
class Span:
    """Source location: 1-based lines, 0-based columns, end column exclusive."""

    start_line: int
    start_col: int
    end_line: int
    end_col: int


@dataclass
class Mutant:
    id: str
    number: int
    function: str
    status: str
    exit_code: int | None
    mutator: str
    span: Span | None = None
    original: str | None = None
    replacement: str | None = None
    diff: str = ""
    duration: float | None = None
    tests: list[str] = field(default_factory=list)
    type_check_error: str | None = None


@dataclass
class Counts:
    total: int = 0
    by_status: dict[str, int] = field(default_factory=dict)

    def add(self, status: str) -> None:
        self.total += 1
        self.by_status[status] = self.by_status.get(status, 0) + 1

    def merge(self, other: Counts) -> None:
        self.total += other.total
        for k, v in other.by_status.items():
            self.by_status[k] = self.by_status.get(k, 0) + v

    @property
    def detected(self) -> int:
        return sum(self.by_status.get(s, 0) for s in DETECTED)

    @property
    def undetected(self) -> int:
        return sum(self.by_status.get(s, 0) for s in UNDETECTED)

    @property
    def score(self) -> float | None:
        """Mutation score in percent: detected / (detected + undetected)."""
        valid = self.detected + self.undetected
        return round(100.0 * self.detected / valid, 2) if valid else None

    @property
    def covered_score(self) -> float | None:
        """Score among mutants that at least one test executed."""
        valid = self.detected + self.by_status.get("survived", 0)
        return round(100.0 * self.detected / valid, 2) if valid else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "byStatus": dict(self.by_status),
            "detected": self.detected,
            "undetected": self.undetected,
            "score": self.score,
            "coveredScore": self.covered_score,
        }


@dataclass
class SourceFile:
    path: str
    source: str | None
    mutants: list[Mutant] = field(default_factory=list)

    @property
    def counts(self) -> Counts:
        c = Counts()
        for m in self.mutants:
            c.add(m.status)
        return c


@dataclass
class Report:
    files: list[SourceFile]
    title: str = "Mutation testing report"
    generated_at: str = ""
    mutmut_stats: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    # Overall totals from another source (``mutmut export-cicd-stats``), used
    # when the per-mutant data is incomplete (e.g. killed mutants not listed).
    summary_override: Counts | None = None
    # "mutants-dir" (full detail) or "results" (status list only).
    source_kind: str = "mutants-dir"
    comparison: Comparison | None = None
    # Link template for source lines, with {path} and {line} placeholders.
    source_url: str | None = None

    @property
    def counts(self) -> Counts:
        if self.summary_override is not None:
            return self.summary_override
        c = Counts()
        for f in self.files:
            c.merge(f.counts)
        return c

    @property
    def mutants(self) -> list[Mutant]:
        return [m for f in self.files for m in f.mutants]

    def to_dict(self) -> dict[str, Any]:
        new_ids = {m.id for m in self.comparison.new_undetected} if self.comparison else set()
        return {
            "schema": "mutmut-dashboard/1",
            "title": self.title,
            "generatedAt": self.generated_at,
            "summary": self.counts.to_dict(),
            "statsTime": self.mutmut_stats.get("stats_time"),
            "sourceKind": self.source_kind,
            "warnings": self.warnings,
            "sourceUrl": self.source_url,
            "comparison": self.comparison.to_dict(self.counts.score) if self.comparison else None,
            "files": [
                {
                    "path": f.path,
                    "source": f.source,
                    "summary": f.counts.to_dict(),
                    "mutants": [_mutant_dict(m, new_ids) for m in f.mutants],
                }
                for f in self.files
            ],
        }


def _mutant_dict(m: Mutant, new_ids: set[str] = frozenset()) -> dict[str, Any]:
    d = asdict(m)
    d["isNew"] = m.id in new_ids
    d["exitCode"] = d.pop("exit_code")
    d["typeCheckError"] = d.pop("type_check_error")
    if m.span is not None:
        d["span"] = [m.span.start_line, m.span.start_col, m.span.end_line, m.span.end_col]
    return d
