PYTHON ?= python3

.PHONY: check

check:
	$(PYTHON) -m unittest -v
	$(PYTHON) checker.py sample.csv
	$(PYTHON) sql_check.py
