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

## Where to go next

- [Manual](manual.md): install, every option, exit codes, the JSON report and the Python API.
- [What it handles](handled.md): what pyporter rewrites automatically, what it flags for review, and how it differs from 2to3, futurize and modernize.
- [How it works](how-it-works.md): the pipeline, how division and bytes are decided, and the recommended workflow.
- [Benchmark](benchmark.md): behaviour, review-flag and throughput results against the baselines.
- [Scope and safety](scope.md): the safety model, known limitations and what is out of scope.
- [Development](development.md): running the tests and what each suite pins down.
- [Changelog](https://github.com/imhasin/pyporter/blob/main/CHANGELOG.md)
