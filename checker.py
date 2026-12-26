import argparse
from contextlib import closing
import csv
from decimal import Context, Decimal, InvalidOperation, localcontext
import json
from io import TextIOWrapper
import math
import os
from stat import S_ISREG
from pathlib import Path
from statistics import mean, quantiles
import sys
from tempfile import NamedTemporaryFile


DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t"}


def terminal_name(value):
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in value)


def percentage(part, total):
    if total == 0:
        return 0.0
    return part / total * 100


def outlier_count(values):
    """Count values outside inclusive quartiles plus 1.5 times their range."""
    if len(values) < 4:
        return None
    # Decimal keeps fence arithmetic finite even for extreme float values.
    with localcontext(Context(prec=1100)):
        numbers = [Decimal(value) for value in values]
        lower, _, upper = quantiles(numbers, n=4, method="inclusive")
        margin = (upper - lower) * Decimal("1.5")
        lower_fence = lower - margin
        upper_fence = upper + margin
        return sum(value < lower_fence or value > upper_fence for value in numbers)


def csv_rows(reader):
    while True:
        start = reader.line_num + 1
        try:
            row = next(reader)
        except StopIteration:
            return
        except csv.Error as error:
            raise csv.Error(f"{line_label(start, reader.line_num)}: {error}") from error
        yield row, line_label(start, reader.line_num)


def line_label(start, end):
    return f"Line {start}" if start == end else f"Lines {start}–{end}"


def open_csv(path):
    def opener(name, flags):
        return os.open(name, flags | getattr(os, "O_NONBLOCK", 0))
    file = open(path, newline="", encoding="utf-8-sig", opener=opener)
    try:
        if not S_ISREG(os.fstat(file.fileno()).st_mode):
            raise ValueError("CSV path must point to a regular file; use - for piped input.")
    except BaseException:
        file.close()
        raise
    return file


def file_version(file):
    info = os.fstat(file.fileno())
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink


def check_csv(path, numeric_columns=(), outlier_columns=(), *, delimiter=",", max_rows=None):
    """Count missing cells and repeated rows in a CSV."""
    with open_csv(path) as file:
        before = file_version(file)
        report = check_csv_stream(file, numeric_columns, outlier_columns, delimiter=delimiter, max_rows=max_rows)
        after = file_version(file)
        if after[:2] != before[:2] or (after[3] == before[3] and after[2] != before[2]):
            raise ValueError("The file changed during the check. Run the check again.")
        return report


def check_csv_stream(file, numeric_columns=(), outlier_columns=(), *, delimiter=",", max_rows=None):
    """Check a CSV from an open text stream positioned at the header."""
    if not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in "\r\n":
        raise ValueError("The delimiter must be one character other than a line break.")
    if isinstance(numeric_columns, (str, bytes)) or isinstance(outlier_columns, (str, bytes)):
        raise ValueError("Use a sequence of column names, such as ['age'], rather than one string.")
    try:
        numeric_columns = tuple(numeric_columns)
        outlier_columns = tuple(outlier_columns)
    except TypeError as error:
        raise ValueError("Selected columns must be iterable collections of names.") from error
    if any(not isinstance(name, str) for name in (*numeric_columns, *outlier_columns)):
        raise ValueError("Selected column names must be strings.")
    if max_rows is not None and (type(max_rows) is not int or max_rows < 0):
        raise ValueError("The row limit must be a nonnegative integer.")
    reader = csv.reader(file, delimiter=delimiter, strict=True)
    rows = csv_rows(reader)
    columns = []
    for row, location in rows:
        if row:
            columns = row
            break
    if not columns:
        raise ValueError("The file needs a header row.")

    columns = [name.strip() for name in columns]
    positions = {}
    for index, column in enumerate(columns, start=1):
        if not column:
            raise ValueError(
                f"{location}: each column needs a name. "
                f"Column {index} is blank."
            )
        if column in positions:
            raise ValueError(
                f"{location}: found {column!r} more than once, "
                f"in columns {positions[column]} and {index}."
            )
        positions[column] = index
    outlier_columns = dict.fromkeys(outlier_columns)
    numeric_values = {column: [] for column in (*numeric_columns, *outlier_columns)}
    for column in numeric_values:
        if column not in positions:
            raise ValueError(f"Numeric column {column!r} is not in the header.")

    missing = dict.fromkeys(columns, 0)
    seen = set()
    row_count = 0
    duplicates = 0

    for row, location in rows:
        if not row:
            continue
        if len(row) != len(columns):
            raise ValueError(
                f"{location}: expected {len(columns)} values, "
                f"got {len(row)}."
            )

        if max_rows is not None and row_count >= max_rows:
            raise ValueError(f"{location}: row limit of {max_rows} exceeded.")
        row_count += 1
        for column, value in zip(columns, row):
            if value.strip() == "":
                missing[column] += 1
            elif column in numeric_values:
                try:
                    number = float(value)
                    if not math.isfinite(number):
                        raise ValueError
                    # The exponent changes the scale, but never makes a mantissa zero.
                    mantissa = value.lower().partition("e")[0]
                    underflow = number == 0 and not Decimal(mantissa).is_zero()
                except (ValueError, InvalidOperation) as error:
                    raise ValueError(
                        f"{location}: {column!r} needs a finite number."
                    ) from error
                if underflow:
                    raise ValueError(
                        f"{location}: {column!r} is too small to represent."
                    )
                numeric_values[column].append(number)

        # Count repeats after the first copy.
        record = tuple(row)
        previous_size = len(seen)
        seen.add(record)
        if len(seen) == previous_size:
            duplicates += 1

    report = {
        "rows": row_count,
        "columns": columns,
        "missing": missing,
        "duplicates": duplicates,
    }
    if numeric_values:
        report["numeric"] = {
            column: {
                "count": len(values),
                "min": min(values) if values else None,
                "max": max(values) if values else None,
                "mean": mean(values) if values else None,
            }
            for column, values in numeric_values.items()
        }
        for column in outlier_columns:
            report["numeric"][column]["potential_outliers"] = outlier_count(numeric_values[column])
    return report


