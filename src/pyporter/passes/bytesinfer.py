"""Bytes/str inference pass (runs on the Python 2 tree).

A Python 2 ``str`` is a byte string. When it ends up next to real binary data (``struct.pack``,
``socket.recv``, ``\\x90``-style shellcode, ``open(..., 'rb')``, hashes, base64, ...) the
Python 3 port must use ``bytes``; mixing ``str`` and ``bytes`` raises ``TypeError``.

The pass finds *bytes evidence*, propagates it through simple variables (flow-insensitive,
fixed point), and then:

* promotes plain string literals that are combined/compared with bytes to ``b''`` literals
  (``buf = "A" * 100 + struct.pack("<I", ret)`` -> ``b"A" * 100 + ...``),
* rewrites ``chr(n)`` inside a bytes concatenation to ``bytes([n])``,
* rewrites ``ord(data[i])`` to ``data[i]`` when ``data`` is bytes (indexing bytes yields int),
* adds TODOs where bytes are mixed with values it cannot prove (``"USER " + name``),
  printed, or passed to APIs that now require bytes.
"""

from __future__ import annotations

from typing import Optional, Set

from fissix.fixer_util import does_tree_import
from fissix.pgen2 import token
from fissix.pygram import python_symbols as syms

from ..annotate import Annotator
from ..snippets import parse_expr
from ..treeutil import Base, call_args, code_text, is_attr_trailer, is_call_trailer, snippet, walk
from .division import dotted_name
from .scopes import ScopeIndex
from .strings import split_literal, fix_escapes

BYTES_FUNCS = {
    "struct.pack", "binascii.unhexlify", "binascii.hexlify", "binascii.a2b_hex", "binascii.b2a_hex",
    "binascii.a2b_base64", "binascii.b2a_base64", "base64.b64encode", "base64.b64decode",
    "base64.b32encode", "base64.b32decode", "base64.b16encode", "base64.b16decode",
    "base64.urlsafe_b64encode", "base64.urlsafe_b64decode", "base64.standard_b64encode",
    "base64.standard_b64decode", "base64.encodestring", "base64.decodestring",
    "base64.encodebytes", "base64.decodebytes", "zlib.compress", "zlib.decompress",
    "bz2.compress", "bz2.decompress", "os.urandom", "bytes", "bytearray",
    "p8", "p16", "p32", "p64", "flat", "pack", "asm", "pwn.p32", "pwn.p64", "pwn.p16", "pwn.p8",
}
BYTES_METHODS = {"digest", "recv", "recvline", "recvuntil", "recvall", "recvn", "recvrepeat", "encode", "tobytes"}
BINARY_READ_METHODS = {"read", "readline"}
BYTES_ARG_METHODS = {
    "startswith", "endswith", "split", "rsplit", "find", "rfind", "index", "rindex", "count",
    "replace", "strip", "lstrip", "rstrip", "partition", "rpartition",
}
SEND_METHODS_ALWAYS = {"sendall", "sendto"}
PWN_SEND_METHODS = {"send", "sendline", "sendafter", "sendlineafter", "recvuntil", "sendthen", "sendlinethen"}
NEEDS_BYTES_FUNCS = {
    "hashlib.md5", "hashlib.sha1", "hashlib.sha224", "hashlib.sha256", "hashlib.sha384",
    "hashlib.sha512", "hashlib.new", "base64.b64encode", "base64.b64decode", "base64.b32encode",
    "base64.b16encode", "base64.urlsafe_b64encode", "binascii.hexlify", "zlib.compress",
    "struct.unpack", "base64.encodebytes", "base64.decodebytes", "zlib.decompress", "bz2.compress",
    "bz2.decompress", "hmac.new",
}


RE_FUNCS = {"re.search", "re.match", "re.fullmatch", "re.findall", "re.finditer", "re.split", "re.sub", "re.subn"}
URLOPEN_FUNCS = {"urllib2.urlopen", "urllib2.Request", "urllib.urlopen", "urllib.request.urlopen", "urllib.request.Request"}
OPENER_FACTORIES = {"urllib2.build_opener", "urllib.request.build_opener"}
TEXT_FUNCS = {"raw_input", "str", "unicode", "urllib.urlencode", "urllib.parse.urlencode", "urllib.quote",
              "urllib.quote_plus", "urllib.parse.quote", "urllib.parse.quote_plus", "json.dumps", "os.getenv", "os.environ.get", "getpass.getpass", "repr", "hex", "oct", "format"}
