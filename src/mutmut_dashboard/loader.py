"""Read mutmut output and build a :class:`~mutmut_dashboard.model.Report`.

Supported inputs:

* the ``mutants/`` directory left by ``mutmut run`` (mutmut 3.x): ``*.meta``
  files, the mutated copies of the sources and ``mutmut-stats.json``. This is
  the richest input: diffs, exact source spans, covering tests and durations.
* the text printed by ``mutmut results`` (``    module.x_func__mutmut_3: survived``).
* the JSON written by ``mutmut export-cicd-stats`` (overall totals only).
"""

from __future__ import annotations

import ast
import difflib
import json
import re
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from .model import Counts, Mutant, Report, SourceFile, Span, status_for_exit_code
from .mutators import classify

CLASS_SEP = "ǁ"  # "ǁ": mutmut's separator for methods, e.g. xǁAccountǁdeposit

_RESULT_LINE = re.compile(r"^\s*(?P<key>\S+__mutmut_\d+)\s*:\s*(?P<status>.+?)\s*$")

_STATUS_ALIASES = {
    "caught by type check": "type check",
    "check was interrupted by user": "interrupted",
    "no_tests": "no tests",
    "check_was_interrupted_by_user": "interrupted",
    "caught_by_type_check": "type check",
    "not_checked": "not checked",
}


def normalize_status(status: str) -> str:
    s = status.strip().lower()
    return _STATUS_ALIASES.get(s, s)


@dataclass
class MutantKey:
    key: str
    module: str
    mangled: str  # e.g. "x_add" or "xǁAccountǁdeposit"
    number: int

    @property
    def function(self) -> str:
        """Human readable name: ``add`` or ``Account.deposit``."""
        if self.mangled.startswith("x" + CLASS_SEP):
            return self.mangled[2:].replace(CLASS_SEP, ".")
        if self.mangled.startswith("x_"):
            return self.mangled[2:]
        return self.mangled

    @property
    def class_and_name(self) -> tuple[list[str], str]:
        parts = self.function.split(".")
        return parts[:-1], parts[-1]


def parse_key(key: str) -> MutantKey:
    prefix, _, number = key.rpartition("__mutmut_")
    module, _, mangled = prefix.rpartition(".")
    return MutantKey(key=key, module=module, mangled=mangled, number=int(number) if number.isdigit() else 0)


# --------------------------------------------------------------------------- #
# Source helpers
# --------------------------------------------------------------------------- #


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _functions_by_name(tree: ast.AST) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _find_def(tree: ast.Module, classes: list[str], name: str) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    body: list[ast.stmt] = tree.body
    for cls in classes:
        found = next((n for n in body if isinstance(n, ast.ClassDef) and n.name == cls), None)
        if found is None:
            return None
        body = found.body
    return next(
        (n for n in body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name),
        None,
    )


def _parse(source: str | None) -> ast.Module | None:
    if source is None:
        return None
    try:
        return ast.parse(source)
    except SyntaxError:
        return None


def _segment(source: str, node: ast.AST) -> str:
    lines = source.splitlines()[node.lineno - 1 : node.end_lineno]
    return textwrap.dedent("\n".join(lines))


def _line_change(orig: str, mutated: str) -> tuple[int, str, str] | None:
    """First changed line (0-based) and the differing fragments on it."""
    a, b = orig.splitlines(), mutated.splitlines()
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            p = 0
            while p < min(len(x), len(y)) and x[p] == y[p]:
                p += 1
            s = 0
            while s < min(len(x), len(y)) - p and x[len(x) - 1 - s] == y[len(y) - 1 - s]:
                s += 1
            return i, x[p : len(x) - s], y[p : len(y) - s]
    if len(a) != len(b):
        i = min(len(a), len(b))
        return i, a[i] if i < len(a) else "", b[i] if i < len(b) else ""
    return None


def _replacement_in_span(
    orig_code: str,
    mut_code: str,
    span: Span,
    def_node: ast.AST,
    source_lines: list[str],
) -> str | None:
    """Cut the text that replaced ``span`` out of the mutated function.

    ``orig_code`` is the dedented original function; it starts on the line of
    ``def_node`` in the source file. Everything before and after the span must
    be unchanged in ``mut_code``, otherwise ``None`` is returned.
    """
    lines = orig_code.split("\n")
    indent = def_node.col_offset
    rel_start, rel_end = span.start_line - def_node.lineno, span.end_line - def_node.lineno
    if not (0 <= rel_start <= rel_end < len(lines)):
        return None
    if source_lines[span.start_line - 1][indent:] != lines[rel_start]:
        return None  # source and mutants/ copy disagree (e.g. edited since the run)

    def offset(rel_line: int, col: int) -> int:
        return sum(len(line) + 1 for line in lines[:rel_line]) + max(col - indent, 0)

    start, end = offset(rel_start, span.start_col), offset(rel_end, span.end_col)
    prefix, suffix = orig_code[:start], orig_code[end:]
    if len(prefix) + len(suffix) > len(mut_code):
        return None
    if not (mut_code.startswith(prefix) and mut_code.endswith(suffix)):
        return None
    return mut_code[len(prefix) : len(mut_code) - len(suffix)]


