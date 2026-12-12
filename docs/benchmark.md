# Benchmark

[`bench/run_benchmark.py`](https://github.com/imhasin/pyporter/blob/main/bench/run_benchmark.py) ports every fixture in `tests/fixtures/cases/` with each tool, then checks
that the output **parses** as Python 3 and that it **runs and prints exactly what the Python 2
program printed** (recorded in `<case>.expected`). Two realistic exploit-style scripts are
checked for syntax only.

Results (Python 3.11.18 runner for the baselines, `future` 1.0.0, `modernize` 0.8.0 with `six`;
pyporter on Python 3.13):

| tool | valid Python 3 | behaves like Python 2 | total time (s) |
|---|---|---|---|
| **pyporter** (default) | **21/21** | **19/19** | 3.1 |
| **pyporter --flag-only** | **21/21** | **16/19** (other 3 carry the TODO that names the gap) | 3.3 |
| futurize | 19/21 | 8/19 | 2.7 |
| 2to3 | 19/21 | 7/19 | 2.5 |
| modernize | 19/21 | 5/19 | 2.5 |

Per-fixture breakdown: [`bench/RESULTS.md`](https://github.com/imhasin/pyporter/blob/main/bench/RESULTS.md). Raw numbers: [`bench/results.json`](https://github.com/imhasin/pyporter/blob/main/bench/results.json).

## Review flags: does it tell you where to look?

A port that runs but behaves differently is the expensive failure, so the second benchmark scores the
review markers themselves. [`bench/corpus/v1/review_flags.jsonl`](https://github.com/imhasin/pyporter/blob/main/bench/corpus/v1/review_flags.jsonl) is a hand-labelled corpus of 49
small Python 2 snippets:

- **22 hazardous**: a reviewer must look at these. Division with unknown operand types, `input()`,
  `round()`, `map(None, a, b)`, `exec` in a function, ordering against `None`, `e.message`,
  `__getslice__`, Py2 pickles, `DictMixin`, `__eq__` without `__hash__`, socket and HTTP bytes mixed
  with text, removed modules and builtins, high-byte literals.
- **27 safe**: these should be rewritten silently. Provably int or float division, `__future__`
  division, lib2to3-only syntax, `cmp`/`sort(cmp=)`, `md5`/`sets`, mixed tabs, Windows paths,
  shellcode-style bytes, codec methods, `__div__`.

Each snippet is labelled with the category of hazard it really contains, decided from Python 2 vs 3
semantics rather than from pyporter's output. A snippet counts as flagged when pyporter leaves a
TODO, or, for the baselines, when they print any `RefactoringTool: Line N:` warning.

| tool | precision | recall | F1 | false-positive rate | category F1 |
|---|---|---|---|---|---|
| **pyporter --flag-only** | 0.952 | **0.909** | **0.930** | 0.037 | 0.930 |
| 2to3 | 1.000 | 0.045 | 0.087 | 0.000 | n/a (no categories) |
| futurize | 1.000 | 0.045 | 0.087 | 0.000 | n/a |
| modernize | 1.000 | 0.045 | 0.087 | 0.000 | n/a |

The baselines warn on exactly one hazard (`map(None, ...)`) and port the other 21 silently.
pyporter's misses are `http-body-split` (bytes from `urlopen().read()` split on a `str`) and
`high-bytes-literal-text`. Its one false alarm is `dunder-div`, where `/` between instances of a
class that defines `__div__` is flagged conservatively. `tests/test_review_flag_corpus.py` runs the
same corpus with these three as `xfail(strict=True)`, so fixing one forces the label and these
numbers to be updated. The default mode isn't scored here: it resolves division and `round()` with
exact helpers instead of flagging them, so this table is for `--flag-only`.

## Throughput

210 files (every fixture copied 10x, 3,670 lines), one directory-mode run per tool:

| tool | seconds | files/s | lines/s |
|---|---|---|---|
| pyporter (default) | 13.0 | 16.1 | 282 |
| pyporter --flag-only | 13.4 | 15.6 | 273 |
| 2to3 | 0.9 | 240.3 | 4,200 |
| futurize | 1.3 | 160.4 | 2,803 |
| modernize | 0.8 | 259.8 | 4,540 |

pyporter is roughly 15x slower than plain lib2to3. The cost is the extra type-inference passes and
re-validating every output as Python 3. At ~270 lines/s a 50k-line codebase takes about three
minutes. Throughput isn't the bottleneck for a one-off port, but it's the number to watch.

**Read these numbers with care.** The fixtures and the flag corpus were written to exercise the
caveats listed in [What it handles](handled.md), so they measure *coverage of known porting traps*, not performance on
arbitrary code. The `.expected` outputs were worked out by hand from Python 2.7 semantics (a Python 2
interpreter was not available in the build environment). `--flag-only` deliberately misses three
behavioural fixtures: it refuses to guess integer division for unknown types and `round()`
semantics, and flags them instead. The default mode passes all 19.

Reproduce:

```console
make benchmark      # creates .venv311 with future/modernize/six, then runs bench/run_benchmark.py
```
