# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Security
- Text report and `--diff` headers escape control characters in file names, error text and
  review notes, so a hostile file name can no longer inject terminal escape sequences.
- `--report-file` no longer follows a symlink at the destination, refuses non-regular files and
  creates new files with mode 0600. An unwritable report target now exits 1 with a message
  instead of a traceback.

## [2.1.2] - 2026-12-04

### Changed
- Documentation only: README usage section, a complete user manual (`docs/manual.md`), and
  certification/lab-platform wording removed from docs, comments and this changelog. No change
  to porting behaviour; released so installs from the latest tag match `main`.

## [2.1.1] - 2026-12-03

### Fixed
- `pyporter --version`, `pyporter.__version__` and the package metadata still reported
  `2.0.0` in the 2.1.0 release. They now carry the release version.

## [2.1.0] - 2026-12-03

### Fixed
- **`sys.exc_type` / `sys.exc_value` / `sys.exc_traceback`** → `sys.exc_info()[0]` / `[1]` /
  `[2]`. These Python 2 post-mortem attributes on the `sys` module were removed in Python 3;
  inside an `except` handler (the only place they hold a meaningful value) the `exc_info()`
  tuple is the exact equivalent. Trailing attribute access (`sys.exc_value.args`) is preserved.
  This is a relic in real-world exploit PoCs — e.g. CloudMe 1.11.2 (EDB-48389) does
  `print sys.exc_value` in a bare `except:`, which raised `AttributeError` in Python 3 before.
- **`ord(x)` iterating bytes** (`ord(c) for c in data` / `for c in data: ord(c)` where `data` is
  bytes): iterating bytes yields `int` in Python 3, so the `ord` is now dropped (it raised
  `TypeError` before). Only fires when the iterable is provably bytes. The two misdirected
  "`x` is bytes; appending ... raises TypeError" TODOs that followed a `x = ''.join(...)`
  reassignment (where the name becomes text) are suppressed via a nearest-assignment flow check.
- **`bytearray(s)` / `bytes(s)` on text**: a provable `str` argument is now encoded
  (`bytearray(cmd.encode())`) or promoted (`bytearray(b"...")`); `bytearray(int)`,
  `bytearray([...])` and generator forms are left untouched. Prevents the Python 3
  `TypeError: string argument without an encoding`.
- **`str(b)` on bytes** → `b.decode('latin-1')` (Python 2 `str(bytes)` was identity; Python 3
  gives `"b'...'"`). Only when the argument is provably bytes — fixes reverse shells that did
  `subprocess.Popen(str(recv_data), ...)` and ran the literal `bytearray(b'...')`.
- **Chained codec methods** such as `x.encode('hex').decode('hex')` now convert *both* halves
  (the codec pass runs to a fixpoint); previously the trailing `.decode('hex')` was left and
  raised `AttributeError` in Python 3.
- **`from string import uppercase, lowercase, letters`** → `ascii_uppercase as uppercase, ...`
  (names removed in Python 3). The `import string; string.uppercase` form was already handled;
  this adds the `from`-import form, keeping bare uses working via an alias.
- **`N * "\x00"` padding** (`pad = (size - n) * "\x00"; buf += pad` into a bytes buffer): the
  string literal is promoted to `b"\x00"` even when written as `count * "lit"` (not only
  `"lit" * count`), and bytes-ness is now back-propagated through `buf += name`.
- **`subprocess.check_output(...)`** is modelled as returning `bytes` (unless `text=`/
  `universal_newlines=`/`encoding=` is passed), so comparing or printing its result as text is
  flagged/encoded.

## [2.0.0] - 2026-12-02

**Major release.** The CLI's default output changed: with no flags, unprovable `/` and
`round()` are now rewritten to `_py2_div()` / `_py2_round()` helpers instead of being left as
review TODOs, and directory mode copies non-Python files. Two things that worked one way in
1.0.0 now work another:

- The ported code itself differs for the same input and the same command line.
- `--strict` (exit non-zero when anything needs review) no longer fails on those division and
  `round()` cases by default, so a CI gate built on 1.0.0 can start passing. Use `--flag-only`
  for the 1.0.0 behaviour.

The Python API (`PortOptions`) keeps its 1.0.0 defaults, and `--safe` / `--copy-other` are still
accepted.

### Changed
- **Full porting by default.** With no flags, unprovable `/` becomes `_py2_div()` and `round()`
  becomes `_py2_round()` (exact Python 2 semantics: 19/19 behavioural fixtures instead of 16/19),
  and directory mode copies non-Python files so the output tree is complete. Flags now only narrow:
  `--flag-only` (= `--division auto --round flag`) leaves those cases as review TODOs,
  `--no-copy-other` ports `.py` files only. `--safe` and `--copy-other` are still accepted.
