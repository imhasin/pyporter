"""Core porting pipeline.

    bytes --decode--> text --normalise--> fissix parse (Py2 grammar)
          --pyporter pre-passes (Py2 tree)--> lib2to3 fixers --> helpers + TODO comments
          --> text --static validation (ast parse, never executed)--> bytes

The input is untrusted source code. Nothing in this module (or anything it calls) executes,
evals or imports it: it is only tokenized and parsed.
"""

from __future__ import annotations

import ast
import codecs
import io
import tokenize
import warnings
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple

from fissix import pygram, refactor
from fissix.pgen2 import parse as pgen_parse
from fissix.pgen2 import tokenize as pgen_tokenize

from .annotate import Annotator, Todo
from .passes import bytesinfer, division, helpers, semantics, strings
from .treeutil import Base

DEFAULT_MAX_BYTES = 4 * 1024 * 1024

# lib2to3 fixers that are deliberately NOT run (pyporter replaces or rejects them)
EXCLUDED_FIXERS = {
    "fissix.fixes.fix_input",  # would wrap input() in eval(): unsafe; pyporter flags instead
    "fissix.fixes.fix_idioms",  # style-only, can change semantics (type(x) == T -> isinstance)
    "fissix.fixes.fix_ws_comma",  # style-only
    "fissix.fixes.fix_set_literal",  # style-only
    "fissix.fixes.fix_buffer",  # pyporter rewrites buffer() itself and flags it
    "fissix.fixes.fix_sorted",  # pyporter's sort pass handles cmp/key/reverse positional args
}


def default_fixers() -> List[str]:
    names = refactor.get_fixers_from_package("fissix.fixes")
    return sorted(n for n in names if n not in EXCLUDED_FIXERS)


@dataclass
class PortOptions:
    division: str = "auto"  # "auto" | "safe"
    round: str = "flag"  # "flag" | "exact"
    bytes_inference: bool = True
    todo_comments: bool = True
    max_bytes: int = DEFAULT_MAX_BYTES
    fixers: Optional[List[str]] = None  # override the lib2to3 fixer list


@dataclass
class PortResult:
    filename: str
    output: Optional[str] = None
    output_bytes: Optional[bytes] = None
    changed: bool = False
    todos: List[Todo] = field(default_factory=list)
    changes: Dict[str, int] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    encoding: str = "utf-8"
    grammar: str = "python2"

    @property
    def ok(self) -> bool:
        return not self.errors and self.output is not None

    def as_dict(self) -> dict:
        return {
            "file": self.filename,
            "ok": self.ok,
            "changed": self.changed,
            "grammar": self.grammar,
            "encoding": self.encoding,
            "changes": dict(sorted(self.changes.items())),
            "todos": [t.as_dict() for t in self.todos],
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }


class _PorterTool(refactor.RefactoringTool):
    """RefactoringTool that runs pyporter's pre-passes, counts fixer activity and turns
    fixer warnings into TODO annotations."""

    def __init__(self, fixers: List[str], options: dict, ann: Annotator, pre: Callable[[Base], None]):
        super().__init__(fixers, options)
        self._ann = ann
        self._pre = pre
        self.counts: Dict[str, int] = {}
        for fixer in self.pre_order + self.post_order:
            self._instrument(fixer)

    def _instrument(self, fixer) -> None:
        name = type(fixer).__module__.rsplit(".", 1)[-1].replace("fix_", "lib2to3:")
        original = fixer.transform
        counts = self.counts
        ann = self._ann

        def transform(node, results, _orig=original, _name=name):
            before = node.was_changed
            new = _orig(node, results)
            if new is not None or (node.was_changed and not before):
                counts[_name] = counts.get(_name, 0) + 1
            return new

        def warning(node, reason, _name=name):
            ann.add(node, _name.split(":", 1)[1], reason)

        def cannot_convert(node, reason=None, _name=name):
            ann.add(node, _name.split(":", 1)[1], reason or "cannot be converted automatically; port by hand")

        fixer.transform = transform
        fixer.warning = warning
        fixer.cannot_convert = cannot_convert

    def refactor_tree(self, tree, name):
        self._pre(tree)
        return super().refactor_tree(tree, name)

    def log_error(self, msg, *args, **kwds):
        raise  # re-raise the parse error to the caller


# ---------------------------------------------------------------------------------------
# text preparation
# ---------------------------------------------------------------------------------------

