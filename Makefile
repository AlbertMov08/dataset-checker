PYTHON ?= python3

.PHONY: check test

check:
	$(PYTHON) tools/check_test_names.py
	$(PYTHON) -m unittest -v
	$(PYTHON) checker.py sample.csv
	$(PYTHON) sql_check.py

TEST_PATTERN ?= test*.py

test:
	$(PYTHON) -m unittest discover -p "$(TEST_PATTERN)" -v

.PHONY: smoke
smoke:
	$(PYTHON) smoke_checker.py

.PHONY: smoke-sql
smoke-sql:
	$(PYTHON) smoke_sql.py
