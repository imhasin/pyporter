# Manual

## Install

```console
pipx install git+https://github.com/imhasin/pyporter     # or: pip install .
pyporter --version
```

Requires Python 3.9+ and `fissix` (installed automatically).

## Synopsis

```
pyporter [options] PATH [PATH ...]
```

Each `PATH` is a Python 2 file, a directory, or `-` for stdin. At least one is required (none: usage error, exit 2). Paths are processed in order; a missing path is reported as an error and the run continues.

| Input | Output (default) |
|---|---|
| `file.py` | `file.py3.py` next to it |
| `directory/` | `directory_py3/` next to it, mirroring the tree |
| `-` | read stdin, write stdout |

Inputs are never overwritten. An existing output is not replaced unless `--force` is given
(a skipped write is reported as an error, exit 1), and even with `--force` the input file itself is refused as a destination.
Outputs keep the input's permission bits.

## Options

### Output

| Option | Default | Meaning |
|---|---|---|
| `-o, --output FILE` | | output file; needs exactly one input file, not a directory; cannot be combined with `-d` |
| `-d, --output-dir DIR` | | write ported files under `DIR`, mirroring the input layout; must not be inside or equal to the input directory. For a single input file the output is `DIR/<basename>` with no suffix added |
| `--suffix SUF` | `.py3.py` | suffix for outputs written next to the input; must not contain a path separator and must not be `.py` or `.pyw` |
| `--stdout` | off | print the ported source to stdout instead of writing files; needs exactly one input file |
| `-f, --force` | off | overwrite existing *output* files |
| `-n, --dry-run` | off | port and report, write nothing (also suppresses stdin output) |
| `--diff` | off | print a unified diff per file to stdout |
| `--copy-other` / `--no-copy-other` | on | directory mode: also copy non-Python files so the output tree is complete (up to 256 MiB per file); `--no-copy-other` ports `.py` and `.pyw` files only. Not applied in `--dry-run` |
| `--exclude GLOB` | none | skip files whose relative path or file name matches the `fnmatch` glob (repeatable); applies to copied files too |

### Porting

| Option | Default | Meaning |
|---|---|---|
| `--division {auto,safe}` | `safe` | `safe`: `//` when provably int, keep `/` when provably float, wrap unprovable divisions in `_py2_div(a, b)` (exact Python 2 behaviour). `auto`: same, but leave a TODO instead of the helper |
| `--round {flag,exact}` | `exact` | `exact`: `_py2_round()` helper (float result, ties away from zero). `flag`: leave `round()` and add a TODO |
| `--flag-only` | off | shorthand for `--division auto --round flag`: idiomatic output, unprovable cases left as TODOs for manual review. An explicit `--division` or `--round` overrides its half of the shorthand |
| `--safe` | off | `--division safe --round exact`; already the default, kept for compatibility. Mutually exclusive with `--flag-only` |
| `--no-bytes-inference` | off | turn off `b''` promotion and the `chr`/`ord`/`.encode()` rewrites |
| `--no-todo-comments` | off | keep TODOs out of the code (still in the report) |
| `--max-bytes N` | 4194304 (4 MiB) | skip inputs larger than N bytes (an error, exit 1); must be positive |
| `--timeout SECONDS` | 120 | give up on a single file after this many seconds, leaving it unported (an error, exit 1); `0` = no limit; POSIX main thread only |

### Reporting and meta

| Option | Default | Meaning |
|---|---|---|
| `--report {text,json,none}` | `text` | report format, written to stderr |
| `--report-file FILE` | stderr | write the report to FILE (created 0600; a symlink at FILE is refused); must not be an input file or inside an input directory |
| `--strict` | off | exit 3 if any TODO was emitted and nothing failed |
| `-q, --quiet` | off | text report: errors and the summary line only |
| `--list-fixers` | | list the pyporter passes and the lib2to3 (fissix) fixers, then exit 0 |
| `--version` | | print `pyporter <version>` and exit |
| `-h, --help` | | show help |

Directory walks skip symlinks and anything that is not a regular file, and skip the directories `.git`, `.hg`, `.svn`, `__pycache__`, `.tox`, `.nox`, `.venv`, `venv`, `node_modules`, `.mypy_cache` and `.pytest_cache`. Only `.py` and `.pyw` files are ported.

### Text report

One line per file (`input -> output: N changes, M TODOs`, `(not written)` for dry runs or failures), then each TODO as `output:line: [category] message`, warnings, and a final summary line (`pyporter: N file(s), N changed, N failed, N changes, N TODOs to review`). Errors are printed as `ERROR file: message`.

### Environment variables and config

None. pyporter reads no environment variables and no config files.

## Exit status

| Code | Meaning |
|---|---|
| `0` | success (TODOs alone do not fail the run) |
| `1` | a file failed to read, parse, port, validate or write, was over `--max-bytes`, timed out, or a path did not exist |
| `2` | usage error: no paths, conflicting or invalid options, invalid `--suffix` or `--max-bytes` |
| `3` | `--strict` and at least one TODO was emitted (errors take precedence with 1) |
| `130` | interrupted (Ctrl-C) |

## Examples

```console
pyporter exploit.py                       # -> exploit.py3.py
pyporter -o exploit3.py exploit.py        # explicit output
pyporter -d ported/ legacy_project/       # whole tree
pyporter --flag-only app.py               # TODOs instead of _py2_div()/_py2_round() helpers
pyporter --diff --dry-run app.py          # preview only
pyporter --exclude "tests/*" -d out/ src/ # skip a subtree
pyporter --strict --report none src/ -n   # CI gate: exit 3 if anything needs review
pyporter --report json --report-file review.json -d out/ src/
grep -rn "TODO(pyporter)" out/            # walk the review list
cat old.py | pyporter - > new.py
```

## JSON report

```json
{
  "version": "2.1.1",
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

## Python API

```python
from pyporter import port_source, PortOptions

result = port_source(py2_text, "app.py", PortOptions(division="safe", round="exact"))
result.output     # Python 3 source (None on failure)
result.todos      # [Todo(line, category, message, output_line)]
result.changes    # {"lib2to3:print": 3, "division-floor": 1, ...}
result.errors     # parse / validation errors
```

`port_bytes(data, filename, options)` does the same from raw bytes, honouring coding cookies.

`PortOptions` fields: `division` (`"auto"` or `"safe"`), `round` (`"flag"` or `"exact"`), `bytes_inference` (bool), `todo_comments` (bool), `max_bytes` (int), `fixers` (optional list overriding the lib2to3 fixer set). The library defaults are `division="auto"` and `round="flag"`; the CLI defaults to `safe` and `exact`, so pass them explicitly to get the CLI's behaviour. `result.ok`, `result.changed`, `result.encoding`, `result.warnings` and `result.as_dict()` (the per-file JSON entry above) are also available.