def _span_text(source_lines: list[str], span: Span) -> str:
    if span.start_line == span.end_line:
        return source_lines[span.start_line - 1][span.start_col : span.end_col]
    parts = [source_lines[span.start_line - 1][span.start_col :]]
    parts += source_lines[span.start_line : span.end_line - 1]
    parts.append(source_lines[span.end_line - 1][: span.end_col])
    return "\n".join(parts)


# --------------------------------------------------------------------------- #
# mutants/ directory
# --------------------------------------------------------------------------- #


@dataclass
class _FileContext:
    rel_path: str
    source: str | None
    source_tree: ast.Module | None
    mutated_source: str | None
    mutated_defs: dict[str, ast.AST] = field(default_factory=dict)


def load_mutants_dir(mutants_dir: Path, project_root: Path) -> Report:
    mutants_dir = Path(mutants_dir)
    project_root = Path(project_root)
    if not mutants_dir.is_dir():
        raise FileNotFoundError(f"mutants directory not found: {mutants_dir}")

    warnings: list[str] = []
    stats: dict = {}
    stats_path = mutants_dir / "mutmut-stats.json"
    if stats_path.exists():
        try:
            stats = json.loads(stats_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            warnings.append(f"could not read {stats_path.name}: {exc}")
    tests_by_function: dict[str, list[str]] = stats.get("tests_by_mangled_function_name", {})

    files: list[SourceFile] = []
    for meta_path in sorted(mutants_dir.rglob("*.meta")):
        rel = meta_path.relative_to(mutants_dir).as_posix()[: -len(".meta")]
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            warnings.append(f"skipped {rel}: {exc}")
            continue
        exit_codes: dict[str, int | None] = meta.get("exit_code_by_key", {})
        if not exit_codes:
            continue

        source = _read_text(project_root / rel)
        if source is None:
            warnings.append(f"original source for {rel} not found under {project_root}")
        mutated_source = _read_text(mutants_dir / rel)
        mutated_tree = _parse(mutated_source)
        ctx = _FileContext(
            rel_path=rel,
            source=source,
            source_tree=_parse(source),
            mutated_source=mutated_source,
            mutated_defs=_functions_by_name(mutated_tree) if mutated_tree else {},
        )

        sf = SourceFile(path=rel, source=source)
        for key, exit_code in exit_codes.items():
            sf.mutants.append(_build_mutant(key, exit_code, meta, ctx, tests_by_function))
        sf.mutants.sort(key=lambda m: (m.span.start_line if m.span else 0, m.function, m.number))
        files.append(sf)

    if not files:
        warnings.append(f"no mutmut results (*.meta files) found in {mutants_dir}")
    return Report(files=files, mutmut_stats=stats, warnings=warnings)


def _build_mutant(
    key: str,
    exit_code: int | None,
    meta: dict,
    ctx: _FileContext,
    tests_by_function: dict[str, list[str]],
) -> Mutant:
    k = parse_key(key)
    orig_node = ctx.mutated_defs.get(f"{k.mangled}__mutmut_orig")
    mut_node = ctx.mutated_defs.get(f"{k.mangled}__mutmut_{k.number}")

    orig_code = mut_code = None
    diff = ""
    if ctx.mutated_source and orig_node is not None and mut_node is not None:
        orig_code = _segment(ctx.mutated_source, orig_node)
        mut_code = _segment(ctx.mutated_source, mut_node)
        # Show the mutant with the real function name instead of the mangled one.
        orig_code = orig_code.replace(f"{k.mangled}__mutmut_orig", k.class_and_name[1], 1)
        mut_code = mut_code.replace(f"{k.mangled}__mutmut_{k.number}", k.class_and_name[1], 1)
        diff = "\n".join(
            difflib.unified_diff(
                orig_code.splitlines(), mut_code.splitlines(), ctx.rel_path, ctx.rel_path, lineterm=""
            )
        )

    classes, name = k.class_and_name
    def_node = _find_def(ctx.source_tree, classes, name) if ctx.source_tree is not None else None
    source_lines = ctx.source.splitlines() if ctx.source is not None else []

    span = None
    raw_span = meta.get("source_span_by_key", {}).get(key)
    if raw_span and len(raw_span) == 4:
        span = Span(*map(int, raw_span))

    original = replacement = None
    if span is not None and source_lines:
        try:
            original = _span_text(source_lines, span)
        except IndexError:
            original = None
        if original is not None and def_node is not None and orig_code is not None and mut_code is not None:
            replacement = _replacement_in_span(orig_code, mut_code, span, def_node, source_lines)

    if replacement is None and orig_code is not None and mut_code is not None:
        # No usable span (older mutmut, or the source changed): fall back to the changed line.
        change = _line_change(orig_code, mut_code)
        if change is not None:
            idx = change[0]
            o_lines, m_lines = orig_code.splitlines(), mut_code.splitlines()
            original = o_lines[idx].strip() if idx < len(o_lines) else ""
            replacement = m_lines[idx].strip() if idx < len(m_lines) else ""
            if span is None and def_node is not None:
                line_no = def_node.lineno + idx
                if line_no <= len(source_lines):
                    text = source_lines[line_no - 1]
                    indent = len(text) - len(text.lstrip())
                    span = Span(line_no, indent, line_no, len(text))

    if original and replacement is not None and span is not None and span.start_line == span.end_line:
        # libcst spans of comparison targets include the surrounding blanks: trim
        # the whitespace both sides share so the highlight hugs the code.
        lead = len(original) - len(original.lstrip())
        trail = len(original) - len(original.rstrip())
        if lead and replacement[:lead] == original[:lead]:
            original, replacement = original[lead:], replacement[lead:]
            span = Span(span.start_line, span.start_col + lead, span.end_line, span.end_col)
        if trail and replacement.endswith(original[len(original) - trail :]):
            original, replacement = original[: len(original) - trail], replacement[: len(replacement) - trail]
            span = Span(span.start_line, span.start_col, span.end_line, span.end_col - trail)

    status = status_for_exit_code(exit_code)
    tests = tests_by_function.get(f"{k.module}.{k.mangled}", [])
    return Mutant(
        id=key,
        number=k.number,
        function=k.function,
        status=status,
        exit_code=exit_code,
        mutator=classify(original, replacement),
        span=span,
        original=original,
        replacement=replacement,
        diff=diff,
        duration=meta.get("durations_by_key", {}).get(key),
        tests=list(tests),
        type_check_error=meta.get("type_check_error_by_key", {}).get(key),
    )


# --------------------------------------------------------------------------- #
# `mutmut results` text and `mutmut export-cicd-stats` JSON
# --------------------------------------------------------------------------- #


def module_to_path(module: str, source_root: Path | None) -> str:
    """Best effort guess of a module's file path (relative to ``source_root``)."""
    base = module.replace(".", "/")
    if source_root is not None:
        for prefix in ("", "src/"):
            for candidate in (f"{prefix}{base}.py", f"{prefix}{base}/__init__.py"):
                if (source_root / candidate).is_file():
                    return candidate
    return f"{base}.py"


def load_results_text(text: str, source_root: Path | None = None) -> Report:
    by_path: dict[str, SourceFile] = {}
    trees: dict[str, ast.Module | None] = {}
    warnings: list[str] = []
    for line in text.splitlines():
        match = _RESULT_LINE.match(line)
        if not match:
            continue
        k = parse_key(match["key"])
        status = normalize_status(match["status"])
        path = module_to_path(k.module, source_root)
        if path not in by_path:
            source = _read_text(source_root / path) if source_root else None
            by_path[path] = SourceFile(path=path, source=source)
            trees[path] = _parse(source)
        sf = by_path[path]

        span = None
        tree = trees[path]
        if tree is not None:
            classes, name = k.class_and_name
            node = _find_def(tree, classes, name)
            if node is not None:
                span = Span(node.lineno, node.col_offset, node.lineno, node.col_offset)
        sf.mutants.append(
            Mutant(
                id=k.key,
                number=k.number,
                function=k.function,
                status=status,
                exit_code=None,
                mutator="unknown",
                span=span,
            )
        )

    if not by_path:
        warnings.append("no mutant lines found in the results text")
    files = sorted(by_path.values(), key=lambda f: f.path)
    for f in files:
        f.mutants.sort(key=lambda m: (m.function, m.number))
    return Report(files=files, warnings=warnings, source_kind="results")


def load_cicd_stats(path: Path) -> Counts:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    counts = Counts()
    known = 0
    for raw_key, value in data.items():
        if raw_key == "total" or not isinstance(value, int) or value <= 0:
            continue
        status = normalize_status(raw_key.replace("_", " "))
        counts.by_status[status] = counts.by_status.get(status, 0) + value
        known += value
    total = int(data.get("total", known))
    if total > known:
        counts.by_status["not checked"] = counts.by_status.get("not checked", 0) + total - known
    counts.total = max(total, known)
    return counts
