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
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CASES = os.path.join(ROOT, "tests", "fixtures", "cases")
REALISTIC = os.path.join(ROOT, "tests", "fixtures", "realistic")
FLAG_CORPUS = os.path.join(HERE, "corpus", "v1", "review_flags.jsonl")
THROUGHPUT_COPIES = 10  # each fixture copied N times for the throughput run

# pyporter's TODO categories that are the same hazard under another name
CATEGORY_ALIASES = {"map": "iterators"}
_BASELINE_WARNING = re.compile(r"^RefactoringTool: Line \d+: ", re.M)


def tool_commands(runner: str, bindir: str):
    return {
        # default = exact Python 2 division/round() semantics via helpers (full porting)
        "pyporter": lambda src, dst: [sys.executable, "-m", "pyporter", "-o", dst, "--force", "--report", "none", src],
        # narrowed mode: leave unprovable division/round() as review TODOs
        "pyporter --flag-only": lambda src, dst: [sys.executable, "-m", "pyporter", "--flag-only", "-o", dst, "--force", "--report", "none", src],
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


def load_flag_corpus(path: str = FLAG_CORPUS) -> list:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def flags_for(tool: str, cmd_for, src: str, workdir: str):
    """Return (flagged_any, categories) for one snippet. pyporter: TODO
    categories from its JSON report. Baselines: any `RefactoringTool: Line N:`
    warning (they have no categories)."""
    if tool.startswith("pyporter"):
        dst = os.path.join(workdir, os.path.basename(src))
        argv = cmd_for(src, dst)
        argv[argv.index("--report") + 1] = "json"
        env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"))
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=300, env=env)
        try:
            report = json.loads(proc.stderr[proc.stderr.index("{"):])
        except ValueError:
            return False, set()
        cats = {CATEGORY_ALIASES.get(t["category"], t["category"]) for f in report["files"] for t in f["todos"]}
        return bool(cats), cats
    _, _, proc = port(tool, cmd_for, src, workdir)
    return bool(_BASELINE_WARNING.search(proc.stdout + proc.stderr)), set()


def score_flags(tools, cmds, tmp: str) -> dict:
    corpus = load_flag_corpus()
    out = {}
    for tool in tools:
        wd = os.path.join(tmp, "flags_" + tool.replace(" ", "_").replace("-", ""))
        os.makedirs(os.path.join(wd, "in"))
        tp = fp = fn = tn = 0
        cat_tp = cat_fp = cat_fn = 0
        misses, false_alarms = [], []
        for case in corpus:
            src = os.path.join(wd, "in", "src_" + case["id"].replace("-", "_") + ".py")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write(case["source"])
            flagged, cats = flags_for(tool, cmds[tool], src, wd)
            expect = set(case["expect"])
            if expect and flagged:
                tp += 1
            elif expect:
                fn += 1
                misses.append(case["id"])
            elif flagged:
                fp += 1
                false_alarms.append(case["id"])
            else:
                tn += 1
            cat_tp += len(cats & expect)
            cat_fp += len(cats - expect)
            cat_fn += len(expect - cats)
        out[tool] = {
            "snippet": _prf(tp, fp, fn), "fpr": fp / (fp + tn) if fp + tn else 0.0,
            "category": _prf(cat_tp, cat_fp, cat_fn) if tool.startswith("pyporter") else None,
            "misses": misses, "false_alarms": false_alarms,
            "positives": tp + fn, "negatives": fp + tn,
        }
    return out


def _prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0}


