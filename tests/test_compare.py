import json
from pathlib import Path

import pytest

from mutmut_dashboard.cli import main
from mutmut_dashboard.compare import compare, load_baseline
from mutmut_dashboard.loader import load_mutants_dir
from mutmut_dashboard.render import render_json, render_markdown

FIXTURES = Path(__file__).parent / "fixtures" / "mutmut3"
BASE = FIXTURES / "project"
# The same project after a change: a new untested function `sub` inserted above
# `clamp` (shifting lines) and a new test that kills the `greet` mutants.
CHANGED = FIXTURES / "project_changed"


@pytest.fixture(scope="module")
def baseline_json(tmp_path_factory):
    path = tmp_path_factory.mktemp("base") / "report.json"
    path.write_text(render_json(load_mutants_dir(BASE / "mutants", BASE)))
    return path


@pytest.fixture(scope="module")
def comparison(baseline_json):
    report = load_mutants_dir(CHANGED / "mutants", CHANGED)
    report.comparison = compare(report, load_baseline(baseline_json), "main@abc")
    return report


def test_new_undetected_is_only_the_new_function(comparison):
    comp = comparison.comparison
    assert [m.id for m in comp.new_undetected] == ["calc.ops.x_sub__mutmut_1"]
    # clamp's survivors moved down 5 lines but are not reported as new.
    assert all(m.function != "clamp" for m in comp.new_undetected)


def test_fixed_mutants(comparison):
    fixed = comparison.comparison.fixed
    assert len(fixed) == 6
    assert {b.function for b, _ in fixed} == {"greet"}
    assert {now for _, now in fixed} == {"killed"}
    assert all(b.status == "no tests" for b, _ in fixed)


def test_score_delta_and_file_scores(comparison):
    comp = comparison.comparison
    assert comp.baseline_score == 25.0
    assert comp.score_delta(comparison.counts.score) == pytest.approx(27.38, abs=0.01)
    assert comp.file_scores == {"src/calc/ops.py": 25.0}


def test_json_marks_new_mutants(comparison):
    data = json.loads(render_json(comparison))
    assert data["comparison"]["newUndetected"] == ["calc.ops.x_sub__mutmut_1"]
    new = [m["id"] for f in data["files"] for m in f["mutants"] if m["isNew"]]
    assert new == ["calc.ops.x_sub__mutmut_1"]


def test_markdown_lists_new_and_fixed_with_links(comparison):
    comparison.source_url = "https://github.com/o/r/blob/sha/{path}#L{line}"
    md = render_markdown(comparison, report_url="https://example.com/report")
    assert "(▲ +27.4)" in md
    assert "Compared to **main@abc** (25.0%, 20 mutants)" in md
    assert "**1** new undetected" in md and "**6** fixed" in md
    assert "[`src/calc/ops.py:7`](https://github.com/o/r/blob/sha/src/calc/ops.py#L7)" in md
    assert "`a - b` → `a + b`" in md
    assert "[Full HTML report](https://example.com/report)" in md


def test_identical_runs_have_no_changes(baseline_json):
    report = load_mutants_dir(BASE / "mutants", BASE)
    comp = compare(report, load_baseline(baseline_json))
    assert comp.new_undetected == [] and comp.fixed == []
    assert comp.score_delta(report.counts.score) == 0


def test_baseline_from_results_text_matches_by_id(tmp_path):
    base = {
        "schema": "mutmut-dashboard/1",
        "summary": {"score": 50.0, "total": 2},
        "files": [{"path": "src/calc/ops.py", "mutants": [
            {"id": "calc.ops.x_clamp__mutmut_2", "function": "clamp", "status": "survived"},
            {"id": "calc.ops.x_gone__mutmut_1", "function": "gone", "status": "survived"},
        ]}],
    }
    report = load_mutants_dir(BASE / "mutants", BASE)
    for m in report.mutants:  # simulate a report without code details
        m.original = m.replacement = None
    comp = compare(report, base)
    assert "calc.ops.x_clamp__mutmut_2" not in {m.id for m in comp.new_undetected}
    assert [(b.id, now) for b, now in comp.fixed] == [("calc.ops.x_gone__mutmut_1", "removed")]


def test_not_a_report(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("{}")
    with pytest.raises(ValueError):
        load_baseline(p)


def run_changed(*extra):
    return main(["--mutants-dir", str(CHANGED / "mutants"), "--project-root", str(CHANGED), "--no-html", "-q", *extra])


def test_cli_fail_on_new_survivors(baseline_json, capsys):
    assert run_changed("--baseline", str(baseline_json)) == 0
    assert run_changed("--baseline", str(baseline_json), "--fail-on-new-survivors") == 1
    assert "1 new undetected mutant compared to baseline" in capsys.readouterr().err


def test_cli_missing_baseline_is_a_warning(tmp_path, capsys):
    assert run_changed("--baseline", str(tmp_path / "none.json"), "--fail-on-new-survivors") == 0
    assert "nothing to compare with" in capsys.readouterr().err


def test_cli_html_embeds_comparison(baseline_json, tmp_path):
    out = tmp_path / "index.html"
    assert main([
        "--mutants-dir", str(CHANGED / "mutants"), "--project-root", str(CHANGED),
        "--baseline", str(baseline_json), "--baseline-label", "main@abc", "-o", str(out), "-q",
        "--source-url", "https://x/{path}#L{line}",
    ]) == 0
    html = out.read_text()
    assert '"label":"main@abc"' in html and '"sourceUrl":"https://x/{path}#L{line}"' in html
