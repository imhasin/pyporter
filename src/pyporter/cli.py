"""Command-line interface: ``pyporter [options] PATH [PATH ...]``."""

from __future__ import annotations

import argparse
import contextlib
import difflib
import fnmatch
import json
import os
import re
import signal
import stat
import sys
import threading
from typing import List, Optional, Tuple

from . import __version__
from .engine import DEFAULT_MAX_BYTES, PortOptions, PortResult, default_fixers, port_bytes
from .fsutil import (
    UnsafePathError,
    is_within,
    iter_python_files,
    output_mode_for,
    read_regular_file,
    safe_join,
    write_atomic,
)

EXIT_OK, EXIT_ERRORS, EXIT_USAGE, EXIT_TODOS = 0, 1, 2, 3
DEFAULT_TIMEOUT = 120
COPY_MAX_BYTES = 256 * 1024 * 1024  # --copy-other: plain copies, never parsed


class PortTimeout(BaseException):
    # BaseException, not Exception: the engine deliberately catches Exception
    # around each pass/fixer so one bad pass can't lose a file. A timeout that
    # fired inside one of those blocks used to be swallowed there, and the
    # file kept porting past --timeout (seen under coverage, where it's slower).
    pass


@contextlib.contextmanager
def time_limit(seconds: int):
    """Per-file wall-clock limit (POSIX main thread only; a no-op elsewhere)."""
    usable = seconds > 0 and hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread()
    if not usable:
        yield
        return

    def _raise(signum, frame):
        raise PortTimeout()

    old = signal.signal(signal.SIGALRM, _raise)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)

DESCRIPTION = """\
Port Python 2 source code to Python 3.

Each input file is parsed statically (never executed or imported), rewritten, validated as
Python 3, and written to a NEW file. Inputs are never overwritten. Anything that cannot be
ported with certainty is marked with a `# TODO(pyporter): [category] ...` comment.
"""

