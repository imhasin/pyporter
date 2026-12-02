# Security

pyporter processes **untrusted source code**. Its guarantees and the review behind them:

## Guarantees

- Input is never executed, `eval`'d, `exec`'d or imported. It is tokenized and parsed with
  fissix (lib2to3); the output is validated with `compile(..., ast.PyCF_ONLY_AST)`, which parses
  without running. No `subprocess`, shell, `pickle` or YAML is used anywhere in the porting path.
- Python 2 `input()` is flagged, never rewritten to `eval(input())` (which 2to3, futurize and
  modernize all do).
- Inputs are never overwritten; the input file is refused as a destination even with `--force`,
  and `--report-file` may not point at an input.
- Writes are atomic (`mkstemp` in the target directory + `os.replace`), never replace a symlink,
  and in directory mode every destination is checked to stay inside the output directory both
  before and after directories are created. Symlinks, FIFOs and devices in the input tree are
  skipped; only regular files are read.
- Output files keep the input's permission bits and are never made wider.
- Resource limits: 4 MiB input limit (`--max-bytes`), per-file wall-clock limit (`--timeout`,
  default 120 s), iterative tree walks, memoised and depth-bounded inference, caught
  `RecursionError`/`MemoryError`. Literal scanning is hand-written linear code (no regular
  expressions over input). TODO comments are whitespace-collapsed and length-capped, so crafted
  input cannot break out of the comment line.

## Review log (v1.0.0)

| Area | Finding | Fix |
|---|---|---|
| Secrets exposure | outputs were created `0644` regardless of a private (`0600`) input | output mode copied from the input, never widened |
| Path traversal | `os.makedirs` could create directories through a symlink pre-planted inside the output dir before the containment check ran | deepest existing ancestor is checked before creating anything; re-checked after |
| Clobbering | `--report-file` could point at an input file | refused |
| Resource exhaustion | lib2to3 fixers (`touch_import`/`find_binding`) are quadratic on files with thousands of imports | per-file `--timeout` |
| Resource exhaustion | import hoisting was O(n²) | single linear pass |
| Resource exhaustion | name inference could revisit shared bindings (exponential on DAG-shaped assignments); bytes inference cloned nodes repeatedly | memoised per binding set; views cached |
| Resource exhaustion | default input limit 10 MiB | lowered to 4 MiB |
| Crash safety | unknown operator characters made the pgen driver raise `KeyError` (found by fuzzing) | treated as a parse error; any other fixer exception is reported, not raised |
| Crash safety | a bug in one pyporter pass would abort the file | each pass isolated; failure becomes a warning |
| Crash safety | parse-error messages could embed a multi-megabyte token | truncated |

Verification: 234 tests (including hostile-input and path-safety tests), `bandit -r src`
with no findings, and 3,000 mutation-fuzz runs with no crashes. No secrets are committed.

Please report issues privately to the repository owner.
