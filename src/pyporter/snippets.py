"""Build tree fragments from small, *pyporter-generated* source snippets.

Snippets are assembled from pyporter's own templates plus the text of nodes that were
already parsed from the input, so they are always parsed (never executed).
"""

from __future__ import annotations

from typing import List

from fissix import pygram, pytree
from fissix.pgen2 import driver

from .treeutil import Base

_driver = driver.Driver(pygram.python_grammar_no_print_statement, convert=pytree.convert)


def parse_expr(text: str) -> Base:
    """Parse a single expression and return its (detached) node."""
    tree = _driver.parse_string("(" + text + ")\n")
    stmt = tree.children[0]  # simple_stmt
    atom = stmt.children[0]  # the parenthesised atom
    inner = atom.children[1]
    inner.remove()
    inner.prefix = ""
    return inner


def parse_stmts(text: str) -> List[Base]:
    """Parse module-level statements and return the detached statement nodes."""
    if not text.endswith("\n"):
        text += "\n"
    tree = _driver.parse_string(text)
    out = []
    for child in list(tree.children):
        if child.type == 0 or str(child) == "":  # ENDMARKER
            continue
        child.remove()
        out.append(child)
    return out
