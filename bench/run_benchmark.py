#!/usr/bin/env python3
"""Benchmark pyporter against 2to3, futurize and python-modernize.

For every fixture in tests/fixtures/cases/ (a Python 2 program plus the stdout Python 2
produces, recorded in <case>.expected), each tool ports a *copy* of the file, then:

  parses : the output is valid Python 3 syntax (compile(..., PyCF_ONLY_AST), not executed)
  runs   : the output runs under Python 3 and prints exactly what Python 2 printed

Running the ported fixtures is fine: they are this repository's own test programs.

Usage:
  python bench/run_benchmark.py --runner /path/to/python3.11 [--tools-bin DIR] [--out bench/RESULTS.md]

--runner must be a Python 3.8-3.12 interpreter (lib2to3 was removed from Python 3.13) with
`future`, `modernize` and `six` installed (futurize/modernize output needs them at runtime):
  python3.11 -m venv .venv311 && .venv311/bin/pip install future modernize six
"""

from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CASES = os.path.join(ROOT, "tests", "fixtures", "cases")
REALISTIC = os.path.join(ROOT, "tests", "fixtures", "realistic")


def tool_commands(runner: str, bindir: str):
    return {
        "pyporter": lambda src, dst: [sys.executable, "-m", "pyporter", "-o", dst, "--force", "--report", "none", src],
        "pyporter --safe": lambda src, dst: [sys.executable, "-m", "pyporter", "--safe", "-o", dst, "--force", "--report", "none", src],
        "2to3": lambda src, dst: [runner, "-m", "lib2to3", "-w", "-n", "--no-diffs", dst],
        "futurize": lambda src, dst: [os.path.join(bindir, "futurize"), "--both-stages", "-w", "-n", "--no-diffs", dst],
        "modernize": lambda src, dst: [os.path.join(bindir, "python-modernize"), "-w", "-n", "--no-diffs", dst],
    }


def port(tool: str, cmd_for, src: str, workdir: str):
    dst = os.path.join(workdir, os.path.basename(src))
    if not tool.startswith("pyporter"):
        shutil.copyfile(src, dst)  # 2to3-style tools rewrite in place: give them a copy
    env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"))
    t0 = time.perf_counter()
    proc = subprocess.run(cmd_for(src, dst), capture_output=True, text=True, timeout=300, env=env)
    elapsed = time.perf_counter() - t0
    ok = os.path.exists(dst)
    return dst if ok else None, elapsed, proc


def parses(runner: str, path: str) -> bool:
    code = "import ast,sys; ast.parse(open(sys.argv[1], 'rb').read())"
    return subprocess.run([runner, "-I", "-c", code, path], capture_output=True, timeout=60).returncode == 0


def runs_like_py2(runner: str, path: str, expected: str, cwd: str) -> bool:
    try:
        proc = subprocess.run([runner, "-I", path], capture_output=True, text=True, timeout=60, cwd=cwd)
    except subprocess.TimeoutExpired:
        return False
    return proc.returncode == 0 and proc.stdout == expected


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runner", required=True, help="Python 3.8-3.12 with future, modernize and six installed")
    ap.add_argument("--tools-bin", help="directory with futurize/python-modernize (default: runner's bin dir)")
    ap.add_argument("--out", default=os.path.join(HERE, "RESULTS.md"))
    args = ap.parse_args()
    bindir = args.tools_bin or os.path.dirname(args.runner)
    cmds = tool_commands(args.runner, bindir)
    tools = list(cmds)

    cases = sorted(glob.glob(os.path.join(CASES, "*.py")))
    realistic = sorted(glob.glob(os.path.join(REALISTIC, "*.py")))
    table = {t: {} for t in tools}
    timing = {t: 0.0 for t in tools}
    with tempfile.TemporaryDirectory(prefix="pyporter-bench-") as tmp:
        for tool in tools:
            wd = os.path.join(tmp, tool.replace(" ", "_").replace("-", ""))
            os.makedirs(wd)
            for src in cases + realistic:
                name = os.path.basename(src)[:-3]
                out, elapsed, _ = port(tool, cmds[tool], src, wd)
                timing[tool] += elapsed
                if out is None:
                    table[tool][name] = ("fail", "fail")
                    continue
                p = parses(args.runner, out)
                if src in realistic:
                    table[tool][name] = ("yes" if p else "NO", "n/a")
                    continue
                with open(src[:-3] + ".expected", encoding="utf-8") as fh:
                    expected = fh.read()
                r = p and runs_like_py2(args.runner, out, expected, wd)
                table[tool][name] = ("yes" if p else "NO", "yes" if r else "NO")

    names = [os.path.basename(c)[:-3] for c in cases]
    lines = ["# Benchmark results", ""]
    lines.append(f"Runner: `{subprocess.run([args.runner, '--version'], capture_output=True, text=True).stdout.strip()}`; "
                 f"{len(names)} behavioural fixtures + {len(realistic)} realistic scripts (syntax only).")
    lines.append("")
    lines.append("| tool | valid Python 3 | behaves like Python 2 | total time (s) |")
    lines.append("|---|---|---|---|")
    for t in tools:
        valid = sum(1 for n in names if table[t][n][0] == "yes") + sum(1 for r in realistic if table[t][os.path.basename(r)[:-3]][0] == "yes")
        same = sum(1 for n in names if table[t][n][1] == "yes")
        lines.append(f"| {t} | {valid}/{len(names) + len(realistic)} | {same}/{len(names)} | {timing[t]:.1f} |")
    lines.append("")
    lines.append("## Per fixture (parses / behaves like Python 2)")
    lines.append("")
    lines.append("| fixture | " + " | ".join(tools) + " |")
    lines.append("|---|" + "---|" * len(tools))
    for n in names + [os.path.basename(r)[:-3] for r in realistic]:
        lines.append(f"| {n} | " + " | ".join(f"{table[t][n][0]} / {table[t][n][1]}" for t in tools) + " |")
    text = "\n".join(lines) + "\n"
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
