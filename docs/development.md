# Development

```console
make install          # editable install + pytest, pytest-cov
make test             # ~310 tests
make coverage         # fails under 84% (currently ~86%)
make test-adversarial # hostile input + filesystem suite only
make golden           # regenerate golden outputs after reviewing a change
```

| Suite | What it pins down |
|---|---|
| `tests/test_fixtures.py` + `tests/fixtures/golden/` | golden output for every behavioural fixture |
| `tests/test_review_flag_corpus.py` | exact TODO categories for 49 labelled snippets (positives and negatives) |
| `tests/test_transforms.py` | individual rewrites |
| `tests/test_hostile.py` | input is never executed, deep nesting, size limits, malformed bytes, timeouts, TODO-comment injection |
| `tests/test_adversarial_fs.py` | symlink loops, symlinks escaping the input tree, hostile filenames, FIFOs, output inside input, no clobbering, file modes, hostile encodings |
| `tests/test_cli.py` | CLI behaviour and exit codes |

CI runs everything on Python 3.9-3.13 with the coverage gate, then runs the benchmark and uploads
the results.

Security notes: [`SECURITY.md`](https://github.com/imhasin/pyporter/blob/main/SECURITY.md). License: MIT.
