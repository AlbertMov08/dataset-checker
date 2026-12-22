import argparse
import csv
import json
import os
import sqlite3
import sys
from pathlib import Path

from checker import DELIMITERS, check_csv_stream, terminal_name, open_csv


def file_version(file):
    info = os.fstat(file.fileno())
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink


def compare_row_counts(path, *, delimiter=","):
    with open_csv(path) as file:
        version = file_version(file)
        report = check_csv_stream(file, delimiter=delimiter)
        if report["columns"] != ["name", "age", "city"]:
            raise ValueError("This example needs name, age, city columns in that order.")

        # Read the same open file even if the path is replaced between passes.
        file.seek(0)
        reader = csv.reader(file, delimiter=delimiter, strict=True)
        for row in reader:
            if row:
                break

        connection = sqlite3.connect(":memory:")
        try:
            connection.execute("CREATE TABLE people (name TEXT, age TEXT, city TEXT)")
            connection.executemany(
                "INSERT INTO people VALUES (?, ?, ?)",
                (row for row in reader if row),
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
    args = parser.parse_args()
    try:
        python_count, sql_count = compare_row_counts(args.path, delimiter=DELIMITERS[args.delimiter])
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
