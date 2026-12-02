"""Hostile / malformed input: pyporter must never execute input and never crash."""

import os
import time

import pytest

from pyporter.cli import main
from pyporter.engine import PortOptions, port_bytes, port_source

pytestmark = pytest.mark.adversarial


def test_input_code_is_never_executed(tmp_path):
    marker = tmp_path / "PWNED"
    payload = (
        "import os\n"
        f"open({str(marker)!r}, 'w').write('x')\n"
        f"os.system('touch {marker}')\n"
        "class M(type):\n"
        f"    def __new__(m, *a): open({str(marker)!r}, 'w')\n"
        "__metaclass__ = M\n"
        "exec \"open('%s', 'w')\" % 'x'\n"
        f"print eval(\"__import__('os').system('touch {marker}')\")\n"
    )
    src = tmp_path / "evil.py"
    src.write_text(payload)
    assert main([str(src), "--report", "none"]) == 0
    assert not marker.exists()
    assert (tmp_path / "evil.py3.py").exists()


def test_deeply_nested_expression_does_not_crash():
    src = "x = " + "(" * 3000 + "1" + ")" * 3000 + "\n"
    r = port_source(src)
    assert r.output is not None or r.errors  # either ported or a clean error, never an exception


def test_deeply_nested_blocks():
    src = "".join("    " * i + "if x:\n" for i in range(90)) + "    " * 90 + "pass\n"
    r = port_source(src)
    assert r.output is not None or r.errors


def test_size_limit(tmp_path):
    r = port_bytes(b"x = 1\n" * 100, "big.py", PortOptions(max_bytes=50))
    assert r.errors and "limit" in r.errors[0]
    big = tmp_path / "big.py"
    big.write_bytes(b"x = 1\n" * 100)
    assert main([str(big), "--max-bytes", "50", "--report", "none"]) == 1


@pytest.mark.parametrize("data", [
    b"",
    b"\n\n",
    b"# only a comment",
    b"\x00\x01\x02binary\xff\xfe",
    b"\xff\xfe\x00p\x00r\x00i\x00n\x00t\x00",
    b"# -*- coding: bogus-codec -*-\nprint 1\n",
    b"# -*- coding: latin-1 -*-\ns = '\xe9'\n",
    b"s = '\xe9\xe8'\n",
    b"\xef\xbb\xbfprint 'bom'\n",
    b"def f(:\n",
    b"x = '''unterminated\n",
    b"x = f'{y}'\n",
    b"async def f():\n    await g()\n",
    b"if True:\n  x = 1\n\ty = 2\n",
    b"print 'a' if 1 else 'b'\n",
    b"x = (yield)\n",
    b"lambda: (yield)\n",
    b"\r\r\rprint 1\r",
    b"class A:\n    def __cmp__(self, o): return 0\n",
    b"x = cmp\n",
    b"from __future__ import braces\n",
    "x = 1 \u00b9 2\n".encode(),  # unknown operator char (pgen KeyError)
    "print \u00bd\n".encode("latin-1"),
])
def test_malformed_inputs_never_raise(data):
    r = port_bytes(data, "x.py")
    assert r.output is not None or r.errors
    if r.output is not None and not r.errors:
        compile(r.output, "x.py", "exec", flags=0x400, dont_inherit=True)  # ast.PyCF_ONLY_AST


def test_long_string_literal_is_linear_time():
    lit = "\\" + "\\d" * 200_000
    src = f'x = "{lit}"\n'.encode()
    t = time.perf_counter()
    r = port_bytes(src, "s.py")
    assert r.ok
    assert time.perf_counter() - t < 20


def test_many_divisions_scale():
    src = "".join(f"v{i} = a{i} / {i + 1}\n" for i in range(2000))
    t = time.perf_counter()
    r = port_source(src)
    assert r.ok and len(r.todos) == 2000
    assert time.perf_counter() - t < 30


def test_todo_messages_cannot_inject_code():
    # a crafted literal ends up in a TODO comment; it must stay on the comment line
    src = 'import struct\ndef f(x):\n    return struct.pack("<I", 1) + x["\\n__import__(\'os\')"]\n'
    r = port_source(src)
    for line in r.output.splitlines():
        if "__import__" in line and "TODO" not in line:
            assert line.strip().startswith("return")


def test_fifo_input_is_rejected(tmp_path):
    fifo = tmp_path / "pipe.py"
    os.mkfifo(fifo)
    assert main([str(fifo), "--report", "none"]) == 1


def test_timeout_bounds_pathological_input(tmp_path):
    src = tmp_path / "slow.py"
    src.write_text("".join(f"v{i} = intern('a')\n" for i in range(3000)) + "".join(f"import m{i}\n" for i in range(3000)))
    t = time.perf_counter()
    assert main([str(src), "--timeout", "1", "--report", "none"]) == 1
    assert time.perf_counter() - t < 10
    assert not (tmp_path / "slow.py3.py").exists()


def test_private_file_permissions_preserved(tmp_path):
    src = tmp_path / "creds.py"
    src.write_text("PASSWORD = 'x'\nprint PASSWORD\n")
    os.chmod(src, 0o600)
    assert main([str(src), "--report", "none"]) == 0
    assert os.stat(tmp_path / "creds.py3.py").st_mode & 0o777 == 0o600
