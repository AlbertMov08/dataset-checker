Command exit codes

checker.py and sql_check.py return zero after a completed check. Duplicate rows, missing cells, and potential outliers are report findings, so they do not by themselves change checker.py to a failure status. A script that rejects those findings must inspect the saved JSON fields.

Both commands return one for expected input or operational failures, such as unreadable CSV, malformed records, invalid numeric cells, or an unusable report destination. sql_check.py also returns one if its Python and SQLite counts differ. Invalid command arguments are handled by argparse and return two.

For a synthetic sample in a POSIX shell:

python3 checker.py sample.csv && echo "Check completed; review the findings"

Check the exit status immediately after the Python command, before another command replaces it. Terminal totals can already have printed when saving the JSON report fails. Treat the exit status and existence of the requested new report together; printed totals alone do not prove publication.

Use a fresh --output filename and keep stderr when troubleshooting. Existing report files are preserved. This is a small-file learning tool, not a policy engine; the planned ML comparison remains the next step.

With --fail-on-issues, checker.py returns 2 after a complete report finds missing values, duplicate rows, or selected IQR outliers. Without that option, those findings still return 0. A failed parse or output publication returns 1 and takes precedence.
