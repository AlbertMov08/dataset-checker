dataset-checker

A small Python tool for checking CSV files before using them in a data or ML project.

It counts rows, columns, missing values, and duplicate rows. It also shows the percentage of missing values for each column and can save the counts as JSON.

Empty cells and cells with only spaces count as missing. Duplicate rows have to match exactly, and only copies after the first row count. The original CSV stays the same.

Run the example with Python 3:

python3 checker.py sample.csv

The sample has four rows and one duplicate. Age and city each have one missing
value, so both show 25.0%. The duplicate still counts toward the four rows.

Replace sample.csv with your own file to check it. The file should use UTF-8 and start with a header row. Each column needs a different name. For now, NA and null are treated as text.

The checker assumes comma-separated values. For spreadsheet exports with tabs
or semicolons, pass --delimiter tab or --delimiter semicolon.

python3 checker.py export.tsv --delimiter tab

A UTF-8 byte order mark at the start of the file is accepted. The checker skips
blank lines between CSV records. A row made of separators still counts as a row
with missing cells. Put cells containing the field separator or a line break inside double
quotes.
Repeated column names are reported after surrounding spaces are trimmed.

To save the counts and column names as JSON:

python3 checker.py sample.csv --output report.json

Terminal column names appear with control characters escaped so a header cannot change the terminal display. JSON keeps the original column names. Error messages also escape control characters in filenames.

The results still print in the terminal. Give --output a new filename each time. Existing files are preserved. The report appears at the requested path after the temporary file closes successfully. Use a folder on a filesystem that supports hard links. The JSON writer rejects NaN and infinity.

To get the minimum, maximum, and average for a numerical column:

python3 checker.py sample.csv --numeric-column age

The ages are 19, 19, and 20 after skipping the blank. The printed mean is
19.3333. Both copies of 19 contribute to that mean.

Repeat --numeric-column for more columns. Empty cells are excluded from these summaries, while repeated rows still count. A column with no numbers has null statistics in JSON. Other nonnumeric values, including NA, NaN, and infinity, stop the check with a line number. Nonzero values too small for Python to represent as a float also stop the check instead of becoming zero. Columns are summarized only when you name them, so numeric-looking identifiers stay text by default. Add --output report.json to include the summaries in a JSON report.

To count potential outliers in a numerical column:

python3 checker.py sample.csv --outlier-column age

This also includes the numerical summary. Repeat the option for more columns. The check uses inclusive quartiles and flags values strictly outside Q1 - 1.5 IQR and Q3 + 1.5 IQR, where IQR is Q3 - Q1. At least four nonmissing values are required; smaller samples return null. Repeated rows count, and no values are removed. A flag is a reason to review a value, not proof of an error. Small or skewed samples can give misleading results. JSON reports include potential_outliers for the chosen columns.

A made-up outlier example is included for reviewing the rule:

python3 checker.py outlier_example.csv --outlier-column amount

It has five rows, one duplicate, no missing cells, and an average amount of 21.6.
The sorted amounts are 1, 2, 2, 3, 100. Inclusive Q1 is 2 and Q3 is 3, so the
fences are 0.5 and 4.5. Only 100 is flagged. If 100 represents a valid large
purchase, the flag is not a data error. The repeated 2 is counted in the
quartiles but flagged only as a duplicate row. Review what the values mean
before removing anything. Values exactly on a fence are not flagged.

There's also a small SQL example for files like sample.csv. It loads the name, age, and city columns into SQLite, counts the rows with SELECT COUNT(*), and compares that with the Python count. The database only exists while the example runs. Malformed rows, unfinished quotes, and invalid UTF-8 stop the comparison without changing the CSV.

The example validates the CSV, rewinds the same open file, and uses executemany to pass rows to one parameterized INSERT statement.

python3 sql_check.py

For sample.csv, Python and SQLite both count four rows and the command prints
Counts match: True.

Pass a path to check another file with the same three columns.

python3 sql_check.py people.csv

Use --delimiter tab or --delimiter semicolon for another separator. Both the
Python check and the SQLite load use the same separator.

Both counts include duplicate rows and rows with empty cells. Matching counts
only show that the two readers counted the same number of rows.

To run the tests:

python3 -m unittest -v

Start with a small sample when exploring a large file. The checker reads records
one at a time, but exact duplicate detection keeps each distinct row in memory.
Requested numeric summaries also keep their values for analysis. The SQLite
example stores a second copy of the rows in an in-memory database and is meant
for practice with small files.

First-version progress: 6 of 8 milestones are done (75% by milestone count). CSV checks, missing-value percentages, JSON export, the SQLite example, numerical summaries, and an opt-in outlier check are done. The example outputs above cover the rule-based checks. The final walkthrough will also cover the planned ML comparison.

Saved report paths escape control characters in the terminal; the filename on disk stays unchanged.

Malformed CSV errors identify the physical line or range of lines for the record.

Zero values in scientific notation remain valid even when the exponent is very large.


To check text that is already open in a Python program, pass the stream to
check_csv_stream from checker. Start at the header. The function leaves the
stream open at the end of the records; it does not rewind it. Numeric and outlier
column names are optional, just as with check_csv.

python3 -c 'from io import StringIO; from checker import check_csv_stream; print(check_csv_stream(StringIO("name,amount\nAna,2\nBen,5\n"), numeric_columns=["amount"]))'

This prints two rows, no duplicates or missing cells, and an amount mean of 3.5.

Run make check from the repository root to run the local validation commands.
The target stops at the first failure. It uses the installed tools and does not
install dependencies or run opt-in hardware or network checks.

See STREAM_USAGE.md for decoded streams, UTF-8 BOM handling, and retry behavior.

See SQL_USAGE.md for the row count comparison and its limits.


See CONTRIBUTING.md for focused test commands and validation limits.


See REPORT_FORMAT.md for JSON fields and null-value meanings.


See EXIT_STATUS.md for shell exit codes and report findings.


See NUMERIC_PRECISION.md for numeric precision and range limits.


Use --max-rows 10000 to reject inputs larger than 10000 data rows without publishing a partial report. See RESOURCE_LIMITS.md for memory use and field-size limits.

Use - as the input path to read a UTF-8 text pipeline. The same delimiter and numeric options apply; the command does not close standard input. For example:

printf 'age\n2\n4\n' | python3 checker.py - --numeric-column age

Use --json for one JSON report on standard output, with diagnostics on standard error. With --output, stdout is emitted only after the file is saved successfully.

Use --fail-on-issues in a CI command to return status 2 when a complete report finds missing cells, repeated rows, or outliers in explicitly selected columns. The report is still printed or saved; parsing and file errors return 1.

Next step: choose a small, clearly labeled synthetic dataset with reviewed normal and anomalous cases for an ML comparison.
