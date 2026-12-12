"""Before/after fixtures.

* golden:     default-mode output must match tests/fixtures/golden/<case>.py exactly
              (regenerate with PYPORTER_UPDATE_GOLDEN=1 after reviewing the diff)
* behaviour:  the ported file is run with Python 3 and its stdout must equal the Python 2
              output recorded in <case>.expected. These fixtures are our own trusted test
              programs; pyporter itself never executes code.
"""

import glob
import os
import subprocess
import sys

import pytest

from pyporter.engine import PortOptions, port_bytes

HERE = os.path.dirname(os.path.abspath(__file__))
CASES_DIR = os.path.join(HERE, "fixtures", "cases")
GOLDEN_DIR = os.path.join(HERE, "fixtures", "golden")
REALISTIC_DIR = os.path.join(HERE, "fixtures", "realistic")
CASES = sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(CASES_DIR, "*.py")))
REALISTIC = sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(REALISTIC_DIR, "*.py")))

# In default ("auto") mode these cases contain constructs pyporter flags instead of guessing
# (unprovable int division, round()); exact mode (--safe) must still reproduce Python 2.
AUTO_FLAGGED = {"02_division": "division", "10_classes": "division", "18_misc_builtins": "round"}
UPDATE = os.environ.get("PYPORTER_UPDATE_GOLDEN") == "1"


def _port(path, **opts):
    with open(path, "rb") as fh:
        data = fh.read()
    result = port_bytes(data, os.path.basename(path), PortOptions(**opts))
    assert result.ok, result.errors
    return result


def _run(tmp_path, name, data):
    out = tmp_path / f"{name}.py"
    out.write_bytes(data)
    proc = subprocess.run(
        [sys.executable, "-I", str(out)], capture_output=True, text=True, timeout=60, cwd=str(tmp_path)
    )
    return proc


@pytest.mark.parametrize("case", CASES)
def test_golden_output(case):
    result = _port(os.path.join(CASES_DIR, case + ".py"))
    golden = os.path.join(GOLDEN_DIR, case + ".py")
    if UPDATE:
        with open(golden, "wb") as fh:
            fh.write(result.output_bytes)
    with open(golden, "rb") as fh:
        assert result.output_bytes.decode() == fh.read().decode()


@pytest.mark.parametrize("case", CASES)
def test_output_is_clean_python3(case):
    for opts in ({}, {"division": "safe", "round": "exact"}):
        result = _port(os.path.join(CASES_DIR, case + ".py"), **opts)
        assert not result.errors
        assert not [w for w in result.warnings if "compiler warning" in w], result.warnings


@pytest.mark.parametrize("case", CASES)
def test_behaviour_exact_mode(case, tmp_path):
    result = _port(os.path.join(CASES_DIR, case + ".py"), division="safe", round="exact")
    proc = _run(tmp_path, case, result.output_bytes)
    with open(os.path.join(CASES_DIR, case + ".expected"), encoding="utf-8") as fh:
        expected = fh.read()
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == expected


@pytest.mark.parametrize("case", CASES)
def test_behaviour_default_mode(case, tmp_path):
    result = _port(os.path.join(CASES_DIR, case + ".py"))
    if case in AUTO_FLAGGED:
        assert any(t.category == AUTO_FLAGGED[case] for t in result.todos)
        return
    proc = _run(tmp_path, case, result.output_bytes)
    with open(os.path.join(CASES_DIR, case + ".expected"), encoding="utf-8") as fh:
        expected = fh.read()
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == expected


@pytest.mark.parametrize("case", REALISTIC)
def test_realistic_golden(case):
    result = _port(os.path.join(REALISTIC_DIR, case + ".py"))
    golden = os.path.join(GOLDEN_DIR, "realistic_" + case + ".py")
    if UPDATE:
        with open(golden, "wb") as fh:
            fh.write(result.output_bytes)
    with open(golden, "rb") as fh:
        assert result.output_bytes.decode() == fh.read().decode()
    assert not [w for w in result.warnings if "compiler warning" in w]


def test_package_relative_imports(tmp_path):
    """Directory mode: implicit relative imports become explicit and the package runs."""
    from pyporter.cli import main

    src = os.path.join(HERE, "fixtures", "pkg")
    out = tmp_path / "out"
    assert main(["-d", str(out), "--report", "none", src]) == 0
    text = (out / "app" / "main.py").read_text()
    assert "from . import helpers" in text and "from .helpers import double" in text
    proc = subprocess.run([sys.executable, "-E", "-s", "-m", "app.main"], capture_output=True, text=True, timeout=60, cwd=str(out))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "4 6\n"
