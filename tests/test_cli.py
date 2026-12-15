import json
import re
from pathlib import Path

from mutmut_dashboard.cli import main

FIXTURES = Path(__file__).parent / "fixtures" / "mutmut3"
PROJECT = FIXTURES / "project"


def run(tmp_path, *extra):
    return main(["--mutants-dir", str(PROJECT / "mutants"), "--project-root", str(PROJECT), *extra])


def embedded_data(html: str) -> dict:
    raw = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', html, re.S).group(1)
    return json.loads(raw)


def test_writes_all_outputs(tmp_path, capsys):
    out = tmp_path / "report" / "index.html"
    code = run(
        tmp_path,
        "-o", str(out),
        "--json", str(tmp_path / "r.json"),
        "--stryker-json", str(tmp_path / "s.json"),
        "--markdown", str(tmp_path / "s.md"),
        "--title", "My <project>",
    )
    assert code == 0
    html = out.read_text(encoding="utf-8")
    assert "<title>My &lt;project&gt;</title>" in html
    data = embedded_data(html)
    assert data["summary"]["total"] == 20
    assert data["title"] == "My <project>"
    assert "Mutation score: 25.00%" in capsys.readouterr().out

    stryker = json.loads((tmp_path / "s.json").read_text())
    mutants = stryker["files"]["src/calc/ops.py"]["mutants"]
    assert {m["status"] for m in mutants} == {"Killed", "Survived", "NoCoverage"}
    m = next(m for m in mutants if m["id"] == "calc.ops.x_clamp__mutmut_3")
    assert m["location"] == {"start": {"line": 6, "column": 10}, "end": {"line": 6, "column": 14}}
    assert m["replacement"] == "<= lo"

    md = (tmp_path / "s.md").read_text()
    assert "Mutation score: 25.0%" in md and "`src/calc/ops.py`" in md


def test_html_escapes_script_breakers(tmp_path):
    src = tmp_path / "src"
    (src / "calc").mkdir(parents=True)
    for f in (PROJECT / "src" / "calc").iterdir():
        text = f.read_text()
        (src / "calc" / f.name).write_text(text.replace('"bad"', '"</script><b>bad"'))
    out = tmp_path / "index.html"
    assert main(["--mutants-dir", str(PROJECT / "mutants"), "--project-root", str(tmp_path), "-o", str(out), "-q"]) == 0
    html = out.read_text()
    assert html.count("</script>") == 2  # only the real closing tags
    assert "</script><b>bad" in embedded_data(html)["files"][0]["source"]


def test_break_under(tmp_path, capsys):
    assert run(tmp_path, "--no-html", "-q", "--break-under", "20") == 0
    assert run(tmp_path, "--no-html", "-q", "--break-under", "30") == 1
    assert "below --break-under" in capsys.readouterr().err


def test_results_mode_with_cicd_stats(tmp_path):
    out = tmp_path / "index.html"
    code = main([
        "--results", str(FIXTURES / "results.txt"),
        "--cicd-stats", str(FIXTURES / "cicd-stats.json"),
        "--project-root", str(FIXTURES / "srcroot"),
        "-o", str(out), "-q",
    ])
    assert code == 0
    data = embedded_data(out.read_text())
    assert data["sourceKind"] == "results"
    assert data["summary"]["total"] == 102
    assert len(data["files"]) == 2


def test_results_from_stdin(tmp_path, monkeypatch):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("    a.b.x_f__mutmut_1: survived\n"))
    out = tmp_path / "index.html"
    assert main(["--results", "-", "-o", str(out), "-q", "--project-root", str(tmp_path)]) == 0
    assert embedded_data(out.read_text())["summary"]["byStatus"] == {"survived": 1}


def test_missing_input_is_an_error(tmp_path, capsys):
    assert main(["--mutants-dir", str(tmp_path / "missing"), "--no-html"]) == 2
    assert "mutants directory not found" in capsys.readouterr().err


def test_bad_thresholds(tmp_path):
    assert run(tmp_path, "--threshold-low", "90", "--threshold-high", "50") == 2
