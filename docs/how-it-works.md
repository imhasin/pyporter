# How it works

## Pipeline

```
bytes ─ decode (PEP 263 cookie, BOM, latin-1 fallback)
      ─ normalise newlines; expand tabs if the file mixes tabs and spaces
      ─ parse with the Python 2 grammar (fissix/lib2to3; falls back to the
        print_function and exec-function grammars for already-modernised code)
      ─ pyporter passes on the Python 2 tree
            strings → stdlib/string/codecs → builtins → cmp/sort → classes
            → dict mutation → flags → division → bytes inference
      ─ lib2to3 fixers (all default fixers except: input, idioms, ws_comma,
        set_literal, buffer, sorted, which pyporter replaces or rejects)
      ─ tidy (tuple-param names, duplicate imports, hoist imports above first use,
        insert helpers), TODO comments placed at the owning statement
      ─ validate: compile(output, PyCF_ONLY_AST): syntax errors and Python 3
        compiler warnings are reported, the code is not run
      ─ re-encode (same encoding; cookie rewritten to utf-8 if needed), restore CRLF
```

pyporter's passes run on the Python 2 tree **before** lib2to3, so they see the original names
(`xrange`, `long`, `has_key`) and the original literal prefixes.

## How division is decided

A small flow-insensitive type inference runs over each scope:

* literals: `7` int, `7.0`/`1e3` float, `1j` complex; `True/False` int
* calls: `len`, `int`, `ord`, `hash`, `.count/.find/.index` → int; `float`, `time.time`, `math.*`
  (Python 2 `math.floor` returns float), `round` (float in Python 2) → float
* names: the join of **every** binding in the scope (assignments, `+=`, `for i in range(...)`);
  any unknown binding (parameter, tuple unpacking, import, `with`, `except`) makes it unknown
* operators: int∘int stays int, float is contagious

Then `int / int` → `//`; anything with a float → `/` unchanged; anything else → TODO (or
`_py2_div` in safe mode). The analysis never guesses: a function parameter is unknown even if
every call site passes ints.

## How bytes inference works

Python 2 `str` was bytes. pyporter collects **bytes evidence**: `b''` literals, literals with
`\x80-\xff` escapes, `struct.pack`, `socket.recv`, `binascii`/`base64`/`zlib`/`bz2`, `.digest()`,
`.encode()`, binary-mode file reads, `os.urandom`, pwntools `p32/p64/flat/recv*`. It propagates
that through simple variables to a fixed point, including backwards from APIs that *require*
bytes in Python 3 (hashes, socket `send*`, `zlib.compress`, …). Then:

* plain literals combined (`+`, `*`, `==`, `in`, `.startswith`, `.split`, `.replace`, `re.*`) with
  bytes become `b''`;
* `chr(n)` inside a bytes concatenation becomes `bytes([n])`, `ord(buf[i])` becomes `buf[i]`;
* provably textual values (`raw_input()`, `sys.argv[...]`, `os.environ`, `urlencode(...)`,
  `"%s" % ...`) passed where bytes are required get `.encode()`;
* everything else that mixes bytes with an unknown value gets a `bytes-str` TODO.

Typical exploit-style code (`"A" * offset + struct.pack("<I", ret) + "\x90" * 16 + shellcode`,
`s.send(payload + "\r\n")`, `if "220" in s.recv(1024)`) ports to correct, runnable Python 3.

## Recommended workflow

1. `pyporter -d out/ src/` (exact Python 2 semantics by default; add `--flag-only` if you'd rather
   get idiomatic code plus TODOs for the unprovable cases).
2. Run your tests on Python 3.
3. Work through the review list: `grep -rn "TODO(pyporter)" out/` or the JSON report.
   Division and bytes/str items come first; they are the ones that change results silently.
4. Optionally `pyporter --strict` in CI on still-unported directories.
