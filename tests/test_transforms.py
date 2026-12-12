"""Targeted checks for every Python 2 -> 3 caveat pyporter handles or flags."""

import ast

import pytest

from pyporter.engine import PortOptions, port_source


def port(src, **opts):
    result = port_source(src, "t.py", PortOptions(**opts))
    assert result.ok, result.errors
    ast.parse(result.output)  # always valid Python 3
    return result


def out(src, **opts):
    return port(src, todo_comments=False, **opts).output


def cats(src, **opts):
    return {t.category for t in port(src, **opts).todos}


# --- syntax ------------------------------------------------------------------------------

@pytest.mark.parametrize("src,expected", [
    ("print 'a', 'b'\n", "print('a', 'b')\n"),
    ("print 'a',\n", "print('a', end=' ')\n"),
    ("import sys\nprint >>sys.stderr, 'x'\n", "import sys\nprint('x', file=sys.stderr)\n"),
    ("try:\n    pass\nexcept ValueError, e:\n    pass\n", "try:\n    pass\nexcept ValueError as e:\n    pass\n"),
    ("raise ValueError, 'x'\n", "raise ValueError('x')\n"),
    ("exec 'x = 1'\n", "exec('x = 1')\n"),
    ("exec code in ns\n", "exec(code, ns)\n"),
    ("x = `1`\n", "x = repr(1)\n"),
    ("x = 1 <> 2\n", "x = 1 != 2\n"),
    ("x = 0777\n", "x = 0o777\n"),
    ("x = 10L\n", "x = 10\n"),
    ("def f((a, b)):\n    return a\n", "def f(a_b):\n    (a, b) = a_b\n    return a\n"),
    ("f = lambda (a, b): a\n", "f = lambda a_b: a_b[0]\n"),
    ("x = ur'\\u00e9'\n", "x = 'é'\n"),
    ("x = u'abc'\n", "x = 'abc'\n"),
    ("class A:\n    __metaclass__ = M\n", "class A(metaclass=M):\n    pass\n"),
])
def test_syntax(src, expected):
    assert out(src) == expected


# --- builtins ------------------------------------------------------------------------------

@pytest.mark.parametrize("src,expected", [
    ("for i in xrange(3): pass\n", "for i in range(3): pass\n"),
    ("x = raw_input()\n", "x = input()\n"),
    ("x = unicode(y)\n", "x = str(y)\n"),
    ("x = isinstance(y, basestring)\n", "x = isinstance(y, str)\n"),
    ("x = long(y)\n", "x = int(y)\n"),
    ("x = unichr(65)\n", "x = chr(65)\n"),
    ("x = reduce(f, y)\n", "from functools import reduce\nx = reduce(f, y)\n"),
    ("x = map(f, y)\n", "x = list(map(f, y))\n"),
    ("x = filter(f, y)\n", "x = list(filter(f, y))\n"),
    ("x = zip(a, b)\n", "x = list(zip(a, b))\n"),
    ("x = apply(f, args)\n", "x = f(*args)\n"),
    ("x = intern(s)\n", "import sys\nx = sys.intern(s)\n"),
    ("f = file('x')\n", "f = open('x')\n"),
    ("x = it.next()\n", "x = next(it)\n"),
    ("x = d.has_key(k)\n", "x = k in d\n"),
    ("x = d.iteritems()\n", "x = iter(d.items())\n"),
    ("for k, v in d.iteritems(): pass\n", "for k, v in d.items(): pass\n"),
    ("x = d.keys()\n", "x = list(d.keys())\n"),
    ("import sys\nx = sys.maxint\n", "import sys\nx = sys.maxsize\n"),
])
def test_builtins(src, expected):
    assert out(src) == expected


def test_file_shadowing_is_respected():
    assert "file(" in out("def file(x): return x\ny = file(1)\n")