def decode_source(data: bytes) -> Tuple[str, str, List[str]]:
    """Return (text, codec_name, warnings). Never raises on bad input."""
    notes: List[str] = []
    try:
        enc, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    except (SyntaxError, LookupError) as exc:
        notes.append(f"invalid coding cookie ({exc}); assuming utf-8")
        enc = "utf-8"
    try:
        text = data.decode(enc)
    except (UnicodeDecodeError, LookupError):
        try:
            text = data.decode("utf-8")
            enc = "utf-8"
        except UnicodeDecodeError:
            text = data.decode("latin-1")
            notes.append(f"file is not valid {enc}; decoded as latin-1 (Python 2 would have required a coding cookie)")
            enc = "latin-1"
    if text.startswith("﻿"):
        text = text[1:]
        enc = "utf-8-sig"
    return text, enc, notes


def encode_output(text: str, enc: str) -> Tuple[bytes, str, List[str]]:
    notes: List[str] = []
    try:
        return text.encode(enc), enc, notes
    except (UnicodeEncodeError, LookupError):
        pass
    # rewrite the coding cookie (first two lines) to utf-8
    lines = text.split("\n", 2)
    for i in range(min(2, len(lines))):
        line = lines[i]
        if line.lstrip().startswith("#") and "coding" in line:
            lines[i] = "# -*- coding: utf-8 -*-"
    text = "\n".join(lines)
    notes.append(f"output could not be encoded as {enc}; wrote utf-8 and updated the coding cookie")
    return text.encode("utf-8"), "utf-8", notes


