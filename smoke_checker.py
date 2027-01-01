"""Check the CSV pipe and report publication without retaining fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    command = [sys.executable, str(Path(__file__).with_name("checker.py")), "-", "--json", "--numeric-column", "age"]
    with tempfile.TemporaryDirectory(prefix="checker-smoke-") as folder:
        path = Path(folder) / "report.json"
        result = subprocess.run(command + ["--output", str(path)], input="age\n2\n4\n4\n", text=True, capture_output=True, timeout=15)
        if result.returncode:
            raise RuntimeError(result.stderr)
        report = json.loads(result.stdout)
        if report != json.loads(path.read_text()) or report["duplicates"] != 1 or report["rows"] != 3:
            raise RuntimeError("Pipe counts and saved JSON disagree.")
        before = path.read_bytes()
        refused = subprocess.run(command + ["--output", str(path)], input="age\n5\n", text=True, capture_output=True, timeout=15)
        if refused.returncode != 1 or refused.stdout or path.read_bytes() != before:
            raise RuntimeError("Existing report was not preserved.")
        invalid = subprocess.run(command, input="age\ninvalid\n", text=True, capture_output=True, timeout=15)
        if invalid.returncode != 1 or invalid.stdout:
            raise RuntimeError("Invalid numeric input did not fail cleanly.")
        ci_command = command + ["--fail-on-issues", "--outlier-column", "age", "--max-rows", "4"]
        for data, expected in (("age\n1\n2\n3\n100\n", 2), ("age\n1\n2\n3\n4\n", 0)):
            destination = Path(folder) / f"ci-{expected}.json"
            checked = subprocess.run(ci_command + ["--output", str(destination)], input=data, text=True, capture_output=True, timeout=15)
            if checked.returncode != expected or checked.stderr:
                raise RuntimeError(f"Unexpected CI quality result: {checked.stderr}")
            report = json.loads(checked.stdout)
            if json.loads(destination.read_text()) != report or report["rows"] != 4:
                raise RuntimeError("CI mode did not publish the complete report.")
            if report["numeric"]["age"]["potential_outliers"] != int(expected == 2):
                raise RuntimeError("Selected outliers did not control CI status.")
        rejected_path = Path(folder) / "over-limit.json"
        limited = subprocess.run(ci_command + ["--output", str(rejected_path)], input="age\n1\n2\n3\n4\n5\n", text=True, capture_output=True, timeout=15)
        if limited.returncode != 1 or limited.stdout or rejected_path.exists():
            raise RuntimeError("Input limit failure published an incomplete CI report.")
        for label, data in (("missing", "age,name\n2,\n"), ("duplicate", "age,name\n2,Ana\n2,Ana\n")):
            destination = Path(folder) / f"{label}.json"
            result = subprocess.run(command + ["--fail-on-issues", "--output", str(destination)], input=data, text=True, capture_output=True, timeout=15)
            if result.returncode != 2 or result.stderr:
                raise RuntimeError(f"{label} alone did not set the CI quality status.")
            report = json.loads(result.stdout)
            if json.loads(destination.read_text()) != report:
                raise RuntimeError('Quality failure did not preserve its complete report.')
            if label == "missing" and (report["missing"]["name"] != 1 or report["duplicates"]):
                raise RuntimeError('Missing-only fixture no longer isolates missing values.')
            if label == "duplicate" and (report["duplicates"] != 1 or any(report["missing"].values())):
                raise RuntimeError('Duplicate-only fixture no longer isolates duplicates.')
        encoded_command = command + ["--delimiter", "semicolon"]
        for data, expected in ((b"\xef\xbb\xbfage;name\r\n2;Ana\r\n", 0), (b"age;name\n2;\xff\n", 1)):
            result = subprocess.run(encoded_command, input=data, capture_output=True, timeout=15)
            if result.returncode != expected:
                raise RuntimeError("Encoded pipe returned an incorrect exit status.")
            if expected:
                if result.stdout or b"UTF-8" not in result.stderr or b"Traceback" in result.stderr:
                    raise RuntimeError("Invalid UTF-8 pipe lacked a clean encoding diagnostic.")
            elif result.stderr or json.loads(result.stdout)["numeric"]["age"]["mean"] != 2:
                raise RuntimeError("BOM/CRLF pipe was not decoded correctly.")
        for dialect, separator in (("tab", "\t"), ("semicolon", ";")):
            data = f'age{separator}name\r\n2{separator}"Ana{separator}Lopez"\r\n4{separator}"two\r\nlines"\r\n'
            result = subprocess.run(command + ["--delimiter", dialect], input=data, text=True, capture_output=True, timeout=15)
            if result.returncode or result.stderr:
                raise RuntimeError("Quoted dialect pipe failed.")
            report = json.loads(result.stdout)
            if report["rows"] != 2 or report["columns"] != ["age", "name"] or report["numeric"]["age"]["mean"] != 3:
                raise RuntimeError("Quoted separators or embedded CRLF changed logical row counts.")
        for destination in (Path(folder), Path(folder) / "missing" / "report.json"):
            names = sorted(str(item.relative_to(folder)) for item in Path(folder).rglob("*"))
            result = subprocess.run(command + ["--output", str(destination)], input="age\n2\n", text=True, capture_output=True, timeout=15)
            if result.returncode != 1 or result.stdout or "Could not save the report" not in result.stderr or "Traceback" in result.stderr:
                raise RuntimeError("Invalid report destination lacked a clean publication failure.")
            if sorted(str(item.relative_to(folder)) for item in Path(folder).rglob("*")) != names:
                raise RuntimeError("Failed report publication left temporary files or created directories.")
        for data, limit, expected, rows in (("\nage\n\n", 0, 0, 0), ("age\n\n2\n\n", 0, 1, None), ("age,name\n\n2,\n\n", 1, 0, 1)):
            result = subprocess.run(command + ["--max-rows", str(limit)], input=data, text=True, capture_output=True, timeout=15)
            if result.returncode != expected:
                raise RuntimeError("Row budget boundary returned an incorrect exit status.")
            if expected:
                if result.stdout or "row limit" not in result.stderr:
                    raise RuntimeError("Zero row budget published an incomplete report.")
            elif result.stderr or json.loads(result.stdout)["rows"] != rows:
                raise RuntimeError("Blank physical lines consumed the logical row budget.")
        for value in ('NaN', 'Infinity', '-Infinity', '1e9999', '1e-9999'):
            destination = Path(folder) / 'numeric-error.json'
            result = subprocess.run(command + ['--output', str(destination)], input='age\n' + value + '\n', text=True, capture_output=True, timeout=15)
            if result.returncode != 1 or result.stdout or not result.stderr or 'Traceback' in result.stderr or destination.exists():
                raise RuntimeError('Unrepresentable numeric input published a partial report or crashed.')

        for data in ('age,age\n1,2\n', 'age,\n1,2\n', 'age,name\n2,Ana,extra\n', 'age,name\n2\n', 'age,name\n2,"unfinished\n'):
            destination = Path(folder) / 'structure-error.json'
            result = subprocess.run(command + ['--output', str(destination)], input=data, text=True, capture_output=True, timeout=15)
            if result.returncode != 1 or result.stdout or not result.stderr or 'Traceback' in result.stderr or destination.exists():
                raise RuntimeError('Malformed CSV structure published a report or lacked a clean diagnostic.')

        source = Path(folder) / 'source.csv'
        source.write_bytes(b'age\n2\n4\n')
        contents = source.read_bytes()
        file_command = [sys.executable, str(Path(__file__).with_name('checker.py')), str(source), '--json', '--output', str(source)]
        result = subprocess.run(file_command, text=True, capture_output=True, timeout=15)
        if result.returncode != 1 or result.stdout or not result.stderr or source.read_bytes() != contents:
            raise RuntimeError('Choosing the source as the report destination damaged input or reported success.')

        for arguments in (['--delimiter', 'pipe'], ['--max-rows', 'many'], ['--unknown-option']):
            destination = Path(folder) / 'argument-error.json'
            result = subprocess.run(command + ['--output', str(destination), *arguments], input='age\n2\n', text=True, capture_output=True, timeout=15)
            if result.returncode != 2 or result.stdout or 'error:' not in result.stderr or 'Traceback' in result.stderr or destination.exists():
                raise RuntimeError('Invalid checker arguments reached report publication.')

        for source_path in (Path(folder) / 'absent.csv', Path(folder)):
            destination = Path(folder) / 'path-error.json'
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('checker.py')), str(source_path), '--json', '--output', str(destination)], capture_output=True, text=True, timeout=5)
            if result.returncode != 1 or result.stdout or not result.stderr or 'Traceback' in result.stderr or destination.exists():
                raise RuntimeError('Invalid input path created a report or failed without a clean diagnostic.')

        for option, name in (('--numeric-column', 'missing'), ('--outlier-column', 'missing')):
            destination = Path(folder) / 'column-error.json'
            result = subprocess.run(command + [option, name, '--output', str(destination)], input='age\n2\n', capture_output=True, text=True, timeout=15)
            if result.returncode != 1 or result.stdout or 'not in the header' not in result.stderr or destination.exists():
                raise RuntimeError('Unknown selected column produced a report instead of a header diagnostic.')

        alias = Path(folder) / 'report-alias.json'
        alias.symlink_to(path)
        names = set(Path(folder).iterdir())
        result = subprocess.run(command + ['--output', str(alias)], input='age\n9\n', capture_output=True, text=True, timeout=15)
        if result.returncode != 1 or result.stdout or not result.stderr or not alias.is_symlink() or path.read_bytes() != before or set(Path(folder).iterdir()) != names:
            raise RuntimeError('Report publication followed an existing symlink or left temporary files.')
        alias.unlink()
        alias.symlink_to(Path(folder) / 'absent-target.json')
        result = subprocess.run(command + ['--output', str(alias)], input='age\n9\n', capture_output=True, text=True, timeout=15)
        if result.returncode != 1 or result.stdout or not alias.is_symlink() or alias.exists() or set(Path(folder).iterdir()) != names:
            raise RuntimeError('Dangling report symlink was replaced or its target created.')

        plain = [sys.executable, str(Path(__file__).with_name('checker.py')), '-']
        result = subprocess.run(plain, input='name\x1b[31m\n\n', capture_output=True, text=True, timeout=15)
        if result.returncode or result.stderr or '\x1b' in result.stdout or 'name\\x1b[31m' not in result.stdout or '0 (0.0%)' not in result.stdout:
            raise RuntimeError('Plain report emitted terminal controls or lost empty-column percentages.')

        destination = Path(folder) / 'plain-report.json'
        result = subprocess.run(plain + ['--output', str(destination), '--fail-on-issues'], input='name\nAna\nAna\n', capture_output=True, text=True, timeout=15)
        if result.returncode != 2 or result.stderr or 'Duplicate rows: 1' not in result.stdout or 'Report saved to ' not in result.stdout or json.loads(destination.read_text())['duplicates'] != 1:
            raise RuntimeError('Plain CI output did not save the complete report before returning a quality failure.')

        result = subprocess.run(command + ['--numeric-column', 'score', '--numeric-column', 'age', '--outlier-column', 'score', '--outlier-column', 'score'], input='age,score\n2,1\n4,2\n6,3\n8,100\n', capture_output=True, text=True, timeout=15)
        report = json.loads(result.stdout)
        if result.returncode or result.stderr or set(report['numeric']) != {'age', 'score'} or report['numeric']['age']['mean'] != 5 or report['numeric']['score']['potential_outliers'] != 1 or 'potential_outliers' in report['numeric']['age']:
            raise RuntimeError('Repeated selections duplicated summaries or applied outlier checks to unselected columns.')

        for value, expected in (('5e-324', 5e-324), ('-5e-324', -5e-324), ('0e-9999', 0), ('-0e9999', 0)):
            result = subprocess.run(command, input='age\n' + value + '\n', capture_output=True, text=True, timeout=15)
            if result.returncode or result.stderr or json.loads(result.stdout)['numeric']['age']['min'] != expected:
                raise RuntimeError('Valid subnormal or exact-zero numeric input was rejected or changed.')

        if hasattr(os, 'mkfifo'):
            fifo = Path(folder) / 'source.pipe'
            os.mkfifo(fifo)
            names = set(Path(folder).iterdir())
            destination = Path(folder) / 'fifo-report.json'
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('checker.py')), str(fifo), '--json', '--output', str(destination)], capture_output=True, text=True, timeout=5)
            if result.returncode != 1 or result.stdout or 'regular file' not in result.stderr or 'Traceback' in result.stderr or set(Path(folder).iterdir()) != names:
                raise RuntimeError('Named-pipe filename blocked the command or published a report.')

    print("CSV pipeline smoke passed; temporary report removed.")


if __name__ == "__main__":
    main()