def test_input_is_flagged_not_eval_wrapped():
    o = port("x = input('n: ')\n").output
    assert "x = input('n: ')" in o and "= eval(" not in o and "TODO(pyporter): [input]" in o


# --- division ----------------------------------------------------------------------------

@pytest.mark.parametrize("src,expected", [
    ("x = 7 / 2\n", "x = 7 // 2\n"),
    ("x = 7.0 / 2\n", "x = 7.0 / 2\n"),
    ("x = len(a) / 2\n", "x = len(a) // 2\n"),
    ("n = 10\nn /= 3\n", "n = 10\nn //= 3\n"),
    ("t = 0\nfor i in range(9):\n    t += i\nx = t / 2\n", "t = 0\nfor i in range(9):\n    t += i\nx = t // 2\n"),
    ("x = float(a) / b\n", "x = float(a) / b\n"),
    ("import time\nx = time.time() / 60\n", "import time\nx = time.time() / 60\n"),
    ("from __future__ import division\nx = 7 / 2\n", "x = 7 / 2\n"),
])
def test_division_proven(src, expected):
    assert out(src) == expected


def test_division_unknown_is_flagged():
    r = port("def f(a, b):\n    return a / b\n")
    assert "a / b" in r.output and any(t.category == "division" for t in r.todos)


def test_division_safe_mode_uses_helper():
    o = out("def f(a, b):\n    return a / b * 2\n", division="safe")
    assert "return _py2_div(a, b) * 2" in o and "def _py2_div(a, b):" in o
    ns = {}
    exec(compile(o, "t", "exec"), ns)  # our own generated test code
    assert ns["f"](7, 2) == 6 and ns["f"](7.0, 2) == 7.0


def test_division_safe_augassign():
    o = out("def f(x, y):\n    x /= y\n    return x\n", division="safe")
    assert "x = _py2_div(x, y)" in o


# --- strings / bytes ---------------------------------------------------------------------

@pytest.mark.parametrize("src,expected", [
    ('p = "C:\\New"\n', 'p = "C:\\\\New"\n'),
    ('r = "\\d+"\n', 'r = "\\\\d+"\n'),
    ('b = "\\u1234"\n', 'b = "\\\\u1234"\n'),
    ('x = b"caf\\xe9"\n', 'x = b"caf\\xe9"\n'),
])
def test_string_escapes(src, expected):
    assert out(src) == expected


def test_bytes_inference_exploit_pattern():
    src = (
        "import struct\n"
        "buf = 'A' * 10 + struct.pack('<I', 1) + '\\x90' * 4\n"
        "x = ord(buf[0])\n"
        "pkt = '\\x01' + chr(2)\n"
        "z = pkt + buf\n"
    )
    o = out(src)
    assert "buf = b'A' * 10 + struct.pack('<I', 1) + b'\\x90' * 4" in o
    assert "x = buf[0]" in o
    assert "pkt = b'\\x01' + bytes([2])" in o


def test_bytes_socket_send_text_is_encoded():
    o = out("import socket, sys\ns = socket.socket()\nuser = sys.argv[1]\ns.send('USER ' + user + '\\r\\n')\n")
    assert "s.send(('USER ' + user + '\\r\\n').encode())" in o


def test_bytes_recv_comparisons_promoted():
    o = out("import socket\ns = socket.socket()\nd = s.recv(10)\nif '220' in d and d.startswith('2'): pass\n")
    assert "b'220' in d" in o and "d.startswith(b'2')" in o


def test_bytes_mixing_unknown_is_flagged():
    assert "bytes-str" in cats("import struct\ndef f(x):\n    return struct.pack('<I', 1) + x\n")


def test_hashlib_literal_and_text():
    o = out("import hashlib\na = hashlib.md5('abc')\np = raw_input()\nb = hashlib.sha1(p)\n")
    assert "hashlib.md5(b'abc')" in o and "hashlib.sha1(p.encode())" in o