- README trimmed to install, how it works, why it exists and a docs link; the manual, pipeline,
  scope, benchmark and development notes move to a MkDocs site in `docs/`.

### Added
- Labelled review-flag corpus (`bench/corpus/v1/review_flags.jsonl`, 22 hazardous + 27 safe
  snippets), scored for precision/recall/F1/FPR against 2to3, futurize and modernize, and run as a
  table-driven test.
- Throughput benchmark (files/s, lines/s, MB/s) in directory mode for every tool.
- Adversarial filesystem suite: symlink loops and escapes, hostile filenames, FIFOs, output-in-input.
- `make benchmark` / `make coverage`; CI on Python 3.9-3.13 with a coverage gate.

### Fixed
- `--timeout` could be swallowed when the alarm fired inside a pass's defensive
  `except Exception`, so the file kept porting past the limit. `PortTimeout` now derives from
  `BaseException`.

### Security
- Directory walks open files with `O_NOFOLLOW`, so a file swapped for a symlink between the walk
  and the read can't pull an out-of-tree file into the output (more relevant now that
  non-Python files are copied by default).
- Workflows: the new docs workflow runs with `contents: read`; Pages write only on its deploy job.

## [1.0.0] - 2026-12-02

### Added
- `pyporter` CLI: ports files, directories (mirrored into a new tree) or stdin; never
  overwrites inputs; `--diff`, `--dry-run`, `--stdout`, `--exclude`, `--copy-other`,
  text/JSON reports, `--strict` CI exit code.
- Python API: `port_source()`, `port_bytes()`, `PortOptions`, `PortResult`.
- lib2to3 fixer set via `fissix` (works on Python 3.13+), with `fix_input` (adds `eval`),
  `fix_idioms`, `fix_ws_comma`, `fix_set_literal`, `fix_buffer` and `fix_sorted` replaced or
  disabled.
- Type-inferred classic division: `//` when both operands are provably int, `/` kept when a
  float is involved, TODO otherwise; `--division safe` emits an exact `_py2_div()` helper.
- Bytes/str inference: `b''` promotion around `struct`, sockets, shellcode-style escapes,
  hashes, base64/binascii/zlib and binary files; `chr()`/`ord()` rewrites; `.encode()` for
  provably textual values sent where bytes are required (sockets, hashes, POST data).
- `cmp()` builtin, `sort/sorted` with `cmp=` (positional or keyword, combined with `key=`),
  `__cmp__` → rich comparisons, `__div__`/`__idiv__`/`__rdiv__`, `__unicode__`/`__str__` →
  `__str__`/`__bytes__`.
- `string` module functions, `string.letters/lowercase/uppercase`, `sys.maxint`,
  `sys.setdefaultencoding`, codec methods (`hex`, `base64`, `zlib`, `bz2`, `rot13`,
  `string_escape`), `md5`, `sha`, `sets`, `exceptions`, `UserDict`, `file()`, `buffer()`.
- Escape-sequence pass (`\N`, `\u`, `\U` in byte strings; invalid escapes; `ur''` literals;
  non-ASCII bytes literals).
- Dict-mutation-during-iteration detection, mixed tab/space normalisation, import hoisting
  and de-duplication, readable names for unpacked tuple parameters.
- Review flags: `input()`, `round()` (or `--round exact`), `exec` in functions, `None`
  ordering, `e.message`, pickle compatibility, removed modules and dunder methods,
  `__eq__` without `__hash__`, multi-iterable `map()`.
- Output validation with `compile(..., PyCF_ONLY_AST)` (never executed); Python 3 compiler
  warnings are reported.
- Test suite: 19 behavioural before/after fixtures (Python 2 output vs ported Python 3
  output), golden files, transform unit tests, CLI path-safety tests, hostile-input tests.
- `bench/run_benchmark.py` comparing pyporter, 2to3, futurize and python-modernize.

[Unreleased]: https://github.com/imhasin/pyporter/compare/v2.1.2...HEAD
[2.1.2]: https://github.com/imhasin/pyporter/compare/v2.1.1...v2.1.2
[2.1.1]: https://github.com/imhasin/pyporter/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/imhasin/pyporter/compare/v2.0.0...v2.1.0
[2.0.0]: https://github.com/imhasin/pyporter/compare/v1.0.0...v2.0.0
[1.0.0]: https://github.com/imhasin/pyporter/releases/tag/v1.0.0
