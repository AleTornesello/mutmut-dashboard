import pytest

from mutmut_dashboard.mutators import classify


@pytest.mark.parametrize(
    "original, replacement, expected",
    [
        ("a + b", "a - b", "ArithmeticOperator"),
        ("x < y", "x <= y", "EqualityOperator"),
        ("x == y", "x != y", "EqualityOperator"),
        ("x is None", "x is not None", "EqualityOperator"),
        ("a and b", "a or b", "LogicalOperator"),
        ("True", "False", "BooleanLiteral"),
        ("1", "2", "NumberLiteral"),
        ("'a'", "'XXaXX'", "StringLiteral"),
        ("x += 1", "x -= 1", "AssignmentOperator"),
        ("x += 1", "x = 1", "AssignmentOperator"),
        ("foo(a)", "foo(None)", "NoneReplacement"),
        ("break", "return", "KeywordReplacement"),
        ("not x", "x", "UnaryOperator"),
        ("foo(a, b)", "foo(b)", "ArgumentChange"),
        (None, None, "unknown"),
    ],
)
def test_classify(original, replacement, expected):
    assert classify(original, replacement) == expected
