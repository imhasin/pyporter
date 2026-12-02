# Scope and safety

## Safety model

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

## Known limitations

* Inference is intra-file and flow-insensitive; attributes (`self.x`) and container contents are
  unknown, so they produce TODOs rather than rewrites.
* `isinstance(x, str)` keeps its spelling but now means text. Code that branched on Python 2
  `str` vs `unicode` needs a human decision.
* Dynamic features (`getattr` on removed names, string-built imports, `exec`'d code) are not
  analysed.
* Doctests inside docstrings are not ported.

## What it doesn't cover

- Cross-file type inference. Types are inferred within one file, so `a / b` across a module
  boundary becomes a TODO.
- Runtime-only behaviour: dict ordering assumptions, `hash()` randomisation, C extension modules,
  `__builtin__` monkey-patching.
- Making code run on both 2 and 3. That's futurize/modernize territory.
- Doctests, Cython, and anything built from strings and `exec`'d.
