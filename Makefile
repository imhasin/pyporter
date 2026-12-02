# pyporter dev targets. `make benchmark` reproduces the README numbers.
PYTHON ?= python3
RUNNER ?= $(CURDIR)/.venv311/bin/python
COV_MIN ?= 84

.PHONY: install test test-adversarial coverage golden runner benchmark

install:
	$(PYTHON) -m pip install -e '.[test]'

test:
	$(PYTHON) -m pytest -q

test-adversarial:
	$(PYTHON) -m pytest -q -m adversarial

coverage:
	$(PYTHON) -m pytest -q --cov --cov-report=term --cov-fail-under=$(COV_MIN)

golden:
	PYPORTER_UPDATE_GOLDEN=1 $(PYTHON) -m pytest -q tests/test_fixtures.py

# 2to3/futurize/modernize need lib2to3, which left the stdlib in 3.13
runner: $(RUNNER)
$(RUNNER):
	python3.11 -m venv .venv311
	.venv311/bin/pip install -q future==1.0.0 modernize==0.8.0 six

benchmark: $(RUNNER)
	$(PYTHON) bench/run_benchmark.py --runner $(RUNNER)
