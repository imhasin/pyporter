"""
Adversarial filesystem inputs for directory mode: symlink loops, symlinks
that escape the input tree, hostile filenames, special files, and output
locations that would clobber or recurse into the input.
"""

from __future__ import annotations

import os
import stat
import time

import pytest

from pyporter.cli import main

pytestmark = pytest.mark.adversarial

posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX symlink/FIFO semantics")


def _tree(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.py").write_text("print 'a'\n")
    return src


@posix_only
def test_symlink_directory_cycle_terminates(tmp_path):
    src = _tree(tmp_path)
    (src / "loop").symlink_to(src, target_is_directory=True)
    (src / "sub").mkdir()
    (src / "sub" / "back").symlink_to(src / "sub", target_is_directory=True)
    t0 = time.perf_counter()
    rc = main([str(src), "-d", str(tmp_path / "out"), "--report", "none"])
    assert time.perf_counter() - t0 < 30
    assert rc in (0, 1)
    assert (tmp_path / "out" / "a.py").exists()


@posix_only
def test_symlink_escaping_input_tree_is_not_followed(tmp_path):
    src = _tree(tmp_path)
    outside = tmp_path / "secret"
    outside.mkdir()
    (outside / "creds.py").write_text("PASSWORD = 'hunter2'\nprint PASSWORD\n")
    (src / "escape").symlink_to(outside, target_is_directory=True)
    (src / "file_link.py").symlink_to(outside / "creds.py")
    main([str(src), "-d", str(tmp_path / "out"), "--report", "none"])
    ported = [p for p in (tmp_path / "out").rglob("*") if p.is_file()]
    assert all("hunter2" not in p.read_text(errors="replace") for p in ported)


@posix_only
@pytest.mark.parametrize("name", ["new\nline.py", "-rf.py", "--help.py", "sp ace.py", "unié.py", "semi;colon.py"])
def test_hostile_filenames(tmp_path, name):
    src = tmp_path / "src"
    src.mkdir()
    (src / name).write_text("print 'x'\n")
    rc = main([str(src), "-d", str(tmp_path / "out"), "--report", "json", "--report-file", str(tmp_path / "r.json")])
    assert rc == 0
    assert (tmp_path / "out" / name).exists()


@posix_only
def test_fifo_inside_directory_is_skipped_not_blocking(tmp_path):
    src = _tree(tmp_path)
    os.mkfifo(src / "pipe.py")
    t0 = time.perf_counter()
    main([str(src), "-d", str(tmp_path / "out"), "--report", "none"])
    assert time.perf_counter() - t0 < 30
    assert (tmp_path / "out" / "a.py").exists()


def test_output_dir_inside_input_dir_does_not_recurse(tmp_path):
    src = _tree(tmp_path)
    out = src / "out"
    main([str(src), "-d", str(out), "--report", "none"])
    main([str(src), "-d", str(out), "--report", "none", "--force"])
    assert not (out / "out").exists()


def test_existing_output_not_clobbered_without_force(tmp_path):
    src = tmp_path / "x.py"
    src.write_text("print 1\n")
    dst = tmp_path / "x.py3.py"
    dst.write_text("KEEP\n")
    main([str(src), "--report", "none"])
    assert dst.read_text() == "KEEP\n"


def test_input_never_modified(tmp_path):
    src = _tree(tmp_path)
    before = (src / "a.py").read_bytes()
    main([str(src), "-d", str(tmp_path / "out"), "--report", "none"])
    assert (src / "a.py").read_bytes() == before


@posix_only
def test_output_not_world_writable(tmp_path):
    src = tmp_path / "x.py"
    src.write_text("print 1\n")
    os.chmod(src, 0o600)
    main([str(src), "--report", "none"])
    mode = os.stat(tmp_path / "x.py3.py").st_mode
    assert not mode & stat.S_IWOTH


@pytest.mark.parametrize(
    "blob",
    [b"\xff\xfe\x00p\x00r\x00i\x00n\x00t", b"# -*- coding: rot13 -*-\nprint 1\n", b"# coding: nonexistent-codec\nprint 1\n",
     b"\x00" * 1024, b"print '\\N{NOT A REAL NAME}'\n", b"x = 1\r\ny = 2\rprint x\n"],
)
def test_hostile_encodings_never_crash(tmp_path, blob):
    src = tmp_path / "e.py"
    src.write_bytes(blob)
    assert main([str(src), "--report", "none"]) in (0, 1)


@posix_only
def test_report_escapes_control_chars_in_file_names(tmp_path, capsys):
    src = _tree(tmp_path)
    (src / "e\x1b[31mvil\x1b]0;pwn\x07.py").write_text("print 'x'\n")
    rc = main([str(src), "-d", str(tmp_path / "out")])
    assert rc == 0
    err = capsys.readouterr().err
    assert "\x1b" not in err and "\x07" not in err
    assert "\\x1b" in err


@posix_only
def test_report_file_does_not_follow_symlink_and_is_private(tmp_path):
    src = _tree(tmp_path)
    victim = tmp_path / "victim"
    victim.write_text("keep")
    (tmp_path / "rep.json").symlink_to(victim)
    rc = main([str(src), "-d", str(tmp_path / "out"), "--report", "json", "--report-file", str(tmp_path / "rep.json")])
    assert rc == 1
    assert victim.read_text() == "keep"
    fresh = tmp_path / "fresh.json"
    rc = main([str(src), "-d", str(tmp_path / "out2"), "--report", "json", "--report-file", str(fresh)])
    assert rc == 0
    assert stat.S_IMODE(fresh.stat().st_mode) == 0o600
