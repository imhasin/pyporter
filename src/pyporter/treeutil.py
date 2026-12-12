"""Small helpers for walking and building fissix (lib2to3) concrete syntax trees.

Everything here is purely structural: no code from the tree is ever executed.
"""

from __future__ import annotations

from typing import Iterator, List, Optional, Tuple

from fissix import pytree
from fissix.pgen2 import token
from fissix.pygram import python_symbols as syms

Node = pytree.Node
Leaf = pytree.Leaf
Base = pytree.Base

STMT_PARENTS = (syms.file_input, syms.suite)
SCOPE_TYPES = (syms.funcdef, syms.classdef, syms.lambdef)


def walk(node: Base) -> Iterator[Base]:
    """Iterative pre-order walk (no recursion, so deep trees cannot blow the stack)."""
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        if n.children:
            stack.extend(reversed(n.children))


def leaves(node: Base) -> Iterator[Leaf]:
    for n in walk(node):
        if not n.children and isinstance(n, Leaf):
            yield n


def first_leaf(node: Base) -> Optional[Leaf]:
    while node.children:
        node = node.children[0]
    return node if isinstance(node, Leaf) else None


def root_of(node: Base) -> Base:
    while node.parent is not None:
        node = node.parent
    return node


def enclosing_stmt(node: Base) -> Optional[Base]:
    """Return the statement node (child of a suite / file_input) that contains ``node``."""
    n = node
    while n.parent is not None and n.parent.type not in STMT_PARENTS:
        n = n.parent
    if n.parent is None:
        return None
    return n


def enclosing_scope(node: Base) -> Base:
    """Nearest enclosing funcdef/classdef/lambdef, or the module root."""
    n = node.parent
    while n is not None:
        if n.type in SCOPE_TYPES:
            return n
        if n.parent is None:
            return n
        n = n.parent
    return node


def enclosing_funcdef(node: Base) -> Optional[Base]:
    n = node.parent
    while n is not None:
        if n.type == syms.funcdef:
            return n
        n = n.parent
    return None


def code_text(node: Base) -> str:
    """Source text of a node without its prefix (leading comments/whitespace)."""
    return str(node)[len(node.prefix):].strip()


def snippet(node: Base, limit: int = 60) -> str:
    """Single-line, length-capped source text of a node for use in comments."""
    text = " ".join(code_text(node).split())
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text


def is_name(node: Base, value: Optional[str] = None) -> bool:
    return node.type == token.NAME and (value is None or node.value == value)


def call_args(trailer: Base) -> List[Base]:
    """Argument nodes of a '(' ... ')' trailer (commas stripped)."""
    if len(trailer.children) < 3:
        return []
    inner = trailer.children[1]
    if inner.type == syms.arglist:
        return [c for c in inner.children if c.type != token.COMMA]
    return [inner]


def is_call_trailer(node: Base) -> bool:
    return (
        node.type == syms.trailer
        and len(node.children) >= 2
        and node.children[0].type == token.LPAR
    )


def is_attr_trailer(node: Base) -> bool:
    return (
        node.type == syms.trailer
        and len(node.children) == 2
        and node.children[0].type == token.DOT
        and node.children[1].type == token.NAME
    )


def iter_calls(tree: Base) -> Iterator[Tuple[Base, str, int]]:
    """Yield (power_node, dotted_func_name, call_trailer_index) for calls whose callee is a
    plain dotted name, e.g. ``foo(...)``, ``os.path.join(...)``, ``x.sort(...)``.

    Only the *first* call of a trailer chain is reported with its full dotted name;
    later calls in the chain (``a.b().c()``) are reported with a leading ``()``.
    """
    for node in list(walk(tree)):
        if node.type != syms.power or not node.children:
            continue
        base = node.children[0]
        if base.type != token.NAME:
            continue
        parts = [base.value]
        dotted = True
        for i, tr in enumerate(node.children[1:], start=1):
            if is_attr_trailer(tr):
                parts.append(tr.children[1].value)
            elif is_call_trailer(tr):
                prefix = ".".join(parts) if dotted else "()." + ".".join(parts)
                yield node, prefix, i
                dotted = False
                parts = []
            else:
                dotted = False
                parts = []


def kwarg_name(arg: Base) -> Optional[str]:
    if arg.type == syms.argument and len(arg.children) == 3 and arg.children[1].type == token.EQUAL:
        first = arg.children[0]
        if first.type == token.NAME:
            return first.value
    return None


def is_star_arg(arg: Base) -> bool:
    if arg.type == syms.argument and arg.children and arg.children[0].type in (token.STAR, token.DOUBLESTAR):
        return True
    return arg.type in (syms.star_expr,) or (arg.children and arg.children[0].type in (token.STAR, token.DOUBLESTAR))


def string_leaf_prefix(value: str) -> str:
    """Return the lowercase string prefix of a STRING token value (e.g. 'ur', 'b', '')."""
    i = 0
    while i < len(value) and value[i] not in "'\"":
        i += 1
    return value[:i].lower()


def is_simple_operand(node: Base) -> bool:
    """True for nodes that are safe to evaluate twice (names, dotted names, literals)."""
    if node.type in (token.NAME, token.NUMBER, token.STRING):
        return True
    if node.type == syms.power:
        return node.children[0].type == token.NAME and all(is_attr_trailer(t) for t in node.children[1:])
    return False


def name_is_binding(n: Base) -> bool:
    """True if the NAME leaf ``n`` is a binding occurrence (assignment target, def/class
    name, import alias, parameter, loop target)."""
    p = n.parent
    if p is None:
        return False
    if p.type in (syms.funcdef, syms.classdef) and len(p.children) > 1 and p.children[1] is n:
        return True
    if p.type in (syms.expr_stmt, syms.annassign) and n.next_sibling is not None and n.next_sibling.type in (token.EQUAL, token.COLON):
        return True
    if p.type == syms.import_as_names:
        return True
    if p.type in (syms.import_as_name, syms.dotted_as_name) and n is p.children[-1]:
        return True
    if p.type == syms.import_from and n.prev_sibling is not None and getattr(n.prev_sibling, "value", None) == "import":
        return True
    if p.type == syms.import_name or (p.type == syms.dotted_as_names):
        return True
    if p.type == syms.dotted_name and p.children[0] is n and p.parent is not None and p.parent.type in (syms.import_name, syms.dotted_as_names):
        return True
    if p.type in (syms.parameters, syms.typedargslist, syms.varargslist, syms.tname, syms.tfpdef, syms.vfpdef, syms.tfplist, syms.vfplist):
        return n.prev_sibling is None or n.prev_sibling.type != token.EQUAL
    if p.type == syms.with_item or p.type == syms.with_var:
        return n is p.children[-1]
    if _is_for_target(n):
        return True
    return False


def module_binds_name(tree: Base, name: str) -> bool:
    """Conservative check: is ``name`` defined/assigned/imported/a parameter anywhere in the file?"""
    for n in walk(tree):
        if n.type == token.NAME and n.value == name and name_is_binding(n):
            return True
    return False


def _is_for_target(n: Base) -> bool:
    p = n
    while p.parent is not None and p.parent.type in (syms.exprlist, syms.testlist_gexp, syms.atom):
        p = p.parent
    parent = p.parent
    if parent is None or parent.type not in (syms.for_stmt, syms.comp_for):
        return False
    return len(parent.children) > 1 and parent.children[1] is p


def touch_import_safe(package: Optional[str], name: str, node: Base) -> None:
    from fissix.fixer_util import touch_import

    touch_import(package, name, node)
