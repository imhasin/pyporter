"""CLI behaviour, including the filesystem safety guarantees."""

import json
import os
import stat
import subprocess
import sys

import pytest

from pyporter.cli import main

PY2 = "print 'hi'\nx = 7 / 2\n"


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def run(*args):
    return main([*map(str, args), "--report", "none"])


def test_help_runs():
    proc = subprocess.run([sys.executable, "-m", "pyporter", "--help"], capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": os.path.join(os.path.dirname(__file__), "..", "src")})
    assert proc.returncode == 0 and "Port Python 2 source code to Python 3" in proc.stdout


def test_default_output_is_new_file_and_input_untouched(tmp_path):
    src = write(tmp_path / "a.py", PY2)
    assert run(src) == 0
    assert src.read_text() == PY2
    assert (tmp_path / "a.py3.py").read_text() == "print('hi')\nx = 7 // 2\n"


def test_refuses_to_overwrite_existing_output_without_force(tmp_path):
    src = write(tmp_path / "a.py", PY2)
    dest = write(tmp_path / "a.py3.py", "keep me\n")
    assert run(src) == 1
    assert dest.read_text() == "keep me\n"
    assert run(src, "--force") == 0
    assert dest.read_text().startswith("print('hi')")


def test_output_equal_to_input_is_refused_even_with_force(tmp_path):
    src = write(tmp_path / "a.py", PY2)
    assert run(src, "-o", src, "--force") == 1
    assert src.read_text() == PY2


def test_symlink_at_destination_is_not_followed(tmp_path):
    src = write(tmp_path / "a.py", PY2)
    victim = write(tmp_path / "victim.txt", "secret\n")
    os.symlink(victim, tmp_path / "out.py")
    assert run(src, "-o", tmp_path / "out.py", "--force") == 1
    assert victim.read_text() == "secret\n"


def test_suffix_validation(tmp_path):
    src = write(tmp_path / "a.py", PY2)
    with pytest.raises(SystemExit):
        main([str(src), "--suffix", "/../../x.py"])
    with pytest.raises(SystemExit):
        main([str(src), "--suffix", ".py"])


def test_directory_mode_mirrors_tree_and_skips_symlinks(tmp_path):
    root = tmp_path / "proj"
    write(root / "pkg" / "__init__.py", "")
    write(root / "pkg" / "mod.py", PY2)
    write(root / "data.txt", "not python\n")
    outside = write(tmp_path / "outside.py", "print 'outside'\n")
    os.symlink(outside, root / "link.py")
    os.symlink(tmp_path, root / "dirlink")
    out = tmp_path / "ported"
    assert run("-d", out, "--no-copy-other", root) == 0
    assert (out / "pkg" / "mod.py").read_text() == "print('hi')\nx = 7 // 2\n"
    assert not (out / "link.py").exists() and not (out / "dirlink").exists()
    assert not (out / "data.txt").exists()
    assert run("-d", tmp_path / "ported2", "--copy-other", root) == 0
    assert (tmp_path / "ported2" / "data.txt").read_text() == "not python\n"


def test_default_directory_output_is_sibling(tmp_path):
    root = tmp_path / "proj"
    write(root / "m.py", PY2)
    assert run(root) == 0
    assert (tmp_path / "proj_py3" / "m.py").exists()


def test_output_dir_inside_input_is_refused(tmp_path):
    root = tmp_path / "proj"
    write(root / "m.py", PY2)
    assert run("-d", root / "out", root) == 1
    assert not (root / "out").exists()


def test_output_dir_symlink_escape_refused(tmp_path):
    root = tmp_path / "proj"
    write(root / "sub" / "m.py", PY2)
    out = tmp_path / "out"
    out.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.symlink(elsewhere, out / "sub")  # pre-planted symlink inside the output dir
    assert run("-d", out, root) == 1
    assert not (elsewhere / "m.py").exists()


def test_exclude(tmp_path):
    root = tmp_path / "proj"
    write(root / "keep.py", PY2)
    write(root / "skip_me.py", PY2)
    assert run("-d", tmp_path / "o", "--exclude", "skip_*", root) == 0
    assert (tmp_path / "o" / "keep.py").exists() and not (tmp_path / "o" / "skip_me.py").exists()


def test_dry_run_writes_nothing(tmp_path):
    src = write(tmp_path / "a.py", PY2)
    assert run(src, "--dry-run") == 0
    assert not (tmp_path / "a.py3.py").exists()


def test_stdout_and_stdin(tmp_path, capsys, monkeypatch):
    src = write(tmp_path / "a.py", PY2)
    assert run(src, "--stdout") == 0
    assert capsys.readouterr().out == "print('hi')\nx = 7 // 2\n"
    proc = subprocess.run([sys.executable, "-m", "pyporter", "-", "--report", "none"], input="print 1\n",
                          capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": os.path.join(os.path.dirname(__file__), "..", "src")})
    assert proc.returncode == 0 and proc.stdout == "print(1)\n"


def test_strict_exit_code_and_json_report(tmp_path):
    src = write(tmp_path / "a.py", "def f(a, b):\n    return a / b\n")
    report = tmp_path / "r.json"
    assert main([str(src), "--flag-only", "--strict", "--report", "json", "--report-file", str(report)]) == 3
    data = json.loads(report.read_text())
    assert data["summary"]["todos"] == 1
    assert data["files"][0]["todos"][0]["category"] == "division"


def test_parse_failure_exit_code(tmp_path):
    src = write(tmp_path / "bad.py", "def f(:\n")
    assert run(src) == 1
    assert not (tmp_path / "bad.py3.py").exists()


def test_executable_bit_preserved(tmp_path):
    src = write(tmp_path / "tool.py", "#!/usr/bin/env python\nprint 1\n")
    os.chmod(src, 0o755)
    assert run(src) == 0
    mode = os.stat(tmp_path / "tool.py3.py").st_mode
    assert mode & stat.S_IXUSR and not mode & stat.S_IWOTH


def test_diff_output(tmp_path, capsys):
    src = write(tmp_path / "a.py", PY2)
    assert run(src, "--diff", "--dry-run") == 0
    o = capsys.readouterr().out
    assert "-print 'hi'" in o and "+print('hi')" in o


def test_list_fixers(capsys):
    assert main(["--list-fixers"]) == 0
    assert "division" in capsys.readouterr().out


def test_report_file_cannot_clobber_input(tmp_path):
    src = write(tmp_path / "a.py", PY2)
    with pytest.raises(SystemExit):
        main([str(src), "--report-file", str(src)])
    assert src.read_text() == PY2


# --- full-capability defaults ---------------------------------------------------------------
UNPROVABLE = "def f(a, b):\n    return a / b\nx = round(2.5)\n"


def test_default_uses_exact_py2_semantics_without_flags(tmp_path):
    src = write(tmp_path / "a.py", UNPROVABLE)
    report = tmp_path / "r.json"
    assert main([str(src), "--strict", "--report", "json", "--report-file", str(report)]) == 0
    out = (tmp_path / "a.py3.py").read_text()
    assert "_py2_div(a, b)" in out and "_py2_round(2.5)" in out
    assert json.loads(report.read_text())["summary"]["todos"] == 0


def test_safe_flag_is_a_compatible_noop(tmp_path):
    src = write(tmp_path / "a.py", UNPROVABLE)
    assert run(src, "--stdout", "--safe") == 0


def test_flag_only_narrows_to_todos(tmp_path):
    src = write(tmp_path / "a.py", UNPROVABLE)
    report = tmp_path / "r.json"
    assert main([str(src), "--flag-only", "--report", "json", "--report-file", str(report)]) == 0
    out = (tmp_path / "a.py3.py").read_text()
    assert "_py2_div" not in out and "_py2_round" not in out
    cats = {t["category"] for t in json.loads(report.read_text())["files"][0]["todos"]}
    assert {"division", "round"} <= cats


def test_individual_flags_narrow_one_pass_each(tmp_path):
    src = write(tmp_path / "a.py", UNPROVABLE)
    assert run(src, "--division", "auto") == 0
    out = (tmp_path / "a.py3.py").read_text()
    assert "_py2_div" not in out and "_py2_round(2.5)" in out
    assert run(src, "--round", "flag", "--force") == 0
    out = (tmp_path / "a.py3.py").read_text()
    assert "_py2_div(a, b)" in out and "_py2_round" not in out


def test_explicit_flag_beats_flag_only(tmp_path):
    src = write(tmp_path / "a.py", UNPROVABLE)
    assert run(src, "--flag-only", "--division", "safe") == 0
    out = (tmp_path / "a.py3.py").read_text()
    assert "_py2_div(a, b)" in out and "_py2_round" not in out


def test_safe_and_flag_only_conflict(tmp_path):
    src = write(tmp_path / "a.py", UNPROVABLE)
    with pytest.raises(SystemExit):
        main([str(src), "--safe", "--flag-only"])


def test_directory_mode_copies_other_files_by_default(tmp_path):
    root = tmp_path / "proj"
    write(root / "m.py", PY2)
    write(root / "payloads" / "shell.bin", "\x90\x90")
    write(root / ".git" / "config", "[core]\n")
    assert run("-d", tmp_path / "out", root) == 0
    assert (tmp_path / "out" / "payloads" / "shell.bin").read_text() == "\x90\x90"
    assert not (tmp_path / "out" / ".git").exists()
    assert run("-d", tmp_path / "out2", "--no-copy-other", root) == 0
    assert not (tmp_path / "out2" / "payloads").exists()


def test_directory_read_refuses_symlink_swapped_in_after_walk(tmp_path):
    from pyporter.fsutil import UnsafePathError, read_regular_file

    secret = write(tmp_path / "secret.txt", "hunter2\n")
    link = tmp_path / "proj" / "notes.txt"
    link.parent.mkdir()
    os.symlink(secret, link)
    with pytest.raises((OSError, UnsafePathError)):
        read_regular_file(str(link), 1024, nofollow=True)
    assert read_regular_file(str(link), 1024) == b"hunter2\n"  # explicit single-file inputs still resolve
