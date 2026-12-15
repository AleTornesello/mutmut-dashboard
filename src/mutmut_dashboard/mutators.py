"""Infer a Stryker-like mutator name from the original and mutated code.

mutmut does not record which operator produced a mutant, so this is a
heuristic: both fragments are split into Python-ish tokens and the tokens
that differ decide the category.
"""

from __future__ import annotations

import re

_TOKEN = re.compile(
    r"""[rRbBuUfF]{0,2}(?:"(?:[^"\\]|\\.)*"?|'(?:[^'\\]|\\.)*'?)"""  # strings
    r"""|\d[\w.]*"""  # numbers
    r"""|[A-Za-z_]\w*"""  # names and keywords
    r"""|\*\*=?|//=?|<<=?|>>=?|->|:="""  # multi-char operators
    r"""|[-+*/%&|^@<>=!]=|\S"""
)
_ARITH = {"+", "-", "*", "/", "//", "%", "**", "<<", ">>", "&", "|", "^", "@", "~"}
_AUG = {op + "=" for op in _ARITH}
_COMPARE = {"<", "<=", ">", ">=", "==", "!=", "is", "in"}
_LOGICAL = {"and", "or"}
_KEYWORDS = {"break", "continue", "return", "pass", "yield"}
_NUMBER = re.compile(r"^\d[\w.]*$")
_STRING = re.compile(r"""^[rRbBuUfF]{0,2}["']""")


def tokens(text: str | None) -> list[str]:
    return _TOKEN.findall(text or "")


def token_diff(original: str | None, replacement: str | None) -> tuple[list[str], list[str]]:
    a, b = tokens(original), tokens(replacement)
    p = 0
    while p < min(len(a), len(b)) and a[p] == b[p]:
        p += 1
    s = 0
    while s < min(len(a), len(b)) - p and a[-1 - s] == b[-1 - s]:
        s += 1
    return a[p : len(a) - s], b[p : len(b) - s]


def classify(original: str | None, replacement: str | None) -> str:
    if original is None and replacement is None:
        return "unknown"
    o, r = token_diff(original, replacement)
    both = set(o) | set(r)
    if not o and not r:
        return "Other"
    if r == ["None"]:
        return "NoneReplacement"
    if both & _AUG or (o == ["="] or r == ["="]) and both <= _AUG | {"="}:
        return "AssignmentOperator"
    if both <= _COMPARE | {"not"} and both & _COMPARE:
        return "EqualityOperator"
    if both <= _LOGICAL:
        return "LogicalOperator"
    if both <= _ARITH:
        return "ArithmeticOperator"
    if both <= {"True", "False"}:
        return "BooleanLiteral"
    if both == {"not"}:
        # "is" -> "is not" / "in" -> "not in" are comparison changes.
        context = set(tokens(original)) | set(tokens(replacement))
        return "EqualityOperator" if context & {"is", "in"} else "UnaryOperator"
    if both <= _KEYWORDS:
        return "KeywordReplacement"
    if o and r and all(_NUMBER.match(t) or t == "-" for t in o + r):
        return "NumberLiteral"
    if any(_STRING.match(t) for t in o + r):
        return "StringLiteral"
    if "lambda" in both:
        return "LambdaReplacement"
    if "," in both:
        return "ArgumentChange"
    if not r:
        return "Removal"
    if "(" in (original or "") and len(o) != len(r):
        return "ArgumentChange"
    if len(o) == 1 and len(r) == 1 and o[0].isidentifier() and r[0].isidentifier():
        return "NameReplacement"
    return "Other"
