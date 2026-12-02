"""Collects review notes and turns them into ``# TODO(pyporter): ...`` comments."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from fissix.pgen2 import token
from fissix.pygram import python_symbols as syms

from .treeutil import Base, enclosing_stmt, first_leaf

TODO_TAG = "TODO(pyporter)"
_MAX_MSG = 240


@dataclass
class Todo:
    line: int  # 1-based line in the *input* file (0 if unknown)
    category: str
    message: str
    output_line: int = 0  # filled in after rendering

    def as_dict(self) -> dict:
        return {
            "line": self.line,
            "output_line": self.output_line,
            "category": self.category,
            "message": self.message,
        }


def _clean(msg: str) -> str:
    msg = " ".join(str(msg).split())  # strip newlines / control whitespace
    if len(msg) > _MAX_MSG:
        msg = msg[: _MAX_MSG - 3] + "..."
    return msg


@dataclass
class Annotator:
    """Records TODOs and (when ``comments`` is true) immediately writes them as comment lines
    into the prefix of the enclosing statement, so they survive later node replacements."""

    comments: bool = True
    todos: List[Todo] = field(default_factory=list)
    _seen: Dict[int, List[str]] = field(default_factory=dict)
    _keep: List[Base] = field(default_factory=list)

    def add(self, node: Base, category: str, message: str) -> None:
        message = _clean(message)
        try:
            line = node.get_lineno() or 0
        except Exception:  # pragma: no cover - defensive
            line = 0
        stmt = enclosing_stmt(node)
        text = f"[{category}] {message}"
        if stmt is not None:
            msgs = self._seen.setdefault(id(stmt), [])
            if text in msgs:
                return
            msgs.append(text)
            self._keep.append(stmt)  # keep id() stable
        self.todos.append(Todo(line, category, message))
        if stmt is None or not self.comments:
            return
        leaf = first_leaf(stmt)
        if leaf is None:
            return
        indent = statement_indent(stmt)
        leaf.prefix = leaf.prefix + f"# {TODO_TAG}: {text}\n{indent}"

    def locate_output_lines(self, output: str) -> None:
        """Map TODOs to the line numbers where their comments ended up in the output."""
        positions: Dict[str, List[int]] = {}
        for i, line in enumerate(output.splitlines(), start=1):
            idx = line.find(f"# {TODO_TAG}: ")
            if idx != -1:
                positions.setdefault(line[idx + len(TODO_TAG) + 4 :].strip(), []).append(i)
        used: Dict[str, int] = {}
        for t in self.todos:
            key = f"[{t.category}] {t.message}"
            lst = positions.get(key)
            if lst:
                i = used.get(key, 0)
                t.output_line = lst[min(i, len(lst) - 1)]
                used[key] = i + 1


def statement_indent(stmt: Base) -> str:
    """Indentation of a statement: the INDENT of its suite (or '' at module level)."""
    parent = stmt.parent
    while parent is not None:
        if parent.type == syms.file_input:
            return ""
        for c in parent.children:
            if c.type == token.INDENT:
                return "".join(ch for ch in c.value if ch in " \t")
        # single-line suites have no INDENT: fall back to the enclosing statement
        parent = parent.parent
    return ""


def first_todo_line(todos: List[Todo]) -> Optional[int]:
    return min((t.line for t in todos if t.line), default=None)
