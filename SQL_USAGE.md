Comparing CSV and SQLite counts

Run these commands from the checkout:

python3 checker.py sample.csv
python3 sql_check.py sample.csv

The supplied made-up sample gives four rows in both commands. sql_check accepts
only name, age, city headers in that order, after trimming header whitespace.
A different schema needs a different example rather than guessing a SQL table.
For semicolon input, pass --delimiter semicolon to both commands.

The SQLite database exists only in memory and closes after the comparison.
Cell values are bound as text, so an age is not validated as a number here.
Use checker.py with --numeric-column age for that separate check. Duplicate
records count as separate rows; matching counts do not prove uniqueness,
correctness, or agreement on every cell.

Both passes read the same open file, even if its path is replaced. Changes to
its size or modification time during the comparison cause an error. Keep the
source unchanged during the command; this check is not a file lock or a full
content-integrity proof. The command writes no database file and leaves the
source CSV intact. Successful output ends with Counts match: True.

For scripts, add --json to return python_count, sqlite_count and match in one object. Failed validation prints no JSON on stdout and keeps the diagnostic on stderr.

python3 sql_check.py sample.csv --json

Use --max-rows 10000 to reject a larger CSV during the validation pass, before opening SQLite. Library callers can pass max_rows to compare_row_counts. Limit failures publish no counts and leave the CSV intact.
