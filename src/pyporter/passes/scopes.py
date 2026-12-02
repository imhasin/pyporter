"""Flow-insensitive name-binding index used by the type-inference passes.

For every scope (module, function, class, lambda) it records, per name, *how* the name is
bound: ``("assign", value_node)``, ``("aug", op, value_node)``, ``("for", iter_node)``,
``("with", context_expr_node)`` or ``("unknown", None)`` for anything else (parameters,
imports, tuple unpacking, except targets, ...). Unknown bindings make inference give up,
which is what keeps the passes conservative.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

from fissix.pgen2 import token
from fissix.pygram import python_symbols as syms

from ..treeutil import Base, SCOPE_TYPES, name_is_binding, walk

Binding = Tuple

_TARGET_CONTAINERS = (
    syms.atom,
    syms.testlist_star_expr,
    syms.exprlist,
    syms.testlist_gexp,
    syms.listmaker,
    syms.star_expr,
    syms.testlist,
)

AUG_OPS = {
    "+=", "-=", "*=", "/=", "//=", "%=", "**=", ">>=", "<<=", "&=", "^=", "|=",
}


class ScopeIndex:
    def __init__(self, tree: Base) -> None:
        self.tree = tree
        self.bindings: Dict[int, Dict[str, List[Binding]]] = {}
        self.globals: Dict[int, Set[str]] = {}
        self.scope_nodes: Dict[int, Base] = {}
        self._build()

    # -- construction -------------------------------------------------------------
    def scope_of(self, node: Base) -> Base:
        n = node.parent
        while n is not None:
            if n.type in SCOPE_TYPES:
                # the def/class *name* and decorators live in the enclosing scope
                if n.type in (syms.funcdef, syms.classdef) and _in_header(node, n):
                    n = n.parent
                    continue
                if n.type == syms.funcdef and _in_defaults(node, n):
                    n = n.parent
                    continue
                return n
            if n.parent is None:
                return n
            n = n.parent
        return node

    def _add(self, scope: Base, name: str, binding: Binding) -> None:
        self.scope_nodes[id(scope)] = scope
        self.bindings.setdefault(id(scope), {}).setdefault(name, []).append(binding)

    def _build(self) -> None:
        self.scope_nodes[id(self.tree)] = self.tree
        for n in walk(self.tree):
            if n.type == syms.global_stmt:
                scope = self.scope_of(n)
                names = {c.value for c in n.children[1:] if c.type == token.NAME}
                self.globals.setdefault(id(scope), set()).update(names)
        for n in walk(self.tree):
            if n.type != token.NAME:
                continue
            binding = self._classify(n)
            if binding is None:
                continue
            scope = self.scope_of(n)
            if scope is not self.tree and n.value in self.globals.get(id(scope), ()):
                scope = self.tree
            self._add(scope, n.value, binding)

    def _classify(self, n: Base) -> Optional[Binding]:
        p = n.parent
        if p is None:
            return None
        # simple `name = value` / `a = name = value`
        if p.type == syms.expr_stmt:
            ch = p.children
            idx = ch.index(n)
            if idx + 1 < len(ch) and ch[idx + 1].type == token.EQUAL:
                return ("assign", ch[-1])
            if idx == 0 and len(ch) == 3 and getattr(ch[1], "value", None) in AUG_OPS:
                return ("aug", ch[1].value, ch[2])
            if idx + 1 < len(ch) and ch[idx + 1].type == syms.annassign:
                return ("unknown", None)
            return None
        if p.type == syms.for_stmt and len(p.children) > 3 and p.children[1] is n:
            return ("for", p.children[3])
        if p.type in (syms.with_item,) and p.children[-1] is n and len(p.children) == 3:
            return ("with", p.children[0])
        if p.type == syms.with_stmt:
            idx = p.children.index(n)
            if idx >= 2 and getattr(p.children[idx - 1], "value", None) == "as":
                return ("with", p.children[idx - 2])
        if _in_store_container(n):
            return ("unknown", None)
        if name_is_binding(n):
            return ("unknown", None)
        if p.type == syms.except_clause:
            idx = p.children.index(n)
            if idx >= 2 and (
                p.children[idx - 1].type == token.COMMA or getattr(p.children[idx - 1], "value", None) == "as"
            ):
                return ("unknown", None)
        return None

    # -- queries ------------------------------------------------------------------
    def resolve(self, name_leaf: Base) -> List[Binding]:
        """All bindings that a *load* of ``name_leaf`` may observe (flow-insensitive)."""
        name = name_leaf.value
        scope = self.scope_of(name_leaf)
        first = True
        while True:
            if first or scope.type != syms.classdef:  # class scopes are skipped for nested lookups
                if scope is not self.tree and name in self.globals.get(id(scope), ()):
                    scope = self.tree
                found = self.bindings.get(id(scope), {}).get(name)
                if found:
                    return found
            first = False
            if scope is self.tree or scope.parent is None:
                return []
            scope = self.scope_of(scope)


def _in_header(node: Base, defnode: Base) -> bool:
    """True if ``node`` is the def/class name (not part of the body/params)."""
    return len(defnode.children) > 1 and defnode.children[1] is node


def _in_defaults(node: Base, funcdef: Base) -> bool:
    """Default values in a def's parameter list are evaluated in the enclosing scope."""
    params = funcdef.children[2] if len(funcdef.children) > 2 else None
    if params is None:
        return False
    n = node
    while n is not None and n is not params:
        if n.prev_sibling is not None and n.prev_sibling.type == token.EQUAL and n.parent is not None and n.parent.type in (syms.typedargslist, syms.parameters):
            return True
        n = n.parent
    return False


def _in_store_container(n: Base) -> bool:
    """NAME inside a tuple/list target of an assignment or for loop."""
    child = n
    p = n.parent
    moved = False
    while p is not None and p.type in _TARGET_CONTAINERS:
        child, p = p, p.parent
        moved = True
    if not moved or p is None:
        return False
    if p.type == syms.expr_stmt:
        idx = p.children.index(child)
        return idx + 1 < len(p.children) and p.children[idx + 1].type == token.EQUAL
    if p.type in (syms.for_stmt, syms.comp_for):
        return len(p.children) > 1 and p.children[1] is child
    return False