EPILOG = """\
output locations:
  file.py            -> file.py3.py next to it        (change with --suffix, -o or -d)
  directory/         -> directory_py3/ next to it     (change with -d)
  -                  -> read stdin, write stdout

exit status:
  0 success   1 a file failed to parse/port/validate   2 usage error
  3 --strict and at least one TODO was emitted

examples:
  pyporter exploit.py                     # writes exploit.py3.py
  pyporter -o out.py legacy.py            # explicit output file
  pyporter -d ported/ src/                # mirror src/ into ported/
  pyporter --diff app.py                  # show a diff (exact Py2 division/round() semantics by default)
  pyporter --flag-only app.py             # leave unprovable division/round() as TODOs instead of helpers
  pyporter --report json --dry-run src/   # machine-readable review list, write nothing
"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pyporter",
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("paths", nargs="*", metavar="PATH", help="Python 2 file(s) or directories, or - for stdin")
    out = p.add_argument_group("output")
    out.add_argument("-o", "--output", metavar="FILE", help="output file (only with a single input file)")
    out.add_argument("-d", "--output-dir", metavar="DIR", help="write ported files under DIR, mirroring the input layout")
    out.add_argument("--suffix", default=".py3.py", help="suffix for outputs written next to their input (default: %(default)s)")
    out.add_argument("--stdout", action="store_true", help="print the ported source to stdout instead of writing files (single input)")
    out.add_argument("-f", "--force", action="store_true", help="overwrite existing output files (inputs are never overwritten)")
    out.add_argument("-n", "--dry-run", action="store_true", help="port and report, but write nothing")
    out.add_argument("--diff", action="store_true", help="print a unified diff of each change")
    out.add_argument("--copy-other", action=argparse.BooleanOptionalAction, default=True,
                     help="when porting a directory, also copy non-Python files so the output tree is complete "
                          "(default: on; --no-copy-other ports .py files only)")
    out.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="skip files whose relative path matches GLOB (repeatable)")
    port = p.add_argument_group("porting")
    port.add_argument("--division", choices=("auto", "safe"), default=None,
                      help="safe (default): // when both operands are provably int, wrap unprovable divisions in a "
                           "_py2_div() helper (exact Python 2 semantics); auto: // when provably int, TODO when unknown")
    port.add_argument("--round", choices=("flag", "exact"), default=None,
                      help="exact (default): rewrite round() to a _py2_round() helper (float result, ties away from zero); "
                           "flag: leave round() and add a TODO")
    port.add_argument("--safe", action="store_true",
                      help="--division safe --round exact; this is already the default, kept for compatibility")
    port.add_argument("--flag-only", action="store_true",
                      help="shorthand for --division auto --round flag: leave unprovable division and round() as "
                           "TODOs for manual review instead of rewriting them to helpers")
    port.add_argument("--no-bytes-inference", action="store_true", help="do not promote literals to bytes / rewrite chr/ord around binary data")
    port.add_argument("--no-todo-comments", action="store_true", help="do not write TODO comments into the output (still listed in the report)")
    port.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, metavar="SECONDS",
                      help="give up on a single file after this many seconds, 0 = no limit (default: %(default)s)")
    port.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, metavar="N", help="skip input files larger than N bytes (default: %(default)s)")
    rep = p.add_argument_group("reporting")
    rep.add_argument("--report", choices=("text", "json", "none"), default="text", help="report format on stderr (default: %(default)s)")
    rep.add_argument("--report-file", metavar="FILE", help="write the report to FILE instead of stderr")
    rep.add_argument("--strict", action="store_true", help="exit with status 3 if any TODO was emitted")
    rep.add_argument("-q", "--quiet", action="store_true", help="only report errors")
    p.add_argument("--list-fixers", action="store_true", help="list the lib2to3 fixers and pyporter passes, then exit")
    p.add_argument("--version", action="version", version=f"pyporter {__version__}")
    return p


PASSES = [
    ("strings", "escape fixes (\\N, \\u, invalid escapes), ur'' literals, non-ASCII bytes literals"),
    ("division", "classic division: // when provably int, keep / for float, TODO or _py2_div() otherwise"),
    ("bytes", "bytes/str inference: b'' promotion around struct/socket/hash/shellcode data, chr()/ord()"),
    ("cmp", "cmp() builtin, sort/sorted(cmp=...), __cmp__ -> rich comparisons"),
    ("classes", "__div__/__idiv__/__rdiv__, __unicode__/__str__, __hash__ and removed dunder flags"),
    ("stdlib", "string module functions, sys.maxint, md5/sha/sets/exceptions/UserDict, codec methods"),
    ("builtins", "file(), buffer(), input()/round()/coerce()/map() flags"),
    ("dicts", "dict mutation while iterating keys()/items()/values()"),
    ("flags", "exec in functions, None ordering, e.message, pickle, os.popen2, str.translate"),
]


# C0/C1 controls, DEL and Unicode bidi/line-separator controls: never let these reach a terminal.
_UNSAFE_TEXT = re.compile("[\x00-\x1f\x7f-\x9f\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


def safe_text(text: object) -> str:
    """Escape control characters in text taken from input paths or source code before it is
    printed (a hostile file name must not be able to emit terminal escape sequences)."""
    return _UNSAFE_TEXT.sub(lambda m: "\\x%02x" % ord(m.group()) if ord(m.group()) < 0x100 else "\\u%04x" % ord(m.group()), str(text))


def open_report_file(path: str):
    """Open the --report-file target without following a symlink at the destination; new
    files are created 0600 (reports list file names and review notes taken from the input)."""
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"{path}: not a regular file")
        os.ftruncate(fd, 0)
        return os.fdopen(fd, "w", encoding="utf-8")
    except BaseException:
        os.close(fd)
        raise


def _default_output(path: str, suffix: str) -> str:
    base = path[:-3] if path.endswith(".py") else path
    return base + suffix


def _matches(rel: str, patterns: List[str]) -> bool:
    rel = rel.replace(os.sep, "/")
    return any(fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(os.path.basename(rel), pat) for pat in patterns)


def resolve_division(args: argparse.Namespace) -> str:
    """Full Python 2 semantics unless the user narrows it with --division auto / --flag-only."""
    if args.division:
        return args.division
    return "auto" if args.flag_only else "safe"


def resolve_round(args: argparse.Namespace) -> str:
    if args.round:
        return args.round
    return "flag" if args.flag_only else "exact"


class Runner:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.options = PortOptions(
            division=resolve_division(args),
            round=resolve_round(args),
            bytes_inference=not args.no_bytes_inference,
            todo_comments=not args.no_todo_comments,
            max_bytes=args.max_bytes,
        )
        self.results: List[Tuple[PortResult, Optional[str]]] = []
        self.failures = 0
        self.report_stream = sys.stderr

    # ---------------------------------------------------------------------------
    def port_one(self, src: str, display: str, nofollow: bool = False) -> Tuple[Optional[PortResult], Optional[bytes]]:
        try:
            data = read_regular_file(src, self.args.max_bytes, nofollow=nofollow)
        except (OSError, UnsafePathError) as exc:
            self._fail(display, str(exc))
            return None, None
        try:
            with time_limit(self.args.timeout):
                result = port_bytes(data, src, self.options)
        except PortTimeout:
            self._fail(display, f"gave up after {self.args.timeout}s (--timeout); file left unported")
            return None, None
        except Exception as exc:  # internal bug: never crash the whole run on one file
            self._fail(display, f"internal error while porting: {type(exc).__name__}: {exc}")
            return None, None
        result.filename = display
        if result.errors:
            self.failures += 1
        return result, data

    def _fail(self, display: str, msg: str) -> None:
        self.failures += 1
        r = PortResult(filename=display)
        r.errors.append(msg)
        self.results.append((r, None))

    def emit(self, result: PortResult, original: bytes, dest: Optional[str], mode: int, root: Optional[str]) -> None:
        if self.args.diff and result.output is not None:
            self._print_diff(result, original, dest)
        if result.output_bytes is None:
            self.results.append((result, None))
            return
        if self.args.stdout:
            sys.stdout.write(result.output)
            sys.stdout.flush()
            self.results.append((result, "<stdout>"))
            return
        if self.args.dry_run or dest is None:
            self.results.append((result, None))
            return
        try:
            write_atomic(dest, result.output_bytes, mode=mode, force=self.args.force, root=root)
        except (OSError, UnsafePathError) as exc:
            result.errors.append(f"not written: {exc}")
            self.failures += 1
            self.results.append((result, None))
            return
        self.results.append((result, dest))

    def _print_diff(self, result: PortResult, original: bytes, dest: Optional[str]) -> None:
        before = original.decode(result.encoding if result.encoding else "utf-8", errors="replace").splitlines(keepends=True)
        after = (result.output or "").splitlines(keepends=True)
        diff = difflib.unified_diff(before, after, fromfile=safe_text(result.filename), tofile=safe_text(dest or result.filename + " (ported)"))
        sys.stdout.writelines(diff)
        sys.stdout.flush()

    # ---------------------------------------------------------------------------
    def run_file(self, path: str) -> None:
        dest: Optional[str]
        if self.args.output:
            dest = self.args.output
        elif self.args.output_dir:
            dest = os.path.join(self.args.output_dir, os.path.basename(path))
        else:
            dest = _default_output(path, self.args.suffix)
        if dest and os.path.exists(dest) and os.path.exists(path) and os.path.samefile(dest, path):
            self._fail(path, "output path is the input file; refusing to overwrite the input")
            return
        result, data = self.port_one(path, path)
        if result is None:
            return
        root = os.path.realpath(self.args.output_dir) if self.args.output_dir else None
        self.emit(result, data, dest, output_mode_for(path), root)

    def run_dir(self, path: str) -> None:
        out_root = self.args.output_dir or (os.path.abspath(path).rstrip(os.sep) + "_py3")
        if not self.args.dry_run and not self.args.stdout:
            if is_within(out_root, path):
                self._fail(path, f"output directory {out_root} is inside the input directory; choose another -d")
                return
            if os.path.realpath(out_root) == os.path.realpath(path):
                self._fail(path, "output directory is the input directory; refusing to overwrite inputs")
                return
        out_root_real = os.path.realpath(out_root) if os.path.exists(out_root) else os.path.abspath(out_root)
        for full, rel, is_py in iter_python_files(path, copy_other=self.args.copy_other):
            if _matches(rel, self.args.exclude):
                continue
            display = os.path.join(path, rel)
            try:
                dest = safe_join(out_root_real, rel)
            except UnsafePathError as exc:
                self._fail(display, str(exc))
                continue
            if not is_py:
                if self.args.dry_run:
                    continue
                try:
                    data = read_regular_file(full, COPY_MAX_BYTES, nofollow=True)
                    write_atomic(dest, data, mode=output_mode_for(full), force=self.args.force, root=out_root_real)
                except (OSError, UnsafePathError) as exc:
                    self._fail(display, f"copy failed: {exc}")
                continue
            result, data = self.port_one(full, display, nofollow=True)
            if result is None:
                continue
            self.emit(result, data, dest, output_mode_for(full), out_root_real)

    def run_stdin(self) -> None:
        data = sys.stdin.buffer.read(self.args.max_bytes + 1)
        if len(data) > self.args.max_bytes:
            self._fail("<stdin>", f"input exceeds the {self.args.max_bytes}-byte limit")
            return
        try:
            with time_limit(self.args.timeout):
                result = port_bytes(data, "<stdin>", self.options)
        except PortTimeout:
            self._fail("<stdin>", f"gave up after {self.args.timeout}s (--timeout)")
            return
        if result.errors:
            self.failures += 1
        if result.output is not None and not self.args.dry_run:
            sys.stdout.write(result.output)
            sys.stdout.flush()
        self.results.append((result, "<stdout>"))

    # ---------------------------------------------------------------------------
    def report(self) -> None:
        fmt = self.args.report
        if fmt == "none":
            return
        stream = self.report_stream
        close = False
        if self.args.report_file:
            stream = open_report_file(self.args.report_file)
            close = True
        try:
            if fmt == "json":
                payload = {
                    "version": __version__,
                    "files": [dict(r.as_dict(), output=dest) for r, dest in self.results],
                    "summary": self.summary(),
                }
                json.dump(payload, stream, indent=2)
                stream.write("\n")
            else:
                self._text_report(stream)
        finally:
            if close:
                stream.close()

    def summary(self) -> dict:
        return {
            "files": len(self.results),
            "failed": sum(1 for r, _ in self.results if r.errors),
            "changed": sum(1 for r, _ in self.results if r.changed),
            "todos": sum(len(r.todos) for r, _ in self.results),
            "changes": sum(sum(r.changes.values()) for r, _ in self.results),
        }

    def _text_report(self, stream) -> None:
        quiet = self.args.quiet
        for r, dest in self.results:
            if r.errors:
                for e in r.errors:
                    stream.write(f"ERROR {safe_text(r.filename)}: {safe_text(e)}\n")
            if quiet:
                continue
            if not r.errors or r.output is not None:
                target = dest or "(not written)"
                stream.write(f"{safe_text(r.filename)} -> {safe_text(target)}: {sum(r.changes.values())} changes, {len(r.todos)} TODOs\n")
            for w in r.warnings:
                stream.write(f"  warning: {safe_text(w)}\n")
            for t in sorted(r.todos, key=lambda t: (t.output_line or t.line)):
                where = t.output_line or t.line
                stream.write(f"  {safe_text(dest or r.filename)}:{where}: [{t.category}] {safe_text(t.message)}\n")
        s = self.summary()
        stream.write(
            f"pyporter: {s['files']} file(s), {s['changed']} changed, {s['failed']} failed, "
            f"{s['changes']} changes, {s['todos']} TODOs to review\n"
        )


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_fixers:
        print("pyporter passes:")
        for name, desc in PASSES:
            print(f"  {name:10s} {desc}")
        print("lib2to3 (fissix) fixers:")
        for f in default_fixers():
            print("  " + f.rsplit(".", 1)[-1])
        return EXIT_OK
    if not args.paths:
        parser.print_usage(sys.stderr)
        print("pyporter: error: no input paths given", file=sys.stderr)
        return EXIT_USAGE
    if args.safe and args.flag_only:
        parser.error("--safe and --flag-only are mutually exclusive")
    if args.max_bytes <= 0:
        parser.error("--max-bytes must be positive")
    if args.output and (len(args.paths) != 1 or os.path.isdir(args.paths[0])):
        parser.error("-o/--output needs exactly one input file (use -d for directories)")
    if args.output and args.output_dir:
        parser.error("use either -o or -d, not both")
    if args.stdout and (len(args.paths) != 1 or os.path.isdir(args.paths[0])):
        parser.error("--stdout needs exactly one input file")
    if not args.suffix or "/" in args.suffix or "\\" in args.suffix or args.suffix in (".py", ".pyw"):
        parser.error("--suffix must be a plain suffix that differs from the input extension, e.g. .py3.py")

    if args.report_file:
        for path in args.paths:
            if path != "-" and os.path.exists(args.report_file) and os.path.exists(path):
                if os.path.samefile(args.report_file, path) or (os.path.isdir(path) and is_within(args.report_file, path)):
                    parser.error("--report-file must not be an input file or live inside an input directory")
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 8000))
    runner = Runner(args)
    try:
        for path in args.paths:
            if path == "-":
                runner.run_stdin()
            elif os.path.isdir(path):
                runner.run_dir(path)
            elif os.path.isfile(path):
                runner.run_file(path)
            else:
                runner._fail(path, "no such file or directory")
    except KeyboardInterrupt:
        print("pyporter: interrupted", file=sys.stderr)
        return 130
    try:
        runner.report()
    except OSError as exc:
        print(f"pyporter: cannot write report: {safe_text(exc.strerror or exc)}", file=sys.stderr)
        runner.failures += 1
    if runner.failures:
        return EXIT_ERRORS
    if args.strict and any(r.todos for r, _ in runner.results):
        return EXIT_TODOS
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
