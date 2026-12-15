"""Command line interface: ``mutmut-dashboard``."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .compare import compare, load_baseline
from .loader import load_cicd_stats, load_mutants_dir, load_results_text
from .model import Report
from .render import render_html, render_json, render_markdown, render_stryker_json

EXIT_OK = 0
EXIT_BELOW_THRESHOLD = 1
EXIT_INPUT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mutmut-dashboard",
        description="Convert mutmut results into an interactive, self-contained HTML report.",
        epilog=(
            "Examples:\n"
            "  mutmut run; mutmut-dashboard\n"
            "  mutmut-dashboard --mutants-dir mutants -o report/index.html --break-under 70\n"
            "  mutmut results --all true | mutmut-dashboard --results - --cicd-stats mutants/mutmut-cicd-stats.json"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    src = p.add_argument_group("input")
    src.add_argument(
        "--mutants-dir",
        type=Path,
        default=Path("mutants"),
        help="directory created by `mutmut run` (default: ./mutants)",
    )
    src.add_argument(
        "--project-root",
        type=Path,
        default=Path("."),
        help="project root holding the original sources (default: .)",
    )
    src.add_argument(
        "--results",
        metavar="FILE",
        help="use the text output of `mutmut results` instead of the mutants directory ('-' for stdin)",
    )
    src.add_argument(
        "--cicd-stats",
        type=Path,
        metavar="FILE",
        help="JSON from `mutmut export-cicd-stats`, used for the overall totals",
    )

    cmp = p.add_argument_group("comparison with a baseline (e.g. the main branch)")
    cmp.add_argument(
        "--baseline",
        type=Path,
        metavar="FILE",
        help="JSON report of an earlier run (written with --json) to compare with; "
        "a missing file only prints a warning",
    )
    cmp.add_argument(
        "--baseline-label",
        default="baseline",
        metavar="TEXT",
        help="name of the baseline shown in the report, e.g. 'main@1a2b3c4' (default: baseline)",
    )

    out = p.add_argument_group("output")
    out.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("mutation-report/index.html"),
        help="HTML file to write (default: mutation-report/index.html)",
    )
    out.add_argument("--json", type=Path, metavar="FILE", help="also write the report data as JSON")
    out.add_argument(
        "--stryker-json",
        type=Path,
        metavar="FILE",
        help="also write a mutation-testing-report-schema JSON (Stryker dashboard compatible)",
    )
    out.add_argument(
        "--markdown",
        type=Path,
        metavar="FILE",
        help="also write a Markdown summary (e.g. $GITHUB_STEP_SUMMARY or a PR comment)",
    )
    out.add_argument(
        "--source-url",
        metavar="TEMPLATE",
        help="link source lines to a code host, e.g. "
        "'https://github.com/o/r/blob/<sha>/{path}#L{line}'",
    )
    out.add_argument(
        "--report-url",
        metavar="URL",
        help="link to the full report added at the end of the Markdown summary",
    )
    out.add_argument("--no-html", action="store_true", help="do not write the HTML report")
    out.add_argument("--title", default="Mutation testing report", help="report title")
    out.add_argument("--open", action="store_true", help="open the HTML report in a browser")

    q = p.add_argument_group("quality gate")
    q.add_argument("--threshold-low", type=float, default=60.0, help="score below this is shown red (default 60)")
    q.add_argument("--threshold-high", type=float, default=80.0, help="score from this is shown green (default 80)")
    q.add_argument(
        "--break-under",
        type=float,
        metavar="SCORE",
        help="exit with status 1 when the mutation score is below SCORE",
    )
    q.add_argument(
        "--fail-on-new-survivors",
        action="store_true",
        help="exit with status 1 when there are undetected mutants that the baseline did not have",
    )

    p.add_argument("-q", "--quiet", action="store_true", help="only print errors")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def load_report(args: argparse.Namespace) -> Report:
    if args.results:
        text = sys.stdin.read() if args.results == "-" else Path(args.results).read_text(encoding="utf-8")
        report = load_results_text(text, source_root=args.project_root)
        if args.cicd_stats is None:
            listed = report.counts.by_status.get("killed", 0)
            if not listed:
                report.warnings.append(
                    "killed mutants are not listed, so the score only counts the listed mutants: "
                    "use `mutmut results --all true` or pass --cicd-stats"
                )
    else:
        report = load_mutants_dir(args.mutants_dir, args.project_root)
    if args.cicd_stats is not None:
        report.summary_override = load_cicd_stats(args.cicd_stats)
    return report


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.threshold_low > args.threshold_high:
        print("error: --threshold-low must not exceed --threshold-high", file=sys.stderr)
        return EXIT_INPUT_ERROR
    thresholds = (args.threshold_low, args.threshold_high)

    try:
        report = load_report(args)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    report.title = args.title
    report.source_url = args.source_url
    if args.baseline is not None:
        if args.baseline.is_file():
            try:
                report.comparison = compare(report, load_baseline(args.baseline), args.baseline_label)
            except (OSError, ValueError, KeyError) as exc:
                report.warnings.append(f"baseline ignored: {exc}")
        else:
            report.warnings.append(f"baseline {args.baseline} not found: nothing to compare with")
    report.generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for w in report.warnings:
        print(f"warning: {w}", file=sys.stderr)

    written: list[Path] = []
    if not args.no_html:
        _write(args.output, render_html(report, thresholds))
        written.append(args.output)
    if args.json:
        _write(args.json, render_json(report))
        written.append(args.json)
    if args.stryker_json:
        _write(args.stryker_json, render_stryker_json(report, thresholds))
        written.append(args.stryker_json)
    if args.markdown:
        _write(args.markdown, render_markdown(report, thresholds, report_url=args.report_url))
        written.append(args.markdown)

    counts = report.counts
    score = counts.score
    if not args.quiet:
        score_text = f"{score:.2f}%" if score is not None else "n/a"
        parts = ", ".join(f"{n} {s}" for s, n in sorted(counts.by_status.items(), key=lambda kv: -kv[1]))
        print(f"Mutation score: {score_text} ({counts.total} mutants: {parts or 'none'})")
        comp = report.comparison
        if comp is not None:
            delta = comp.score_delta(score)
            print(
                f"Compared to {comp.label}: "
                + (f"score {delta:+.2f} points, " if delta is not None else "")
                + f"{len(comp.new_undetected)} new undetected, {len(comp.fixed)} fixed"
            )
        for path in written:
            print(f"Wrote {path}")

    if args.open and not args.no_html:
        webbrowser.open(args.output.resolve().as_uri())

    if args.break_under is not None and (score is None or score < args.break_under):
        print(
            f"error: mutation score {score if score is not None else 'n/a'} is below --break-under {args.break_under}",
            file=sys.stderr,
        )
        return EXIT_BELOW_THRESHOLD
    if args.fail_on_new_survivors and report.comparison and report.comparison.new_undetected:
        n = len(report.comparison.new_undetected)
        print(f"error: {n} new undetected mutant{'s' if n != 1 else ''} compared to {report.comparison.label}", file=sys.stderr)
        return EXIT_BELOW_THRESHOLD
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
