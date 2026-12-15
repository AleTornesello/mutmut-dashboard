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


def _md_code(text: str | None, limit: int = 60) -> str:
    if text is None:
        return ""
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    # Inline code cannot contain the fence or a table pipe.
    text = text.replace("|", "\\|")
    fence = "``" if "`" in text else "`"
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _location(report: Report, path: str, line: int | None) -> str:
    label = f"{path}:{line}" if line else path
    if report.source_url and line:
        url = report.source_url.replace("{path}", path).replace("{line}", str(line))
        return f"[`{label}`]({url})"
    return f"`{label}`"


def _change(original: str | None, replacement: str | None) -> str:
    if original is None and replacement is None:
        return "–"
    return f"{_md_code(original)} → {_md_code(replacement) if replacement else '*(removed)*'}"


def render_markdown(
    report: Report,
    thresholds: tuple[float, float] = (60, 80),
    max_files: int = 25,
    max_new: int = 25,
    report_url: str | None = None,
) -> str:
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
    comp = report.comparison
    delta = comp.score_delta(score) if comp else None
    if delta is None:
        delta_text = ""
    elif abs(delta) < 0.05:
        delta_text = " (±0)"
    else:
        delta_text = f" ({'▲' if delta > 0 else '▼'} {delta:+.1f})"
    lines.append(
        f"**Mutation score: {score_text}**{delta_text}"
        + (f" · covered code: {covered:.1f}%" if covered is not None else "")
        + f" · {c.total} mutants"
    )
    lines.append("")

    if comp is not None:
        base_score = f"{comp.baseline_score:.1f}%" if comp.baseline_score is not None else "n/a"
        n_new, n_fixed = len(comp.new_undetected), len(comp.fixed)
        lines.append(
            f"Compared to **{comp.label}** ({base_score}, {comp.baseline_total} mutants): "
            f"{'🆕' if n_new else '✅'} **{n_new}** new undetected · 🛠️ **{n_fixed}** fixed"
        )
        lines.append("")
        if comp.new_undetected:
            paths = {m.id: f.path for f in report.files for m in f.mutants}
            lines.append("| | New undetected mutant | Function | Change |")
            lines.append("| --- | --- | --- | --- |")
            for m in comp.new_undetected[:max_new]:
                line = m.span.start_line if m.span else None
                lines.append(
                    f"| {STATUS_EMOJI.get(m.status, '')} {m.status} | {_location(report, paths[m.id], line)} "
                    f"| `{m.function}` | {_change(m.original, m.replacement)} |"
                )
            if len(comp.new_undetected) > max_new:
                lines.append(f"| | … {len(comp.new_undetected) - max_new} more | | |")
            lines.append("")
        if comp.fixed:
            lines.append(f"<details><summary>{n_fixed} mutant{'s' if n_fixed != 1 else ''} fixed since {comp.label}</summary>")
            lines.append("")
            lines.append("| Mutant | Before | Now |")
            lines.append("| --- | --- | --- |")
            for b, now in comp.fixed[:max_new]:
                where = f"{b.path}:{b.line}" if b.line else b.path
                lines.append(f"| `{where}` `{b.function}` {_change(b.original, b.replacement)} | {b.status} | {now} |")
            if n_fixed > max_new:
                lines.append(f"| … {n_fixed - max_new} more | | |")
            lines.append("")
            lines.append("</details>")
            lines.append("")

    lines.append("<details><summary>Status breakdown</summary>" if comp is not None else "")
    lines.append("")
    lines.append("| Status | Count |")
    lines.append("| --- | ---: |")
    for status in ALL_STATUSES:
        n = c.by_status.get(status, 0)
        if n:
            lines.append(f"| {STATUS_EMOJI.get(status, '')} {status} | {n} |")
    lines.append("")
    if comp is not None:
        lines.append("</details>")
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
            if s is not None and comp is not None:
                before = comp.file_scores.get(f.path)
                if before is not None and abs(s - before) >= 0.05:
                    score_cell += f" ({s - before:+.0f})"
            lines.append(
                f"| `{f.path}` | {score_cell} | {fc.by_status.get('survived', 0)} | {fc.by_status.get('no tests', 0)} |"
            )
        if len(files) > max_files:
            lines.append(f"| … {len(files) - max_files} more | | | |")
        lines.append("")
        lines.append("</details>")
        lines.append("")
    if report_url:
        lines.append(f"📦 [Full HTML report]({report_url}) (download and open `index.html`)")
        lines.append("")
    return "\n".join(lines)
