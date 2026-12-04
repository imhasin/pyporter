# pyporter

A static, safety-first Python 2 to Python 3 porter. It runs the proven lib2to3 fixers (via `fissix`, so it works on Python 3.13+) and adds its own type-aware passes for the cases those fixers miss: integer division, bytes vs. str, `cmp`, the `string` module, escape sequences and more. It never executes the code it ports and writes a new file instead of touching your input.

**Docs: https://imhasin.github.io/pyporter/** · [Changelog](CHANGELOG.md)

## Install

```
pipx install git+https://github.com/imhasin/pyporter.git
```

Python 3.9+; `fissix` is installed automatically. `pipx upgrade pyporter` / `pipx uninstall pyporter` to update or remove.

## Usage

Run `pyporter` on a Python 2 file or directory. It writes a new Python 3 file (or tree) and prints a report listing every `# TODO(pyporter)` spot that needs a human decision. Inputs are never overwritten.

| Flag | What it does |
|---|---|
| `-o FILE` | Output file (single input file only) |
| `-d DIR` | Write ported files under DIR, mirroring the input layout |
| `-n`, `--dry-run` | Port and report, write nothing |
| `--diff` | Print a unified diff of each change |
| `--stdout` | Print the ported source instead of writing a file |
| `-f`, `--force` | Overwrite existing output files (never the input) |
| `--flag-only` | Leave unprovable division and `round()` as TODOs instead of `_py2_div()` / `_py2_round()` helpers |
| `--exclude GLOB` | Skip matching paths (repeatable) |
| `--report {text,json,none}` | Report format on stderr; `--report-file FILE` writes it to a file |
| `--strict` | Exit 3 if any TODO was emitted (CI gate) |
| `--no-bytes-inference` | Do not promote literals to `bytes` |

```
pyporter exploit.py                       # writes exploit.py3.py next to it
pyporter -o exploit3.py exploit.py        # choose the output file
pyporter -d ported/ legacy_project/       # port a whole tree into ported/
pyporter --diff --dry-run app.py          # preview the changes, write nothing
pyporter --flag-only app.py               # TODOs instead of division/round helpers
cat old.py | pyporter - > new.py          # stdin to stdout
```

Every flag, exit code and the JSON report format are in the [manual](https://imhasin.github.io/pyporter/manual/).

## How it works

Each file is parsed with the Python 2 grammar, rewritten by pyporter's own passes and then by the lib2to3 fixers, and validated as Python 3 before being written to a new file. Where a change cannot be proven correct, pyporter leaves a `# TODO(pyporter): [category] ...` comment at the exact statement and lists it in the report. By default unprovable division and `round()` become exact helpers; `--flag-only` leaves them as TODOs instead.

## Why it exists

`2to3` is purely syntactic: it cannot tell whether `a / b` was integer division, whether `"A" * 100 + eip` is binary data, or that `"C:\New"` becomes a `SyntaxError`, so the result often parses but behaves differently, and it left the standard library in Python 3.13. `futurize` and `modernize` target code that runs on both Python 2 and 3, lean on `future` or `six`, and share the same lib2to3 blind spots. pyporter aims for a clean Python 3-only result with no runtime dependency, and on the bundled fixtures its default output behaves like the Python 2 original in 19 of 19 cases (2to3: 7 of 19). See the [benchmark](https://imhasin.github.io/pyporter/benchmark/) for the full write-up.

## Documentation

The [docs site](https://imhasin.github.io/pyporter/) has the [manual](https://imhasin.github.io/pyporter/manual/) (options, exit codes, JSON report, Python API), [what it handles](https://imhasin.github.io/pyporter/handled/), [how it works](https://imhasin.github.io/pyporter/how-it-works/), the [benchmark](https://imhasin.github.io/pyporter/benchmark/), [scope and safety](https://imhasin.github.io/pyporter/scope/) and [development](https://imhasin.github.io/pyporter/development/) notes. Sources are in [`docs/`](docs/).

## License

MIT