def test_codecs():
    o = out("x = s.encode('hex')\ny = s.decode('hex')\nz = s.encode('rot13')\n")
    assert "binascii.hexlify(s).decode('ascii')" in o and "binascii.unhexlify(s)" in o and "codecs.encode(s, 'rot13')" in o
    assert o.startswith("import binascii\nimport codecs\n") or "import binascii" in o


def test_bytes_inference_can_be_disabled():
    o = out("import struct\nb = 'A' + struct.pack('<I', 1)\n", bytes_inference=False)
    assert "b = 'A' +" in o


# --- dicts / iterators ---------------------------------------------------------------------

def test_dict_mutation_during_iteration_gets_list_copy():
    o = out("for k in d.keys():\n    del d[k]\nfor k, v in d.iteritems():\n    d.pop(k)\n")
    assert "for k in list(d.keys()):" in o and "for k, v in list(d.items()):" in o


def test_map_multiple_iterables_flagged():
    assert "iterators" in cats("x = map(f, a, b)\n")


# --- cmp / sorting -------------------------------------------------------------------------

def test_cmp_builtin_inline_and_helper():
    o = out("x = cmp(a, b)\ny = cmp(f(a), g(b))\n")
    assert "x = ((a > b) - (a < b))" in o and "y = _py2_cmp(f(a), g(b))" in o


def test_sort_cmp_keyword_and_positional():
    o = out("l.sort(mycmp)\nm = sorted(l, cmp=mycmp, reverse=True)\n")
    assert "l.sort(key=functools.cmp_to_key(mycmp))" in o
    assert "sorted(l, key=functools.cmp_to_key(mycmp), reverse=True)" in o
    assert "import functools" in o


def test_cmp_method_gets_rich_comparisons():
    o = out("class V(object):\n    def __cmp__(self, o):\n        return 0\n    def __hash__(self):\n        return 1\n")
    for m in ("__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__"):
        assert f"def {m}(self, other):" in o


def test_eq_without_hash_flagged():
    assert "hash" in cats("class V(object):\n    def __eq__(self, o):\n        return True\n")


# --- classes -------------------------------------------------------------------------------

def test_dunder_renames():
    o = out(
        "class A(object):\n"
        "    def __nonzero__(self): return True\n"
        "    def __div__(self, o): return 1\n"
        "    def __unicode__(self): return u'a'\n"
        "    def next(self): return 1\n"
    )
    for name in ("__bool__", "__truediv__", "__str__", "__next__"):
        assert f"def {name}(" in o


def test_getslice_flagged():
    assert "removed" in cats("class A(object):\n    def __getslice__(self, i, j): pass\n")


# --- stdlib ----------------------------------------------------------------------------------

@pytest.mark.parametrize("src,needle", [
    ("import urllib2\nurllib2.urlopen(u)\n", "urllib.request.urlopen(u)"),
    ("import urlparse\nurlparse.urljoin(a, b)\n", "urllib.parse.urljoin(a, b)"),
    ("import urllib\nurllib.quote(x)\n", "urllib.parse.quote(x)"),
    ("import StringIO\nStringIO.StringIO()\n", "io.StringIO()"),
    ("from cStringIO import StringIO\n", "from io import StringIO"),
    ("import ConfigParser\n", "import configparser"),
    ("import Queue\n", "import queue"),
    ("import cPickle\n", "import pickle"),
    ("import httplib\n", "import http.client"),
    ("import Tkinter\n", "import tkinter"),
    ("import itertools\nitertools.izip(a, b)\n", "zip(a, b)"),
    ("from itertools import imap\n", ""),
    ("import md5\nmd5.new(x)\n", "hashlib.md5(x)"),
    ("from sets import Set\n", "Set = set"),
    ("import exceptions\nexceptions.ValueError\n", "ValueError"),
    ("from UserDict import UserDict\n", "from collections import UserDict"),
    ("import commands\ncommands.getoutput(c)\n", "subprocess.getoutput(c)"),
    ("import string\nstring.join(l, ',')\n", "','.join(l)"),
    ("import string\nstring.letters\n", "string.ascii_letters"),
    ("import os\nos.getcwdu()\n", "os.getcwd()"),
])
def test_stdlib(src, needle):
    assert needle in out(src)