def throughput(tools, cmds, tmp: str, copies: int = THROUGHPUT_COPIES) -> dict:
    """Port a directory of copies of every fixture in one invocation per tool
    (directory mode, so process start-up is paid once)."""
    sources = sorted(glob.glob(os.path.join(CASES, "*.py"))) + sorted(glob.glob(os.path.join(REALISTIC, "*.py")))
    out = {}
    for tool in tools:
        base = os.path.join(tmp, "tp_" + tool.replace(" ", "_").replace("-", ""))
        src_dir = os.path.join(base, "src")
        os.makedirs(src_dir)
        lines = nbytes = files = 0
        for i in range(copies):
            for s in sources:
                dst = os.path.join(src_dir, f"c{i:02d}_{os.path.basename(s)}")
                shutil.copyfile(s, dst)
                with open(s, "rb") as fh:
                    data = fh.read()
                lines += data.count(b"\n")
                nbytes += len(data)
                files += 1
        if tool.startswith("pyporter"):
            argv = cmds[tool](src_dir, os.path.join(base, "out"))
            argv[argv.index("-o")] = "-d"
        else:
            argv = cmds[tool](src_dir, src_dir)
        env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"))
        t0 = time.perf_counter()
        subprocess.run(argv, capture_output=True, text=True, timeout=1800, env=env)
        elapsed = time.perf_counter() - t0
        out[tool] = {"files": files, "lines": lines, "bytes": nbytes, "seconds": elapsed,
                     "files_per_s": files / elapsed, "lines_per_s": lines / elapsed,
                     "mb_per_s": nbytes / elapsed / 1e6}
    return out


def render_flags_and_throughput(flag_scores, tput, tools) -> list:
    n_pos = next(iter(flag_scores.values()))["positives"]
    n_neg = next(iter(flag_scores.values()))["negatives"]
    lines = ["", f"## Review flags ({n_pos} hazardous + {n_neg} safe labelled snippets, `bench/corpus/v1/review_flags.jsonl`)", "",
             "Snippet level: did the tool tell you to look at a snippet that needs review, and stay quiet on one that doesn't?",
             "Baselines count any `RefactoringTool: Line N:` warning as a flag.", "",
             "| tool | precision | recall | F1 | false-positive rate | category F1 |", "|---|---|---|---|---|---|"]
    for t in [t for t in tools if t in flag_scores]:
        f = flag_scores[t]
        cat = f"{f['category']['f1']:.3f}" if f["category"] else "n/a (no categories)"
        lines.append(f"| {t} | {f['snippet']['precision']:.3f} | {f['snippet']['recall']:.3f} | {f['snippet']['f1']:.3f} | {f['fpr']:.3f} | {cat} |")
    for t in [t for t in tools if t in flag_scores]:
        if t.startswith("pyporter"):
            lines.append("")
            lines.append(f"{t} misses: {', '.join(flag_scores[t]['misses']) or 'none'}; false alarms: {', '.join(flag_scores[t]['false_alarms']) or 'none'}")
    first = next(iter(tput.values()))
    lines += ["", f"## Throughput ({first['files']} files, {first['lines']} lines, one directory-mode run per tool)", "",
              "| tool | seconds | files/s | lines/s | MB/s |", "|---|---|---|---|---|"]
    for t in tools:
        r = tput[t]
        lines.append(f"| {t} | {r['seconds']:.1f} | {r['files_per_s']:.1f} | {r['lines_per_s']:.0f} | {r['mb_per_s']:.3f} |")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runner", default=shutil.which("python3.11") or shutil.which("python3.12"),
                    help="Python 3.8-3.12 with future, modernize and six installed")
    ap.add_argument("--tools-bin", help="directory with futurize/python-modernize (default: runner's bin dir)")
    ap.add_argument("--out", default=os.path.join(HERE, "RESULTS.md"))
    ap.add_argument("--json-out", default=os.path.join(HERE, "results.json"))
    args = ap.parse_args()
    if not args.runner:
        ap.error("no Python 3.8-3.12 found for --runner (2to3/futurize/modernize need lib2to3)")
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
        # the default resolves division/round with exact helpers instead of
        # flagging them, so only --flag-only is scored on review flags (the
        # default would read as "misses")
        flag_scores = score_flags([t for t in tools if t != "pyporter"], cmds, tmp)
        tput = throughput(tools, cmds, tmp)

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
    lines += render_flags_and_throughput(flag_scores, tput, tools)
    text = "\n".join(lines) + "\n"
    with open(args.json_out, "w", encoding="utf-8") as fh:
        json.dump({"table": table, "timing": timing, "flags": flag_scores, "throughput": tput},
                  fh, indent=1, sort_keys=True, default=sorted)
        fh.write("\n")
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
