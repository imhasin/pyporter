"""Classic-division pass (runs on the Python 2 tree).

In Python 2 (without ``from __future__ import division``) ``a / b`` floor-divides when both
operands are integers and true-divides otherwise. Python 3 always true-divides. The pass
infers operand types statically:

* both provably int  -> rewrite ``/`` to ``//`` (and ``/=`` to ``//=``)
* either provably float/complex -> leave ``/`` alone (same result in both versions)
* otherwise -> ``auto`` mode: keep ``/`` and add a review TODO;
               ``safe`` mode: rewrite to ``_py2_div(a, b)``, a helper that reproduces
               Python 2 semantics at runtime.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

from fissix import pytree
from fissix.pgen2 import token
from fissix.pygram import python_symbols as syms

from ..annotate import Annotator
from ..treeutil import Base, code_text, is_attr_trailer, is_call_trailer, snippet, walk
from .scopes import ScopeIndex

INT, FLOAT, COMPLEX, STR, UNKNOWN = "int", "float", "complex", "str", "unknown"

INT_FUNCS = {
    "int", "long", "len", "ord", "hash", "id", "abs_int",
    "math.factorial", "math.trunc", "struct.calcsize", "os.getpid", "os.getppid",
    "random.randint", "random.randrange", "random.getrandbits", "operator.index",
    "sys.getsizeof", "sys.getrefcount", "bisect.bisect", "bisect.bisect_left", "bisect.bisect_right",
}
FLOAT_FUNCS = {
    "float", "round",  # Python 2 round() always returns float
    "time.time", "time.clock", "time.mktime", "random.random", "random.uniform",
    "random.gauss", "random.normalvariate", "random.expovariate", "random.betavariate",
    "math.fsum", "timeit.default_timer",
}
FLOAT_ATTRS = {"math.pi", "math.e", "math.tau", "math.inf", "math.nan", "sys.float_info.epsilon"}
INT_ATTRS = {"sys.maxint", "sys.maxsize", "sys.maxunicode"}
INT_METHODS = {"count", "index", "find", "rfind", "rindex", "bit_length", "fileno", "tell"}
INT_PRESERVING_OPS = {"+", "-", "*", "%", "//", "/", "<<", ">>", "&", "|", "^"}
MAX_DEPTH = 40

HELPER_NAME = "_py2_div"
HELPER_SOURCE = '''def _py2_div(a, b):
    """Python 2 classic division: floor for two ints, true division otherwise (added by pyporter)."""
    if isinstance(a, int) and isinstance(b, int):
        return a // b
    return a / b
'''


def number_type(value: str) -> str:
    v = value.lower()
    if v.endswith("l"):
        return INT
    if v.startswith(("0x", "0o", "0b")):
        return INT
    if v.endswith("j"):
        return COMPLEX
    if "." in v or "e" in v:
        return FLOAT
    return INT


def _join(types: List[str]) -> str:
    s = set(types)
    if len(s) == 1:
        return s.pop()
    return UNKNOWN


def _combine(a: str, op: str, b: str) -> str:
    if op == "%":
        if a == STR:
            return STR
        if a in (INT, FLOAT) and b in (INT, FLOAT):
            return FLOAT if FLOAT in (a, b) else INT
        return UNKNOWN
    if op in ("+", "-", "*", "/", "//", "**"):
        if COMPLEX in (a, b) and op != "//":
            return COMPLEX
        if FLOAT in (a, b) and STR not in (a, b):
            # float contagion: int|float|unknown-numeric op float -> float
            return FLOAT
    if op == "*" and STR in (a, b) and INT in (a, b):
        return STR
    if op == "+" and a == STR and b == STR:
        return STR
    if a == INT and b == INT and op in INT_PRESERVING_OPS:
        return INT
    return UNKNOWN


def dotted_name(node: Base, upto: int) -> Optional[str]:
    """Dotted name made of power children[0:upto] if they are NAME + '.NAME' trailers."""
    ch = node.children
    if ch[0].type != token.NAME:
        return None
    parts = [ch[0].value]
    for t in ch[1:upto]:
        if not is_attr_trailer(t):
            return None
        parts.append(t.children[1].value)
    return ".".join(parts)


class Inferencer:
    def __init__(self, index: ScopeIndex) -> None:
        self.index = index
        self._visiting: Set[int] = set()
        self._cache: Dict[int, str] = {}

    def infer(self, node: Base, depth: int = 0) -> str:
        if depth > MAX_DEPTH:
            return UNKNOWN
        t = node.type
        if t == token.NUMBER:
            return number_type(node.value)
        if t == token.STRING:
            return STR
        if t == token.NAME:
            if node.value in ("True", "False"):
                return INT
            return self.infer_name(node, depth)
        if t == syms.atom:
            ch = node.children
            if len(ch) == 3 and ch[0].type == token.LPAR:
                return self.infer(ch[1], depth + 1)
            if all(c.type == token.STRING for c in ch):
                return STR
            return UNKNOWN
        if t == syms.factor:
            inner = self.infer(node.children[1], depth + 1)
            return inner if inner in (INT, FLOAT, COMPLEX) else UNKNOWN
        if t in (syms.arith_expr, syms.term, syms.shift_expr, syms.and_expr, syms.xor_expr, syms.expr):
            ch = node.children
            cur = self.infer(ch[0], depth + 1)
            for i in range(1, len(ch) - 1, 2):
                cur = _combine(cur, ch[i].value, self.infer(ch[i + 1], depth + 1))
            return cur
        if t == syms.power:
            return self.infer_power(node, depth)
        if t == syms.test and len(node.children) == 5:  # x if c else y
            return _join([self.infer(node.children[0], depth + 1), self.infer(node.children[4], depth + 1)])
        return UNKNOWN

    def infer_power(self, node: Base, depth: int) -> str:
        ch = node.children
        if any(c.type == token.DOUBLESTAR for c in ch):
            idx = next(i for i, c in enumerate(ch) if c.type == token.DOUBLESTAR)
            base = pytree.Node(syms.power, [c.clone() for c in ch[:idx]]) if idx > 1 else ch[0]
            bt = self.infer(base, depth + 1)
            exp = ch[idx + 1]
            et = self.infer(exp, depth + 1)
            if FLOAT in (bt, et):
                return FLOAT
            if bt == INT and exp.type == token.NUMBER and et == INT:
                return INT
            return UNKNOWN
        # NAME(...)  /  mod.attr(...)  /  obj.method(...)  /  mod.ATTR
        last = ch[-1]
        if is_call_trailer(last):
            name = dotted_name(node, len(ch) - 1)
            if name is not None:
                if name in INT_FUNCS:
                    return INT
                if name in FLOAT_FUNCS or (name.startswith("math.") and name not in INT_FUNCS):
                    return FLOAT
                if name == "abs":
                    from ..treeutil import call_args

                    args = call_args(last)
                    if len(args) == 1:
                        at = self.infer(args[0], depth + 1)
                        return at if at in (INT, FLOAT) else UNKNOWN
            if len(ch) >= 3 and is_attr_trailer(ch[-2]) and ch[-2].children[1].value in INT_METHODS:
                return INT
            return UNKNOWN
        name = dotted_name(node, len(ch))
        if name in FLOAT_ATTRS:
            return FLOAT
        if name in INT_ATTRS:
            return INT
        return UNKNOWN

    def infer_name(self, leaf: Base, depth: int) -> str:
        bindings = self.index.resolve(leaf)
        if not bindings:
            return UNKNOWN
        bkey = id(bindings)
        key = bkey  # flow-insensitive: the answer depends only on the binding set
        if key in self._cache:
            return self._cache[key]
        if bkey in self._visiting:
            return UNKNOWN
        self._visiting.add(bkey)
        try:
            types: List[str] = []
            for b in bindings:
                kind = b[0]
                if kind == "assign":
                    types.append(self.infer(b[1], depth + 1))
                elif kind == "aug":
                    vt = self.infer(b[2], depth + 1)
                    op = b[1][:-1]
                    if vt == FLOAT or vt == COMPLEX:
                        types.append(vt)
                    elif vt == INT and op in INT_PRESERVING_OPS:
                        continue  # int op= int keeps the existing type
                    else:
                        types.append(UNKNOWN)
                elif kind == "for":
                    it = b[1]
                    if it.type == syms.power and it.children[0].type == token.NAME and it.children[0].value in ("range", "xrange") and len(it.children) == 2:
                        types.append(INT)
                    else:
                        types.append(UNKNOWN)
                else:
                    types.append(UNKNOWN)
                if types and types[-1] == UNKNOWN:
                    break
            result = _join(types) if types else UNKNOWN
        finally:
            self._visiting.discard(bkey)
        self._cache[key] = result
        return result


def _parse_expr(text: str) -> Base:
    from ..snippets import parse_expr

    return parse_expr(text)


def run(tree: Base, ann: Annotator, future: frozenset, mode: str, stats: dict, helpers: Set[str]) -> None:
    if "division" in future:
        return
    index = ScopeIndex(tree)
    inf = Inferencer(index)

    terms = [n for n in walk(tree) if n.type == syms.term and any(c.type == token.SLASH for c in n.children)]
    augs = [
        n for n in walk(tree)
        if n.type == syms.expr_stmt and len(n.children) == 3 and n.children[1].type == token.SLASHEQUAL
    ]
    # Decide first (on the untouched tree), then rewrite deepest-first.
    for term in reversed(terms):
        _handle_term(term, inf, ann, mode, stats, helpers)
    for stmt in augs:
        _handle_aug(stmt, inf, ann, mode, stats, helpers)


def _handle_term(term: Base, inf: Inferencer, ann: Annotator, mode: str, stats: dict, helpers: Set[str]) -> None:
    ch = term.children
    cur = inf.infer(ch[0])
    plan: List[Tuple[int, str]] = []  # (op index, action)
    for i in range(1, len(ch) - 1, 2):
        op = ch[i]
        rt = inf.infer(ch[i + 1])
        if op.type == token.SLASH:
            if cur in (FLOAT, COMPLEX) or rt in (FLOAT, COMPLEX):
                plan.append((i, "keep"))
                cur = FLOAT if COMPLEX not in (cur, rt) else COMPLEX
            elif cur == INT and rt == INT:
                plan.append((i, "floor"))
                cur = INT
            else:
                plan.append((i, "unknown"))
                cur = UNKNOWN
        else:
            cur = _combine(cur, op.value, rt)

    if not plan:
        return
    for i, action in plan:
        if action == "floor":
            op = ch[i]
            op.replace(pytree.Leaf(token.DOUBLESLASH, "//", prefix=op.prefix))
            stats["division-floor"] = stats.get("division-floor", 0) + 1
    unknown = [i for i, a in plan if a == "unknown"]
    if not unknown:
        return
    if mode != "safe":
        stats["division-review"] = stats.get("division-review", 0) + len(unknown)
        ann.add(
            term, "division",
            f"`{snippet(term)}`: Python 2 `/` floor-divided ints; operand types could not be proven. "
            "Use `//` if both are ints, keep `/` for true division (or run with --division safe).",
        )
        return
    # safe mode: rebuild the chain left to right, wrapping unknown divisions in _py2_div()
    parts = [str(c) for c in term.children]
    text = code_text(term.children[0])
    for i in range(1, len(parts) - 1, 2):
        rhs = parts[i + 1].strip()
        if i in unknown:
            text = f"{HELPER_NAME}({text.strip()}, {rhs})"
        else:
            text = f"{text}{parts[i]}{parts[i + 1]}"
    new = _parse_expr(text)
    new.prefix = term.prefix
    term.replace(new)
    helpers.add(HELPER_NAME)
    stats["division-helper"] = stats.get("division-helper", 0) + len(unknown)


def _handle_aug(stmt: Base, inf: Inferencer, ann: Annotator, mode: str, stats: dict, helpers: Set[str]) -> None:
    target, op, value = stmt.children
    tt = inf.infer(target) if target.type in (token.NAME, syms.power) else UNKNOWN
    vt = inf.infer(value)
    if tt in (FLOAT, COMPLEX) or vt in (FLOAT, COMPLEX):
        return
    if tt == INT and vt == INT:
        op.replace(pytree.Leaf(token.DOUBLESLASHEQUAL, "//=", prefix=op.prefix))
        stats["division-floor"] = stats.get("division-floor", 0) + 1
        return
    if mode == "safe" and target.type == token.NAME:
        name = target.value
        new = _parse_expr(f"{HELPER_NAME}({name}, {code_text(value)})")
        new.prefix = " "
        op.replace(pytree.Leaf(token.EQUAL, "=", prefix=op.prefix))
        value.replace(new)
        helpers.add(HELPER_NAME)
        stats["division-helper"] = stats.get("division-helper", 0) + 1
        return
    stats["division-review"] = stats.get("division-review", 0) + 1
    ann.add(
        stmt, "division",
        f"`{snippet(stmt)}`: Python 2 `/=` floor-divided ints; operand types could not be proven. "
        "Use `//=` for ints.",
    )