def test_removed_modules_flagged():
    assert "removed" in cats("import popen2\n")


def test_setdefaultencoding_removed():
    o = out("import sys\nreload(sys)\nsys.setdefaultencoding('utf8')\n")
    assert "setdefaultencoding" not in o.split("#")[0] and "pass" in o


@pytest.mark.parametrize("src,expected", [
    ("import sys\nx = sys.exc_value\n", "import sys\nx = sys.exc_info()[1]\n"),
    ("import sys\nx = sys.exc_type\n", "import sys\nx = sys.exc_info()[0]\n"),
    ("import sys\nx = sys.exc_traceback\n", "import sys\nx = sys.exc_info()[2]\n"),
    # trailing attribute access is preserved
    ("import sys\nx = sys.exc_value.args\n", "import sys\nx = sys.exc_info()[1].args\n"),
])
def test_sys_exc_attributes_ported(src, expected):
    assert out(src) == expected


def test_cloudme_except_exc_value_regression():
    # EDB-48389 (CloudMe 1.11.2) did `print sys.exc_value` in a bare except;
    # that attribute is gone in Python 3 and must become sys.exc_info()[1].
    o = out("import sys\ntry:\n    s.connect((ip, 8888))\nexcept:\n    print sys.exc_value\n")
    assert "sys.exc_value" not in o
    assert "print(sys.exc_info()[1])" in o


# --- misc flags ----------------------------------------------------------------------------

@pytest.mark.parametrize("src,cat", [
    ("x = round(2.5)\n", "round"),
    ("def f():\n    exec 'x = 1'\n", "exec"),
    ("x = a < None\n", "ordering"),
    ("try:\n    pass\nexcept Exception, e:\n    print e.message\n", "removed"),
    ("import pickle\npickle.load(f)\n", "pickle"),
    ("import os\nos.popen2('x')\n", "removed"),
    ("x = buffer(y)\n", "bytes-str"),
])
def test_flags(src, cat):
    assert cat in cats(src)


def test_round_exact_helper():
    o = out("x = round(2.5)\ny = round(-0.5)\nz = round(2.675, 2)\n", round="exact")
    ns = {}
    exec(compile(o, "t", "exec"), ns)
    assert (ns["x"], ns["y"], ns["z"]) == (3.0, -1.0, 2.67)


# --- structure / robustness ----------------------------------------------------------------

def test_todo_comment_indentation():
    o = port("def f(a):\n    if a:\n        pass\n    return a / 2\n").output
    lines = o.splitlines()
    i = next(i for i, l in enumerate(lines) if "TODO(pyporter)" in l)
    assert lines[i].startswith("    # TODO") and lines[i + 1] == "    return a / 2"


def test_mixed_tabs_and_spaces_normalised():
    r = port("def f():\n\tif 1:\n\t\treturn 1\n        return 2\n")
    assert "\t" not in r.output and r.changes.get("tabs") == 1


def test_crlf_preserved():
    r = port("print 'a'\r\nprint 'b'\r\n")
    assert r.output == "print('a')\r\nprint('b')\r\n"


def test_print_function_file_parses():
    assert out("from __future__ import print_function\nprint('a', end='')\n") == "print('a', end='')\n"


def test_already_python3_code_is_left_alone():
    src = "def f(x):\n    return x // 2\n"
    r = port(src)
    assert r.output == src and not r.changed


def test_import_hoisted_above_first_use():
    o = out("s = intern('x')\nimport os\n")
    assert o.index("import sys") < o.index("sys.intern")
