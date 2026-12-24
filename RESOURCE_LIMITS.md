Resource limits
CSV path arguments must be regular files. Named pipes and devices are rejected before reading; use checker.py - for an intentional pipeline.

check_csv_stream reads records in one pass, but the report is not constant-memory. It stores every distinct original row for exact duplicate detection. Explicit numeric and outlier columns also keep each nonblank parsed value until the statistics are computed. Repeated rows therefore still add numeric samples even when the duplicate set does not grow.

Use --max-rows 10000 to stop before retaining more than 10000 data rows. Blank lines and the header do not count; multiline quoted records count once. Exceeding the limit returns an error and publishes no report. Library callers can pass max_rows to check_csv or check_csv_stream; the default remains unlimited. This bounds record count, not bytes per record.

For a wide or large CSV, try a small copy first and monitor process memory. Selecting fewer numeric columns reduces numeric storage; it does not disable the exact duplicate set. The checker does not spill data to disk or sample records automatically.

Python's csv parser also limits the size of a single field. An oversized field produces a parsing error with its physical line location. The command does not publish an output report when parsing fails. A multiline quoted field is one field and can reach that limit across many physical lines.

Library callers can inspect csv.field_size_limit() before parsing. Changing that value affects other CSV readers in the process; restore it in a finally block if a caller explicitly raises it for trusted input. Raising the field limit does not solve whole-file memory use. The next project step remains the small ML comparison in PROJECT_NOTES.md.