def save_report(report, path):
    """Publish a complete report only if the destination is still free."""
    if not path:
        raise ValueError("Give --output a new filename.")
    destination = Path(path)
    temporary = NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=destination.parent, delete=False
    )
    try:
        with temporary:
            json.dump(report, temporary, indent=2, allow_nan=False)
            temporary.write("\n")
        # A hard link publishes the complete file and fails if the name exists.
        os.link(temporary.name, path)
    finally:
        os.unlink(temporary.name)


def stdin_lines(source):
    if not hasattr(source, "buffer"):
        for index, line in enumerate(source):
            yield line.removeprefix("\ufeff") if index == 0 else line
        return
    decoded = TextIOWrapper(source.buffer, encoding="utf-8-sig", errors="strict", newline="")
    try:
        for line in decoded:
            yield line
    finally:
        decoded.detach()


def main():
    parser = argparse.ArgumentParser(description="Check a CSV for basic data problems.")
    parser.add_argument("path", help="CSV file to check, or - for standard input")
    parser.add_argument(
        "--delimiter", choices=DELIMITERS, default="comma",
        help="Field separator (default: comma)",
    )
    parser.add_argument("--output", help="Save the report to a new JSON file")
    parser.add_argument(
        "--numeric-column", action="append", default=[], metavar="NAME",
        help="Summarize a numeric column; repeat for more columns",
    )
    parser.add_argument(
        "--outlier-column", action="append", default=[], metavar="NAME",
        help="Count potential outliers using the 1.5 IQR rule; repeat for more columns",
    )
    parser.add_argument("--json", action="store_true", help="Print only the report JSON on standard output")
    parser.add_argument("--max-rows", type=int, help="Stop without a report if data rows exceed this limit")
    parser.add_argument("--fail-on-issues", action="store_true", help="Return 2 for missing cells, duplicates or selected outliers")
    args = parser.parse_args()

    try:
        if args.path == "-":
            with closing(stdin_lines(sys.stdin)) as lines:
                report = check_csv_stream(
                    lines, args.numeric_column, args.outlier_column,
                    delimiter=DELIMITERS[args.delimiter], max_rows=args.max_rows,
                )
        else:
            report = check_csv(
                args.path, args.numeric_column, args.outlier_column,
                delimiter=DELIMITERS[args.delimiter], max_rows=args.max_rows,
            )
    except KeyboardInterrupt:
        print("CSV check interrupted.", file=sys.stderr)
        return 130
    except UnicodeDecodeError:
        print("Could not check the file: the CSV must use UTF-8 encoding.", file=sys.stderr)
        return 1
    except (OSError, ValueError, csv.Error) as error:
        print(f"Could not check the file: {terminal_name(str(error))}", file=sys.stderr)
        return 1

    issues = (report["duplicates"] > 0 or any(report["missing"].values())
              or any((summary.get("potential_outliers") or 0) > 0
                     for summary in report.get("numeric", {}).values()))
    status = 2 if args.fail_on_issues and issues else 0
    if args.json:
        if args.output is not None:
            try:
                save_report(report, args.output)
            except KeyboardInterrupt:
                print("Report save interrupted.", file=sys.stderr)
                return 130
            except (OSError, ValueError) as error:
                print(f"Could not save the report: {terminal_name(str(error))}", file=sys.stderr)
                return 1
        print(json.dumps(report, allow_nan=False, indent=2))
        return status

    print(f"Rows: {report['rows']}")
    print(f"Columns: {len(report['columns'])}")
    print(f"Duplicate rows: {report['duplicates']}")
    print("Missing values:")
    for column, count in report["missing"].items():
        missing_percent = percentage(count, report["rows"])
        print(f"  {terminal_name(column)}: {count} ({missing_percent:.1f}%)")

    for column, summary in report.get("numeric", {}).items():
        if summary["count"]:
            print(f"Numeric {terminal_name(column)}: min={summary['min']:g}, "
                  f"max={summary['max']:g}, mean={summary['mean']:g} "
                  f"({summary['count']} values)")
        else:
            print(f"Numeric {terminal_name(column)}: no numeric values")

        if "potential_outliers" in summary:
            count = summary["potential_outliers"]
            detail = "needs at least 4 values" if count is None else str(count)
            print(f"Potential outliers {terminal_name(column)}: {detail} (1.5 IQR rule)")

    if args.output is not None:
        try:
            save_report(report, args.output)
        except KeyboardInterrupt:
            print("Report save interrupted.", file=sys.stderr)
            return 130
        except (OSError, ValueError) as error:
            print(f"Could not save the report: {terminal_name(str(error))}", file=sys.stderr)
            return 1
        print(f"Report saved to {terminal_name(args.output)}")
    return status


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
