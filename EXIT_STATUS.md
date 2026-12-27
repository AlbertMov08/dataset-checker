Command exit codes

checker.py returns zero after a completed check by default. Missing cells, duplicate rows, and selected IQR outliers are findings rather than parsing failures. With --fail-on-issues, a completed report containing any of those findings returns 2. Fewer than four observations produce a null outlier count; that means unavailable, not validated clean.

Both commands return 1 for expected input or operational failures, such as unreadable CSV, malformed records, invalid numeric cells, or an unusable report destination. sql_check.py also returns 1 if its Python and SQLite counts differ. Invalid command arguments return 2 through argparse, so status 2 alone does not prove a quality finding. Check whether a complete JSON report was produced and keep stderr. Interruption during checking or publication returns 130. A closed stdout pipe returns 1.

For a synthetic sample in a POSIX shell:

python3 checker.py sample.csv --json --fail-on-issues

Check the exit status immediately after the Python command, before another command replaces it. In text mode, totals may already have printed when saving fails. In JSON mode with --output, publication completes before stdout is printed; a failed save leaves stdout empty. Publication failure returns 1 even if the completed analysis found quality issues.

Use a fresh --output filename. Existing report files are preserved, and a quality status of 2 can accompany a successfully saved complete report. This is a small-file learning tool; the planned reviewed ML comparison remains the next step.
