"""String-literal pass (runs on the Python 2 tree, before the lib2to3 fixers).

Python 2 and Python 3 disagree about what the characters inside a literal mean:

* In a Python 2 byte string, ``\\u``, ``\\U`` and ``\\N`` are *not* escapes: they are a
  literal backslash followed by a letter. In Python 3 they are escapes (and ``"C:\\New"``
  is even a SyntaxError). lib2to3 handles ``\\u``/``\\U`` but not ``\\N``.
* Unknown escapes such as ``"\\d"`` keep their backslash in both versions, but Python 3.12+
  warns about them and a future version will reject them. Doubling the backslash keeps the
  exact same value and silences the warning.
* ``ur"..."`` literals are a syntax error in Python 3 and, unlike Python 3 raw strings,
  still process ``\\uXXXX`` escapes. They are re-encoded as ordinary literals with the
  identical value.
* Non-ASCII characters in ``b"..."`` literals are a syntax error in Python 3; they are
  rewritten as ``\\xNN`` escapes of the source-encoded bytes.

All scanning is a single linear pass over each literal (no regular expressions).
"""

from __future__ import annotations

from typing import Optional, Tuple

from fissix.pgen2 import token

from ..annotate import Annotator
from ..treeutil import Base, snippet, walk

_SIMPLE_ESCAPES = set("\\'\"abfnrtv\n")
_OCTAL = set("01234567")
_HEX = set("0123456789abcdefABCDEF")


def split_literal(value: str) -> Tuple[str, str, str]:
    """Split a STRING token into (prefix, quote, inner)."""
    i = 0
    while i < len(value) and value[i] not in "'\"":
        i += 1
    prefix = value[:i]
    body = value[i:]
    if body[:3] in ('"""', "'''") and len(body) >= 6:
        quote = body[:3]
    else:
        quote = body[:1]
    inner = body[len(quote) : len(body) - len(quote)]
    return prefix, quote, inner


def fix_escapes(inner: str, unicode_mode: bool) -> Tuple[str, bool, bool]:
    """Double the backslash of every escape that Python 2 treated literally.

    Returns (new_inner, changed, has_high_byte_escape).
    """
    out = []
    i = 0
    n = len(inner)
    changed = False
    high = False
    while i < n:
        ch = inner[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= n:  # dangling backslash (cannot happen in a valid token)
            out.append(ch)
            i += 1
            continue
        nxt = inner[i + 1]
        if nxt in _SIMPLE_ESCAPES:
            out.append(inner[i : i + 2])
            i += 2
        elif nxt in _OCTAL:
            j = i + 1
            while j < n and j < i + 4 and inner[j] in _OCTAL:
                j += 1
            if int(inner[i + 1 : j], 8) >= 0o200:
                high = True
            out.append(inner[i:j])
            i = j
        elif nxt == "x":
            hexpart = inner[i + 2 : i + 4]
            if len(hexpart) == 2 and all(c in _HEX for c in hexpart):
                if int(hexpart, 16) >= 0x80:
                    high = True
            out.append(inner[i : i + 2])
            i += 2
        elif unicode_mode and nxt in "uUN":
            out.append(inner[i : i + 2])
            i += 2
        else:
            # Python 2 kept the backslash: make that explicit for Python 3.
            out.append("\\\\" + nxt)
            changed = True
            i += 2
    return "".join(out), changed, high


def raw_unicode_value(inner: str) -> str:
    """Value of a Python 2 ``ur''`` literal body (raw, but ``\\uXXXX``/``\\UXXXXXXXX``
    are decoded when preceded by an odd number of backslashes)."""
    out = []
    i = 0
    n = len(inner)
    while i < n:
        ch = inner[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        j = i
        while j < n and inner[j] == "\\":
            j += 1
        run = j - i
        if run % 2 == 1 and j < n and inner[j] in "uU":
            width = 4 if inner[j] == "u" else 8
            digits = inner[j + 1 : j + 1 + width]
            if len(digits) == width and all(c in _HEX for c in digits):
                cp = int(digits, 16)
                if cp <= 0x10FFFF:
                    out.append("\\" * (run - 1))
                    out.append(chr(cp))
                    i = j + 1 + width
                    continue
        out.append("\\" * run)
        i = j
    return "".join(out)


def encode_literal(value: str, quote: str) -> str:
    """Render ``value`` as the inside of a normal (non-raw) literal delimited by ``quote``."""
    triple = len(quote) == 3
    q = quote[0]
    out = []
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == q:
            out.append("\\" + ch)
        elif ch == "\n" and not triple:
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\0":
            out.append("\\x00")
        else:
            out.append(ch)
    return "".join(out)


def _bytes_escape_nonascii(inner: str, encoding: str) -> Optional[str]:
    out = []
    for ch in inner:
        if ord(ch) < 128:
            out.append(ch)
        else:
            try:
                data = ch.encode(encoding)
            except (UnicodeEncodeError, LookupError):
                return None
            out.extend("\\x%02x" % b for b in data)
    return "".join(out)


def run(tree: Base, ann: Annotator, future: frozenset, encoding: str, stats: dict) -> None:
    unicode_literals = "unicode_literals" in future
    for leaf in list(walk(tree)):
        if leaf.type != token.STRING:
            continue
        value = leaf.value
        prefix, quote, inner = split_literal(value)
        if not quote:
            continue
        p = prefix.lower()
        is_raw = "r" in p
        is_bytes = "b" in p
        is_unicode = "u" in p or (unicode_literals and not is_bytes)

        if is_raw and is_unicode:
            # ur'' (or r'' under unicode_literals): raw, but \u escapes are live in Py2.
            if "\\" in inner:
                val = raw_unicode_value(inner)
                if val != inner:
                    leaf.value = encode_literal(val, quote).join((quote, quote))
                    stats["ur-literal"] = stats.get("ur-literal", 0) + 1
                    continue
            if "u" in p:
                # just drop the 'u' (Py3 has no ur prefix); 'r' stays.
                leaf.value = prefix.replace("u", "").replace("U", "") + quote + inner + quote
                stats["ur-literal"] = stats.get("ur-literal", 0) + 1
            continue

        if is_raw:
            if is_bytes and any(ord(c) > 127 for c in inner):
                ann.add(leaf, "bytes-str", f"raw bytes literal {snippet(leaf, 30)} contains non-ASCII characters, which Python 3 rejects; rewrite it with \\x escapes")
            continue

        if "\\" in inner:
            new_inner, changed, high = fix_escapes(inner, unicode_mode=is_unicode)
            if changed:
                leaf.value = prefix + quote + new_inner + quote
                inner = new_inner
                stats["escape"] = stats.get("escape", 0) + 1
        else:
            high = False

        if is_bytes and any(ord(c) > 127 for c in inner):
            esc = _bytes_escape_nonascii(inner, encoding)
            if esc is not None:
                leaf.value = prefix + quote + esc + quote
                stats["bytes-nonascii"] = stats.get("bytes-nonascii", 0) + 1
            else:
                ann.add(leaf, "bytes-str", "bytes literal has characters that cannot be encoded; fix by hand")
        # High-byte escapes / non-ASCII text in plain Py2 str literals are handled by the
        # bytes-inference pass, which knows whether the literal is used as binary data.
