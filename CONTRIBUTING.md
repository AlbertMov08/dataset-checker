Checking a CSV change

Run make check from the checkout. The examples use made-up rows and an in-memory SQLite database. No packages need to be installed.

Run one CSV case with:

    python3 -m unittest test_checker.CheckerTests.test_counts -v

Run the SQL integration cases with:

    python3 -m unittest test_sql_check -v

A new parsing case should distinguish a logical CSV record from a physical line. Include the original bytes when checking embedded line breaks, encoding failures, or file preservation. Numerical summaries stay opt-in; identifiers and duplicate detection retain their original text.

Output tests should check that an existing destination survives and that a failed export leaves no temporary file. By default a completed command exits zero even with duplicates or missing cells. With --fail-on-issues, a completed report containing findings exits 2; input or publication failures exit 1. Status 2 also denotes invalid command arguments, so retain stderr and inspect whether a complete report exists. The SQL example exits one when its two counts disagree.

Keep changes small and use simple Python. Read AGENTS.md and PROJECT_NOTES.md before extending the learning scope. The next feature milestone remains the reviewed ML comparison.

To use a specific virtual environment, run make check PYTHON=/absolute/path/to/venv/bin/python. The override affects every Python check in the target.

Run make test TEST_PATTERN=test_sql_check.py for a focused Python pass. The pattern is matched against filenames. Run make check before committing to include all tests and other project checks; make test alone does not run them.

Run make smoke to check piped input, JSON output, failed numeric validation, and preservation of an existing report through child processes. The synthetic input and report are temporary.

Run make smoke-sql to compare temporary quoted multiline CSV records through the actual SQLite command for all supported separators. It checks JSON output, input preservation, the default sample from another working directory, and the absence of persistent database files.

make check also checks for duplicate test class and method names. Python silently replaces earlier definitions, so a duplicate can hide a regression even when unittest reports success.
