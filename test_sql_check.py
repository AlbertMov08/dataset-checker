import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from checker import check_csv_stream
from sql_check import compare_row_counts


class HeaderNormalizationTests(unittest.TestCase):
    def test_sql_comparison_accepts_trimmed_headers_without_trimming_cell_contents(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "spaced.csv"
            original = b' name , age , city \n Ana , 20 , North \nAna,20,North\n'
            path.write_bytes(original)
            self.assertEqual(compare_row_counts(path), (2, 2))
            self.assertEqual(path.read_bytes(), original)



class SqlMultilineTests(unittest.TestCase):
    def test_sqlite_inserts_logical_records_with_embedded_line_breaks(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "multiline.csv"
            content = b'name,age,city\r\n"Ana\r\nLee",20,"New\r\nYork"\r\n\r\nSam,21,Paris\r\n'
            path.write_bytes(content)
            self.assertEqual(compare_row_counts(path), (2, 2))
            self.assertEqual(path.read_bytes(), content)


class SqlCheckTests(unittest.TestCase):
    def test_header_only_and_blank_physical_lines_load_zero_people(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "empty.csv"
            for content in ("name,age,city\n", "\nname,age,city\n\n\n"):
                with self.subTest(content=content):
                    path.write_text(content, encoding="utf-8")
                    self.assertEqual(compare_row_counts(path), (0, 0))
                    self.assertEqual(path.read_text(encoding="utf-8"), content)


    def test_sql_counts_retain_duplicates_instead_of_counting_distinct_people(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "repeated.csv"
            path.write_text("name,age,city\nAna,20,Paris\n" + "Ana,20,Paris\n" * 4,
                            encoding="utf-8")
            original = path.read_bytes()
            self.assertEqual(compare_row_counts(path), (5, 5))
            self.assertEqual(path.read_bytes(), original)


    def test_database_failure_closes_connection_and_preserves_csv(self):
        import sqlite3

        sample = Path(__file__).with_name("sample.csv")
        original = sample.read_bytes()
        with patch("sql_check.sqlite3.connect") as connect:
            connection = connect.return_value
            connection.executemany.side_effect = sqlite3.OperationalError("database full")
            with self.assertRaisesRegex(sqlite3.OperationalError, "database full"):
                compare_row_counts(sample)
            connection.close.assert_called_once_with()
        self.assertEqual(sample.read_bytes(), original)

    def test_wrong_schema_is_rejected_before_creating_a_database(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wrong.csv"
            for header in ("age,name,city", "name,age,country", "name,age,city,extra"):
                path.write_text(header + "\n", encoding="utf-8")
                with patch("sql_check.sqlite3.connect") as connect:
                    with self.assertRaisesRegex(ValueError, "name, age, city"):
                        compare_row_counts(path)
                    connect.assert_not_called()

    def test_sql_comparison_keeps_nul_cells_as_bound_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "people.csv"
            original = b"name,age,city\nAna\x00Lee,20,Paris\nAna\x00Lee,20,Paris\n"
            path.write_bytes(original)
            self.assertEqual(compare_row_counts(path), (2, 2))
            self.assertEqual(path.read_bytes(), original)

    def test_sample(self):
        sample = Path(__file__).with_name("sample.csv")
        self.assertEqual(compare_row_counts(sample), (4, 4))

    def test_blank_lines_and_quoted_values(self):
        examples = [
            ("\nname,age,city\n\n", (0, 0)),
            ('name,age,city\n\n"O\'Neil",,"Oakland, CA"\n'
             'Sam,20,"two\nlines"\n,,\n\n', (3, 3)),
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "people.csv"
            for text, expected in examples:
                with self.subTest(text=text):
                    path.write_text(text, encoding="utf-8")
                    self.assertEqual(compare_row_counts(path), expected)

    def test_invalid_csv_is_rejected_before_sqlite_loading(self):
        examples = [
            ("name,age,city\nAna,20\n", ValueError),
            ("name,age,city\nAna,20,Oakland,extra\n", ValueError),
            ('name,age,city\nAna,20,"unfinished', csv.Error),
            ("name,age,city\nAna,20,Oakland\n".encode() + b"\xff", UnicodeError),
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "invalid.csv"
            for content, error in examples:
                raw = content.encode() if isinstance(content, str) else content
                path.write_bytes(raw)
                with self.subTest(raw=raw), self.assertRaises(error):
                    compare_row_counts(path)
                self.assertEqual(path.read_bytes(), raw)

    def test_bom_and_crlf_do_not_change_logical_row_counts(self):
        text = '\ufeff\r\n name , age , city \r\nAna,20,"two\r\nlines"\r\nSam,,Oakland'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "windows.csv"
            path.write_bytes(text.encode("utf-8"))
            self.assertEqual(compare_row_counts(path), (2, 2))

    def test_sql_text_values_are_bound_without_changing_the_source(self):
        rows = [
            ["name", "age", "city"],
            ["O'Neil", "20", "City, West"],
            ["'); DROP TABLE people; --", "", "two\nlines"],
            ["Zoë", "21", "東京"],
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "quoted.csv"
            with path.open("w", newline="", encoding="utf-8") as stream:
                csv.writer(stream).writerows(rows)
            original = path.read_bytes()
            self.assertEqual(compare_row_counts(path), (3, 3))
            self.assertEqual(path.read_bytes(), original)

    def test_cli_accepts_a_csv_path_and_reports_invalid_input(self):
        script = Path(__file__).with_name("sql_check.py")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "people.csv"
            path.write_text("name,age,city\nAna,20,Oakland\n", encoding="utf-8")
            command = [sys.executable, str(script), str(path)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("SQLite row count: 1", result.stdout)
            path.write_text("name,age,city\nAna,20\n", encoding="utf-8")
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Line 2: expected 3 values", result.stderr)
            self.assertEqual(result.stdout, "")

    def test_cli_uses_the_separator_for_validation_and_sqlite(self):
        script = Path(__file__).with_name("sql_check.py")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "people.tsv"
            path.write_text('name\tage\tcity\nAna\t20\t"Oakland\tCA"\n', encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(script), str(path), "--delimiter", "tab"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Python row count: 1", result.stdout)
            self.assertIn("SQLite row count: 1", result.stdout)

    def test_both_commands_explain_unsupported_csv_encoding(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "people.csv"
            path.write_bytes("name,age,city\nZoë,20,Paris\n".encode("latin-1"))
            for script in ("checker.py", "sql_check.py"):
                with self.subTest(script=script):
                    result = subprocess.run(
                        [sys.executable, str(Path(__file__).with_name(script)), str(path)],
                        capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn("CSV must use UTF-8", result.stderr)
                    self.assertEqual(result.stdout, "")

    def test_both_counts_use_the_same_file_after_path_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "people.csv"
            path.write_text("name,age,city\nAna,20,Oakland\n", encoding="utf-8")
            replacement = path.with_name("replacement.csv")
            replacement.write_text("name,age,city\nSam,21,Paris\nLee,22,Rome\n",
                                   encoding="utf-8")

            def replace_after_check(stream, **kwargs):
                report = check_csv_stream(stream, **kwargs)
                replacement.replace(path)
                return report

            with patch("sql_check.check_csv_stream", side_effect=replace_after_check):
                self.assertEqual(compare_row_counts(path), (1, 1))
            self.assertEqual(compare_row_counts(path), (2, 2))

    def test_comparison_rejects_an_edit_to_the_open_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "people.csv"
            path.write_text("name,age,city\nAna,20,Oakland\n", encoding="utf-8")

            def append_after_check(stream, **kwargs):
                report = check_csv_stream(stream, **kwargs)
                with path.open("a", encoding="utf-8") as writer:
                    writer.write("Sam,21,Paris\n")
                return report

            with patch("sql_check.check_csv_stream", side_effect=append_after_check):
                with self.assertRaisesRegex(ValueError, "changed during the comparison"):
                    compare_row_counts(path)
            self.assertEqual(compare_row_counts(path), (2, 2))

    def test_cli_escapes_control_characters_in_saved_report_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report\x1b[2J\n.json"
            sample = Path(__file__).with_name("sample.csv")
            result = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("checker.py")),
                 str(sample), "--output", str(path)],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(path.is_file())
            self.assertNotIn("\x1b", result.stdout)
            self.assertIn("\\x1b", result.stdout)
            self.assertIn("\\n.json", result.stdout)

    def test_wrong_columns(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "other.csv"
            path.write_text("product,price\nbook,12\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "name, age, city"):
                compare_row_counts(path)



class SqlReadbackFailureTests(unittest.TestCase):
    def test_failed_count_fetch_closes_database_and_preserves_input(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'sample.csv'
            source = b'name,age,city\nAna,20,North\n'
            path.write_bytes(source)
            with patch('sql_check.sqlite3.connect') as connect:
                connection = connect.return_value
                connection.execute.return_value.fetchone.side_effect = sqlite3.OperationalError('read failed')
                with self.assertRaisesRegex(sqlite3.OperationalError, 'read failed'):
                    compare_row_counts(path)
                connection.close.assert_called_once_with()
            self.assertEqual(path.read_bytes(), source)
            self.assertEqual(list(Path(folder).iterdir()), [path])



class SqlStoredValueTests(unittest.TestCase):
    def test_sqlite_keeps_numeric_looking_and_multiline_cells_as_text(self):
        import sqlite3
        connect = sqlite3.connect
        stored = []
        class InspectConnection(sqlite3.Connection):
            def close(self):
                stored.extend(self.execute('SELECT name, age, city FROM people').fetchall())
                super().close()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'people.csv'
            rows = [['name', 'age', 'city'], ['001', '00020', 'a\nb'], ['Zoë', '', '東京']]
            with path.open('w', newline='', encoding='utf-8') as file:
                csv.writer(file).writerows(rows)
            with patch('sql_check.sqlite3.connect', side_effect=lambda name: connect(name, factory=InspectConnection)):
                self.assertEqual(compare_row_counts(path), (2, 2))
            self.assertEqual(stored, [tuple(row) for row in rows[1:]])



class SqlMismatchStatusTests(unittest.TestCase):
    def test_mismatch_is_visible_and_returns_failure_without_a_traceback(self):
        import io
        from contextlib import redirect_stdout, redirect_stderr
        from sql_check import main
        output, errors = io.StringIO(), io.StringIO()
        with patch('sys.argv', ['sql_check.py']), patch('sql_check.compare_row_counts', return_value=(4, 3)), redirect_stdout(output), redirect_stderr(errors):
            self.assertEqual(main(), 1)
        self.assertIn('Python row count: 4', output.getvalue())
        self.assertIn('SQLite row count: 3', output.getvalue())
        self.assertIn('Counts match: False', output.getvalue())
        self.assertEqual(errors.getvalue(), '')



class SqlConnectionFailureTests(unittest.TestCase):
    def test_cli_connection_failure_keeps_source_and_reports_operational_error(self):
        import io
        import sqlite3
        from contextlib import redirect_stderr, redirect_stdout
        from sql_check import main
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'people.csv'
            original = b'name,age,city\nAna,20,Paris\n'
            path.write_bytes(original)
            output, errors = io.StringIO(), io.StringIO()
            with patch('sys.argv', ['sql_check.py', str(path)]), patch('sql_check.sqlite3.connect', side_effect=sqlite3.OperationalError('cannot open database')), redirect_stdout(output), redirect_stderr(errors):
                self.assertEqual(main(), 1)
            self.assertEqual(output.getvalue(), '')
            self.assertIn('Could not compare row counts: cannot open database', errors.getvalue())
            self.assertNotIn('Traceback', errors.getvalue())
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(folder).iterdir()), [path])



class SqlTableCreationFailureTests(unittest.TestCase):
    def test_create_table_failure_closes_connection_before_any_insert(self):
        import sqlite3
        sample = Path(__file__).with_name('sample.csv')
        before = sample.read_bytes()
        with patch('sql_check.sqlite3.connect') as connect:
            connection = connect.return_value
            connection.execute.side_effect = sqlite3.OperationalError('table unavailable')
            with self.assertRaisesRegex(sqlite3.OperationalError, 'table unavailable'):
                compare_row_counts(sample)
            connection.executemany.assert_not_called()
            connection.close.assert_called_once_with()
        self.assertEqual(sample.read_bytes(), before)



class SqlCancellationTests(unittest.TestCase):
    def test_cancellation_during_insert_closes_database_and_retains_csv(self):
        sample = Path(__file__).with_name('sample.csv')
        original = sample.read_bytes()
        with patch('sql_check.sqlite3.connect') as connect:
            connection = connect.return_value
            connection.executemany.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                compare_row_counts(sample)
            connection.close.assert_called_once_with()
            self.assertEqual(connection.execute.call_count, 1)
        self.assertEqual(sample.read_bytes(), original)



class SqlOpenFailureTests(unittest.TestCase):
    def test_failed_database_open_keeps_source_and_can_be_retried(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'people.csv'
            content = b'name,age,city\nAna,20,Paris\n'
            path.write_bytes(content)
            with patch('sql_check.sqlite3.connect', side_effect=sqlite3.OperationalError('open failed')):
                with self.assertRaisesRegex(sqlite3.OperationalError, 'open failed'):
                    compare_row_counts(path)
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(compare_row_counts(path), (1, 1))



class SqlTextPreservationTests(unittest.TestCase):
    def test_loaded_rows_keep_leading_zeros_empty_cells_and_unicode(self):
        import sqlite3
        captured = []
        class InspectConnection(sqlite3.Connection):
            def close(self):
                captured.extend(self.execute('SELECT name, age, city FROM people ORDER BY rowid').fetchall())
                super().close()
        real_connect = sqlite3.connect
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'people.csv'
            path.write_text('name,age,city\nZoë,0020," North "\n李,,東京\n', encoding='utf-8')
            with patch('sql_check.sqlite3.connect', side_effect=lambda name: real_connect(name, factory=InspectConnection)):
                self.assertEqual(compare_row_counts(path), (2, 2))
            self.assertEqual(captured, [('Zoë', '0020', ' North '), ('李', '', '東京')])



class InterruptedSqlLoadTests(unittest.TestCase):
    def test_interrupt_closes_database_and_preserves_input_for_retry(self):
        sample = Path(__file__).with_name('sample.csv')
        original = sample.read_bytes()
        with patch('sql_check.sqlite3.connect') as connect:
            connection = connect.return_value
            connection.executemany.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                compare_row_counts(sample)
            connection.close.assert_called_once_with()
        self.assertEqual(sample.read_bytes(), original)
        self.assertEqual(compare_row_counts(sample), (4, 4))





class RestoredTimestampTests(unittest.TestCase):
    def test_same_size_edit_with_restored_mtime_is_not_reported_as_consistent(self):
        import os
        from checker import check_csv_stream as validate
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'people.csv'
            path.write_text('name,age,city\nAna,20,Paris\n')
            before = path.stat()
            def edit_after_validation(file, **kwargs):
                report = validate(file, **kwargs)
                path.write_text('name,age,city\nZoe,20,Paris\n')
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                return report
            with patch('sql_check.check_csv_stream', side_effect=edit_after_validation):
                with self.assertRaisesRegex(ValueError, 'changed during the comparison'):
                    compare_row_counts(path)
            self.assertIn('Zoe', path.read_text())


class JsonCountTests(unittest.TestCase):
    def test_json_command_emits_counts_only_and_no_partial_json_on_failure(self):
        import json
        script = Path(__file__).with_name('sql_check.py')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'people.csv'
            for content, expected in (('name,age,city\nAna,20,Paris\n', 0), ('bad\n', 1)):
                path.write_text(content)
                result = subprocess.run([sys.executable, str(script), str(path), '--json'], capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, expected)
                if expected:
                    self.assertEqual(result.stdout, '')
                    self.assertIn('Could not compare', result.stderr)
                else:
                    self.assertEqual(json.loads(result.stdout), {'python_count': 1, 'sqlite_count': 1, 'match': True})
                    self.assertEqual(result.stderr, '')
                self.assertEqual(path.read_text(), content)


class SqlRowLimitTests(unittest.TestCase):
    def test_limit_is_checked_before_sqlite_opens_and_preserves_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "people.csv"
            content = "name,age,city\nAna,20,Paris\nSam,21,Rome\n"
            path.write_text(content)
            with patch("sql_check.sqlite3.connect") as connect:
                with self.assertRaisesRegex(ValueError, "row limit"):
                    compare_row_counts(path, max_rows=1)
                connect.assert_not_called()
            self.assertEqual(compare_row_counts(path, max_rows=2), (2, 2))
            self.assertEqual(path.read_text(), content)
            result = subprocess.run([sys.executable, "sql_check.py", str(path), "--max-rows", "1", "--json"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            self.assertIn("row limit", result.stderr)


class SecondPassLimitTests(unittest.TestCase):
    def test_growth_after_validation_cannot_bypass_the_sqlite_row_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "people.csv"
            path.write_text("name,age,city\nAna,20,Paris\n")
            def grow(*args, **kwargs):
                report = check_csv_stream(*args, **kwargs)
                with path.open("a") as file:
                    file.write("Sam,21,Rome\n")
                return report
            with patch("sql_check.check_csv_stream", side_effect=grow):
                with self.assertRaisesRegex(ValueError, "row limit exceeded"):
                    compare_row_counts(path, max_rows=1)


if __name__ == "__main__":
    unittest.main()
