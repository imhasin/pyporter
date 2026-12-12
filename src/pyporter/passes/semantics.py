"""Semantic rewrites and review flags that lib2to3 does not provide (Python 2 tree).

Everything is a static tree transformation. Rewrites are applied only where the result is
provably equivalent (or is the documented Python 3 replacement); otherwise a TODO is added.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Set

from fissix import pytree
from fissix.fixer_util import does_tree_import, touch_import
from fissix.pgen2 import token
from fissix.pygram import python_symbols as syms

from ..annotate import Annotator
from ..snippets import parse_expr, parse_stmts
from .strings import split_literal
from ..treeutil import (
    Base,
    call_args,
    code_text,
    enclosing_funcdef,
    is_attr_trailer,
    is_call_trailer,
    is_simple_operand,
    is_star_arg,
    iter_calls,
    kwarg_name,
    module_binds_name,
    snippet,
    walk,
)

ROUND_HELPER = "_py2_round"
ROUND_HELPER_SOURCE = '''def _py2_round(x, n=0):
    """Python 2 round(): always returns float, ties round away from zero (added by pyporter)."""
    import decimal
    import math
    x = float(x)
    if math.isinf(x) or math.isnan(x):
        return x
    ctx = decimal.Context(prec=1200)
    q = decimal.Decimal(1).scaleb(-int(n))
    return float(decimal.Decimal(x).quantize(q, rounding=decimal.ROUND_HALF_UP, context=ctx))
'''

CMP_HELPER = "_py2_cmp"
CMP_HELPER_SOURCE = '''def _py2_cmp(a, b):
    """Python 2 cmp() (added by pyporter)."""
    return (a > b) - (a < b)
'''


def _bump(stats: dict, key: str, n: int = 1) -> None:
    stats[key] = stats.get(key, 0) + n


def _text(node: Base) -> str:
    return code_text(node)


def _join_code(nodes) -> str:
    if not nodes:
        return ""
    return "".join(str(c) for c in nodes)[len(nodes[0].prefix):].strip()


def _paren_if_needed(node: Base) -> str:
    t = _text(node)
    if node.type in (token.NAME, token.STRING, token.NUMBER) or (
        node.type == syms.power and not any(c.type == token.DOUBLESTAR for c in node.children)
    ) or (node.type == syms.atom and node.children[0].type in (token.LPAR, token.LSQB, token.LBRACE)):
        return t
    return "(" + t + ")"


def _replace_power_prefix(power: Base, upto: int, new_text: str) -> None:
    """Replace power.children[:upto+1] (callee + call trailer) with ``new_text`` and keep
    any trailing trailers."""
    rest = "".join(str(c) for c in power.children[upto + 1 :])
    new = parse_expr(new_text + rest)
    new.prefix = power.prefix
    power.replace(new)


# ---------------------------------------------------------------------------------------
# builtins whose meaning changed
# ---------------------------------------------------------------------------------------

def builtins_pass(tree: Base, ann: Annotator, stats: dict, helpers: Set[str], exact_round: bool = False) -> None:
    bound = {name: module_binds_name(tree, name) for name in ("cmp", "file", "input", "round", "buffer", "coerce", "map")}
    for power, name, idx in list(iter_calls(tree)):
        if power.parent is None and power is not tree:
            continue  # already replaced
        if idx != 1:
            continue
        trailer = power.children[idx]
        args = call_args(trailer)
        if name == "cmp" and not bound["cmp"] and len(args) == 2 and not any(is_star_arg(a) or kwarg_name(a) for a in args):
            a, b = args
            if is_simple_operand(a) and is_simple_operand(b):
                ta, tb = _text(a), _text(b)
                _replace_power_prefix(power, idx, f"(({ta} > {tb}) - ({ta} < {tb}))")
            else:
                _replace_power_prefix(power, idx, f"{CMP_HELPER}({_text(a)}, {_text(b)})")
                helpers.add(CMP_HELPER)
            _bump(stats, "cmp-builtin")
        elif name == "file" and not bound["file"]:
            power.children[0].value = "open"
            power.children[0].changed()
            _bump(stats, "file-builtin")
        elif name == "input" and not bound["input"]:
            ann.add(power, "input", "Python 2 input() evaluated the typed text as an expression; Python 3 input() returns a str. "
                    "pyporter does not wrap it in eval() (unsafe); convert explicitly, e.g. int(input()) or ast.literal_eval(input()).")
        elif name == "round" and not bound["round"] and exact_round and 1 <= len(args) <= 2 and not any(is_star_arg(a) or kwarg_name(a) for a in args):
            power.children[0].value = ROUND_HELPER
            power.children[0].changed()
            helpers.add(ROUND_HELPER)
            _bump(stats, "round-exact")
        elif name == "round" and not bound["round"]:
            ann.add(power, "round", "round() changed: Python 3 rounds halves to even and round(x) returns int (Python 2: float, halves away from zero). Use --round exact for a Python 2 compatible helper.")
        elif name == "buffer" and not bound["buffer"]:
            power.children[0].value = "memoryview"
            power.children[0].changed()
            ann.add(power, "bytes-str", "buffer() was replaced with memoryview(); slicing/str() behaviour differs, check usage.")
            _bump(stats, "buffer")
        elif name == "coerce" and not bound["coerce"]:
            ann.add(power, "removed", "coerce() was removed in Python 3; convert the operands explicitly.")
        elif name == "map" and not bound["map"] and len(args) >= 3 and not any(is_star_arg(a) for a in args):
            if not (args[0].type == token.NAME and args[0].value == "None"):
                ann.add(power, "iterators", "map() with several iterables: Python 2 padded shorter ones with None, Python 3 stops at the shortest (use itertools.zip_longest if lengths differ).")
        elif name == "isinstance" and not bound["file"] and len(args) == 2:
            for leaf in walk(args[1]):
                if leaf.type == token.NAME and leaf.value == "file" and (leaf.parent is None or not is_attr_trailer(leaf.parent)):
                    repl = parse_expr("io.IOBase")
                    repl.prefix = leaf.prefix
                    leaf.replace(repl)
                    touch_import(None, "io", tree)
                    _bump(stats, "file-builtin")
                    break


# ---------------------------------------------------------------------------------------
# sort / sorted with cmp
# ---------------------------------------------------------------------------------------

SORT_POSITIONAL = {"sort": ["cmp", "key", "reverse"], "sorted": ["iterable", "cmp", "key", "reverse"]}


def sort_pass(tree: Base, ann: Annotator, stats: dict) -> None:
    sorted_bound = module_binds_name(tree, "sorted")
    for power, name, idx in list(iter_calls(tree)):
        if power.parent is None and power is not tree:
            continue
        method = name.rsplit(".", 1)[-1]
        if method == "sorted":
            if name != "sorted" or idx != 1 or sorted_bound:
                continue
            kind = "sorted"
        elif method == "sort" and "." in name:
            kind = "sort"
        else:
            continue
        trailer = power.children[idx]
        args = call_args(trailer)
        if any(is_star_arg(a) for a in args):
            if any(kwarg_name(a) == "cmp" for a in args):
                ann.add(power, "cmp", "sort cmp= argument passed via *args/**kwargs: convert with functools.cmp_to_key by hand.")
            continue
        names = SORT_POSITIONAL[kind]
        positional: List[str] = []
        keywords: Dict[str, str] = {}
        order: List[str] = []
        for a in args:
            kw = kwarg_name(a)
            if kw is None:
                positional.append(_text(a))
            else:
                keywords[kw] = _text(a.children[2])
                order.append(kw)
        if len(positional) > len(names):
            continue  # not a list.sort / sorted call we understand
        extra_pos = positional[1:] if kind == "sorted" else positional
        pos_names = names[1:] if kind == "sorted" else names
        if not extra_pos and "cmp" not in keywords:
            continue
        for pname, value in zip(pos_names, extra_pos):
            keywords[pname] = value
            order.insert(len(order), pname)
        cmp_val = keywords.pop("cmp", None)
        if cmp_val is not None and cmp_val != "None":
            key_val = keywords.get("key")
            if key_val is not None and key_val != "None":
                # Python 2 applied cmp to the key values; default args evaluate both once.
                keywords["key"] = (
                    f"lambda _x, _cmp=functools.cmp_to_key({cmp_val}), _key={key_val}: _cmp(_key(_x))"
                )
            else:
                keywords["key"] = f"functools.cmp_to_key({cmp_val})"
            touch_import(None, "functools", tree)
        new_args = []
        if kind == "sorted":
            new_args.append(positional[0] if positional else "")
        for k in ("key", "reverse"):
            if k in keywords:
                new_args.append(f"{k}={keywords.pop(k)}")
        for k, v in keywords.items():
            new_args.append(f"{k}={v}")
        callee = _join_code(power.children[:idx])
        _replace_power_prefix(power, idx, f"{callee}({', '.join(a for a in new_args if a)})")
        _bump(stats, "sort-cmp")


def _is_simple_text(t: str) -> bool:
    return all(part.isidentifier() for part in t.split("."))


# ---------------------------------------------------------------------------------------
# classes: __cmp__, __div__, __unicode__, __getslice__, __hash__
# ---------------------------------------------------------------------------------------

RICH = [("__eq__", "=="), ("__ne__", "!="), ("__lt__", "<"), ("__le__", "<="), ("__gt__", ">"), ("__ge__", ">=")]
DIV_RENAMES = {"__div__": "__truediv__", "__rdiv__": "__rtruediv__", "__idiv__": "__itruediv__"}
FLAG_DUNDERS = {
    "__getslice__": "__getslice__ is never called in Python 3; handle slice objects in __getitem__.",
    "__setslice__": "__setslice__ is never called in Python 3; handle slice objects in __setitem__.",
    "__delslice__": "__delslice__ is never called in Python 3; handle slice objects in __delitem__.",
    "__coerce__": "__coerce__ is not used by Python 3.",
    "__oct__": "__oct__ is not used by Python 3 (oct() uses __index__).",
    "__hex__": "__hex__ is not used by Python 3 (hex() uses __index__).",
    "__long__": "__long__ is not used by Python 3 (int() uses __int__).",
}


def _class_methods(classdef: Base) -> Dict[str, Base]:
    suite = classdef.children[-1]
    out: Dict[str, Base] = {}
    if suite.type != syms.suite:
        return out
    for stmt in suite.children:
        node = stmt
        if node.type == syms.decorated:
            node = node.children[-1]
        if node.type == syms.funcdef:
            out[node.children[1].value] = node
        elif node.type == syms.simple_stmt and node.children[0].type == syms.expr_stmt:
            first = node.children[0].children[0]
            if first.type == token.NAME:
                out.setdefault(first.value, node)
    return out


def _class_indent(classdef: Base) -> Optional[str]:
    suite = classdef.children[-1]
    if suite.type != syms.suite:
        return None
    for c in suite.children:
        if c.type == token.INDENT:
            return c.value
    return None


def class_pass(tree: Base, ann: Annotator, stats: dict) -> None:
    for cls in [n for n in walk(tree) if n.type == syms.classdef]:
        methods = _class_methods(cls)
        indent = _class_indent(cls)
        if indent is None:
            continue
        added: List[str] = []
        if "__cmp__" in methods:
            for meth, op in RICH:
                if meth not in methods:
                    added.append(
                        f"\n{indent}def {meth}(self, other):\n{indent}{indent}return self.__cmp__(other) {op} 0\n"
                    )
            if added:
                _bump(stats, "cmp-method")
                ann.add(methods["__cmp__"], "cmp", "Python 3 ignores __cmp__; pyporter added rich comparison methods that delegate to it.")
        defines_eq = "__eq__" in methods or "__cmp__" in methods
        if defines_eq and "__hash__" not in methods:
            ann.add(cls.children[1], "hash", f"class {cls.children[1].value} defines __eq__/__cmp__ but not __hash__: Python 3 makes its instances unhashable (add __hash__ if they go in sets or dict keys).")
        for old, new in DIV_RENAMES.items():
            if old in methods and methods[old].type == syms.funcdef:
                if new in methods:
                    ann.add(methods[old], "division", f"{old} is never called in Python 3 and {new} already exists; merge them.")
                else:
                    name_leaf = methods[old].children[1]
                    name_leaf.value = new
                    name_leaf.changed()
                    _bump(stats, "dunder-rename")
                    if old == "__div__" and "__floordiv__" not in methods:
                        ann.add(methods[old], "division", "__div__ renamed to __truediv__; Python 2 used __div__ for `/` on ints-like objects, check whether a __floordiv__ is also needed.")
        if "__unicode__" in methods and methods["__unicode__"].type == syms.funcdef:
            uni = methods["__unicode__"]
            if "__str__" in methods and methods["__str__"].type == syms.funcdef:
                if "__bytes__" not in methods:
                    s = methods["__str__"].children[1]
                    s.value = "__bytes__"
                    s.changed()
                    ann.add(methods["__str__"], "bytes-str", "old __str__ (Python 2 byte string) renamed to __bytes__; it must return bytes.")
                    uni.children[1].value = "__str__"
                    uni.children[1].changed()
                    _bump(stats, "dunder-rename", 2)
                else:
                    ann.add(uni, "bytes-str", "__unicode__ is not used by Python 3; merge it into __str__.")
            else:
                uni.children[1].value = "__str__"
                uni.children[1].changed()
                _bump(stats, "dunder-rename")
        for old, msg in FLAG_DUNDERS.items():
            if old in methods:
                ann.add(methods[old], "removed", msg)
        if added:
            # insert the generated methods right after __cmp__ (keeps class formatting intact)
            cmp_node = methods["__cmp__"]
            anchor = cmp_node.parent if cmp_node.parent is not None and cmp_node.parent.type == syms.decorated else cmp_node
            suite = anchor.parent
            pos = suite.children.index(anchor)
            block = "".join(added).lstrip("\n")
            last = anchor
            while last.children:
                last = last.children[-1]
            pending = last.prefix.rsplit("\n", 1)[-1] if last.type == token.DEDENT else ""
            if pending and not pending.strip():
                # the next statement's indentation was already emitted by the DEDENT
                last.prefix = last.prefix[: len(last.prefix) - len(pending)]
                block = "\n" + block + pending
            else:
                block = "\n" + block
            leaf = pytree.Leaf(token.NAME, block)
            suite.insert_child(pos + 1, leaf)
            suite.changed()


# ---------------------------------------------------------------------------------------
# string module, sys.maxint, codec methods, removed stdlib pieces
# ---------------------------------------------------------------------------------------

STRING_ATTR_RENAMES = {"letters": "ascii_letters", "lowercase": "ascii_lowercase", "uppercase": "ascii_uppercase"}
STRING_FUNCS_TO_METHODS = {
    "capitalize", "center", "count", "expandtabs", "find", "index", "ljust", "lower", "lstrip",
    "replace", "rfind", "rindex", "rjust", "rsplit", "rstrip", "split", "strip", "swapcase",
    "translate", "upper",
}
STRING_FUNCS_RENAMED = {"splitfields": "split", "zfill": "zfill"}
STRING_CONVERTERS = {"atoi": "int", "atol": "int", "atof": "float"}

CODEC_REWRITES = {
    ("encode", "hex"): ("binascii", "binascii.hexlify({x}).decode('ascii')"),
    ("decode", "hex"): ("binascii", "binascii.unhexlify({x})"),
    ("encode", "base64"): ("base64", "base64.encodebytes({x}).decode('ascii')"),
    ("decode", "base64"): ("base64", "base64.decodebytes({x})"),
    ("encode", "base_64"): ("base64", "base64.encodebytes({x}).decode('ascii')"),
    ("decode", "base_64"): ("base64", "base64.decodebytes({x})"),
    ("encode", "zlib"): ("zlib", "zlib.compress({x})"),
    ("decode", "zlib"): ("zlib", "zlib.decompress({x})"),
    ("encode", "zip"): ("zlib", "zlib.compress({x})"),
    ("decode", "zip"): ("zlib", "zlib.decompress({x})"),
    ("encode", "bz2"): ("bz2", "bz2.compress({x})"),
    ("decode", "bz2"): ("bz2", "bz2.decompress({x})"),
    ("encode", "rot13"): ("codecs", "codecs.encode({x}, 'rot13')"),
    ("decode", "rot13"): ("codecs", "codecs.decode({x}, 'rot13')"),
    ("encode", "rot_13"): ("codecs", "codecs.encode({x}, 'rot13')"),
    ("decode", "rot_13"): ("codecs", "codecs.decode({x}, 'rot13')"),
    ("encode", "string_escape"): ("codecs", "codecs.escape_encode({x})[0]"),
    ("decode", "string_escape"): ("codecs", "codecs.escape_decode({x})[0]"),
    ("encode", "string-escape"): ("codecs", "codecs.escape_encode({x})[0]"),
    ("decode", "string-escape"): ("codecs", "codecs.escape_decode({x})[0]"),
}

# Python 2's post-mortem exception attributes on the sys module. They were
# removed in Python 3; the equivalent is the tuple from sys.exc_info(), which
# is what these mapped to all along inside an except handler (the only place
# they carry a meaningful value). This is exactly the relic that breaks real
# real-world exploit PoCs - e.g. CloudMe 1.11.2 (EDB-48389) did `print sys.exc_value`
# in a bare `except:`, which raises AttributeError in Python 3.
SYS_EXC_INFO_INDEX = {"exc_type": 0, "exc_value": 1, "exc_traceback": 2}

REMOVED_MODULES = {
    "popen2": "use subprocess",
    "mimetools": "use email",
    "rfc822": "use email",
    "htmllib": "use html.parser",
    "sgmllib": "use html.parser",
    "new": "use types",
    "imputil": "use importlib",
    "compiler": "use ast",
    "dircache": "use os.listdir",
    "mhlib": "use mailbox",
    "multifile": "use email",
    "posixfile": "use fcntl.lockf",
    "statvfs": "use os.statvfs",
    "user": "removed",
    "Bastion": "removed (no safe replacement)",
    "rexec": "removed (no safe replacement)",
    "md5": None,
    "sha": None,
    "sets": None,
    "exceptions": None,
    "UserDict": None,
}


def string_module_pass(tree: Base, ann: Annotator, stats: dict) -> None:
    has_string = does_tree_import(None, "string", tree)
    has_sys = does_tree_import(None, "sys", tree)
    for node in list(walk(tree)):
        if node.type != syms.power or node.parent is None:
            continue
        ch = node.children
        if ch[0].type != token.NAME or len(ch) < 2 or not is_attr_trailer(ch[1]):
            continue
        mod, attr = ch[0].value, ch[1].children[1].value
        if mod == "sys" and has_sys and attr == "maxint":
            ch[1].children[1].value = "maxsize"
            ch[1].children[1].changed()
            _bump(stats, "sys-maxint")
            continue
        if mod == "sys" and has_sys and attr in ("setdefaultencoding", "exc_clear"):
            _remove_or_flag_stmt(node, ann, stats, f"sys.{attr}() does not exist in Python 3")
            continue
        if mod == "sys" and has_sys and attr in SYS_EXC_INFO_INDEX:
            # sys.exc_value -> sys.exc_info()[1] (and exc_type -> [0], exc_traceback -> [2]).
            # upto=1 replaces `sys.<attr>`, keeping any trailing trailers (e.g. `.args`).
            _replace_power_prefix(node, 1, f"sys.exc_info()[{SYS_EXC_INFO_INDEX[attr]}]")
            _bump(stats, "sys-exc-info")
            continue
        if mod == "os" and attr == "getcwdu":
            continue  # handled by lib2to3
        if mod == "os" and len(ch) >= 3 and is_attr_trailer(ch[2]) and ch[1].children[1].value == "path" and ch[2].children[1].value == "walk":
            ann.add(node, "removed", "os.path.walk() was removed; use os.walk().")
            continue
        if mod == "operator" and attr in ("div", "idiv"):
            ann.add(node, "division", f"operator.{attr} was removed: use operator.floordiv/truediv (or ifloordiv/itruediv).")
            continue
        if mod != "string" or not has_string:
            continue
        if attr in STRING_ATTR_RENAMES:
            ch[1].children[1].value = STRING_ATTR_RENAMES[attr]
            ch[1].children[1].changed()
            _bump(stats, "string-module")
            continue
        if attr == "maketrans" and len(ch) >= 3:
            ch[0].value = "str"
            ch[0].changed()
            _bump(stats, "string-module")
            ann.add(node, "bytes-str", "string.maketrans -> str.maketrans (text). Use bytes.maketrans if the table is applied to bytes.")
            continue
        if len(ch) < 3 or not is_call_trailer(ch[2]):
            continue
        args = call_args(ch[2])
        if not args or any(is_star_arg(a) or kwarg_name(a) for a in args):
            continue
        rest = [_text(a) for a in args[1:]]
        subject = args[0]
        if attr in STRING_CONVERTERS:
            _replace_power_prefix(node, 2, f"{STRING_CONVERTERS[attr]}({', '.join([_text(subject)] + rest)})")
        elif attr in ("join", "joinfields"):
            sep = rest[0] if rest else "' '"
            _replace_power_prefix(node, 2, f"{_paren_if_needed_text(sep)}.join({_text(subject)})")
        elif attr == "zfill":
            _replace_power_prefix(node, 2, f"str({_text(subject)}).zfill({', '.join(rest)})")
        elif attr in STRING_FUNCS_TO_METHODS or attr in STRING_FUNCS_RENAMED:
            meth = STRING_FUNCS_RENAMED.get(attr, attr)
            if attr == "translate" and len(rest) > 1:
                ann.add(node, "bytes-str", "string.translate(s, table, deletechars): Python 3 str.translate takes one mapping; build it with str.maketrans(from, to, deletechars).")
                continue
            _replace_power_prefix(node, 2, f"{_paren_if_needed(subject)}.{meth}({', '.join(rest)})")
        else:
            continue
        _bump(stats, "string-module")


def _paren_if_needed_text(t: str) -> str:
    if t.isidentifier() or (t[:1] in "'\"" and t[-1:] == t[:1]):
        return t
    return "(" + t + ")"


def _remove_or_flag_stmt(node: Base, ann: Annotator, stats: dict, why: str) -> None:
    """Remove an expression statement that is only a call to a removed API; if it is the
    only statement in its block, turn it into ``pass``."""
    stmt = node.parent
    if stmt is None or stmt.type != syms.simple_stmt or len(stmt.children) != 2 or stmt.children[0] is not node:
        ann.add(node, "removed", why + "; remove this call.")
        return
    comment = f"# pyporter: removed `{snippet(node, 50)}` ({why})"
    leaf = stmt.children[0]
    new = pytree.Leaf(token.NAME, "pass", prefix=leaf.prefix)
    node.replace(new)
    # attach the comment as a trailing comment on the same line
    newline = stmt.children[-1]
    newline.prefix = "  " + comment
    _bump(stats, "removed-call")


def codec_pass(tree: Base, ann: Annotator, stats: dict) -> None:
    # Fixpoint: one replacement at a time, re-walking afterwards, so chained codec calls like
    # ``x.encode('hex').decode('hex')`` convert *both* halves (each rewrite removes one codec
    # trailer and introduces none, so this terminates; the bound guards against pathological input).
    for _ in range(10000):
        if not _codec_once(tree, ann, stats):
            break


def _codec_once(tree: Base, ann: Annotator, stats: dict) -> bool:
    for node in list(walk(tree)):
        if node.type != syms.power or node.parent is None:
            continue
        ch = node.children
        for i in range(1, len(ch) - 1):
            if not (is_attr_trailer(ch[i]) and ch[i].children[1].value in ("encode", "decode") and is_call_trailer(ch[i + 1])):
                continue
            args = call_args(ch[i + 1])
            if len(args) != 1 or args[0].type != token.STRING:
                continue
            codec = split_literal(args[0].value)[2].lower()
            key = (ch[i].children[1].value, codec)
            if key not in CODEC_REWRITES:
                continue
            module, template = CODEC_REWRITES[key]
            subject = _join_code(ch[:i])
            rest = "".join(str(c) for c in ch[i + 2 :])
            new = parse_expr(template.format(x=subject) + rest)
            new.prefix = node.prefix
            node.replace(new)
            touch_import(None, module, tree)
            _bump(stats, "codec")
            if "escape" in codec:
                ann.add(new, "bytes-str", f"str.{key[0]}('{codec}') -> {template.format(x='...')}: operates on bytes in Python 3.")
            return True
    return False


def stdlib_pass(tree: Base, ann: Annotator, stats: dict) -> None:
    """Modules lib2to3 does not map: md5, sha, sets, exceptions, UserDict, plus removed ones."""
    hashlib_needed = False
    for node in list(walk(tree)):
        if node.parent is None and node is not tree:
            continue
        if node.type == syms.import_name:
            _rewrite_import_name(node, ann, stats)
        elif node.type == syms.import_from:
            _rewrite_import_from(node, ann, stats)
    # attribute uses
    for node in list(walk(tree)):
        if node.type != syms.power or node.parent is None:
            continue
        ch = node.children
        if ch[0].type != token.NAME or len(ch) < 2 or not is_attr_trailer(ch[1]):
            continue
        mod, attr = ch[0].value, ch[1].children[1].value
        repl = None
        if mod == "md5" and attr in ("new", "md5"):
            repl = "hashlib.md5"
        elif mod == "sha" and attr in ("new", "sha"):
            repl = "hashlib.sha1"
        elif mod == "sets" and attr == "Set":
            repl = "set"
        elif mod == "sets" and attr == "ImmutableSet":
            repl = "frozenset"
        elif mod == "exceptions":
            repl = attr
        elif mod == "UserDict" and attr in ("UserDict", "IterableUserDict"):
            repl = "collections.UserDict"
        elif mod == "UserDict" and attr == "DictMixin":
            repl = "collections.abc.MutableMapping"
            ann.add(node, "stdlib", "UserDict.DictMixin -> collections.abc.MutableMapping: implement __iter__ and __len__ as well.")
        if repl is None:
            continue
        rest = "".join(str(c) for c in ch[2:])
        new = parse_expr(repl + rest)
        new.prefix = node.prefix
        node.replace(new)
        if repl.startswith("hashlib."):
            hashlib_needed = True
        if repl.startswith("collections."):
            touch_import(None, "collections.abc" if ".abc." in repl else "collections", tree)
        _bump(stats, "stdlib-rename")
    if hashlib_needed:
        touch_import(None, "hashlib", tree)


def _rewrite_import_name(node: Base, ann: Annotator, stats: dict) -> None:
    text = _text(node)
    names = text[len("import"):].split(",")
    mods = [n.strip().split(" as ")[0].strip() for n in names]
    for mod in mods:
        top = mod.split(".")[0]
        if top in REMOVED_MODULES and REMOVED_MODULES[top] is not None:
            ann.add(node, "removed", f"module {top} was removed in Python 3 ({REMOVED_MODULES[top]}).")
    mapping = {"md5": "hashlib", "sha": "hashlib", "sets": None, "exceptions": None, "UserDict": "collections"}
    if not any(m in mapping for m in mods):
        return
    if any(" as " in n for n in names):
        ann.add(node, "stdlib", "aliased import of a removed module; port by hand.")
        return
    new_mods: List[str] = []
    for m in mods:
        target = mapping.get(m, m) if m in mapping else m
        if target and target not in new_mods:
            new_mods.append(target)
    stmt = node.parent
    if not new_mods:
        _replace_small_stmt_with_pass(node, f"import of {', '.join(mods)} removed (built in to Python 3)")
    else:
        new = parse_stmts("import " + ", ".join(new_mods))[0].children[0]
        new.prefix = node.prefix
        node.replace(new)
    _bump(stats, "stdlib-rename")


def _rewrite_import_from(node: Base, ann: Annotator, stats: dict) -> None:
    mod_node = node.children[1]
    mod = _text(mod_node)
    top = mod.split(".")[0]
    if top in REMOVED_MODULES and REMOVED_MODULES[top] is not None:
        ann.add(node, "removed", f"module {top} was removed in Python 3 ({REMOVED_MODULES[top]}).")
        return
    imported = _text(node).split(" import ", 1)[1].strip().strip("()")
    items = [i.strip() for i in imported.split(",") if i.strip()]
    if mod in ("md5", "sha"):
        algo = "md5" if mod == "md5" else "sha1"
        out = []
        for it in items:
            name, _, alias = it.partition(" as ")
            alias = alias.strip() or name.strip()
            out.append(f"{algo} as {alias}" if alias != algo else algo)
        new = parse_stmts("from hashlib import " + ", ".join(out))[0].children[0]
    elif mod == "sets":
        # from sets import Set [as S]  ->  Set = set
        assigns = []
        for it in items:
            name, _, alias = it.partition(" as ")
            alias = alias.strip() or name.strip()
            builtin = "frozenset" if name.strip() == "ImmutableSet" else "set"
            assigns.append(f"{alias} = {builtin}")
        new = parse_stmts("; ".join(assigns))[0]
        # parse_stmts returns a simple_stmt; we need the small statements in place of node
        stmt = node.parent
        if stmt is not None and stmt.type == syms.simple_stmt and len(stmt.children) == 2:
            new.prefix = stmt.prefix
            stmt.replace(new)
            _bump(stats, "stdlib-rename")
            return
        ann.add(node, "stdlib", "sets module was removed: use the built-in set/frozenset.")
        return
    elif mod == "exceptions":
        _replace_small_stmt_with_pass(node, "exceptions module removed (names are built in)")
        _bump(stats, "stdlib-rename")
        return
    elif mod == "UserDict":
        out = []
        for it in items:
            name, _, alias = it.partition(" as ")
            name = name.strip()
            alias = alias.strip()
            if name in ("UserDict", "IterableUserDict"):
                out.append(f"UserDict as {alias or name}" if (alias or name) != "UserDict" else "UserDict")
            elif name == "DictMixin":
                out.append(f"MutableMapping as {alias or 'DictMixin'}")
                ann.add(node, "stdlib", "DictMixin -> collections.abc.MutableMapping: implement __iter__ and __len__ as well.")
            else:
                ann.add(node, "stdlib", f"UserDict.{name} has no direct Python 3 equivalent.")
                return
        abc = [o for o in out if o.startswith("MutableMapping")]
        plain = [o for o in out if not o.startswith("MutableMapping")]
        stmts = []
        if plain:
            stmts.append("from collections import " + ", ".join(plain))
        if abc:
            stmts.append("from collections.abc import " + ", ".join(abc))
        new = parse_stmts("; ".join(stmts))[0]
        stmt = node.parent
        if stmt is not None and stmt.type == syms.simple_stmt and len(stmt.children) == 2:
            new.prefix = stmt.prefix
            stmt.replace(new)
            _bump(stats, "stdlib-rename")
        return
    elif mod == "string":
        # from string import uppercase/lowercase/letters -> ascii_* (kept under the old name
        # via `as` so bare uses elsewhere still resolve). digits/punctuation/etc. are unchanged.
        if "*" in items or not any(it.partition(" as ")[0].strip() in STRING_ATTR_RENAMES for it in items):
            return
        out = []
        for it in items:
            name, _, alias = it.partition(" as ")
            name = name.strip()
            alias = alias.strip()
            if name in STRING_ATTR_RENAMES:
                out.append(f"{STRING_ATTR_RENAMES[name]} as {alias or name}")
            else:
                out.append(f"{name} as {alias}" if alias else name)
        new = parse_stmts("from string import " + ", ".join(out))[0].children[0]
    else:
        return
    new.prefix = node.prefix
    node.replace(new)
    _bump(stats, "stdlib-rename")


def _replace_small_stmt_with_pass(node: Base, why: str) -> None:
    stmt = node.parent
    new = pytree.Leaf(token.NAME, "pass", prefix=node.prefix)
    node.replace(new)
    if stmt is not None and stmt.type == syms.simple_stmt and stmt.children[-1].type == token.NEWLINE:
        stmt.children[-1].prefix = f"  # pyporter: {why}"


# ---------------------------------------------------------------------------------------
# misc statement-level flags and fixes
# ---------------------------------------------------------------------------------------

DICT_MUTATORS = {"pop", "popitem", "clear", "update", "setdefault"}
DICT_VIEWS = {"keys", "items", "values", "iterkeys", "iteritems", "itervalues"}


def dict_mutation_pass(tree: Base, ann: Annotator, stats: dict) -> None:
    """``for k in d.keys(): del d[k]`` worked on Python 2 (keys() was a list copy) but raises
    RuntimeError on Python 3. Wrap the view in list() when the body mutates the dict."""
    for loop in [n for n in walk(tree) if n.type == syms.for_stmt]:
        it = loop.children[3]
        if it.type != syms.power or len(it.children) < 3:
            continue
        if not (is_attr_trailer(it.children[-2]) and it.children[-2].children[1].value in DICT_VIEWS and is_call_trailer(it.children[-1]) and len(it.children[-1].children) == 2):
            continue
        subject = _join_code(it.children[:-2])
        body = loop.children[5] if len(loop.children) > 5 else None
        if body is None or not _mutates(body, subject):
            continue
        new = parse_expr(f"list({_text(it)})")
        new.prefix = it.prefix
        it.replace(new)
        _bump(stats, "dict-mutation")


def _mutates(body: Base, subject: str) -> bool:
    for n in walk(body):
        if n.type == syms.del_stmt:
            target = n.children[1]
            for t in walk(target):
                if t.type == syms.power and _subject_text(t) == subject and t.children and _has_subscript(t, subject):
                    return True
            if _text(target) == subject:
                return True
        if n.type == syms.expr_stmt and len(n.children) >= 3 and n.children[1].type == token.EQUAL:
            for target in n.children[:-1:2]:
                if target.type == syms.power and _has_subscript(target, subject):
                    return True
        if n.type == syms.power and _subject_text(n) == subject:
            pass
        if n.type == syms.power:
            ch = n.children
            for i in range(1, len(ch) - 1):
                if is_attr_trailer(ch[i]) and ch[i].children[1].value in DICT_MUTATORS and is_call_trailer(ch[i + 1]):
                    if _join_code(ch[:i]) == subject:
                        return True
    return False


def _subject_text(power: Base) -> str:
    ch = power.children
    if ch and ch[-1].type == syms.trailer and ch[-1].children[0].type == token.LSQB:
        return _join_code(ch[:-1])
    return _text(power)


def _has_subscript(power: Base, subject: str) -> bool:
    ch = power.children
    return (
        len(ch) >= 2
        and ch[-1].type == syms.trailer
        and ch[-1].children[0].type == token.LSQB
        and _join_code(ch[:-1]) == subject
    )


def misc_flags_pass(tree: Base, ann: Annotator, stats: dict) -> None:
    except_names: Dict[str, List[Base]] = {}
    for n in walk(tree):
        if n.type == syms.exec_stmt and enclosing_funcdef(n) is not None and len(n.children) == 2:
            ann.add(n, "exec", "exec inside a function can no longer create or modify local variables in Python 3; pass an explicit namespace dict.")
        elif n.type == syms.comparison and len(n.children) == 3 and n.children[1].type in (token.LESS, token.GREATER, token.LESSEQUAL, token.GREATEREQUAL):
            if any(c.type == token.NAME and c.value == "None" for c in (n.children[0], n.children[2])):
                ann.add(n, "ordering", "ordering comparison with None raises TypeError in Python 3.")
        elif n.type == syms.except_clause:
            ch = n.children
            if len(ch) == 4 and (ch[2].type == token.COMMA or getattr(ch[2], "value", None) == "as") and ch[3].type == token.NAME:
                handler = n.next_sibling.next_sibling if n.next_sibling is not None else None
                if handler is not None:
                    for m in walk(handler):
                        if m.type == syms.power and len(m.children) >= 2 and m.children[0].type == token.NAME and m.children[0].value == ch[3].value and is_attr_trailer(m.children[1]) and m.children[1].children[1].value == "message":
                            ann.add(m, "removed", f"BaseException.message was removed: use str({ch[3].value}) or {ch[3].value}.args[0].")
        elif n.type == syms.power and n.children[0].type == token.NAME and n.children[0].value in ("pickle", "cPickle") and len(n.children) >= 3 and is_attr_trailer(n.children[1]) and n.children[1].children[1].value in ("load", "loads"):
            ann.add(n, "pickle", "pickles written by Python 2 that contain str/bytes need pickle.load(..., encoding='latin1') (or 'bytes') in Python 3. Never unpickle untrusted data.")
        elif n.type == syms.power and n.children[0].type == token.NAME and n.children[0].value == "os" and len(n.children) >= 3 and is_attr_trailer(n.children[1]) and n.children[1].children[1].value in ("popen2", "popen3", "popen4"):
            ann.add(n, "removed", "os.popen2/3/4 were removed: use subprocess.Popen.")
        elif n.type == syms.power and len(n.children) >= 3:
            ch = n.children
            for i in range(1, len(ch) - 1):
                if is_attr_trailer(ch[i]) and ch[i].children[1].value == "translate" and is_call_trailer(ch[i + 1]) and len(call_args(ch[i + 1])) == 2:
                    ann.add(n, "bytes-str", "str.translate(table, deletechars) takes one argument in Python 3; use str.maketrans(from, to, deletechars).")
        elif n.type == syms.funcdef and n.children[1].value == "__nonzero__":
            pass  # lib2to3 renames it
    _ = except_names


def run(tree: Base, ann: Annotator, stats: dict, helpers: Set[str], exact_round: bool = False) -> None:
    stdlib_pass(tree, ann, stats)
    string_module_pass(tree, ann, stats)
    codec_pass(tree, ann, stats)
    builtins_pass(tree, ann, stats, helpers, exact_round)
    sort_pass(tree, ann, stats)
    class_pass(tree, ann, stats)
    dict_mutation_pass(tree, ann, stats)
    misc_flags_pass(tree, ann, stats)
