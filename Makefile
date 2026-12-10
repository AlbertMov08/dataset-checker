PYTHON ?= python3

.PHONY: check test

check:
	$(PYTHON) -m unittest -v
	$(PYTHON) checker.py sample.csv
	$(PYTHON) sql_check.py

TEST_PATTERN ?= test*.py

test:
	$(PYTHON) -m unittest discover -p "$(TEST_PATTERN)" -v
