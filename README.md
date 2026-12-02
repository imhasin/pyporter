# pyporter

A static, safety-first **Python 2 → Python 3 porter**. It runs the proven lib2to3 fixers (via
[`fissix`](https://pypi.org/project/fissix/), so it works on Python 3.13+ where `lib2to3` is gone)
and adds its own type-aware passes for the caveats those fixers miss or get wrong:
classic integer division, bytes vs. str, `cmp`, `__cmp__`, the `string` module, codec methods,
escape sequences, mixed tabs, dict mutation while iterating, and more.

Each file is parsed, rewritten, **validated as Python 3**, and written to a **new file**. pyporter
never executes, `eval`s, or imports the code it ports. Where a change cannot be proven correct,
it leaves a `# TODO(pyporter): [category] ...` comment at the exact statement and lists it in
the report.

```console
$ pyporter exploit.py
exploit.py -> exploit.py3.py: 27 changes, 1 TODOs
  exploit.py3.py:31: [bytes-str] `"[*] Banner: " + banner` is bytes in Python 3: print() shows b'...'; ...
pyporter: 1 file(s), 1 changed, 0 failed, 27 changes, 1 TODOs to review
```

Contents: [1. What and why](#1-what-and-why) · [2. Benchmark and capability matrix](#2-benchmark-and-capability-matrix) ·
[3. Manual](#3-manual) · [4. Methodology and usage](#4-methodology-and-usage)

---

## 1. What and why

### The problem

`2to3` handles syntax well (print, `except X, e`, `<>`, backticks, renamed modules) but it is
purely syntactic. It cannot tell whether `a / b` was integer division, whether `"A" * 100 + eip`
is binary data, or that `"C:\New"` becomes a `SyntaxError`. The result often *parses* but behaves
differently, and nothing tells you where. It also left the standard library in Python 3.13.

`futurize` and `modernize` aim at code that runs on **both** Python 2 and 3. They lean on runtime
compatibility libraries (`future`/`past`, `six`) and share the same lib2to3 blind spots.

pyporter targets a clean, Python 3-only result with no runtime dependency:

| | 2to3 | futurize | modernize | **pyporter** |
|---|---|---|---|---|
| Goal | Py3 only | Py2+Py3 via `future` | Py2+Py3 via `six` | **Py3 only** |
| Runtime dependency added | none | `future` | `six` | **none** (tiny inline helpers only when asked) |
| Runs on Python 3.13+ | no (lib2to3 removed) | no (needs lib2to3) | yes (fissix) | **yes** (fissix) |
| Writes over your input | yes (`-w`, keeps `.bak`) | yes | yes | **never** (new file / dir) |
| Validates its own output | no | no | no | **yes** (parsed as Py3, warnings reported) |
| Marks what it could not prove | a few log lines | a few log lines | a few log lines | **inline TODO comments + text/JSON report** |
| `input()` | wraps in `eval()` | wraps in `eval()` | wraps in `eval()` | **flags it, never adds `eval`** |

### What it handles automatically

| Caveat | What pyporter does |
|---|---|
| `print` statement, `>>f`, trailing comma | `print()` with `file=` / `end=` (lib2to3) |
| `except E, e` / `raise E, v` / `raise E, v, tb` | `as` / `E(v)` / `.with_traceback(tb)` (lib2to3) |
| `exec` statement, backticks, `<>`, octal `0777`, `10L` | `exec()`, `repr()`, `!=`, `0o777`, `10` (lib2to3) |
| tuple parameters `def f((a, b))`, `lambda (a, b):` | unpacked in the body, with a readable name (`a_b`) instead of `xxx_todo_changeme` |
| `xrange`, `raw_input`, `unicode`, `unichr`, `basestring`, `long`, `intern`, `apply`, `reduce`, `execfile`, `reload` | renamed / imported (lib2to3) |
| `file(...)`, `isinstance(x, file)` | `open(...)`, `io.IOBase` |
| `buffer(x)` | `memoryview(x)` + review note |
| **classic division** `/`, `/=` | `//` when both operands are provably int; untouched when either is provably float; otherwise TODO, or an exact `_py2_div()` helper with `--division safe` |
| `from __future__ import division` | respected (no division rewrite) |
| `dict.has_key`, `iteritems/iterkeys/itervalues`, `viewkeys…`, `keys()` returning a list | `in`, `items()`, `list(d.keys())` where a list is needed (lib2to3) |
| **mutating a dict while looping over `keys()`/`items()`** | `list(...)` copy added only when the loop body mutates that dict |
| `map`/`filter`/`zip` returning lists | `list(...)` or comprehension where a list is needed (lib2to3) |
| **`cmp(a, b)`** | `((a > b) - (a < b))`, or a `_py2_cmp` helper when arguments have side effects |
| **`sort(cmp=f)`, `sort(f)`, `sorted(x, f)`, `sorted(cmp=, key=)`** | `key=functools.cmp_to_key(f)`, composed correctly with `key=` |
| **`__cmp__`** | rich comparison methods generated that delegate to it |
| `__nonzero__`, `next()` method, `__metaclass__` | `__bool__`, `__next__`, `metaclass=` (lib2to3) |
| **`__div__/__idiv__/__rdiv__`** | renamed to the `truediv` variants |
| **`__unicode__` + byte-returning `__str__`** | `__str__` + `__bytes__` |
| **escape sequences** `"C:\New"`, `"\d"`, `"\u1234"` in byte strings | backslashes doubled so the value is unchanged (2to3 emits a `SyntaxError` for `\N`) |
| **`ur"\u00e9\d"`** | re-encoded as a normal literal with the identical value |
| `u''` / `b''` literals, non-ASCII bytes literals | `''`, `b''`, non-ASCII bytes turned into `\xNN` escapes |
| **bytes vs. str around binary data** | literals promoted to `b''` when combined with `struct.pack`, `socket.recv`, shellcode `"\x90"`, hashes, base64, binary files; `ord(data[i])` → `data[i]`; `chr(n)` in bytes → `bytes([n])`; text sent to sockets / hashes / POST data gets `.encode()` |
| **codec methods** `.encode('hex'/'base64'/'zlib'/'bz2'/'rot13')` | `binascii` / `base64` / `zlib` / `bz2` / `codecs` calls |
| **`string` module functions** `string.join/split/upper/atoi/zfill/...`, `string.letters` | str methods / `int()` / `ascii_letters` |
| `sys.maxint`, `sys.setdefaultencoding`, `sys.exc_clear` | `sys.maxsize`; removed calls replaced by `pass` with a comment |
| stdlib moves: `urllib/urllib2/urlparse`, `StringIO/cStringIO`, `ConfigParser`, `Queue`, `cPickle`, `httplib`, `Tkinter`, `cookielib`, `commands`, `itertools.izip/imap/ifilter`, … | new names (lib2to3) |
| **modules lib2to3 does not map**: `md5`, `sha`, `sets`, `exceptions`, `UserDict` | `hashlib`, built-in `set`/`frozenset`, built-in exceptions, `collections` |
| implicit relative imports | explicit `from . import x` when the sibling module exists (lib2to3) |
| **mixed tabs and spaces** (TabError in Py3) | expanded with Python 2's tab-stop rule |
| **imports added after their first use** (a lib2to3 bug with mid-file imports) | hoisted; duplicate imports removed |
| `round()` | TODO by default; `--round exact` uses a helper with Python 2 semantics |

### What it flags for review (`# TODO(pyporter): [category]`)

| Category | When |
|---|---|
| `division` | `/` whose operand types cannot be proven (default mode) |
| `bytes-str` | bytes mixed with values it cannot prove are bytes, bytes printed or `%`-formatted into text, HTTP response bodies, literals with `\x80-\xff` escapes outside a binary context |
| `input` | Python 2 `input()` (it evaluated the text; never auto-wrapped in `eval`) |
| `round` | `round()` (ties-to-even and int result in Py3) unless `--round exact` |
| `cmp` / `hash` | `__cmp__` handled; classes defining `__eq__`/`__cmp__` without `__hash__` become unhashable |
| `iterators` | `map(f, a, b)` with several iterables (Py2 padded with `None`) |
| `exec` | `exec` inside a function (can no longer create locals) |
| `ordering` | `<`/`>` comparisons with `None` |
| `removed` | `e.message`, `__getslice__`, `__coerce__`, `__oct__/__hex__`, `os.popen2`, removed modules (`popen2`, `rfc822`, `new`, …), `coerce()`, `os.path.walk` |
| `pickle` | `pickle.load(s)`, which needs `encoding='latin1'` for Python 2 pickles |
| `stdlib` | `UserDict.DictMixin` and similar partial mappings |
| lib2to3 fixer names (`map`, `raise`, `except`, `metaclass`, …) | warnings lib2to3 itself emits (e.g. string exceptions) |

---

## 2. Benchmark and capability matrix

`bench/run_benchmark.py` ports every fixture in `tests/fixtures/cases/` with each tool, then checks
that the output **parses** as Python 3 and that it **runs and prints exactly what the Python 2
program printed** (recorded in `<case>.expected`). Two realistic exploit-style scripts are
checked for syntax only.

Results (Python 3.11.18 runner, `future` 1.0.0, `modernize` 0.8.0 with `six`):

| tool | valid Python 3 | behaves like Python 2 | total time (s) |
|---|---|---|---|
| **pyporter --safe** | **21/21** | **19/19** | 3.1 |
| **pyporter** (default) | **21/21** | **16/19** (other 3 carry the TODO that names the gap) | 3.3 |
| futurize | 19/21 | 8/19 | 3.4 |
| 2to3 | 19/21 | 7/19 | 2.7 |
| modernize | 19/21 | 5/19 | 2.6 |

Per-fixture breakdown: [`bench/RESULTS.md`](bench/RESULTS.md).

**Read these numbers with care.** The fixtures were written to exercise the caveats in this README,
so they measure *coverage of known porting traps*, not performance on arbitrary code. The
`.expected` outputs were worked out by hand from Python 2.7 semantics (a Python 2 interpreter was
not available in the build environment). Default mode deliberately misses three fixtures: it refuses
to guess integer division for unknown types and `round()` semantics, and flags them instead.

Reproduce:

```console
python3.11 -m venv .venv311 && .venv311/bin/pip install future modernize six
python bench/run_benchmark.py --runner .venv311/bin/python
```

---

## 3. Manual

### Install

```console
pipx install git+https://github.com/imhasin/pyporter     # or: pip install .
pyporter --version
```

Requires Python 3.9+ and `fissix` (installed automatically).

### Synopsis

```
pyporter [options] PATH [PATH ...]
```

| Input | Output (default) |
|---|---|
| `file.py` | `file.py3.py` next to it |
| `directory/` | `directory_py3/` next to it, mirroring the tree |
| `-` | read stdin, write stdout |

Inputs are never overwritten. An existing output is not replaced unless `--force` is given,
and even with `--force` the input file itself is refused as a destination.

### Options

| Option | Meaning |
|---|---|
| `-o, --output FILE` | output file (single input file only) |
| `-d, --output-dir DIR` | write ported files under `DIR`, mirroring the input layout; must not be inside the input directory |
| `--suffix SUF` | suffix for outputs written next to the input (default `.py3.py`) |
| `--stdout` | print the ported source instead of writing (single file) |
| `-f, --force` | overwrite existing *output* files |
| `-n, --dry-run` | port and report, write nothing |
| `--diff` | print a unified diff per file |
| `--copy-other` | directory mode: also copy non-Python files |
| `--exclude GLOB` | skip matching relative paths or file names (repeatable) |
| `--division {auto,safe}` | `auto` (default): `//` when provably int, keep `/` when provably float, TODO otherwise. `safe`: wrap unprovable divisions in `_py2_div(a, b)` (exact Python 2 behaviour) |
| `--round {flag,exact}` | `flag` (default): TODO on `round()`. `exact`: `_py2_round()` helper (float result, ties away from zero) |
| `--safe` | shorthand for `--division safe --round exact` |
| `--no-bytes-inference` | turn off `b''` promotion and the `chr`/`ord`/`.encode()` rewrites |
| `--no-todo-comments` | keep TODOs out of the code (still in the report) |
| `--max-bytes N` | skip inputs larger than N bytes (default 4 MiB) |
| `--timeout S` | give up on a single file after S seconds (default 120, `0` = no limit; POSIX) |
| `--report {text,json,none}` | report format on stderr (default `text`) |
| `--report-file FILE` | write the report to a file |
| `--strict` | exit 3 if any TODO was emitted (CI gate) |
| `-q, --quiet` | only report errors |
| `--list-fixers` | list pyporter passes and lib2to3 fixers |

Exit status: `0` success · `1` a file failed to read, parse, port, validate or write · `2` usage
error · `3` `--strict` and TODOs were emitted · `130` interrupted.

### Examples

```console
pyporter exploit.py                       # -> exploit.py3.py
pyporter -o exploit3.py exploit.py        # explicit output
pyporter -d ported/ legacy_project/       # whole tree
pyporter --safe app.py                    # exact Py2 division and round() via helpers
pyporter --diff --dry-run app.py          # preview only
pyporter --report json --report-file review.json -d out/ src/
grep -rn "TODO(pyporter)" out/            # walk the review list
cat old.py | pyporter - > new.py
```

### JSON report

```json
{
  "version": "1.0.0",
  "files": [{
    "file": "app.py", "output": "app.py3.py", "ok": true, "changed": true,
    "grammar": "python2", "encoding": "utf-8",
    "changes": {"lib2to3:print": 9, "division-floor": 2, "bytes-literal": 4},
    "todos": [{"line": 12, "output_line": 14, "category": "division", "message": "..."}],
    "errors": [], "warnings": []
  }],
  "summary": {"files": 1, "failed": 0, "changed": 1, "todos": 1, "changes": 15}
}
```

`line` is the line in the input; `output_line` is where the TODO comment landed in the output.

### Python API

```python
from pyporter import port_source, PortOptions

result = port_source(py2_text, "app.py", PortOptions(division="safe"))
result.output     # Python 3 source (None on failure)
result.todos      # [Todo(line, category, message, output_line)]
result.changes    # {"lib2to3:print": 3, "division-floor": 1, ...}
result.errors     # parse / validation errors
```

`port_bytes(data, filename, options)` does the same from raw bytes, honouring coding cookies.

---

## 4. Methodology and usage

### Pipeline

```
bytes ─ decode (PEP 263 cookie, BOM, latin-1 fallback)
      ─ normalise newlines; expand tabs if the file mixes tabs and spaces
      ─ parse with the Python 2 grammar (fissix/lib2to3; falls back to the
        print_function and exec-function grammars for already-modernised code)
      ─ pyporter passes on the Python 2 tree
            strings → stdlib/string/codecs → builtins → cmp/sort → classes
            → dict mutation → flags → division → bytes inference
      ─ lib2to3 fixers (all default fixers except: input, idioms, ws_comma,
        set_literal, buffer, sorted, which pyporter replaces or rejects)
      ─ tidy (tuple-param names, duplicate imports, hoist imports above first use,
        insert helpers), TODO comments placed at the owning statement
      ─ validate: compile(output, PyCF_ONLY_AST): syntax errors and Python 3
        compiler warnings are reported, the code is not run
      ─ re-encode (same encoding; cookie rewritten to utf-8 if needed), restore CRLF
```

pyporter's passes run on the Python 2 tree **before** lib2to3, so they see the original names
(`xrange`, `long`, `has_key`) and the original literal prefixes.

### How division is decided

A small flow-insensitive type inference runs over each scope:

* literals: `7` int, `7.0`/`1e3` float, `1j` complex; `True/False` int
* calls: `len`, `int`, `ord`, `hash`, `.count/.find/.index` → int; `float`, `time.time`, `math.*`
  (Python 2 `math.floor` returns float), `round` (float in Python 2) → float
* names: the join of **every** binding in the scope (assignments, `+=`, `for i in range(...)`);
  any unknown binding (parameter, tuple unpacking, import, `with`, `except`) makes it unknown
* operators: int∘int stays int, float is contagious

Then `int / int` → `//`; anything with a float → `/` unchanged; anything else → TODO (or
`_py2_div` in safe mode). The analysis never guesses: a function parameter is unknown even if
every call site passes ints.

### How bytes inference works

Python 2 `str` was bytes. pyporter collects **bytes evidence**: `b''` literals, literals with
`\x80-\xff` escapes, `struct.pack`, `socket.recv`, `binascii`/`base64`/`zlib`/`bz2`, `.digest()`,
`.encode()`, binary-mode file reads, `os.urandom`, pwntools `p32/p64/flat/recv*`. It propagates
that through simple variables to a fixed point, including backwards from APIs that *require*
bytes in Python 3 (hashes, socket `send*`, `zlib.compress`, …). Then:

* plain literals combined (`+`, `*`, `==`, `in`, `.startswith`, `.split`, `.replace`, `re.*`) with
  bytes become `b''`;
* `chr(n)` inside a bytes concatenation becomes `bytes([n])`, `ord(buf[i])` becomes `buf[i]`;
* provably textual values (`raw_input()`, `sys.argv[...]`, `os.environ`, `urlencode(...)`,
  `"%s" % ...`) passed where bytes are required get `.encode()`;
* everything else that mixes bytes with an unknown value gets a `bytes-str` TODO.

Typical exploit-style code (`"A" * offset + struct.pack("<I", ret) + "\x90" * 16 + shellcode`,
`s.send(payload + "\r\n")`, `if "220" in s.recv(1024)`) ports to correct, runnable Python 3.

### Safety model

* **No execution.** Input is only tokenized and parsed. There is no `eval`, `exec`, `import`,
  `pickle`, `subprocess`, or shell anywhere in the porting path, and output validation uses
  `compile(..., ast.PyCF_ONLY_AST)`. Python 2 `input()` is flagged rather than turned into
  `eval(input())`.
* **No clobbering.** Outputs go to new files; inputs are never overwritten. Writes are atomic
  (temp file + `os.replace`), refuse to replace a symlink, and in directory mode every
  destination is re-checked to stay inside the output directory after directories are created
  (pre-planted symlinks cannot redirect writes). Symlinked files and directories in the input
  tree are skipped, and only regular files are read (no FIFOs or devices).
* **Hostile input.** Inputs are size-limited before reading (4 MiB default) and each file has a
  wall-clock limit (`--timeout`, because some lib2to3 fixers are quadratic on pathological
  files); NUL bytes, bad encodings and bad coding cookies are reported, not raised; deep nesting
  is caught; an internal error in one pass is reported as a warning and the file still ports.
  Outputs keep the input's permission bits (a `0600` script stays `0600`). All literal scanning is
  hand-written linear code (no regular expressions, so no ReDoS). TODO text is whitespace
  collapsed and length-capped so crafted literals cannot break out of the comment line.

### Recommended workflow

1. `pyporter -d out/ src/` (or `--safe` if you prefer exact semantics over idiomatic code).
2. Run your tests on Python 3.
3. Work through the review list: `grep -rn "TODO(pyporter)" out/` or the JSON report.
   Division and bytes/str items come first; they are the ones that change results silently.
4. Optionally `pyporter --strict` in CI on still-unported directories.

### Known limitations

* Inference is intra-file and flow-insensitive; attributes (`self.x`) and container contents are
  unknown, so they produce TODOs rather than rewrites.
* `isinstance(x, str)` keeps its spelling but now means text. Code that branched on Python 2
  `str` vs `unicode` needs a human decision.
* Dynamic features (`getattr` on removed names, string-built imports, `exec`'d code) are not
  analysed.
* Doctests inside docstrings are not ported.

### Development

```console
python -m venv .venv && .venv/bin/pip install -e '.[test]'
.venv/bin/python -m pytest -q
PYPORTER_UPDATE_GOLDEN=1 .venv/bin/python -m pytest tests/test_fixtures.py   # after reviewing output changes
```

Security notes: [`SECURITY.md`](SECURITY.md). License: MIT.
