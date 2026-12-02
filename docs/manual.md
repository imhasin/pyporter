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

| Input | Output (default) |
|---|---|
| `file.py` | `file.py3.py` next to it |
| `directory/` | `directory_py3/` next to it, mirroring the tree |
| `-` | read stdin, write stdout |

Inputs are never overwritten. An existing output is not replaced unless `--force` is given,
and even with `--force` the input file itself is refused as a destination.

## Options

| Option | Meaning |
|---|---|
| `-o, --output FILE` | output file (single input file only) |
| `-d, --output-dir DIR` | write ported files under `DIR`, mirroring the input layout; must not be inside the input directory |
| `--suffix SUF` | suffix for outputs written next to the input (default `.py3.py`) |
| `--stdout` | print the ported source instead of writing (single file) |
| `-f, --force` | overwrite existing *output* files |
| `-n, --dry-run` | port and report, write nothing |
| `--diff` | print a unified diff per file |
| `--no-copy-other` | directory mode: port `.py` files only. By default non-Python files are copied too so the output tree is complete (`--copy-other` is accepted for compatibility) |
| `--exclude GLOB` | skip matching relative paths or file names (repeatable) |
| `--division {auto,safe}` | `safe` (default): `//` when provably int, keep `/` when provably float, wrap unprovable divisions in `_py2_div(a, b)` (exact Python 2 behaviour). `auto`: same, but TODO instead of the helper |
| `--round {flag,exact}` | `exact` (default): `_py2_round()` helper (float result, ties away from zero). `flag`: TODO on `round()` |
| `--flag-only` | shorthand for `--division auto --round flag`: idiomatic output, unprovable cases left as TODOs for manual review |
| `--safe` | `--division safe --round exact`; already the default, kept for compatibility |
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

## Examples

```console
pyporter exploit.py                       # -> exploit.py3.py
pyporter -o exploit3.py exploit.py        # explicit output
pyporter -d ported/ legacy_project/       # whole tree
pyporter --flag-only app.py               # TODOs instead of _py2_div()/_py2_round() helpers
pyporter --diff --dry-run app.py          # preview only
pyporter --report json --report-file review.json -d out/ src/
grep -rn "TODO(pyporter)" out/            # walk the review list
cat old.py | pyporter - > new.py
```

## JSON report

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

## Python API

```python
from pyporter import port_source, PortOptions

result = port_source(py2_text, "app.py", PortOptions(division="safe"))
result.output     # Python 3 source (None on failure)
result.todos      # [Todo(line, category, message, output_line)]
result.changes    # {"lib2to3:print": 3, "division-floor": 1, ...}
result.errors     # parse / validation errors
```

`port_bytes(data, filename, options)` does the same from raw bytes, honouring coding cookies.