TEXT_METHODS = {"format", "lower", "upper", "strip", "lstrip", "rstrip", "title", "capitalize", "replace", "zfill", "ljust", "rjust", "center"}


class BytesInference:
    def __init__(self, tree: Base, future: frozenset, encoding: str, ann: Annotator, stats: dict) -> None:
        self.tree = tree
        self.index = ScopeIndex(tree)
        self.unicode_literals = "unicode_literals" in future
        self.encoding = encoding
        self.ann = ann
        self.stats = stats
        self.bytes_vars: Set[int] = set()
        self.binfile_vars: Set[int] = set()
        self.text_reassigned: Set[int] = set()
        self.uses_socket = does_tree_import(None, "socket", tree) or _imports_pwn(tree)
        self.uses_pwn = _imports_pwn(tree)
        self._orig: dict = {}
        self._text_memo: dict = {}
        self._views: dict = {}
        self.opener_vars: Set[int] = set()
        self.response_vars: Set[int] = set()
        self._keep: list = []

    # -- evidence -------------------------------------------------------------------
    def plain_literal(self, node: Base) -> bool:
        """A Python 2 byte-string literal without b/u prefix (target for promotion)."""
        if node.type != token.STRING or self.unicode_literals:
            return False
        prefix, _, _ = split_literal(node.value)
        p = prefix.lower()
        return "u" not in p and "b" not in p

    def literal_is_binary(self, node: Base) -> bool:
        if node.type != token.STRING:
            return False
        prefix, _, inner = split_literal(node.value)
        p = prefix.lower()
        if "b" in p:
            return True
        if "u" in p or self.unicode_literals or "r" in p:
            return False
        return fix_escapes(inner, unicode_mode=False)[2]

    def is_text(self, node: Base, depth: int = 0) -> bool:
        """Provably a (text) str in Python 3: input(), argv, environ, %-formatting of a text
        literal, str(), ... or a variable bound only to such values."""
        if depth > 20:
            return False
        t = node.type
        if t == token.STRING:
            prefix, _, _ = split_literal(node.value)
            return "b" not in prefix.lower()
        if t == token.NAME:
            blist = self.index.resolve(self._orig.get(id(node), node))
            if not blist or id(blist) in self.bytes_vars:
                return False
            key = id(blist)
            if key in self._text_memo:
                return self._text_memo[key]
            self._text_memo[key] = False  # cycle guard
            res = all(b[0] == "assign" and self.is_text(b[1], depth + 1) for b in blist)
            self._text_memo[key] = res
            return res
        if t == syms.atom and len(node.children) == 3 and node.children[0].type == token.LPAR:
            return self.is_text(node.children[1], depth + 1)
        if t == syms.term and len(node.children) == 3 and node.children[1].type == token.PERCENT:
            return self.is_text(node.children[0], depth + 1) and not self.is_bytes(node.children[0])
        if t == syms.arith_expr and {c.value for c in node.children[1::2]} == {"+"}:
            return all(self.is_text(c, depth + 1) for c in node.children[0::2])
        if t == syms.power:
            ch = node.children
            if is_call_trailer(ch[-1]):
                name = dotted_name(node, len(ch) - 1)
                if name in TEXT_FUNCS:
                    return True
                if len(ch) >= 3 and is_attr_trailer(ch[-2]) and ch[-2].children[1].value in TEXT_METHODS:
                    return self.is_text(self.view(node, len(ch) - 2), depth + 1)
                if len(ch) >= 3 and is_attr_trailer(ch[-2]) and ch[-2].children[1].value == "join":
                    recv = ch[0] if len(ch) == 3 else None
                    return recv is not None and recv.type == token.STRING and self.is_text(recv, depth + 1)
                return False
            if ch[-1].type == syms.trailer and ch[-1].children[0].type == token.LSQB:
                base = dotted_name(node, len(ch) - 1)
                return base in ("sys.argv", "os.environ")
        return False

    def encode_in_place(self, node: Base) -> None:
        text = code_text(node)
        if node.type in (token.NAME,) or (node.type == syms.power and not any(c.type == token.DOUBLESTAR for c in node.children)):
            new = parse_expr(f"{text}.encode()")
        else:
            new = parse_expr(f"({text}).encode()")
        new.prefix = node.prefix
        node.replace(new)
        self.stats["bytes-encode"] = self.stats.get("bytes-encode", 0) + 1

    def view(self, node: Base, upto: int) -> Optional[Base]:
        """Node for power.children[:upto]; clones remember their original leaves so that
        name resolution still works on them."""
        if upto <= 0:
            return None
        if upto == 1:
            return node.children[0]
        from fissix import pytree

        vkey = (id(node), upto)
        cached = self._views.get(vkey)
        if cached is not None and cached[0] is node:
            return cached[1]
        orig = node.children[:upto]
        clone = pytree.Node(syms.power, [c.clone() for c in orig])
        self._views[vkey] = (node, clone)
        for o_leaf, c_leaf in zip(_leaves_of(orig), _leaves_of(clone.children)):
            self._orig[id(c_leaf)] = o_leaf
        self._keep.append(clone)
        return clone

    def var_key(self, leaf: Base) -> Optional[int]:
        leaf = self._orig.get(id(leaf), leaf)
        b = self.index.resolve(leaf)
        return id(b) if b else None

    def _assign_type_before(self, name_leaf: Base) -> Optional[str]:
        """Flow approximation: the type the nearest *assignment* preceding ``name_leaf`` in
        source order gives the name ("text"/"bytes"/None). Aug-assigns do not reset the type."""
        use_ln = _lineno(name_leaf)
        if use_ln is None:
            return None
        blist = self.index.resolve(self._orig.get(id(name_leaf), name_leaf))
        best = None
        best_ln = -1
        for b in blist:
            if b[0] != "assign":
                continue
            ln = _lineno(b[1])
            if ln is not None and ln < use_ln and ln > best_ln:
                best, best_ln = b[1], ln
        if best is None:
            return None
        if self.is_text(best):
            return "text"
        if self.is_bytes(best):
            return "bytes"
        return None

    def _loop_iter_for(self, name_leaf: Base) -> Optional[Base]:
        """If ``name_leaf`` is the single loop target of an enclosing ``for`` statement or of a
        comprehension that contains this expression, return the iterable; else None. Iterating
        bytes yields ints in Python 3, so ``ord(x)`` over bytes must drop the ``ord``.

        In a comprehension the ``comp_for`` is a *sibling* of the element expression (both live
        under the same container node), not an ancestor, so each ancestor's children are scanned.
        """
        target = name_leaf.value

        def _matches(for_node: Base) -> Optional[Base]:
            ch = for_node.children
            if (len(ch) >= 4 and ch[0].type == token.NAME and ch[0].value == "for"
                    and ch[1].type == token.NAME and ch[1].value == target
                    and ch[2].type == token.NAME and ch[2].value == "in"):
                return ch[3]
            return None

        node = name_leaf.parent
        depth = 0
        while node is not None and depth < 200:
            depth += 1
            if node.type == syms.for_stmt:
                it = _matches(node)
                if it is not None:
                    return it
            for c in node.children:
                if c.type == syms.comp_for:
                    it = _matches(c)
                    if it is not None:
                        return it
            node = node.parent
        return None

    def is_bytes(self, node: Base, depth: int = 0) -> bool:
        if depth > 30:
            return False
        t = node.type
        if t == token.STRING:
            return self.literal_is_binary(node)
        if t == token.NAME:
            return self.var_key(node) in self.bytes_vars
        if t == syms.atom:
            ch = node.children
            if ch and ch[0].type == token.STRING:
                return any(self.literal_is_binary(c) for c in ch)
            if len(ch) == 3 and ch[0].type == token.LPAR:
                return self.is_bytes(ch[1], depth + 1)
            return False
        if t == syms.arith_expr:
            ops = {c.value for c in node.children[1::2]}
            return ops == {"+"} and any(self.is_bytes(c, depth + 1) for c in node.children[0::2])
        if t == syms.term:
            ops = [c.value for c in node.children[1::2]]
            return ops and ops[0] in ("*", "%") and self.is_bytes(node.children[0], depth + 1)
        if t == syms.power:
            return self.power_is_bytes(node, depth)
        return False

    def power_is_bytes(self, node: Base, depth: int) -> bool:
        ch = node.children
        last = ch[-1]
        if is_call_trailer(last):
            name = dotted_name(node, len(ch) - 1)
            if name is not None and name in BYTES_FUNCS:
                return True
            if name == "subprocess.check_output" and not _call_text_mode(last):
                return True
            if len(ch) >= 3 and is_attr_trailer(ch[-2]):
                meth = ch[-2].children[1].value
                if meth in BYTES_METHODS:
                    return True
                if meth in BINARY_READ_METHODS:
                    recv = node.children[0]
                    if len(ch) == 3 and recv.type == token.NAME and self.var_key(recv) in self.binfile_vars:
                        return True
                    if len(ch) == 4 and _is_binary_open(ch[0], ch[1]):
                        return True
                if meth in BYTES_ARG_METHODS and meth not in ("find", "rfind", "index", "rindex", "count", "split", "rsplit", "partition", "rpartition"):
                    sub = self.view(node, len(ch) - 2)
                    return sub is not None and self.is_bytes(sub, depth + 1)
            return False
        if last.type == syms.trailer and last.children[0].type == token.LSQB:
            sub = self.view(node, len(ch) - 1)
            if sub is not None and _is_slice(last) and self.is_bytes(sub, depth + 1):
                return True
        return False

    def _is_response_expr(self, node: Base) -> bool:
        if node.type != syms.power or not is_call_trailer(node.children[-1]):
            return False
        name = dotted_name(node, len(node.children) - 1)
        if name in ("urllib2.urlopen", "urllib.urlopen", "urllib.request.urlopen"):
            return True
        ch = node.children
        return (len(ch) == 3 and ch[0].type == token.NAME and is_attr_trailer(ch[1]) and ch[1].children[1].value == "open"
                and self.var_key(ch[0]) in self.opener_vars)

    def demand(self) -> None:
        """Backward inference: a Python 2 ``str`` variable handed to an API that needs
        bytes in Python 3 (hexlify, hashlib, zlib, socket send, ...) *was* binary data in
        Python 2. If every binding of it is a literal or bytes, treat it as bytes."""
        for n in walk(self.tree):
            if n.type != syms.power:
                continue
            ch = n.children
            for i in range(1, len(ch)):
                if not is_call_trailer(ch[i]):
                    continue
                name = dotted_name(n, i)
                args = call_args(ch[i])
                sinks = []
                if name in NEEDS_BYTES_FUNCS and args:
                    sinks.append(args[1] if name == "struct.unpack" and len(args) > 1 else args[0])
                elif i >= 2 and is_attr_trailer(ch[i - 1]):
                    meth = ch[i - 1].children[1].value
                    if meth in SEND_METHODS_ALWAYS or (meth == "send" and self.uses_socket) or (meth in PWN_SEND_METHODS and self.uses_pwn):
                        sinks.extend(args[:1])
                for a in sinks:
                    self._demand_name(a)

    def _demand_name(self, a: Base) -> bool:
        """Mark NAME ``a`` as bytes if every binding is a promotable literal or bytes."""
        if a.type != token.NAME:
            return False
        blist = self.index.resolve(self._orig.get(id(a), a))
        if not blist or id(blist) in self.bytes_vars:
            return False
        for b in blist:
            if b[0] == "assign" and (self.can_promote(b[1]) or self.is_bytes(b[1])):
                continue
            if b[0] == "aug" and b[1] in ("+=", "*=") and (self.can_promote(b[2]) or self.is_bytes(b[2])):
                continue
            return False
        self.bytes_vars.add(id(blist))
        return True

    def propagate(self) -> None:
        self.demand()
        concats = [n for n in walk(self.tree) if n.type == syms.arith_expr and {c.value for c in n.children[1::2]} == {"+"}]
        # `buf += name` / `buf += name[i]` where buf is bytes: the appended name was binary data.
        augs = [n for n in walk(self.tree)
                if n.type == syms.expr_stmt and len(n.children) == 3
                and getattr(n.children[1], "value", None) == "+=" and n.children[0].type == token.NAME]
        for _ in range(50):
            changed = False
            for n in concats:
                operands = n.children[0::2]
                if any(self.is_bytes(c) for c in operands):
                    for c in operands:
                        if c.type == token.NAME and self._demand_name(c):
                            changed = True
            for n in augs:
                if self.var_key(n.children[0]) in self.bytes_vars:
                    val = n.children[2]
                    if val.type == token.NAME and self._demand_name(val):
                        changed = True
            for scope_map in self.index.bindings.values():
                for blist in scope_map.values():
                    key = id(blist)
                    for b in blist:
                        if b[0] == "assign" and key not in self.binfile_vars and _is_binary_open_expr(b[1]):
                            self.binfile_vars.add(key)
                            changed = True
                        if b[0] == "assign" and key not in self.opener_vars and b[1].type == syms.power and dotted_name(b[1], len(b[1].children) - 1) in OPENER_FACTORIES:
                            self.opener_vars.add(key)
                            changed = True
                        if b[0] == "assign" and key not in self.response_vars and self._is_response_expr(b[1]):
                            self.response_vars.add(key)
                            changed = True
                        if b[0] == "with" and key not in self.binfile_vars and _is_binary_open_expr(b[1]):
                            self.binfile_vars.add(key)
                            changed = True
                        if key in self.bytes_vars:
                            continue
                        if (b[0] == "assign" and self.is_bytes(b[1])) or (
                            b[0] == "aug" and b[1] in ("+=", "*=") and self.is_bytes(b[2])
                        ):
                            self.bytes_vars.add(key)
                            changed = True
            if not changed:
                break
        # A bytes variable that is also *assigned* a provably-text value somewhere is reused
        # for both: at a given use site the current type depends on the nearest assignment, so
        # avoid claiming "is bytes" where it may already hold text.
        for scope_map in self.index.bindings.values():
            for blist in scope_map.values():
                key = id(blist)
                if key in self.bytes_vars and key not in self.text_reassigned:
                    if any(b[0] == "assign" and self.is_text(b[1]) for b in blist):
                        self.text_reassigned.add(key)

    # -- rewriting ------------------------------------------------------------------
    def promote(self, leaf: Base) -> bool:
        if not self.plain_literal(leaf):
            return False
        prefix, quote, inner = split_literal(leaf.value)
        if any(ord(c) > 127 for c in inner):
            if "r" in prefix.lower():
                return False
            out = []
            for c in inner:
                if ord(c) < 128:
                    out.append(c)
                else:
                    try:
                        out.extend("\\x%02x" % b for b in c.encode(self.encoding))
                    except (UnicodeEncodeError, LookupError):
                        return False
            inner = "".join(out)
        leaf.value = "b" + prefix + quote + inner + quote
        leaf.changed()
        self.stats["bytes-literal"] = self.stats.get("bytes-literal", 0) + 1
        return True

    def can_promote(self, node: Base) -> bool:
        if node.type == token.STRING:
            return self.plain_literal(node)
        if node.type == syms.atom and node.children and node.children[0].type == token.STRING:
            return all(self.plain_literal(c) or self.literal_is_binary(c) for c in node.children)
        if node.type == syms.atom and len(node.children) == 3 and node.children[0].type == token.LPAR:
            return self.can_promote(node.children[1])
        if node.type == syms.term and all(getattr(c, "value", None) == "*" for c in node.children[1::2]):
            # `"lit" * n` or `n * "lit"` (any operand may be the string, the rest are counts).
            return any(self.can_promote(c) for c in node.children[0::2])
        if node.type == syms.arith_expr and {c.value for c in node.children[1::2]} == {"+"}:
            return all(self.is_bytes(c) or self.can_promote(c) for c in node.children[0::2])
        return _is_chr_call(node)

    def promote_operand(self, node: Base) -> bool:
        """Promote a literal (or ``literal * n`` / implicit concatenation / ``chr(n)``)."""
        if node.type == token.STRING:
            return self.promote(node)
        if node.type == syms.atom and node.children and node.children[0].type == token.STRING:
            done = [self.promote(c) for c in node.children if c.type == token.STRING]
            return any(done)
        if node.type == syms.atom and len(node.children) == 3 and node.children[0].type == token.LPAR:
            return self.promote_operand(node.children[1])
        if node.type == syms.term and all(getattr(c, "value", None) == "*" for c in node.children[1::2]):
            done = False
            for c in node.children[0::2]:
                if self.can_promote(c):
                    done = self.promote_operand(c) or done
            return done
        if node.type == syms.arith_expr and {c.value for c in node.children[1::2]} == {"+"}:
            operands = node.children[0::2]
            if not all(self.is_bytes(c) or self.can_promote(c) for c in operands):
                return False
            return any([self.promote_operand(c) for c in operands])
        if node.type == syms.power and len(node.children) == 2 and node.children[0].type == token.NAME and node.children[0].value == "chr" and is_call_trailer(node.children[1]):
            args = call_args(node.children[1])
            if len(args) == 1:
                new = parse_expr(f"bytes([{code_text(args[0])}])")
                new.prefix = node.prefix
                node.replace(new)
                self.stats["bytes-chr"] = self.stats.get("bytes-chr", 0) + 1
                return True
        return False

    def run(self) -> None:
        self.propagate()
        self._rewrite()
        self.leftovers()

    def _rewrite(self) -> None:
        for n in list(walk(self.tree)):
            if n.parent is None and n is not self.tree:
                continue
            t = n.type
            if t == syms.arith_expr:
                self._concat(n)
            elif t == syms.expr_stmt and len(n.children) >= 3:
                self._assign(n)
            elif t == syms.comparison and len(n.children) == 3:
                self._compare(n)
            elif t == syms.power:
                self._calls(n)
            elif t == syms.print_stmt:
                for c in n.children[1:]:
                    if c.type in (token.COMMA, token.RIGHTSHIFT) or c.type == token.STRING:
                        continue
                    if self.is_bytes(c):
                        self.ann.add(n, "bytes-str", f"`{snippet(c, 30)}` is bytes in Python 3: print() shows b'...'; decode it (e.g. .decode('latin-1')) or write to sys.stdout.buffer.")
            elif t == syms.term and len(n.children) == 3 and n.children[1].type == token.PERCENT:
                fmt, rhs = n.children[0], n.children[2]
                if fmt.type == token.STRING and self.plain_literal(fmt) and not self.literal_is_binary(fmt):
                    items = rhs.children[1].children[0::2] if (rhs.type == syms.atom and len(rhs.children) == 3 and rhs.children[1].type == syms.testlist_gexp) else [rhs]
                    bad = [x for x in items if self.is_bytes(x)]
                    if bad:
                        self.ann.add(n, "bytes-str", f"formats bytes `{snippet(bad[0], 30)}` into text: Python 3 inserts \"b'...'\"; decode it first.")

    def leftovers(self) -> None:
        for leaf in list(walk(self.tree)):
            if leaf.type == token.STRING and self.plain_literal(leaf) and self.literal_is_binary(leaf):
                self.ann.add(leaf, "bytes-str", f"{snippet(leaf, 30)} holds \\x80-\\xff byte escapes: Python 3 reads it as text (U+0080-U+00FF). Use a b'' literal for binary data, or real Unicode text.")

    def _concat(self, n: Base) -> None:
        ops = {c.value for c in n.children[1::2]}
        if ops != {"+"}:
            return
        operands = list(n.children[0::2])
        if not any(self.is_bytes(c) for c in operands):
            return
        unknown = []
        for c in operands:
            if self.promote_operand(c) or self.is_bytes(c):
                continue
            unknown.append(c)
        if unknown:
            self.ann.add(n, "bytes-str", "mixes bytes with " + ", ".join(f"`{snippet(u, 30)}`" for u in unknown[:3]) +
                         " which pyporter cannot prove are bytes; Python 3 raises TypeError for bytes + str (use .encode()).")

    def _assign(self, n: Base) -> None:
        ch = n.children
        if ch[1].type == token.EQUAL:
            targets = ch[:-1:2]
            value = ch[-1]
            if all(t.type == token.NAME for t in targets) and any(self.var_key(t) in self.bytes_vars for t in targets):
                if value.type in (token.STRING, syms.term, syms.atom, syms.arith_expr) or _is_chr_call(value):
                    self.promote_operand(value)
        elif getattr(ch[1], "value", None) in ("+=",) and ch[0].type == token.NAME and self.var_key(ch[0]) in self.bytes_vars:
            if self.var_key(ch[0]) in self.text_reassigned and self._assign_type_before(ch[0]) == "text":
                return  # at this point in the flow the name holds text (str += str is fine)
            value = ch[2]
            if not self.promote_operand(value) and not self.is_bytes(value):
                if value.type != syms.arith_expr:
                    self.ann.add(n, "bytes-str", f"`{ch[0].value}` is bytes; appending `{snippet(value, 30)}` raises TypeError if it is str (use .encode()).")

    def _compare(self, n: Base) -> None:
        a, op, b = n.children
        opv = str(op).strip()
        if opv not in ("==", "!=", "in", "not in"):
            return
        if self.is_bytes(b) and a.type == token.STRING:
            self.promote(a)
        elif self.is_bytes(a) and b.type == token.STRING:
            self.promote(b)

    def _calls(self, n: Base) -> None:
        ch = n.children
        for i in range(1, len(ch)):
            if not is_call_trailer(ch[i]):
                continue
            args = call_args(ch[i])
            name = dotted_name(n, i)
            # ord(data[i]) -> data[i]; ord(x) for x in <bytes> -> x (byte iteration yields int)
            if name == "ord" and i == 1 and len(args) == 1 and len(ch) == 2:
                arg = args[0]
                drop = False
                if arg.type == syms.power and arg.children[-1].type == syms.trailer and arg.children[-1].children[0].type == token.LSQB and not _is_slice(arg.children[-1]):
                    sub = self.view(arg, len(arg.children) - 1)
                    drop = sub is not None and self.is_bytes(sub)
                elif arg.type == token.NAME:
                    it = self._loop_iter_for(arg)
                    drop = it is not None and self.is_bytes(it)
                if drop:
                    new = arg.clone()
                    new.prefix = n.prefix
                    n.replace(new)
                    self.stats["bytes-ord"] = self.stats.get("bytes-ord", 0) + 1
                    return
            # bytearray(<str>) / bytes(<str>) need an encoding in Python 3
            if name in ("bytearray", "bytes") and i == 1 and len(ch) == 2 and len(args) == 1:
                arg = args[0]
                if arg.type != syms.argument:
                    if self.promote_operand(arg):  # str literal -> b"..."
                        return
                    if self.is_text(arg):
                        self.encode_in_place(arg)
                        return
                # int / iterable-of-int / unprovable: leave it (bytes/bytearray of those is valid)
                continue
            # str(<bytes>) -> <bytes>.decode(): Python 2 str(bytes) was identity; Python 3 gives "b'...'"
            if name == "str" and i == 1 and len(ch) == 2 and len(args) == 1:
                arg = args[0]
                if arg.type != syms.argument and self.is_bytes(arg):
                    text = code_text(arg)
                    if arg.type == token.NAME or (arg.type == syms.power and not any(c.type == token.DOUBLESTAR for c in arg.children)):
                        new = parse_expr(f"{text}.decode('latin-1')")
                    else:
                        new = parse_expr(f"({text}).decode('latin-1')")
                    new.prefix = n.prefix
                    n.replace(new)
                    self.stats["bytes-str-decode"] = self.stats.get("bytes-str-decode", 0) + 1
                    return
            if name in NEEDS_BYTES_FUNCS and args:
                first = args[1] if name == "struct.unpack" and len(args) > 1 else args[0]
                if name == "struct.unpack" and len(args) < 2:
                    continue
                if first.type == token.STRING:
                    self.promote(first)
                elif first.type == syms.argument or self.is_bytes(first) or self.promote_operand(first):
                    pass
                elif self.is_text(first):
                    self.encode_in_place(first)
                else:
                    self.ann.add(n, "bytes-str", f"{name}() needs bytes in Python 3: make sure `{snippet(first, 30)}` is bytes (e.g. .encode()).")
                continue
            if name in RE_FUNCS and len(args) >= 2:
                subject_idx = 2 if name.endswith(("sub", "subn")) else 1
                if len(args) > subject_idx and self.is_bytes(args[subject_idx]):
                    for a in args[:subject_idx]:
                        if a.type == token.STRING:
                            self.promote(a)
                continue
            if (name in URLOPEN_FUNCS or (i >= 2 and is_attr_trailer(ch[i - 1]) and ch[i - 1].children[1].value == "open"
                    and ch[0].type == token.NAME and self.var_key(ch[0]) in self.opener_vars and i == 2)) and len(args) >= 2:
                data = args[1]
                if data.type == syms.argument or self.is_bytes(data) or self.promote_operand(data):
                    continue
                if self.is_text(data):
                    self.encode_in_place(data)
                else:
                    self.ann.add(n, "bytes-str", f"POST data must be bytes in Python 3: encode `{snippet(data, 30)}` (e.g. urlencode(...).encode()).")
                continue
            if i >= 2 and is_attr_trailer(ch[i - 1]):
                meth = ch[i - 1].children[1].value
                receiver = self.view(n, i - 1)
                if receiver is None:
                    continue
                if meth in BYTES_ARG_METHODS and self.is_bytes(receiver):
                    for a in args:
                        self.promote_operand(a) if a.type == token.STRING else None
                elif meth in SEND_METHODS_ALWAYS or (meth == "send" and self.uses_socket) or (meth in PWN_SEND_METHODS and self.uses_pwn):
                    for a in args[:1] if meth not in ("sendafter", "sendlineafter", "sendthen", "sendlinethen") else args[:2]:
                        if a.type == syms.argument:
                            continue
                        if self.promote_operand(a) or self.is_bytes(a):
                            continue
                        if self.is_text(a):
                            self.encode_in_place(a)
                            continue
                        self.ann.add(n, "bytes-str", f".{meth}() sends bytes in Python 3: make sure `{snippet(a, 30)}` is bytes (e.g. .encode()).")
                elif meth == "write" and receiver.type == token.NAME and self.var_key(receiver) in self.binfile_vars:
                    for a in args[:1]:
                        if not self.promote_operand(a) and not self.is_bytes(a):
                            self.ann.add(n, "bytes-str", f"file opened in binary mode: .write() needs bytes, check `{snippet(a, 30)}`.")
                elif meth == "read" and receiver.type == token.NAME and self.var_key(receiver) in self.response_vars:
                    self.ann.add(n, "bytes-str", "HTTP response bodies are bytes in Python 3: add .decode('utf-8', 'replace') if this is handled as text.")
                elif meth == "join" and receiver.type == token.STRING and args and self.is_bytes(args[0]):
                    self.promote(receiver)


