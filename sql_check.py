import argparse
import csv
import json
import os
import sqlite3
import sys
from pathlib import Path

from checker import DELIMITERS, check_csv_stream, terminal_name, open_csv, file_version



def compare_row_counts(path, *, delimiter=",", max_rows=None):
    with open_csv(path) as file:
        version = file_version(file)
        report = check_csv_stream(file, delimiter=delimiter, max_rows=max_rows)
        if report["columns"] != ["name", "age", "city"]:
            raise ValueError("This example needs name, age, city columns in that order.")

        # Read the same open file even if the path is replaced between passes.
        file.seek(0)
        reader = csv.reader(file, delimiter=delimiter, strict=True)
        for row in reader:
            if row:
                break

        def checked_rows():
            count = 0
            for row in reader:
                if not row:
                    continue
                if len(row) != 3:
                    raise ValueError("The file changed during the comparison: row width changed.")
                if max_rows is not None and count >= max_rows:
                    raise ValueError("The file changed during the comparison: row limit exceeded.")
                count += 1
                yield row

        connection = sqlite3.connect(":memory:")
        try:
            connection.execute("CREATE TABLE people (name TEXT, age TEXT, city TEXT)")
            connection.executemany(
                "INSERT INTO people VALUES (?, ?, ?)",
                checked_rows(),
            )
            sql_count = connection.execute("SELECT COUNT(*) FROM people").fetchone()[0]
        finally:
            connection.close()
        after = file_version(file)
        # Replacing the path can unlink the still-open original without editing it.
        if after[:2] != version[:2] or (after[3] == version[3] and after[2] != version[2]):
            raise ValueError("The file changed during the comparison. Run the check again.")

    return report["rows"], sql_count


def main():
    parser = argparse.ArgumentParser(description="Compare CSV and SQLite row counts.")
    parser.add_argument("path", nargs="?", type=Path, default=Path(__file__).with_name("sample.csv"),
                        help="CSV with name, age, city columns (default: sample.csv)")
    parser.add_argument(
        "--delimiter", choices=DELIMITERS, default="comma",
        help="Field separator (default: comma)",
    )
    parser.add_argument("--json", action="store_true", help="Write counts as one JSON object")
    parser.add_argument("--max-rows", type=int, help="Reject larger inputs before opening SQLite")
    args = parser.parse_args()
    try:
        python_count, sql_count = compare_row_counts(args.path, delimiter=DELIMITERS[args.delimiter], max_rows=args.max_rows)
    except KeyboardInterrupt:
        print("Row comparison interrupted.", file=sys.stderr)
        return 130
    except UnicodeDecodeError:
        print("Could not compare row counts: the CSV must use UTF-8 encoding.", file=sys.stderr)
        return 1
    except (OSError, ValueError, csv.Error, sqlite3.Error) as error:
        print(f"Could not compare row counts: {terminal_name(str(error))}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"python_count": python_count, "sqlite_count": sql_count, "match": python_count == sql_count}))
    else:
        print(f"Python row count: {python_count}")
        print(f"SQLite row count: {sql_count}")
        print(f"Counts match: {python_count == sql_count}")
    return int(python_count != sql_count)


if __name__ == "__main__":
    import os
    import sys
    try:
        result = main()
        sys.stdout.flush()
    except BrokenPipeError:
        # Avoid a second failure when Python flushes stdout during shutdown.
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        result = 1
    raise SystemExit(result)
