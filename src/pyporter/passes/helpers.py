"""Insert small runtime helpers (only when a rewrite needed one)."""

from __future__ import annotations

from typing import Set

from fissix.pgen2 import token
from fissix.pygram import python_symbols as syms

from ..snippets import parse_stmts
from ..treeutil import Base, code_text
from .division import HELPER_NAME as DIV_HELPER, HELPER_SOURCE as DIV_SOURCE
from .semantics import CMP_HELPER, CMP_HELPER_SOURCE, ROUND_HELPER, ROUND_HELPER_SOURCE

SOURCES = {DIV_HELPER: DIV_SOURCE, CMP_HELPER: CMP_HELPER_SOURCE, ROUND_HELPER: ROUND_HELPER_SOURCE}


def _is_docstring(stmt: Base) -> bool:
    return stmt.type == syms.simple_stmt and stmt.children[0].type == token.STRING


def _is_import(stmt: Base) -> bool:
    return stmt.type == syms.simple_stmt and stmt.children[0].type in (syms.import_name, syms.import_from)


def insert_helpers(tree: Base, names: Set[str]) -> None:
    if not names:
        return
    children = tree.children
    idx = 0
    if idx < len(children) and _is_docstring(children[idx]):
        idx += 1
    while idx < len(children) and _is_import(children[idx]):
        idx += 1
    source = "\n\n".join(SOURCES[n] for n in sorted(names))
    stmts = parse_stmts(source)
    if idx < len(children):
        # blank lines belong to the next statement's prefix; keep the original prefix after us
        nxt = children[idx]
        if idx == 0:
            # keep a shebang / coding cookie / header comments at the very top
            stmts[0].prefix = nxt.prefix.rstrip(" \t")
            nxt.prefix = "\n\n"
        else:
            stmts[0].prefix = "\n\n"
            nxt.prefix = "\n\n" + nxt.prefix.lstrip("\n")
    for offset, st in enumerate(stmts):
        tree.insert_child(idx + offset, st)


def _import_bindings(stmt: Base) -> Set[str]:
    names: Set[str] = set()
    if stmt.type != syms.simple_stmt:
        return names
    small = stmt.children[0]
    if small.type == syms.import_name:
        text = code_text(small)[len("import"):]
        for part in text.split(","):
            part = part.strip()
            if " as " in part:
                names.add(part.split(" as ", 1)[1].strip())
            elif part:
                names.add(part.split(".")[0].strip())
    elif small.type == syms.import_from:
        text = code_text(small)
        if " import " not in text:
            return names
        mod, imported = text.split(" import ", 1)
        if mod.strip() == "from __future__":
            return set()
        imported = imported.strip().strip("()")
        if imported.strip() == "*":
            return set()
        for part in imported.split(","):
            part = part.strip()
            if not part:
                continue
            names.add(part.split(" as ", 1)[1].strip() if " as " in part else part)
    return names


def _loads(stmt: Base) -> Set[str]:
    """NAME values loaded by a top-level statement when it runs (function bodies skipped)."""
    out: Set[str] = set()
    stack = [stmt]
    while stack:
        n = stack.pop()
        if n.type == syms.funcdef:
            continue
        if n.type == syms.decorated:
            stack.extend(c for c in n.children if c.type != syms.funcdef)
            continue
        if n.type in (syms.import_name, syms.import_from):
            continue
        if n.type == token.NAME:
            prev = n.prev_sibling
            if prev is not None and prev.type == token.DOT:
                continue
            out.add(n.value)
            continue
        stack.extend(n.children)
    return out


def hoist_imports(tree: Base) -> int:
    """Move module-level imports above the first top-level statement that uses them.

    lib2to3's ``touch_import`` appends new imports after the *last* existing import, which
    can be below code that already needs it (``import os`` in the middle of a script).
    Single linear pass over the top-level statements."""
    seen_loads: Set[str] = set()
    targets = []
    for st in list(tree.children):
        binds = _import_bindings(st)
        if binds and binds & seen_loads:
            targets.append(st)
            continue
        seen_loads |= _loads(st)
    if not targets:
        return 0
    children = tree.children
    idx = 0
    if idx < len(children) and _is_docstring(children[idx]):
        idx += 1
    while idx < len(children) and children[idx].type == syms.simple_stmt and code_text(children[idx]).startswith("from __future__"):
        idx += 1
    for st in targets:
        st.remove()
    for offset, st in enumerate(targets):
        if idx + offset == 0 and tree.children:
            first = tree.children[0]
            st.prefix = first.prefix
            first.prefix = ""
        else:
            st.prefix = ""
        tree.insert_child(idx + offset, st)
    return len(targets)


def tidy_tuple_params(tree: Base) -> int:
    """lib2to3 names unpacked tuple parameters ``xxx_todo_changeme``; derive a readable name
    from the unpacked names instead (``def f((w, h))`` -> ``def f(w_h)``)."""
    all_names = {n.value for n in _walk(tree) if n.type == token.NAME}
    mapping = {}
    for n in _walk(tree):
        # lib2to3 builds this assignment as an odd node type; match on shape only
        if len(n.children) != 3 or n.children[1].type != token.EQUAL:
            continue
        rhs = n.children[2]
        if rhs.type != token.NAME or not rhs.value.startswith("xxx_todo_changeme") or rhs.value in mapping:
            continue
        names = [x.value for x in _walk(n.children[0]) if x.type == token.NAME]
        if not names:
            continue
        base = "_".join(names)
        if len(base) > 40:
            base = names[0] + "_etc"
        candidate = base
        k = 2
        while candidate in all_names:
            candidate = f"{base}{k}"
            k += 1
        all_names.add(candidate)
        mapping[rhs.value] = candidate
    if not mapping:
        return 0
    for n in _walk(tree):
        if n.type == token.NAME and n.value in mapping:
            n.value = mapping[n.value]
            n.changed()
    return len(mapping)


def _walk(node: Base):
    stack = [node]
    while stack:
        x = stack.pop()
        yield x
        stack.extend(reversed(x.children))


def dedupe_imports(tree: Base) -> int:
    """Drop a top-level ``import a, b`` when every module in it was already imported by an
    earlier top-level ``import`` (lib2to3 emits duplicates for urllib + urllib2)."""
    seen: Set[str] = set()
    removed = 0
    for st in list(tree.children):
        if st.type != syms.simple_stmt or len(st.children) != 2 or st.children[0].type != syms.import_name:
            continue
        text = code_text(st.children[0])[len("import"):]
        mods = [m.strip() for m in text.split(",")]
        if any(" as " in m or not m for m in mods):
            continue
        if all(m in seen for m in mods):
            nxt = st.next_sibling
            if nxt is not None:
                nxt.prefix = st.prefix + nxt.prefix
            st.remove()
            removed += 1
            continue
        seen.update(mods)
    return removed