def normalize_tabs(text: str) -> Tuple[str, bool]:
    """Expand leading tabs (Python 2 rule: next multiple of 8) when a file mixes tabs and
    spaces in indentation, which Python 3 may reject with TabError. Lines inside
    multi-line strings are left untouched."""
    lines = text.split("\n")
    has_tab = has_space = False
    for line in lines:
        ws = line[: len(line) - len(line.lstrip(" \t"))]
        if not ws or not line.strip():
            continue
        if "\t" in ws:
            has_tab = True
        if " " in ws:
            has_space = True
    if not (has_tab and has_space):
        return text, False
    protected: Set[int] = set()
    try:
        for tok in pgen_tokenize.generate_tokens(io.StringIO(text).readline):
            ttype, _, (srow, _), (erow, _), _ = tok
            if ttype == pgen_tokenize.STRING and erow > srow:
                protected.update(range(srow + 1, erow + 1))
    except (pgen_tokenize.TokenError, IndentationError, SyntaxError):
        return text, False
    out = []
    changed = False
    for i, line in enumerate(lines, start=1):
        if i in protected:
            out.append(line)
            continue
        stripped = line.lstrip(" \t")
        ws = line[: len(line) - len(stripped)]
        if "\t" not in ws:
            out.append(line)
            continue
        col = 0
        for ch in ws:
            col = (col // 8 + 1) * 8 if ch == "\t" else col + 1
        out.append(" " * col + stripped)
        changed = True
    return "\n".join(out), changed


# ---------------------------------------------------------------------------------------
# main entry points
# ---------------------------------------------------------------------------------------

def port_bytes(data: bytes, filename: str = "<string>", options: Optional[PortOptions] = None) -> PortResult:
    options = options or PortOptions()
    result = PortResult(filename=filename)
    if len(data) > options.max_bytes:
        result.errors.append(f"input is {len(data)} bytes, larger than the {options.max_bytes}-byte limit (--max-bytes)")
        return result
    text, enc, notes = decode_source(data)
    result.warnings.extend(notes)
    result.encoding = enc
    _port_text(text, filename, options, result)
    if result.output is not None:
        out_enc = "utf-8-sig" if enc == "utf-8-sig" else enc
        result.output_bytes, result.encoding, more = encode_output(result.output, out_enc)
        result.warnings.extend(more)
    return result


def port_source(text: str, filename: str = "<string>", options: Optional[PortOptions] = None) -> PortResult:
    options = options or PortOptions()
    result = PortResult(filename=filename)
    if len(text) > options.max_bytes:
        result.errors.append(f"input is larger than the {options.max_bytes}-byte limit")
        return result
    _port_text(text, filename, options, result)
    return result


def _port_text(text: str, filename: str, options: PortOptions, result: PortResult) -> None:
    if "\x00" in text:
        result.errors.append("input contains NUL bytes; not a Python source file")
        return
    crlf = "\r\n" in text
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    missing_nl = not text.endswith("\n")
    if missing_nl:
        text += "\n"
    original = text

    text, tabs_changed = normalize_tabs(text)
    if tabs_changed:
        result.changes["tabs"] = 1

    try:
        future = frozenset(refactor._detect_future_features(text))
    except Exception:  # pragma: no cover - tokenizer edge cases
        future = frozenset()

    stats: Dict[str, int] = {}
    helper_names: Set[str] = set()
    ann = Annotator(comments=options.todo_comments)

    def pre(tree: Base) -> None:
        if tree.type != pygram.python_symbols.file_input:
            return  # empty / comment-only module: nothing to port
        enc = codecs.lookup(result.encoding).name if result.encoding else "utf-8"
        passes = [
            ("strings", lambda: strings.run(tree, ann, future, enc, stats)),
            ("semantics", lambda: semantics.run(tree, ann, stats, helper_names, exact_round=options.round == "exact")),
            ("division", lambda: division.run(tree, ann, future, options.division, stats, helper_names)),
        ]
        if options.bytes_inference:
            passes.append(("bytes", lambda: bytesinfer.run(tree, ann, future, enc, stats)))
        for pass_name, fn in passes:
            try:
                fn()
            except (RecursionError, MemoryError):
                raise
            except Exception as exc:  # a pass bug must not lose the whole file
                result.warnings.append(
                    f"pass '{pass_name}' stopped early ({type(exc).__name__}); its remaining rewrites were skipped"
                )

    fixers = options.fixers if options.fixers is not None else default_fixers()
    tree = None
    last_error = None
    for grammar_name, tool_opts in (
        ("python2", {}),
        ("python2 (print_function)", {"print_function": True}),
        ("python2 (print/exec functions)", {"print_function": True, "exec_function": True}),
    ):
        # fresh state for each attempt
        stats.clear()
        helper_names.clear()
        ann = Annotator(comments=options.todo_comments)
        tool = _PorterTool(fixers, tool_opts, ann, pre)
        if tool_opts.get("exec_function"):
            tool.grammar = pygram.python_grammar_no_print_and_exec_statement
            tool.driver.grammar = tool.grammar
        try:
            tree = tool.refactor_string(text, filename)
        except (pgen_parse.ParseError, pgen_tokenize.TokenError, IndentationError, SyntaxError, KeyError, UnicodeError) as exc:
            # KeyError: the pgen driver's reaction to unknown operator characters
            last_error = exc
            tree = None
            continue
        except RecursionError:
            result.errors.append("input is nested too deeply to port safely")
            return
        except MemoryError:
            result.errors.append("ran out of memory while porting this input")
            return
        except Exception as exc:  # a lib2to3 fixer choked on unusual input
            result.errors.append(f"porting failed inside a lib2to3 fixer ({type(exc).__name__}); file left unported")
            return
        result.grammar = grammar_name
        stats.update(tool.counts)
        break
    if tree is None:
        result.errors.append(f"could not parse as Python 2 source: {_describe_parse_error(last_error)}")
        return

    try:
        if tree.type == pygram.python_symbols.file_input:
            helpers.tidy_tuple_params(tree)
            helpers.dedupe_imports(tree)
            if helpers.hoist_imports(tree):
                stats["import-hoist"] = stats.get("import-hoist", 0) + 1
            helpers.insert_helpers(tree, helper_names)
        output = str(tree)
    except RecursionError:
        result.errors.append("input is nested too deeply to port safely")
        return

    if output.startswith("\n") and not original.startswith("\n"):
        output = output.lstrip("\n")  # lib2to3 leaves a blank line where a __future__ import was
    ann.locate_output_lines(output)
    result.todos = ann.todos
    result.changes.update(stats)
    result.changed = output != original or tabs_changed

    _validate(output, filename, result)

    if missing_nl and output.endswith("\n"):
        output = output[:-1]
    if crlf:
        output = output.replace("\n", "\r\n")
    result.output = output


def _describe_parse_error(exc: Optional[BaseException]) -> str:
    if exc is None:
        return "unknown error"
    if isinstance(exc, KeyError):
        return "unexpected character in the source"
    if isinstance(exc, pgen_parse.ParseError):
        ctx = getattr(exc, "context", None)
        where = ""
        if ctx and len(ctx) == 2 and isinstance(ctx[1], tuple):
            where = f" at line {ctx[1][0]}, column {ctx[1][1]}"
        token_text = repr(exc.value)
        if len(token_text) > 80:
            token_text = token_text[:77] + "..."
        return f"bad input{where} (token {token_text})"
    text = " ".join(str(exc).split())
    return f"{type(exc).__name__}: {text[:200]}"


def _validate(output: str, filename: str, result: PortResult) -> None:
    """Parse (never execute) the output as Python 3 and record problems."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            compile(output, filename, "exec", flags=ast.PyCF_ONLY_AST, dont_inherit=True)
        except SyntaxError as exc:
            result.errors.append(f"output is not valid Python 3: {exc.msg} (line {exc.lineno})")
        except (ValueError, RecursionError, MemoryError) as exc:
            result.errors.append(f"output could not be validated: {type(exc).__name__}")
    for w in caught:
        result.warnings.append(f"Python 3 compiler warning: {w.message}")