def _leaves_of(nodes):
    for n in nodes:
        for x in walk(n):
            if not x.children:
                yield x


def _lineno(node: Base) -> Optional[int]:
    try:
        ln = node.get_lineno()
    except Exception:
        return None
    return ln or None


def _call_text_mode(call_trailer: Base) -> bool:
    """True if a call passes text/encoding keywords (so its result is str, not bytes)."""
    for a in call_args(call_trailer):
        if a.type == syms.argument and a.children and a.children[0].type == token.NAME \
                and a.children[0].value in ("text", "universal_newlines", "encoding", "errors"):
            return True
    return False


def _imports_pwn(tree: Base) -> bool:
    for n in tree.children:
        s = str(n)
        if "import" in s and ("pwn" in s.split()):
            return True
        if s.lstrip().startswith("from pwn import"):
            return True
    return False


def _is_chr_call(node: Base) -> bool:
    return node.type == syms.power and node.children[0].type == token.NAME and node.children[0].value == "chr"


def _is_slice(trailer: Base) -> bool:
    inner = trailer.children[1] if len(trailer.children) == 3 else None
    if inner is None:
        return False
    return inner.type == syms.subscript and any(c.type == token.COLON for c in inner.children) or inner.type == token.COLON


def _mode_arg(call_trailer: Base) -> Optional[str]:
    args = call_args(call_trailer)
    mode = None
    if len(args) >= 2 and args[1].type == token.STRING:
        mode = args[1].value
    for a in args:
        if a.type == syms.argument and a.children[0].type == token.NAME and a.children[0].value == "mode" and a.children[2].type == token.STRING:
            mode = a.children[2].value
    if mode is None:
        return None
    return mode.strip("'\"uUbBrR")


def _is_binary_open(name_node: Base, call: Base) -> bool:
    if name_node.type != token.NAME or name_node.value not in ("open", "file", "io.open") or not is_call_trailer(call):
        return False
    m = _mode_arg(call)
    return m is not None and "b" in m


def _is_binary_open_expr(node: Base) -> bool:
    return node.type == syms.power and len(node.children) == 2 and _is_binary_open(node.children[0], node.children[1])


def run(tree: Base, ann: Annotator, future: frozenset, encoding: str, stats: dict) -> None:
    BytesInference(tree, future, encoding, ann, stats).run()
