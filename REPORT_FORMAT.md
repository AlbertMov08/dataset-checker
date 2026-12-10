Report fields

The JSON report from checker.py --output has rows, columns, missing, and duplicates. rows counts nonblank logical data records. columns lists trimmed header names in input order. missing maps each name to the number of whitespace-only cells. duplicates counts copies after the first occurrence of each exact row, including its original cell spacing.

An example for sample.csv can be inspected without installing packages:

python3 checker.py sample.csv --numeric-column age --output /tmp/csv-report-new.json

Choose a fresh destination; an existing file is preserved. numeric appears only when a numeric or outlier column was requested. Each selected column has count, min, max, and mean. count excludes missing cells. An empty numeric column has count zero and JSON null for all three statistics.

potential_outliers appears only for an outlier column. null means fewer than four numeric observations, while zero means an available calculation found none. Neither value means that the dataset has been validated. Numerical strings are converted to floats only for these summaries; the original rows determine duplicate counts. The output contains no full data rows, but column names and aggregate statistics can still be sensitive.

There is no report schema version yet. Consumers should check the fields they need and tolerate additional fields. Use python3 -m json.tool /tmp/csv-report-new.json to inspect the saved file. Remove the temporary example when finished.
