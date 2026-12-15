from pathlib import Path

import pytest

from mutmut_dashboard.loader import (
    load_cicd_stats,
    load_mutants_dir,
    load_results_text,
    module_to_path,
    parse_key,
)

FIXTURES = Path(__file__).parent / "fixtures" / "mutmut3"
PROJECT = FIXTURES / "project"


@pytest.fixture(scope="module")
def report():
    return load_mutants_dir(PROJECT / "mutants", PROJECT)


def by_id(report, key):
    return next(m for m in report.mutants if m.id == key)


def test_parse_key_function_and_method():
    k = parse_key("calc.ops.x_add__mutmut_12")
    assert (k.module, k.mangled, k.number, k.function) == ("calc.ops", "x_add", 12, "add")
    k = parse_key("calc.ops.xǁAccountǁdeposit__mutmut_3")
    assert k.function == "Account.deposit"
    assert k.class_and_name == (["Account"], "deposit")
    assert parse_key("a.b.x__private__mutmut_1").function == "_private"


def test_loads_all_mutants_with_statuses(report):
    assert [f.path for f in report.files] == ["src/calc/ops.py"]
    c = report.counts
    assert c.total == 20
    assert c.by_status == {"killed": 5, "survived": 9, "no tests": 6}
    assert c.score == 25.0
    assert c.covered_score == pytest.approx(35.71, abs=0.01)
    assert report.warnings == []


def test_operator_mutant_has_span_replacement_and_diff(report):
    m = by_id(report, "calc.ops.x_clamp__mutmut_3")
    assert m.status == "survived"
    assert (m.original, m.replacement) == ("< lo", "<= lo")
    assert (m.span.start_line, m.span.start_col, m.span.end_line, m.span.end_col) == (6, 9, 6, 13)
    assert m.mutator == "EqualityOperator"
    assert "-    if x < lo:" in m.diff and "+    if x <= lo:" in m.diff
    assert "__mutmut" not in m.diff  # mangled names are replaced by the real name
    assert m.tests == ["tests/test_ops.py::test_clamp"]
    assert m.duration and m.duration > 0


@pytest.mark.parametrize(
    "key, original, replacement, mutator",
    [
        ("calc.ops.x_add__mutmut_1", "a + b", "a - b", "ArithmeticOperator"),
        ("calc.ops.x_clamp__mutmut_2", "10", "11", "NumberLiteral"),
        ("calc.ops.x_greet__mutmut_4", '"Hello, "', '"hello, "', "StringLiteral"),
        ("calc.ops.xǁAccountǁ__init____mutmut_2", "self.balance = balance", "self.balance = None", "NoneReplacement"),
        ("calc.ops.xǁAccountǁdeposit__mutmut_6", "self.balance += amount", "self.balance = amount", "AssignmentOperator"),
    ],
)
def test_replacements(report, key, original, replacement, mutator):
    m = by_id(report, key)
    assert (m.original, m.replacement, m.mutator) == (original, replacement, mutator)


def test_method_mutants_get_tests_and_function_name(report):
    m = by_id(report, "calc.ops.xǁAccountǁdeposit__mutmut_1")
    assert m.function == "Account.deposit"
    assert m.tests == ["tests/test_ops.py::test_acc"]


def test_missing_source_is_reported_but_still_loads(tmp_path):
    report = load_mutants_dir(PROJECT / "mutants", tmp_path)
    assert report.counts.total == 20
    assert any("original source" in w for w in report.warnings)
    m = next(m for m in report.mutants if m.id == "calc.ops.x_add__mutmut_1")
    # Without the source the change is still taken from the mutated copy.
    assert (m.original, m.replacement) == ("return a + b", "return a - b")


def test_missing_mutants_dir_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_mutants_dir(tmp_path / "nope", tmp_path)


def test_results_text():
    text = (FIXTURES / "results.txt").read_text(encoding="utf-8")
    report = load_results_text(text, source_root=FIXTURES / "srcroot")
    assert report.source_kind == "results"
    assert [f.path for f in report.files] == ["pkg/mod.py", "pkg/other.py"]
    assert report.counts.by_status == {"survived": 1, "killed": 1, "no tests": 1, "timeout": 1, "type check": 1}
    mod = report.files[0]
    assert mod.source is not None
    area = next(m for m in mod.mutants if m.function == "Shape.area")
    assert area.span.start_line == 6  # placed on the method's def line
    assert report.files[1].source is None


def test_cicd_stats():
    c = load_cicd_stats(FIXTURES / "cicd-stats.json")
    assert c.total == 102
    assert c.by_status == {"killed": 80, "survived": 15, "no tests": 5, "not checked": 2}
    assert c.score == pytest.approx(80.0)


def test_module_to_path(tmp_path):
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "__init__.py").write_text("")
    assert module_to_path("pkg", tmp_path) == "src/pkg/__init__.py"
    assert module_to_path("a.b", None) == "a/b.py"
