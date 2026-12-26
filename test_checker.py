import io
import csv
from decimal import Context, localcontext
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from checker import check_csv, percentage, save_report


class CsvLineEndingTests(unittest.TestCase):
    def test_cr_only_files_keep_multiline_records_and_error_locations(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "classic.csv"
            path.write_bytes(b'name,note\rAna,"two\rlines"\rAna,"two\rlines"\r')
            report = check_csv(path)
            self.assertEqual(report["rows"], 2)
            self.assertEqual(report["duplicates"], 1)
            path.write_bytes(path.read_bytes() + b'wrong\r')
            with self.assertRaisesRegex(ValueError, "Line 6: expected 2 values"):
                check_csv(path)


class OutlierOffsetTests(unittest.TestCase):
    def test_iqr_counts_survive_negative_offsets_and_positive_unit_changes(self):
        from checker import check_csv_stream
        values = [1, 2, 2, 3, 4, 100]
        for scale, offset in ((1, 0), (1, -100), (10, 700)):
            data = "x\n" + "\n".join(str(value * scale + offset) for value in values)
            report = check_csv_stream(io.StringIO(data), outlier_columns=["x"])
            self.assertEqual(report["numeric"]["x"]["potential_outliers"], 1)
            self.assertEqual(report["numeric"]["x"]["count"], 6)
            self.assertEqual(report["duplicates"], 1)


class ExportPermissionTests(unittest.TestCase):
    def test_unwritable_output_setup_preserves_existing_siblings(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sibling = root / "previous.json"
            sibling.write_text('{"rows": 3}')
            with patch("checker.NamedTemporaryFile", side_effect=PermissionError("read-only directory")):
                with self.assertRaisesRegex(PermissionError, "read-only directory"):
                    save_report({"rows": 1}, root / "new.json")
            self.assertEqual(list(root.iterdir()), [sibling])
            self.assertEqual(json.loads(sibling.read_text()), {"rows": 3})


class OutlierReflectionTests(unittest.TestCase):
    def test_reflecting_measurements_swaps_tails_without_changing_outlier_counts(self):
        from checker import check_csv_stream
        values = [-100, -3, -2, -1, 0, 1, 2, 40]
        reports = []
        for sign in (1, -1):
            source = io.StringIO("x\n" + "\n".join(str(sign * x) for x in values))
            reports.append(check_csv_stream(source, outlier_columns=["x"])["numeric"]["x"])
        self.assertEqual(reports[0]["potential_outliers"], 2)
        self.assertEqual(reports[1]["potential_outliers"], 2)
        self.assertEqual(reports[0]["min"], -reports[1]["max"])
        self.assertEqual(reports[0]["mean"], -reports[1]["mean"])


class EscapedQuoteTests(unittest.TestCase):
    def test_escaped_quotes_keep_header_names_duplicates_and_json_keys_intact(self):
        from checker import check_csv_stream
        source = io.StringIO('"reading ""A""","note"\n2,"said ""yes"""\n2,"said ""yes"""\n4,""\n')
        report = check_csv_stream(source, numeric_columns=['reading "A"'])
        self.assertEqual(report["columns"], ['reading "A"', 'note'])
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(report["missing"], {'reading "A"': 0, 'note': 1})
        self.assertAlmostEqual(report["numeric"]['reading "A"']["mean"], 8 / 3)
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "quoted.json"
            save_report(report, output)
            self.assertEqual(json.loads(output.read_text()), report)


class CheckerTests(unittest.TestCase):
    def test_report_destination_directory_and_contents_are_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "report.json"
            output.mkdir()
            existing = output / "keep.txt"
            existing.write_bytes(b"existing user content")
            with self.assertRaises(FileExistsError):
                save_report({"rows": 0}, output)
            self.assertEqual(existing.read_bytes(), b"existing user content")
            self.assertEqual(list(Path(folder).iterdir()), [output])
            self.assertEqual(list(output.iterdir()), [existing])


    def test_invalid_delimiters_fail_before_reading_the_source(self):
        from checker import check_csv_stream
        for delimiter in (None, True, 1, "", "||", "\n", "\r"):
            source = io.StringIO("name,value\na,2\n")
            with self.subTest(delimiter=delimiter), self.assertRaisesRegex(ValueError, "delimiter"):
                check_csv_stream(source, delimiter=delimiter)
            self.assertEqual(source.tell(), 0)
        report = check_csv_stream(io.StringIO("name|value\na|2\n"), delimiter="|")
        self.assertEqual(report["rows"], 1)
        self.assertEqual(report["columns"], ["name", "value"])


    def test_row_permutation_preserves_counts_and_numeric_summaries(self):
        from checker import check_csv_stream
        rows = ["a,1", "b,", "a,1", "c,9", "d,3", "e,5"]
        baseline = check_csv_stream(io.StringIO("id,value\n" + "\n".join(rows)), ["value"], ["value"])
        for reordered in (rows[::-1], rows[2:] + rows[:2]):
            report = check_csv_stream(io.StringIO("id,value\n" + "\n".join(reordered)), ["value"], ["value"])
            self.assertEqual(report, baseline)
        self.assertEqual(baseline["duplicates"], 1)
        self.assertEqual(baseline["missing"]["value"], 1)


    def test_numeric_missing_cells_are_excluded_from_mean_and_iqr_sample_size(self):
        from checker import check_csv_stream
        report = check_csv_stream(io.StringIO('x,y\n2,a\n,b\n6,c\n" ",d\n10,e\n'), outlier_columns=["x"])
        self.assertEqual(report["rows"], 5)
        self.assertEqual(report["missing"]["x"], 2)
        self.assertEqual(report["numeric"]["x"],
                         {"count": 3, "min": 2, "max": 10, "mean": 6, "potential_outliers": None})


    def test_stream_checker_starts_at_current_position_without_closing_source(self):
        from checker import check_csv_stream
        source = io.StringIO("metadata that is not CSV\nname,value\na,2\nb,4\n")
        source.readline()
        report = check_csv_stream(source, numeric_columns=["value"])
        self.assertEqual(report["columns"], ["name", "value"])
        self.assertEqual(report["rows"], 2)
        self.assertEqual(report["numeric"]["value"]["mean"], 3)
        self.assertFalse(source.closed)
        self.assertEqual(source.read(), "")


    def test_numeric_inference_remains_opt_in_for_identifier_columns(self):
        self.path.write_text("id,amount\n001,5\n1,10\nNA,15\n", encoding="utf-8")
        report = check_csv(self.path, ["amount"])
        self.assertEqual(list(report["numeric"]), ["amount"])
        self.assertEqual(report["numeric"]["amount"]["mean"], 10)
        self.assertEqual(report["duplicates"], 0)
        with self.assertRaisesRegex(ValueError, "Line 4.*id.*finite"):
            check_csv(self.path, ["id", "amount"])


    def test_numeric_missingness_recognizes_unicode_space_without_dropping_zero(self):
        self.path.write_text("value\n\u2003\n\u00a0\n0\n-0\n", encoding="utf-8")
        report = check_csv(self.path, ["value"])
        self.assertEqual(report["rows"], 4)
        self.assertEqual(report["missing"], {"value": 2})
        self.assertEqual(report["numeric"]["value"],
                         {"count": 2, "min": 0, "max": 0, "mean": 0})
        self.assertEqual(report["duplicates"], 0)


    def test_unicode_report_paths_publish_once_and_preserve_existing_content(self):
        output = self.path.parent / "résumé_日本語.json"
        report = {"rows": 1, "columns": ["名前"]}
        save_report(report, output)
        original = output.read_bytes()
        self.assertEqual(json.loads(original), report)
        with self.assertRaises(FileExistsError):
            save_report({"rows": 999}, output)
        self.assertEqual(output.read_bytes(), original)
        self.assertEqual(set(self.path.parent.iterdir()), {output})

    def test_numeric_equivalents_keep_original_duplicate_semantics(self):
        self.path.write_text("amount\n1\n1.0\n1e0\n+1\n1\n", encoding="utf-8")
        report = check_csv(self.path, ["amount"], ["amount"])
        self.assertEqual(report["rows"], 5)
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(report["numeric"]["amount"],
                         {"count": 5, "min": 1, "max": 1, "mean": 1,
                          "potential_outliers": 0})

    def test_quoted_empty_records_count_as_rows_while_blank_lines_do_not(self):
        self.path.write_text('value\n\n""\n""\n7', encoding="utf-8")
        report = check_csv(self.path, ["value"])
        self.assertEqual(report["rows"], 3)
        self.assertEqual(report["missing"], {"value": 2})
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(report["numeric"]["value"],
                         {"count": 1, "min": 7, "max": 7, "mean": 7})

    def test_stream_read_failure_never_returns_a_partial_report(self):
        from checker import check_csv_stream

        class BrokenSource:
            def __iter__(self):
                yield "name,age\n"
                yield "Ana,20\n"
                raise OSError("source disconnected")

        with self.assertRaisesRegex(OSError, "source disconnected"):
            check_csv_stream(BrokenSource(), ["age"])

    def test_cli_handles_oversized_fields_without_publishing_a_report(self):
        content = "name\n" + "a" * (csv.field_size_limit() + 1) + "\n"
        self.path.write_text(content, encoding="utf-8")
        output = self.path.with_suffix(".json")
        result = subprocess.run([sys.executable, "checker.py", str(self.path), "--output", str(output)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Line 2", result.stderr)
        self.assertIn("field larger", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse(output.exists())
        self.assertEqual(self.path.read_text(encoding="utf-8"), content)


    def test_interrupted_export_removes_partial_json_and_preserves_source(self):
        self.path.write_text("name\nAna\n", encoding="utf-8")
        original = self.path.read_bytes()
        output = self.path.with_suffix(".json")

        def interrupt(report, stream, **options):
            stream.write('{"rows":')
            raise KeyboardInterrupt

        with patch("checker.json.dump", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                save_report(check_csv(self.path), output)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])


    def test_column_reordering_keeps_statistics_attached_to_names(self):
        rows = [["name", "amount", "units"], ["A", "2", "10"], ["B", "", "20"],
                ["A", "2", "10"], ["C", "100", ""]]
        baseline = None
        for order in ((0, 1, 2), (2, 0, 1), (1, 2, 0)):
            with self.path.open("w", newline="", encoding="utf-8") as stream:
                csv.writer(stream).writerows([[row[index] for index in order] for row in rows])
            report = check_csv(self.path, ["units"], ["amount"])
            self.assertEqual(report.pop("columns"), [rows[0][index] for index in order])
            if baseline is None:
                baseline = report
            self.assertEqual(report, baseline)
        self.assertEqual(baseline["duplicates"], 1)
        self.assertEqual(baseline["numeric"]["units"]["mean"], 40 / 3)


    def test_stream_checker_accepts_a_single_pass_nonseekable_source(self):
        from checker import check_csv_stream

        class SinglePass:
            def __init__(self):
                self.lines = iter(["name,amount\n", '"two\n', 'lines",3\n', "other,\n"])

            def __iter__(self):
                return self

            def __next__(self):
                return next(self.lines)

        report = check_csv_stream(SinglePass(), ["amount"])
        self.assertEqual(report["rows"], 2)
        self.assertEqual(report["missing"], {"name": 0, "amount": 1})
        self.assertEqual(report["numeric"]["amount"], {"count": 1, "min": 3, "max": 3, "mean": 3})


    def test_signed_and_exponent_zero_are_valid_without_becoming_missing(self):
        self.path.write_text("value\n+0\n-0\n0e-999999\n-0.0e999999\n", encoding="utf-8")
        report = check_csv(self.path, outlier_columns=["value"])
        self.assertEqual(report["missing"], {"value": 0})
        self.assertEqual(report["numeric"]["value"],
                         {"count": 4, "min": 0, "max": 0, "mean": 0, "potential_outliers": 0})
        self.assertEqual(report["duplicates"], 0)

    def test_numeric_and_duplicate_reports_are_equivalent_across_csv_dialects(self):
        rows = [["name", "amount"], ["A;B, C\tD", "2.5"], ["two\nlines", "7.5"],
                ["A;B, C\tD", "2.5"], ["empty", " "]]
        expected = None
        for separator in (",", ";", "\t"):
            with self.subTest(separator=separator):
                with self.path.open("w", newline="", encoding="utf-8") as stream:
                    csv.writer(stream, delimiter=separator).writerows(rows)
                result = check_csv(self.path, ["amount"], delimiter=separator)
                if expected is None:
                    expected = result
                    self.assertEqual(result["duplicates"], 1)
                    self.assertEqual(result["numeric"]["amount"]["count"], 3)
                self.assertEqual(result, expected)

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "data.csv"

    def check_text(self, text):
        self.path.write_text(text, encoding="utf-8")
        return check_csv(self.path)

    def test_cli_escapes_control_characters_in_column_names(self):
        column = "amount\x1b[2J"
        self.path.write_text(f"{column}\n1\n2\n3\n100\n", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "checker.py", str(self.path), "--outlier-column", column],
            capture_output=True, text=True, check=True,
        )
        self.assertNotIn("\x1b", result.stdout)
        self.assertIn("amount\\x1b[2J", result.stdout)

    def test_duplicate_detection_preserves_cell_whitespace_and_spelling(self):
        report = self.check_text("value,other\n1,x\n1 ,x\n01,x\n1,x\n ,\n,\n")
        self.assertEqual(report["rows"], 6)
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(report["missing"], {"value": 2, "other": 2})

    def test_repeated_numeric_flags_produce_one_summary_and_outlier_count(self):
        self.path.write_text("amount\n1\n2\n3\n100\n", encoding="utf-8")
        report = check_csv(self.path, ["amount", "amount"], ["amount", "amount"])
        self.assertEqual(list(report["numeric"]), ["amount"])
        self.assertEqual(report["numeric"]["amount"]["count"], 4)
        self.assertEqual(report["numeric"]["amount"]["potential_outliers"], 1)

    def test_mean_of_opposite_extreme_values_stays_finite(self):
        self.path.write_text("amount\n1e308\n1e308\n-1e308\n-1e308\n", encoding="utf-8")
        report = check_csv(self.path, ["amount"])
        self.assertEqual(report["numeric"]["amount"]["mean"], 0)
        self.assertEqual(report["numeric"]["amount"]["count"], 4)
        json.dumps(report, allow_nan=False)

    def test_nonserializable_report_leaves_no_destination_or_temporary(self):
        output = Path(self.folder.name) / "report.json"
        for report in ({"value": object()}, {"value": float("nan")}):
            with self.subTest(report=report):
                with self.assertRaises((TypeError, ValueError)):
                    save_report(report, output)
                self.assertFalse(output.exists())
                self.assertEqual(list(Path(self.folder.name).iterdir()), [])

    def test_cli_errors_escape_control_characters_in_missing_filenames(self):
        path = Path(self.folder.name) / "missing\x1b[2J.csv"
        for script in ("checker.py", "sql_check.py"):
            with self.subTest(script=script):
                result = subprocess.run([sys.executable, script, str(path)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("\x1b", result.stderr)
                self.assertIn("missing", result.stderr)

        import io
        from contextlib import redirect_stderr
        import checker
        import sql_check
        for module, operation in ((checker, "check_csv"), (sql_check, "compare_row_counts")):
            error_output = io.StringIO()
            with self.subTest(module=module.__name__), \
                    patch.object(module, operation, side_effect=OSError("bad\x1b[2J input")), \
                    patch.object(sys, "argv", [module.__name__, "missing.csv"]), \
                    redirect_stderr(error_output):
                self.assertEqual(module.main(), 1)
            self.assertNotIn("\x1b", error_output.getvalue())
            self.assertIn("bad\\x1b[2J input", error_output.getvalue())

    def test_outlier_counts_are_invariant_to_units_and_row_order(self):
        values = [0, 1, 2, 3, 4, 5, 100]
        for scale, offset in ((1, 0), (1000, 250), (-2, 15)):
            for ordered in (values, list(reversed(values))):
                with self.subTest(scale=scale, offset=offset, ordered=ordered):
                    self.path.write_text("value\n" + "".join(f"{v * scale + offset}\n" for v in ordered))
                    report = check_csv(self.path, outlier_columns=["value"])
                    self.assertEqual(report["numeric"]["value"]["potential_outliers"], 1)
                    self.assertEqual(report["rows"], 7)

    def test_duplicate_records_keep_embedded_line_endings_distinct(self):
        self.path.write_bytes(b'value,other\r\n"a\r\nb",x\r\n"a\nb",x\r\n"a\r\nb",x\r\n')
        original = self.path.read_bytes()
        report = check_csv(self.path)
        self.assertEqual(report["rows"], 3)
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(self.path.read_bytes(), original)

    def test_export_refuses_hard_link_aliases_of_the_source(self):
        self.path.write_text("value\n1\n2\n")
        original = self.path.read_bytes()
        alias = self.path.with_name("alias.json")
        import os
        os.link(self.path, alias)
        with self.assertRaises(FileExistsError):
            save_report(check_csv(self.path), alias)
        self.assertEqual(alias.read_bytes(), original)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(set(self.path.parent.iterdir()), {self.path, alias})

    def test_numeric_summary_exports_smallest_subnormal_without_rounding_to_zero(self):
        self.path.write_text("value\n5e-324\n5e-324\n5e-324\n5e-324\n")
        report = check_csv(self.path, outlier_columns=["value"])
        output = self.path.with_name("subnormal.json")
        save_report(report, output)
        summary = json.loads(output.read_text())["numeric"]["value"]
        for key in ("min", "max", "mean"):
            self.assertEqual(summary[key], 5e-324)
            self.assertGreater(summary[key], 0)
        self.assertEqual(summary["potential_outliers"], 0)

    def test_counts(self):
        report = self.check_text("name,age\nAna,19\nSam,\nAna,19\nAna,19\n")
        self.assertEqual(report["rows"], 4)
        self.assertEqual(report["columns"], ["name", "age"])
        self.assertEqual(report["missing"], {"name": 0, "age": 1})
        self.assertEqual(report["duplicates"], 2)

    def test_blanks(self):
        report = self.check_text('name,age\n\n"   ",\n,\n')
        self.assertEqual(report["rows"], 2)
        self.assertEqual(report["missing"], {"name": 2, "age": 2})
        self.assertEqual(report["duplicates"], 0)

    def test_header_only(self):
        report = self.check_text("name,age\n")
        self.assertEqual(report["rows"], 0)
        self.assertEqual(report["duplicates"], 0)
        self.assertEqual(report["missing"], {"name": 0, "age": 0})

    def test_blank_lines_before_header(self):
        report = self.check_text("\n\nname,age\nAna,19\n")
        self.assertEqual(report["rows"], 1)
        self.assertEqual(report["columns"], ["name", "age"])

    def test_bad_headers(self):
        for text in ["", "\n\n", "name,\n", "name,  \n", "name, name\n"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    self.check_text(text)

    def test_blank_header_name_identifies_the_line_and_column(self):
        with self.assertRaisesRegex(ValueError, r"Line 2: .*Column 2 is blank"):
            self.check_text("\nname, ,city\nAna,20,Oakland\n")

    def test_repeated_header_names_identify_the_trimmed_name(self):
        with self.assertRaisesRegex(ValueError, r"Line 2: .*'age' more than once, in columns 2 and 3"):
            self.check_text("\nname,age, age ,city\n")

    def test_wrong_row_length(self):
        for text in ["name,age\nAna\n", "name,age\nAna,19,Berkeley\n"]:
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "expected 2 values"):
                    self.check_text(text)

    def test_quoted_cells(self):
        report = self.check_text('name,note\nAna,"hello, there"\nSam,"two\nlines"\n')
        self.assertEqual(report["rows"], 2)
        self.assertEqual(report["missing"], {"name": 0, "note": 0})

    def test_cli_accepts_tab_and_semicolon_delimiters_with_quoted_fields(self):
        for kind, separator in (("tab", "\t"), ("semicolon", ";")):
            with self.subTest(kind=kind):
                self.path.write_text(
                    f'name{separator}note{separator}age\n'
                    f'Ana{separator}"one{separator}two"{separator}19\n'
                    f'Sam{separator}{separator}21\n',
                    encoding="utf-8",
                )
                result = subprocess.run(
                    [sys.executable, "checker.py", str(self.path),
                     "--delimiter", kind, "--numeric-column", "age"],
                    capture_output=True, text=True, check=True,
                )
                self.assertIn("Columns: 3", result.stdout)
                self.assertIn("  note: 1 (50.0%)", result.stdout)
                self.assertIn("mean=20 (2 values)", result.stdout)

    def test_multiline_cells_keep_physical_line_numbers_in_errors(self):
        self.check_text('name,age\n"two\nlines",20\nSam,nope\n')
        with self.assertRaisesRegex(ValueError, "Line 4: 'age' needs a finite number"):
            check_csv(self.path, ["age"])
        self.path.write_text('name,age\n"two\nlines",20\nSam\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Line 4: expected 2 values, got 1"):
            check_csv(self.path)

    def test_multiline_row_validation_names_the_full_record_range(self):
        self.path.write_text('name,age\n"two\nlines",nope\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Lines 2–3: 'age' needs a finite number"):
            check_csv(self.path, ["age"])

    def test_header_spaces_and_bom(self):
        report = self.check_text("\ufeff name , age \nAna,19\n")
        self.assertEqual(report["columns"], ["name", "age"])

    def test_unfinished_quote(self):
        with self.assertRaises(csv.Error):
            self.check_text('name,note\nAna,"unfinished')

    def test_csv_parser_errors_include_the_physical_line(self):
        for text, location in (('"unfinished', "Line 1"),
                           ('name,note\nAna,"two\nunfinished', "Lines 2–3"),
                           ('name\n' + 'x' * (csv.field_size_limit() + 1), "Line 2")):
            with self.subTest(location=location):
                with self.assertRaisesRegex(csv.Error, f"{location}:"):
                    self.check_text(text)
                original = self.path.read_bytes()
                result = self.run_export(self.path.with_suffix(".json"))
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"{location}:", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(self.path.read_bytes(), original)
                self.assertFalse(self.path.with_suffix(".json").exists())

    def test_invalid_encoding(self):
        self.path.write_bytes(b"name\n\xff\n")
        with self.assertRaises(UnicodeDecodeError):
            check_csv(self.path)

    def test_percentage(self):
        self.assertEqual(percentage(1, 4), 25.0)
        self.assertEqual(percentage(0, 0), 0.0)

    def test_numeric_summary_skips_missing_values_and_keeps_repeated_rows(self):
        self.check_text("name,age\nAna,19\nSam,\nAna,19\nLee,22\n")
        report = check_csv(self.path, ["age"])
        self.assertEqual(report["numeric"], {
            "age": {"count": 3, "min": 19, "max": 22, "mean": 20},
        })
        self.assertEqual(report["missing"]["age"], 1)
        self.assertEqual(report["duplicates"], 1)

    def test_numeric_empty_columns_have_null_statistics(self):
        for text in ("age\n", 'age\n" "\n'):
            with self.subTest(text=text):
                self.check_text(text)
                self.assertEqual(check_csv(self.path, ["age"])["numeric"]["age"], {
                    "count": 0, "min": None, "max": None, "mean": None,
                })

    def test_numeric_columns_reject_missing_headers_and_invalid_values(self):
        self.check_text("age\n19\n")
        with self.assertRaisesRegex(ValueError, "not in the header"):
            check_csv(self.path, ["height"])
        for value in ("unknown", "NaN", "inf", "-inf", "1e400"):
            with self.subTest(value=value):
                self.check_text(f"age\n{value}\n")
                with self.assertRaisesRegex(ValueError, "Line 2: 'age' needs a finite number"):
                    check_csv(self.path, ["age"])

    def test_multiple_numeric_columns_and_large_finite_means(self):
        self.check_text("x,y\n1e308,-2.5\n1e308,1.5\n")
        report = check_csv(self.path, ["x", "y", "x"])
        self.assertEqual(report["numeric"]["x"]["mean"], 1e308)
        self.assertEqual(report["numeric"]["y"]["mean"], -0.5)
        json.dumps(report, allow_nan=False)

    def test_numeric_underflow_is_reported_instead_of_becoming_zero(self):
        for value in ("1e-400", "-1e-400", "1e-9999999999999999999999"):
            with self.subTest(value=value):
                self.check_text(f"amount\n{value}\n")
                with self.assertRaisesRegex(ValueError, "Line 2:.*too small"):
                    check_csv(self.path, ["amount"])

    def test_small_representable_numbers_and_zero_remain_valid(self):
        self.check_text("amount\n5e-324\n0e-400\n-0.0\n-0e9999999999999999999999\n")
        summary = check_csv(self.path, ["amount"])["numeric"]["amount"]
        self.assertEqual(summary["count"], 4)
        self.assertEqual(summary["max"], 5e-324)
        self.assertEqual(summary["min"], 0)

    def test_numeric_cli_prints_and_exports_summary(self):
        self.check_text("age,height\n19,160\n,170\n21,180\n")
        output = self.path.with_suffix(".json")
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("checker.py")),
             str(self.path), "--numeric-column", "age", "--numeric-column", "height",
             "--output", str(output)], capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Numeric age: min=19, max=21, mean=20 (2 values)", result.stdout)
        self.assertEqual(json.loads(output.read_text())["numeric"]["height"]["mean"], 170)

    def test_outlier_counts_are_opt_in_and_do_not_remove_rows(self):
        self.check_text("x\n1\n2\n2\n3\n100\n")
        self.assertNotIn("numeric", check_csv(self.path))
        report = check_csv(self.path, outlier_columns=["x"])
        self.assertEqual(report["rows"], 5)
        self.assertEqual(report["numeric"]["x"]["potential_outliers"], 1)
        self.assertEqual(report["numeric"]["x"]["count"], 5)

    def test_outlier_small_constant_and_extreme_samples(self):
        for values, expected in (([], None), ([1, 2, 3], None),
                                 ([2]*4, 0), ([0, 1, 1, 2], 0),
                                 ([-1e308, 0, 0, 0, 1e308], 2)):
            with self.subTest(values=values):
                self.check_text("x\n" + "".join(f"{value}\n" for value in values))
                report = check_csv(self.path, outlier_columns=["x"])
                self.assertEqual(report["numeric"]["x"]["potential_outliers"], expected)
                json.dumps(report, allow_nan=False)

    def test_outlier_fences_include_endpoints_but_flag_values_beyond_them(self):
        for last, expected in (("6", 0), ("6.000000000000001", 1)):
            with self.subTest(last=last):
                self.check_text(f"x\n0\n1\n2\n3\n{last}\n")
                summary = check_csv(self.path, outlier_columns=["x"])["numeric"]["x"]
                self.assertEqual(summary["potential_outliers"], expected)

    def test_outlier_fences_do_not_inherit_decimal_exponent_limits(self):
        self.path.write_text("amount\n1e-20\n2e-20\n2e-20\n3e-20\n1e-18\n", encoding="utf-8")
        with localcontext(Context(Emin=-5, Emax=5)):
            report = check_csv(self.path, outlier_columns=["amount"])
        self.assertEqual(report["numeric"]["amount"]["potential_outliers"], 1)

    def test_outlier_cli(self):
        self.check_text("x\n1\n2\n2\n3\n100\n")
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("checker.py")),
             str(self.path), "--outlier-column", "x"], capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Potential outliers x: 1 (1.5 IQR rule)", result.stdout)

    def test_outlier_export_distinguishes_unavailable_from_zero(self):
        output = self.path.with_suffix(".json")
        for values, expected in (([], None), ([2, 2, 2], None),
                                 ([2, 2, 2, 2], 0), ([1, 2, 2, 3, 100], 1)):
            with self.subTest(values=values):
                original = "x,y\n" + "".join(f"{value},\n" for value in values)
                self.path.write_text(original, encoding="utf-8")
                result = subprocess.run(
                    [sys.executable, str(Path(__file__).with_name("checker.py")),
                     str(self.path), "--outlier-column", "x", "--numeric-column", "x",
                     "--outlier-column", "x", "--output", str(output)],
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(output.read_text(encoding="utf-8"))
                self.assertEqual(report["numeric"]["x"]["potential_outliers"], expected)
                self.assertEqual(report["numeric"]["x"]["count"], len(values))
                self.assertEqual(report["rows"], len(values))
                self.assertEqual(report["missing"]["y"], len(values))
                self.assertEqual(result.stdout.count("Potential outliers x:"), 1)
                self.assertEqual(self.path.read_text(encoding="utf-8"), original)
                output.unlink()

    def run_export(self, output):
        return subprocess.run(
            [sys.executable, str(Path(__file__).with_name("checker.py")),
             str(self.path), "--output", str(output)],
            capture_output=True, text=True,
        )

    def test_report_publication_failure_cleans_temporary_file(self):
        output = self.path.with_suffix(".json")
        for failure in (OSError("disk full"), KeyboardInterrupt()):
            with self.subTest(failure=type(failure).__name__):
                with patch("checker.os.link", side_effect=failure):
                    with self.assertRaises(type(failure)):
                        save_report({"rows": 0}, output)
                self.assertEqual(list(Path(self.folder.name).iterdir()), [])

    def test_json_export_preserves_unicode_and_control_character_headers(self):
        report = self.check_text('"東京\nvalue",café\n,hello\n')
        output = self.path.with_suffix(".json")
        save_report(report, output)
        self.assertEqual(json.loads(output.read_text(encoding="utf-8")), report)
        self.assertEqual(report["missing"]["東京\nvalue"], 1)
        self.assertEqual(output.read_bytes()[-1:], b"\n")

    def test_json_export(self):
        self.check_text("name,age\nAna,19\nSam,\nAna,19\n")
        output = self.path.with_suffix(".json")
        result = self.run_export(output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("age: 1 (33.3%)", result.stdout)
        self.assertEqual(json.loads(output.read_text(encoding="utf-8")), {
            "rows": 3, "columns": ["name", "age"],
            "missing": {"name": 0, "age": 1}, "duplicates": 1,
        })

    def test_export_does_not_overwrite_input(self):
        original = "name,age\nAna,19\n"
        self.check_text(original)
        result = self.run_export(self.path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Could not save the report", result.stderr)
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)

    def test_export_refuses_symlinks_without_touching_their_targets(self):
        self.check_text("name,age\nAna,19\n")
        output = self.path.with_suffix(".json")
        target = self.path.parent / "target.json"
        for existing in (False, True):
            with self.subTest(existing=existing):
                if existing:
                    target.write_bytes(b"preserve this report")
                output.symlink_to(target)
                result = self.run_export(output)
                self.assertEqual(result.returncode, 1)
                self.assertIn("Could not save the report", result.stderr)
                self.assertNotIn("Report saved", result.stdout)
                self.assertTrue(output.is_symlink())
                self.assertEqual(output.readlink(), target)
                if existing:
                    self.assertEqual(target.read_bytes(), b"preserve this report")
                else:
                    self.assertFalse(target.exists())
                output.unlink()

    def test_export_preserves_a_report_created_while_writing(self):
        output = self.path.with_suffix(".json")
        original_dump = json.dump

        def write_then_create_destination(report, file, **options):
            original_dump(report, file, **options)
            output.write_text("concurrent report", encoding="utf-8")

        with patch("checker.json.dump", side_effect=write_then_create_destination):
            with self.assertRaises(FileExistsError):
                save_report({"rows": 4}, output)
        self.assertEqual(output.read_text(encoding="utf-8"), "concurrent report")
        self.assertEqual(list(output.parent.iterdir()), [output])

    def test_failed_report_write_leaves_no_partial_output(self):
        output = self.path.with_suffix(".json")

        def fail_after_write(report, file, **options):
            file.write('{"rows":')
            raise OSError("Simulated write failure")

        with patch("checker.json.dump", side_effect=fail_after_write):
            with self.assertRaisesRegex(OSError, "Simulated write failure"):
                save_report({"rows": 4}, str(output))
        self.assertEqual(list(output.parent.iterdir()), [])

    def test_failed_report_close_prevents_publication(self):
        output = self.path.with_suffix(".json")

        class FailingClose:
            def __init__(self, temporary):
                self.temporary = temporary
                self.name = temporary.name

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.temporary.close()
                raise OSError("Simulated close failure")

            def write(self, text):
                return self.temporary.write(text)

        from tempfile import NamedTemporaryFile
        with patch("checker.NamedTemporaryFile",
                   side_effect=lambda **options: FailingClose(NamedTemporaryFile(**options))):
            with self.assertRaisesRegex(OSError, "Simulated close failure"):
                save_report({"rows": 4}, output)
        self.assertEqual(list(output.parent.iterdir()), [])

    def test_export_rejects_nonfinite_values_without_creating_a_report(self):
        output = self.path.with_suffix(".json")
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    save_report({"numeric": {"age": {"mean": value}}}, output)
                self.assertEqual(list(output.parent.iterdir()), [])

    def test_export_missing_folder(self):
        self.check_text("name,age\nAna,19\n")
        result = self.run_export(self.path.parent / "missing" / "report.json")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Could not save the report", result.stderr)
        self.assertNotIn("Report saved", result.stdout)

    def test_export_rejects_an_empty_output_path(self):
        self.check_text("name,age\nAna,19\n")
        result = self.run_export("")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Could not save the report", result.stderr)
        self.assertNotIn("Report saved", result.stdout)

    def test_invalid_csv_does_not_create_report(self):
        self.path.write_text("name,age\nAna\n", encoding="utf-8")
        output = self.path.with_suffix(".json")
        result = self.run_export(output)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Could not check the file", result.stderr)
        self.assertFalse(output.exists())

    def test_cli_parse_failures_preserve_input_and_do_not_create_reports(self):
        for content in (b"name\n\xff\n", b'name,note\nAna,"unfinished',
                        b"name,name\nAna,Sam\n", b"\n\n"):
            with self.subTest(content=content):
                self.path.write_bytes(content)
                output = self.path.with_suffix(".json")
                result = self.run_export(output)
                self.assertEqual(result.returncode, 1)
                self.assertIn("Could not check the file:", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual(self.path.read_bytes(), content)
                self.assertFalse(output.exists())

    def test_numeric_cli_failures_preserve_input_and_existing_reports(self):
        output = self.path.with_suffix(".json")
        for option in ("--numeric-column", "--outlier-column"):
            for value, column in (("bad", "amount"), ("NaN", "amount"),
                                  ("1e-400", "amount"), ("1", "missing")):
                for existing in (False, True):
                    with self.subTest(option=option, value=value, column=column, existing=existing):
                        original = f"amount\n{value}\n".encode()
                        self.path.write_bytes(original)
                        if existing:
                            output.write_bytes(b"previous report")
                        result = subprocess.run(
                            [sys.executable, str(Path(__file__).with_name("checker.py")),
                             str(self.path), option, column, "--output", str(output)],
                            capture_output=True, text=True,
                        )
                        self.assertEqual(result.returncode, 1)
                        self.assertIn("Could not check the file:", result.stderr)
                        self.assertNotIn("Traceback", result.stderr)
                        self.assertEqual(result.stdout, "")
                        self.assertEqual(self.path.read_bytes(), original)
                        if existing:
                            self.assertEqual(output.read_bytes(), b"previous report")
                            output.unlink()
                        else:
                            self.assertFalse(output.exists())

    def test_cli_missing_input_does_not_create_a_report(self):
        output = self.path.with_suffix(".json")
        result = self.run_export(output)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Could not check the file:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.path.exists())
        self.assertFalse(output.exists())



class RepeatedDatasetTests(unittest.TestCase):
    def test_repeating_records_scales_counts_but_keeps_numeric_summary(self):
        from checker import check_csv_stream
        records = 'Ana,1\nBen,\nAna,1\nCal,9\n'
        baseline = check_csv_stream(io.StringIO('name,value\n' + records), ['value'])
        for repeats in (2, 5):
            report = check_csv_stream(io.StringIO('name,value\n' + records * repeats), ['value'])
            self.assertEqual(report['rows'], 4 * repeats)
            self.assertEqual(report['duplicates'], 4 * repeats - 3)
            self.assertEqual(report['missing'], {'name': 0, 'value': repeats})
            self.assertEqual(percentage(report['missing']['value'], report['rows']), 25)
            for field in ('min', 'max', 'mean'):
                self.assertEqual(report['numeric']['value'][field], baseline['numeric']['value'][field])
            self.assertEqual(report['numeric']['value']['count'], 3 * repeats)



class UnicodeIdentityTests(unittest.TestCase):
    def test_canonical_unicode_equivalents_remain_distinct_source_records(self):
        from checker import check_csv_stream
        report = check_csv_stream(io.StringIO('name\nCaf\u00e9\nCafe\u0301\nCaf\u00e9\n'))
        self.assertEqual(report['rows'], 3)
        self.assertEqual(report['duplicates'], 1)
        self.assertEqual(report['missing'], {'name': 0})



class EmbeddedBomTests(unittest.TestCase):
    def test_only_the_file_prefix_bom_is_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'bom.csv'
            path.write_text('\ufeffname,value\nAna,1\n\ufeffAna,1\nAna,1\n', encoding='utf-8')
            before = path.read_bytes()
            report = check_csv(path, ['value'])
            self.assertEqual(report['columns'], ['name', 'value'])
            self.assertEqual(report['rows'], 3)
            self.assertEqual(report['duplicates'], 1)
            self.assertEqual(report['numeric']['value']['count'], 3)
            self.assertEqual(path.read_bytes(), before)



class CombinedNumericCommandTests(unittest.TestCase):
    def test_numeric_and_outlier_flags_keep_separate_missingness_and_json_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, output = root / 'values.csv', root / 'report.json'
            source.write_text('a,b\n1,\n2,10\n2,20\n3,\n100,30\n')
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('checker.py')),
                                     str(source), '--numeric-column', 'b', '--outlier-column', 'a',
                                     '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(output.read_text())
            self.assertEqual(report['missing'], {'a': 0, 'b': 2})
            self.assertEqual(report['numeric']['a']['potential_outliers'], 1)
            self.assertEqual(report['numeric']['a']['count'], 5)
            self.assertEqual(report['numeric']['b'], {'count': 3, 'min': 10, 'max': 30, 'mean': 20})
            self.assertIn('Potential outliers a: 1', result.stdout)



class MultilineNumericErrorTests(unittest.TestCase):
    def test_bad_numeric_cell_reports_the_whole_logical_record(self):
        from checker import check_csv_stream
        with self.assertRaisesRegex(ValueError, "Lines 3–4: 'amount' needs a finite number"):
            check_csv_stream(io.StringIO('name,amount\nAna,2\n"Ben\nLee",not-a-number\n'), ['amount'])



class DecimalRoundingIsolationTests(unittest.TestCase):
    def test_outlier_counts_ignore_host_precision_rounding_and_traps(self):
        from decimal import localcontext, ROUND_UP, Inexact
        from checker import outlier_count
        values = [0.1, 0.2, 0.2, 0.3, 10]
        expected = outlier_count(values)
        self.assertEqual(expected, 1)
        with localcontext() as context:
            context.prec = 2
            context.rounding = ROUND_UP
            context.traps[Inexact] = True
            self.assertEqual(outlier_count(values), expected)
            self.assertEqual(context.prec, 2)
            self.assertTrue(context.traps[Inexact])



class DanglingReportLinkTests(unittest.TestCase):
    def test_report_cannot_replace_a_dangling_symlink_or_create_its_target(self):
        from checker import save_report
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target, link = root/'missing.json', root/'report.json'
            link.symlink_to(target)
            with self.assertRaises(FileExistsError):
                save_report({'rows': 1}, link)
            self.assertTrue(link.is_symlink())
            self.assertFalse(target.exists())
            self.assertEqual(set(root.iterdir()), {link})



class ReportPublicationFailureTests(unittest.TestCase):
    def test_link_failure_does_not_leave_a_partial_report_or_remove_siblings(self):
        from checker import save_report
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sibling = root/'keep.txt'
            sibling.write_text('keep')
            with patch('checker.os.link', side_effect=OSError('link unavailable')):
                with self.assertRaisesRegex(OSError, 'link unavailable'):
                    save_report({'rows': 3}, root/'report.json')
            self.assertEqual(list(root.iterdir()), [sibling])
            self.assertEqual(sibling.read_text(), 'keep')



class ColumnIteratorTests(unittest.TestCase):
    def test_one_shot_column_iterators_are_consumed_once_and_deduplicated(self):
        from checker import check_csv_stream
        text = 'x,y\n1,10\n2,20\n3,30\n4,40\n100,50\n'
        actual = check_csv_stream(io.StringIO(text), iter(['x','x']), iter(['y','x','y']))
        expected = check_csv_stream(io.StringIO(text), ['x'], ['y','x'])
        self.assertEqual(actual, expected)
        self.assertEqual(actual['numeric']['x']['potential_outliers'], 1)
        self.assertEqual(actual['numeric']['y']['potential_outliers'], 0)



class HardLinkOutputTests(unittest.TestCase):
    def test_existing_hard_link_cannot_be_used_as_report_destination(self):
        import os
        from checker import save_report
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, destination = root/'input.csv', root/'alias.json'
            source.write_text('x\n1\n')
            os.link(source, destination)
            with self.assertRaises(FileExistsError):
                save_report({'rows': 1}, destination)
            self.assertEqual(source.read_text(), 'x\n1\n')
            self.assertEqual(destination.read_bytes(), source.read_bytes())
            self.assertTrue(source.samefile(destination))
            self.assertEqual(set(root.iterdir()), {source, destination})



class CircularReportTests(unittest.TestCase):
    def test_circular_report_is_not_published_and_can_be_retried(self):
        from checker import save_report
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            destination = root/'report.json'
            report = {'rows': 1}
            report['cycle'] = report
            with self.assertRaisesRegex(ValueError, 'Circular reference'):
                save_report(report, destination)
            self.assertEqual(list(root.iterdir()), [])
            save_report({'rows': 1}, destination)
            self.assertEqual(json.loads(destination.read_text()), {'rows': 1})



class MultilineHeaderTests(unittest.TestCase):
    def test_quoted_line_break_in_header_remains_one_column(self):
        from checker import check_csv_stream, save_report
        report = check_csv_stream(io.StringIO('"item\nname",amount\nA,2\nA,2\nB,4\n'), ['amount'])
        self.assertEqual(report['columns'], ['item\nname', 'amount'])
        self.assertEqual(report['missing'], {'item\nname': 0, 'amount': 0})
        self.assertEqual(report['duplicates'], 1)
        self.assertEqual(report['numeric']['amount']['mean'], 8/3)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'report.json'
            save_report(report, path)
            self.assertEqual(json.loads(path.read_text()), report)



class RepeatedHeaderDataTests(unittest.TestCase):
    def test_header_shaped_records_are_not_silently_removed(self):
        from checker import check_csv_stream
        report = check_csv_stream(io.StringIO('name,city\nname,city\nname,city\nAna,North\n'))
        self.assertEqual(report['rows'], 3)
        self.assertEqual(report['duplicates'], 1)
        self.assertEqual(report['missing'], {'name': 0, 'city': 0})
        with self.assertRaisesRegex(ValueError, "needs a finite number"):
            check_csv_stream(io.StringIO('amount\namount\n'), ['amount'])



class QuotedWhitespaceNumberTests(unittest.TestCase):
    def test_quoted_numeric_whitespace_is_parsed_but_original_rows_determine_duplicates(self):
        from io import StringIO
        from checker import check_csv_stream
        report = check_csv_stream(StringIO('amount\n" 2 "\n2\n" 2 "\n" "\n'), numeric_columns=['amount'])
        self.assertEqual(report['rows'], 4)
        self.assertEqual(report['duplicates'], 1)
        self.assertEqual(report['missing'], {'amount': 1})
        self.assertEqual(report['numeric']['amount'], {'count': 3, 'min': 2, 'max': 2, 'mean': 2})



class FinalRecordTests(unittest.TestCase):
    def test_unterminated_final_record_keeps_quoted_multiline_values_and_statistics(self):
        from checker import check_csv_stream
        for ending in ('\n', '\r\n', '\r'):
            prefix = f'name,amount{ending}"Ana{ending}Lee",2{ending}'
            final = f'"Ana{ending}Lee",2'
            with self.subTest(ending=repr(ending)):
                expected = check_csv_stream(io.StringIO(prefix+final+ending, newline=''), ['amount'])
                actual = check_csv_stream(io.StringIO(prefix+final, newline=''), ['amount'])
                self.assertEqual(actual, expected)
                self.assertEqual(actual['rows'], 2)
                self.assertEqual(actual['duplicates'], 1)
                self.assertEqual(actual['numeric']['amount']['mean'], 2)



class ColumnSelectionShapeTests(unittest.TestCase):
    def test_bare_column_names_are_rejected_without_consuming_the_stream(self):
        from checker import check_csv_stream
        for kwargs in ({'numeric_columns': 'age'}, {'outlier_columns': 'age'}):
            source = io.StringIO('age\n20\n')
            with self.assertRaisesRegex(ValueError, 'sequence of column names'):
                check_csv_stream(source, **kwargs)
            self.assertEqual(source.tell(), 0)
        report = check_csv_stream(io.StringIO('age\n20\n'), ['age'])
        self.assertEqual(report['numeric']['age']['mean'], 20)



class FailedStreamOwnershipTests(unittest.TestCase):
    def test_numeric_failure_keeps_caller_stream_open_for_a_non_numeric_retry(self):
        from checker import check_csv_stream
        source = io.StringIO('age\nunknown\n20\n')
        with self.assertRaisesRegex(ValueError, 'finite number'):
            check_csv_stream(source, ['age'])
        self.assertFalse(source.closed)
        source.seek(0)
        report = check_csv_stream(source)
        self.assertEqual(report['rows'], 2)
        self.assertNotIn('numeric', report)
        self.assertFalse(source.closed)



class InterruptedReportTests(unittest.TestCase):
    def test_interrupted_serialization_never_publishes_and_allows_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / 'report.json'
            def interrupt(report, stream, **kwargs):
                stream.write('{"rows":')
                raise KeyboardInterrupt
            with patch('checker.json.dump', side_effect=interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    save_report({'rows': 2}, target)
            self.assertEqual(list(root.iterdir()), [])
            save_report({'rows': 2}, target)
            self.assertEqual(json.loads(target.read_text()), {'rows': 2})



class ExistingDanglingReportLinkTests(unittest.TestCase):
    def test_dangling_destination_cannot_be_replaced_or_followed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            missing = root / 'missing.json'
            link = root / 'report.json'
            link.symlink_to(missing)
            with self.assertRaises(FileExistsError):
                save_report({'rows': 1}, link)
            self.assertTrue(link.is_symlink())
            self.assertFalse(missing.exists())
            self.assertEqual(list(root.iterdir()), [link])



class IteratorFailureTests(unittest.TestCase):
    def test_nonseekable_source_failure_never_yields_partial_statistics(self):
        from checker import check_csv_stream
        def rows():
            yield 'age\n'
            yield '10\n'
            raise OSError('source disconnected')
        with self.assertRaisesRegex(OSError, 'source disconnected'):
            check_csv_stream(rows(), ['age'])
        report = check_csv_stream(iter(['age\n', '10\n', '20\n']), ['age'])
        self.assertEqual(report['numeric']['age']['mean'], 15)



class ReportOwnershipTests(unittest.TestCase):
    def test_editing_one_report_never_changes_source_or_future_checks(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'source.csv'
            original = b'age\n10\n20\n'
            path.write_bytes(original)
            baseline = check_csv(path, ['age'], ['age'])
            edited = check_csv(path, ['age'], ['age'])
            edited['columns'].clear()
            edited['missing']['age'] = 100
            edited['numeric']['age']['mean'] = -1
            self.assertEqual(check_csv(path, ['age'], ['age']), baseline)
            self.assertEqual(path.read_bytes(), original)



class RepeatedMeasurementTests(unittest.TestCase):
    def test_duplicate_rows_remain_observations_in_the_mean(self):
        from checker import check_csv_stream
        report = check_csv_stream(io.StringIO('age\n0\n0\n0\n100\n'), ['age'], ['age'])
        self.assertEqual(report['duplicates'], 2)
        self.assertEqual(report['numeric']['age']['count'], 4)
        self.assertEqual(report['numeric']['age']['mean'], 25)
        self.assertEqual(report['numeric']['age']['potential_outliers'], 1)



class GeneratedColumnSelectionTests(unittest.TestCase):
    def test_generators_work_for_both_numeric_and_outlier_selection(self):
        from checker import check_csv_stream
        text = 'a,b\n1,2\n2,2\n3,2\n100,2\n'
        expected = check_csv_stream(io.StringIO(text), ['a','b'], ['a'])
        actual = check_csv_stream(io.StringIO(text), (x for x in ['a','b']), (x for x in ['a']))
        self.assertEqual(actual, expected)
        self.assertEqual(actual['numeric']['a']['potential_outliers'], 1)



class UnicodeSpellingTests(unittest.TestCase):
    def test_canonical_equivalents_are_not_silently_normalized(self):
        from checker import check_csv_stream
        composed, decomposed = 'caf\u00e9', 'cafe\u0301'
        report = check_csv_stream(io.StringIO(f'{composed},{decomposed}\n{composed},1\n{decomposed},1\n{composed},1\n'))
        self.assertEqual(report['columns'], [composed, decomposed])
        self.assertEqual(report['duplicates'], 1)
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / 'unicode.json'
            save_report(report, destination)
            self.assertEqual(json.loads(destination.read_text()), report)



class StreamRetryOwnershipTests(unittest.TestCase):
    def test_failed_validation_leaves_caller_stream_open_for_explicit_retry(self):
        from checker import check_csv_stream
        source = io.StringIO('age\nnot-a-number\n')
        with self.assertRaises(ValueError):
            check_csv_stream(source, numeric_columns=['age'])
        self.assertFalse(source.closed)
        source.seek(0)
        self.assertEqual(check_csv_stream(source)['rows'], 1)
        source.seek(0)
        self.assertEqual(source.read(), 'age\nnot-a-number\n')



class ColumnSelectorValidationTests(unittest.TestCase):
    def test_malformed_names_fail_before_reading_and_generators_remain_supported(self):
        from checker import check_csv_stream
        for names in ([None], [True], [42], [[]], [{'age': 1}]):
            for key in ('numeric_columns', 'outlier_columns'):
                source = io.StringIO('age\n10\n')
                with self.subTest(names=names, key=key):
                    with self.assertRaisesRegex(ValueError, 'column names.*strings'):
                        check_csv_stream(source, **{key: iter(names)})
                    self.assertEqual(source.tell(), 0)
                    self.assertFalse(source.closed)



class StandardInputCommandTests(unittest.TestCase):
    def test_pipe_reports_numeric_values_and_preserves_caller_stream(self):
        from checker import main
        from contextlib import redirect_stdout
        source = io.StringIO('age;city\n2;A\n4;B\n')
        output = io.StringIO()
        with patch('sys.argv', ['checker.py', '-', '--delimiter', 'semicolon', '--numeric-column', 'age']), patch('sys.stdin', source), redirect_stdout(output):
            self.assertEqual(main(), 0)
        self.assertFalse(source.closed)
        self.assertIn('Rows: 2', output.getvalue())
        self.assertIn('mean=3', output.getvalue())

    def test_bad_pipe_does_not_publish_a_report(self):
        result = subprocess.run([sys.executable, 'checker.py', '-', '--numeric-column', 'age'], input='age\ninvalid\n', text=True, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('Line 2', result.stderr)
        self.assertEqual(result.stdout, '')



class JsonOutputCommandTests(unittest.TestCase):
    def test_machine_output_matches_the_published_report(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'report.json'
            command = [sys.executable, 'checker.py', '-', '--json', '--numeric-column', 'age', '--output', str(output)]
            result = subprocess.run(command, input='age\n2\n4\n', text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report, json.loads(output.read_text()))
            self.assertEqual(report['numeric']['age']['mean'], 3)
            again = subprocess.run(command, input='age\n6\n', text=True, capture_output=True)
            self.assertEqual(again.returncode, 1)
            self.assertEqual(again.stdout, '')
            self.assertEqual(json.loads(output.read_text()), report)



class PipeBomTests(unittest.TestCase):
    def test_bom_before_a_quoted_header_matches_file_decoding(self):
        text = '\ufeff"age",note\n2,\ufeffkeep\n4,ok\n'
        result = subprocess.run([sys.executable, 'checker.py', '-', '--json', '--numeric-column', 'age'], input=text, text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['columns'], ['age', 'note'])
        self.assertEqual(report['numeric']['age']['mean'], 3)
        self.assertEqual(report['rows'], 2)



class SpecialCsvPathTests(unittest.TestCase):
    @unittest.skipUnless(hasattr(__import__('os'), 'mkfifo'), 'requires named pipes')
    def test_commands_reject_fifo_without_waiting_and_preserve_it(self):
        import os
        import stat
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'source.pipe'
            os.mkfifo(path)
            for command in ('checker.py', 'sql_check.py'):
                result = subprocess.run([sys.executable, command, str(path)], text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stdout, '')
                self.assertIn('regular file', result.stderr)
                self.assertTrue(stat.S_ISFIFO(path.stat().st_mode))



class PipeEncodingTests(unittest.TestCase):
    def test_invalid_utf8_pipe_is_rejected_without_publishing_json(self):
        import os
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / 'report.json'
            result = subprocess.run([sys.executable, 'checker.py', '-', '--json', '--output', str(destination)], input=b'name\n\xff\n', capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, b'')
            self.assertIn(b'UTF-8', result.stderr)
            self.assertEqual(list(Path(folder).iterdir()), [])
        environment = dict(os.environ, PYTHONIOENCODING='ascii')
        valid = subprocess.run([sys.executable, 'checker.py', '-', '--json'], input='name\nAna\nZoë\n'.encode(), capture_output=True, timeout=5, env=environment)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertEqual(json.loads(valid.stdout)['rows'], 2)



class ClosedOutputPipeTests(unittest.TestCase):
    @unittest.skipUnless(hasattr(__import__('os'), 'pipe'), 'requires file descriptor pipes')
    def test_closed_consumer_returns_failure_without_a_traceback(self):
        import os
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            commands = [[sys.executable, script, 'sample.csv'] for script in ('checker.py', 'sql_check.py')]
            for command in commands:
                reader, writer = os.pipe()
                os.close(reader)
                try:
                    result = subprocess.run(command, stdout=writer, stderr=subprocess.PIPE, timeout=15)
                finally:
                    os.close(writer)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stderr, b'')




class InterruptedCommandTests(unittest.TestCase):
    def test_interruptions_return_130_without_publishing_or_printing_counts(self):
        import checker
        from contextlib import redirect_stdout, redirect_stderr
        import sql_check
        for module, function in ((checker, 'check_csv'), (sql_check, 'compare_row_counts')):
            output, error = io.StringIO(), io.StringIO()
            with patch('sys.argv', ['check', 'unused.csv']), patch.object(module, function, side_effect=KeyboardInterrupt), redirect_stdout(output), redirect_stderr(error):
                self.assertEqual(module.main(), 130)
            self.assertEqual(output.getvalue(), '')
            self.assertIn('interrupted', error.getvalue())

class MultilinePipeTests(unittest.TestCase):
    def test_binary_stdin_preserves_embedded_crlf_and_duplicate_records(self):
        content = b'\xef\xbb\xbfname,note\r\nAna,"line one\r\nline two"\r\nAna,"line one\r\nline two"\r\n'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'input.csv'
            path.write_bytes(content)
            reports = []
            for name in ('-', str(path)):
                result = subprocess.run([sys.executable, 'checker.py', name, '--json'], input=content if name == '-' else None, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                reports.append(json.loads(result.stdout))
            self.assertEqual(reports[0], reports[1])
            self.assertEqual(reports[0]['rows'], 2)
            self.assertEqual(reports[0]['duplicates'], 1)

class BinaryStdinOwnershipTests(unittest.TestCase):
    def test_failed_pipe_validation_leaves_the_callers_buffer_open_for_retry(self):
        import checker
        import gc
        from contextlib import redirect_stdout, redirect_stderr
        raw = io.BytesIO(b'age\ninvalid\n')
        source = io.TextIOWrapper(raw, encoding='utf-8')
        output, error = io.StringIO(), io.StringIO()
        with patch('sys.argv', ['checker.py', '-', '--numeric-column', 'age']), patch('sys.stdin', source), redirect_stdout(output), redirect_stderr(error):
            self.assertEqual(checker.main(), 1)
        gc.collect()
        self.assertFalse(raw.closed)
        self.assertFalse(source.closed)
        raw.seek(0)
        self.assertEqual(source.read(), 'age\ninvalid\n')
        self.assertEqual(output.getvalue(), '')
        source.close()


class RowLimitTests(unittest.TestCase):
    def test_limit_counts_records_not_physical_lines_or_blank_lines(self):
        from checker import check_csv_stream
        data = 'name,note\n\nAna,"two\nlines"\nBob,x\n'
        self.assertEqual(check_csv_stream(io.StringIO(data), max_rows=2)["rows"], 2)
        with self.assertRaisesRegex(ValueError, "Line 5: row limit of 1 exceeded"):
            check_csv_stream(io.StringIO(data), max_rows=1)
        self.assertEqual(check_csv_stream(io.StringIO("x\n"), max_rows=0)["rows"], 0)
        for limit in (True, -1, 1.5, "2"):
            with self.assertRaisesRegex(ValueError, "row limit"):
                check_csv_stream(io.StringIO("x\n"), max_rows=limit)

    def test_command_limit_does_not_publish_an_incomplete_report(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "report.json"
            result = subprocess.run([sys.executable, "checker.py", "sample.csv", "--max-rows", "0", "--json", "--output", str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            self.assertIn("row limit", result.stderr)
            self.assertFalse(output.exists())


class FileReadConsistencyTests(unittest.TestCase):
    def test_replaced_path_keeps_original_report_but_in_place_edits_are_rejected(self):
        import os
        from checker import check_csv_stream
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.csv"
            original = "x\n1\n"
            path.write_text(original)
            def edited(file, *args, **kwargs):
                report = check_csv_stream(file, *args, **kwargs)
                before = path.stat()
                path.write_text("x\n2\n")
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                return report
            with patch("checker.check_csv_stream", side_effect=edited):
                with self.assertRaisesRegex(ValueError, "file changed"):
                    check_csv(path)
            path.write_text(original)
            def replaced(file, *args, **kwargs):
                report = check_csv_stream(file, *args, **kwargs)
                replacement = path.with_suffix(".new")
                replacement.write_text("new\nrow\n")
                replacement.replace(path)
                return report
            with patch("checker.check_csv_stream", side_effect=replaced):
                self.assertEqual(check_csv(path)["columns"], ["x"])


class QualityExitTests(unittest.TestCase):
    def test_ci_mode_preserves_complete_reports_and_distinguishes_parse_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "input.csv", Path(folder) / "report.json"
            for data, expected in (("x\n1\n", 0), ("x\n1\n1\n", 2), ("x,y\n1,\n", 2), ("x\n1,2\n", 1)):
                source.write_text(data)
                command = [sys.executable, "checker.py", str(source), "--json", "--fail-on-issues"]
                result = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(result.returncode, expected, result.stderr)
                if expected != 1:
                    self.assertIn("rows", json.loads(result.stdout))
                else:
                    self.assertEqual(result.stdout, "")
            source.write_text("x\n1\n1\n")
            result = subprocess.run([sys.executable, "checker.py", str(source), "--fail-on-issues", "--output", str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(output.read_text())["duplicates"], 1)


class SelectionContainerTests(unittest.TestCase):
    def test_noniterable_column_selections_fail_before_consuming_caller_input(self):
        from io import StringIO
        from checker import check_csv_stream
        for argument in ("numeric_columns", "outlier_columns"):
            for selection in (None, 42, True):
                stream = StringIO("age\n20\n")
                with self.assertRaisesRegex(ValueError, "iterable collections"):
                    check_csv_stream(stream, **{argument: selection})
                self.assertEqual(stream.tell(), 0)
                self.assertFalse(stream.closed)
                self.assertEqual(check_csv_stream(stream)["rows"], 1)

class InterruptedReportSaveTests(unittest.TestCase):
    def test_interrupted_publication_returns_130_in_both_output_modes(self):
        import io
        from contextlib import redirect_stdout, redirect_stderr
        from unittest.mock import patch
        import checker
        for mode in ([], ["--json"]):
            output, error = io.StringIO(), io.StringIO()
            with patch("sys.argv", ["checker.py", "sample.csv", "--output", "unused.json", *mode]), patch("checker.save_report", side_effect=KeyboardInterrupt), redirect_stdout(output), redirect_stderr(error):
                self.assertEqual(checker.main(), 130)
            self.assertIn("Report save interrupted", error.getvalue())
            if mode:
                self.assertEqual(output.getvalue(), "")
