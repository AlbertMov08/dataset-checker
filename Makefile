.PHONY: check

check:
	python3 -m unittest -v
	python3 checker.py sample.csv
	python3 sql_check.py
