"""Write a :class:`Report` as HTML, JSON, Stryker JSON or Markdown."""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

from . import __version__
from .model import ALL_STATUSES, Report

STRYKER_STATUS = {
    "killed": "Killed",
    "timeout": "Timeout",
    "type check": "CompileError",
    "segfault": "RuntimeError",
    "survived": "Survived",
    "no tests": "NoCoverage",
    "skipped": "Ignored",
    "suspicious": "Ignored",
    "not checked": "Pending",
    "interrupted": "Pending",
}

STATUS_EMOJI = {
    "killed": "🎉",
    "timeout": "⏰",
    "type check": "🧙",
    "segfault": "💥",
    "survived": "🙁",
    "no tests": "🫥",
    "skipped": "🔇",
    "suspicious": "🤔",
    "not checked": "❔",
    "interrupted": "🛑",
}


def _json_for_script(data: Any) -> str:
    """JSON that is safe to inline inside a <script> element."""
    return (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
    )


def render_html(report: Report, thresholds: tuple[float, float] = (60, 80)) -> str:
    template = resources.files("mutmut_dashboard").joinpath("templates/report.html").read_text(encoding="utf-8")
    data = report.to_dict()
    data["thresholds"] = {"low": thresholds[0], "high": thresholds[1]}
    data["version"] = __version__
    html_title = (
        report.title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )
    return template.replace("{{TITLE}}", html_title).replace("{{DATA}}", _json_for_script(data))


def render_json(report: Report) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def render_stryker_json(report: Report, thresholds: tuple[float, float] = (60, 80)) -> str:
    """Export in the mutation-testing-report-schema used by Stryker.

    The result can be opened with the ``mutation-testing-elements`` web component
    or uploaded to the Stryker dashboard.
    """
    files: dict[str, Any] = {}
    for f in report.files:
        mutants = []
        for m in f.mutants:
            if m.span is not None:
                start = {"line": m.span.start_line, "column": m.span.start_col + 1}
                end = {"line": m.span.end_line, "column": max(m.span.end_col, m.span.start_col) + 1}
            else:
                start = end = {"line": 1, "column": 1}
            entry: dict[str, Any] = {
                "id": m.id,
                "mutatorName": m.mutator,
                "location": {"start": start, "end": end},
                "status": STRYKER_STATUS.get(m.status, "Ignored"),
                "description": m.diff or None,
            }
            if m.replacement is not None:
                entry["replacement"] = m.replacement
            if m.duration is not None:
                entry["duration"] = round(m.duration * 1000)
            if m.tests:
                entry["coveredBy"] = m.tests
                if m.status == "killed":
                    entry["killedBy"] = m.tests
            if m.type_check_error:
                entry["statusReason"] = m.type_check_error
            elif m.status in ("suspicious", "skipped", "segfault"):
                entry["statusReason"] = f"mutmut status: {m.status}"
            mutants.append({k: v for k, v in entry.items() if v is not None})
        files[f.path] = {"language": "python", "source": f.source or "", "mutants": mutants}
    data = {
        "$schema": "https://git.io/mutation-testing-schema",
        "schemaVersion": "2",
        "thresholds": {"high": thresholds[1], "low": thresholds[0]},
        "projectRoot": ".",
        "files": files,
        "framework": {"name": "mutmut", "branding": {"homepageUrl": "https://github.com/boxed/mutmut"}},
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


def _bar(score: float | None, width: int = 10) -> str:
    if score is None:
        return ""
    filled = round(score / 100 * width)
    return "█" * filled + "░" * (width - filled)


def render_markdown(report: Report, thresholds: tuple[float, float] = (60, 80), max_files: int = 25) -> str:
    c = report.counts
    score = c.score
    if score is None:
        badge = "⚪"
    elif score >= thresholds[1]:
        badge = "🟢"
    elif score >= thresholds[0]:
        badge = "🟡"
    else:
        badge = "🔴"
    lines = [f"## {badge} {report.title}", ""]
    score_text = f"{score:.1f}%" if score is not None else "n/a"
    covered = c.covered_score
    lines.append(
        f"**Mutation score: {score_text}**"
        + (f" · covered code: {covered:.1f}%" if covered is not None else "")
        + f" · {c.total} mutants"
    )
    lines.append("")
    lines.append("| Status | Count |")
    lines.append("| --- | ---: |")
    for status in ALL_STATUSES:
        n = c.by_status.get(status, 0)
        if n:
            lines.append(f"| {STATUS_EMOJI.get(status, '')} {status} | {n} |")
    lines.append("")

    files = [f for f in report.files if f.counts.undetected]
    files.sort(key=lambda f: (-f.counts.undetected, f.path))
    if files:
        lines.append("<details><summary>Files with undetected mutants</summary>")
        lines.append("")
        lines.append("| File | Score | Survived | No tests |")
        lines.append("| --- | --- | ---: | ---: |")
        for f in files[:max_files]:
            fc = f.counts
            s = fc.score if report.source_kind == "mutants-dir" else None
            score_cell = f"{_bar(s)} {s:.0f}%" if s is not None else "–"
            lines.append(
                f"| `{f.path}` | {score_cell} | {fc.by_status.get('survived', 0)} | {fc.by_status.get('no tests', 0)} |"
            )
        if len(files) > max_files:
            lines.append(f"| … {len(files) - max_files} more | | | |")
        lines.append("")
        lines.append("</details>")
        lines.append("")
    return "\n".join(lines)
