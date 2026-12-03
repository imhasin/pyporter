# What it handles

## The problem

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

## What it handles automatically

| Caveat | What pyporter does |
|---|---|
| `print` statement, `>>f`, trailing comma | `print()` with `file=` / `end=` (lib2to3) |
| `except E, e` / `raise E, v` / `raise E, v, tb` | `as` / `E(v)` / `.with_traceback(tb)` (lib2to3) |
| `exec` statement, backticks, `<>`, octal `0777`, `10L` | `exec()`, `repr()`, `!=`, `0o777`, `10` (lib2to3) |
| tuple parameters `def f((a, b))`, `lambda (a, b):` | unpacked in the body, with a readable name (`a_b`) instead of `xxx_todo_changeme` |
| `xrange`, `raw_input`, `unicode`, `unichr`, `basestring`, `long`, `intern`, `apply`, `reduce`, `execfile`, `reload` | renamed / imported (lib2to3) |
| `file(...)`, `isinstance(x, file)` | `open(...)`, `io.IOBase` |
| `buffer(x)` | `memoryview(x)` + review note |
| **classic division** `/`, `/=` | `//` when both operands are provably int; untouched when either is provably float; otherwise an exact `_py2_div()` helper (default), or a TODO with `--division auto` / `--flag-only` |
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
| **bytes vs. str around binary data** | literals promoted to `b''` when combined with `struct.pack`, `socket.recv`, shellcode `"\x90"`, hashes, base64, binary files; `ord(data[i])` → `data[i]`; **`ord(x)` where `x` iterates bytes** (`ord(c) for c in data`) → `x` (byte iteration yields int); `chr(n)` in bytes → `bytes([n])`; **`count * "\x00"` padding** promoted into bytes buffers; bytes-ness back-propagated through `buf += name`; text sent to sockets / hashes / POST data gets `.encode()` |
| **`bytearray(s)` / `bytes(s)` / `str(b)`** | a text argument to `bytearray`/`bytes` is encoded (`bytearray(cmd.encode())`) or promoted (`bytearray(b'...')`); `str(x)` on provable bytes becomes `x.decode('latin-1')` (Python 2 `str(bytes)` was identity; Python 3 gives `b'...'`). `bytearray(int)` / `bytearray([...])` / generators are left alone |
| **`subprocess.check_output(...)`** | modelled as returning `bytes` (unless `text=`/`universal_newlines=`/`encoding=`), so text comparison / printing of the result is flagged or encoded |
| **codec methods** `.encode('hex'/'base64'/'zlib'/'bz2'/'rot13')`, chained `.encode('hex').decode('hex')` | `binascii` / `base64` / `zlib` / `bz2` / `codecs` calls (every call in a chain is converted) |
| **`string` module functions** `string.join/split/upper/atoi/zfill/...`, `string.letters/uppercase/lowercase`, `from string import uppercase/lowercase/letters` | str methods / `int()` / `ascii_letters` / `ascii_uppercase as uppercase` (bare uses keep working) |
| `sys.maxint`, `sys.setdefaultencoding`, `sys.exc_clear` | `sys.maxsize`; removed calls replaced by `pass` with a comment |
| **`sys.exc_type` / `sys.exc_value` / `sys.exc_traceback`** | `sys.exc_info()[0]` / `[1]` / `[2]` (the Python 2 post-mortem attributes were removed; inside an `except` handler this is the exact equivalent). Fixes PoCs like CloudMe 1.11.2 (EDB-48389) that `print sys.exc_value` in a bare `except:` |
| stdlib moves: `urllib/urllib2/urlparse`, `StringIO/cStringIO`, `ConfigParser`, `Queue`, `cPickle`, `httplib`, `Tkinter`, `cookielib`, `commands`, `itertools.izip/imap/ifilter`, … | new names (lib2to3) |
| **modules lib2to3 does not map**: `md5`, `sha`, `sets`, `exceptions`, `UserDict` | `hashlib`, built-in `set`/`frozenset`, built-in exceptions, `collections` |
| implicit relative imports | explicit `from . import x` when the sibling module exists (lib2to3) |
| **mixed tabs and spaces** (TabError in Py3) | expanded with Python 2's tab-stop rule |
| **imports added after their first use** (a lib2to3 bug with mid-file imports) | hoisted; duplicate imports removed |
| `round()` | `_py2_round()` helper with Python 2 semantics by default; `--round flag` / `--flag-only` leaves a TODO instead |

## What it flags for review (`# TODO(pyporter): [category]`)

| Category | When |
|---|---|
| `division` | `/` whose operand types cannot be proven (`--division auto` / `--flag-only` only; the default rewrites it to `_py2_div()`) |
| `bytes-str` | bytes mixed with values it cannot prove are bytes, bytes printed or `%`-formatted into text, HTTP response bodies, literals with `\x80-\xff` escapes outside a binary context |
| `input` | Python 2 `input()` (it evaluated the text; never auto-wrapped in `eval`) |
| `round` | `round()` (ties-to-even and int result in Py3), only with `--round flag` / `--flag-only` |
| `cmp` / `hash` | `__cmp__` handled; classes defining `__eq__`/`__cmp__` without `__hash__` become unhashable |
| `iterators` | `map(f, a, b)` with several iterables (Py2 padded with `None`) |
| `exec` | `exec` inside a function (can no longer create locals) |
| `ordering` | `<`/`>` comparisons with `None` |
| `removed` | `e.message`, `__getslice__`, `__coerce__`, `__oct__/__hex__`, `os.popen2`, removed modules (`popen2`, `rfc822`, `new`, …), `coerce()`, `os.path.walk` |
| `pickle` | `pickle.load(s)`, which needs `encoding='latin1'` for Python 2 pickles |
| `stdlib` | `UserDict.DictMixin` and similar partial mappings |
| lib2to3 fixer names (`map`, `raise`, `except`, `metaclass`, …) | warnings lib2to3 itself emits (e.g. string exceptions) |
