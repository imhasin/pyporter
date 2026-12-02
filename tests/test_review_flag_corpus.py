"""
Table-driven check of pyporter's review TODOs against the labelled corpus in
bench/corpus/v1/review_flags.jsonl (22 hazardous + 27 safe snippets).

Each row asserts the exact set of TODO categories, so both a missed hazard
and a spurious TODO on safe code fail. Known gaps are xfail(strict=True):
the day one is fixed, the test starts passing and forces the label here to
be updated along with the README benchmark numbers.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pyporter import PortOptions, port_source

CORPUS = Path(__file__).resolve().parent.parent / "bench" / "corpus" / "v1" / "review_flags.jsonl"
ALIASES = {"map": "iterators"}  # lib2to3's fixer name for the same hazard

KNOWN_GAPS = {
    "http-body-split": "bytes inference doesn't follow urlopen().read() into str-method calls with str args",
    "high-bytes-literal-text": "high-byte escapes are only flagged when the literal meets a text sink",
    "dunder-div": "operands are instances of a class defining __div__; flagged conservatively",
}

CASES = [json.loads(line) for line in CORPUS.read_text(encoding="utf-8").splitlines() if line.strip()]


def _params():
    for c in CASES:
        marks = [pytest.mark.xfail(reason=KNOWN_GAPS[c["id"]], strict=True)] if c["id"] in KNOWN_GAPS else []
        yield pytest.param(c, id=c["id"], marks=marks)


@pytest.mark.parametrize("case", list(_params()))
def test_todo_categories_match_label(case):
    result = port_source(case["source"], case["id"] + ".py")
    assert not result.errors, result.errors
    got = {ALIASES.get(t.category, t.category) for t in result.todos}
    assert got == set(case["expect"]), case["note"]


@pytest.mark.parametrize("case", [c for c in CASES if c["id"].startswith("div-") and c["expect"]], ids=lambda c: c["id"])
def test_safe_mode_resolves_division_without_todo(case):
    result = port_source(case["source"], case["id"] + ".py", PortOptions(division="safe"))
    assert "division" not in {t.category for t in result.todos}
    assert "_py2_div" in result.output


def test_corpus_shape():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)), "duplicate ids"
    pos = sum(1 for c in CASES if c["expect"])
    assert pos >= 20 and len(CASES) - pos >= 20
    assert set(KNOWN_GAPS) <= set(ids)
