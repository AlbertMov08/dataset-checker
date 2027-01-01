"""Exercise file-based CSV/SQLite comparisons from an unrelated directory."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    script = Path(__file__).resolve().with_name('sql_check.py')
    with tempfile.TemporaryDirectory(prefix='sql-smoke-') as folder:
        path = Path(folder) / 'people.csv'
        for separator, name in ((',', 'comma'), (';', 'semicolon'), ('\t', 'tab')):
            content = separator.join(('name', 'age', 'city')) + '\n'
            content += separator.join(('"Ana\nLee"', '020', 'Paris')) + '\n'
            content += separator.join(('"Ana\nLee"', '020', 'Paris')) + '\n'
            path.write_text(content, encoding='utf-8')
            before = path.read_bytes()
            result = subprocess.run([sys.executable, str(script), str(path), '--delimiter', name, '--json'], cwd=folder, capture_output=True, text=True, timeout=15)
            if result.returncode or result.stderr or json.loads(result.stdout) != {'python_count': 2, 'sqlite_count': 2, 'match': True}:
                raise RuntimeError(f'SQL comparison failed for {name}: {result.stderr}')
            if path.read_bytes() != before or list(Path(folder).iterdir()) != [path]:
                raise RuntimeError('Comparison modified input or created persistent database files.')
        for data, limit, expected in (("name,age,city\n", 0, 0), ("name,age,city\nAna,20,Paris\n", 1, 0), ("name,age,city\nAna,20,Paris\n", 0, 1)):
            path.write_text("\ufeff" + data, encoding="utf-8")
            before = path.read_bytes()
            result = subprocess.run([sys.executable, str(script), str(path), '--json', '--max-rows', str(limit)], cwd=folder, capture_output=True, text=True, timeout=15)
            if result.returncode != expected or path.read_bytes() != before:
                raise RuntimeError('Row-limited BOM input changed or returned an incorrect status.')
            if expected:
                if result.stdout or 'row limit' not in result.stderr:
                    raise RuntimeError('Over-limit SQL input printed a partial comparison.')
            elif result.stderr or not json.loads(result.stdout)['match']:
                raise RuntimeError('Allowed SQL input did not produce a matching JSON comparison.')
        for content, expected in ((b'name,age,city\nAna,20,\xff\n', 1), (b'name,age,city\nAna,20,Paris\n', 0)):
            path.write_bytes(content)
            result = subprocess.run([sys.executable, str(script), str(path), '--json'], cwd=folder, capture_output=True, timeout=15)
            if result.returncode != expected or path.read_bytes() != content or list(Path(folder).iterdir()) != [path]:
                raise RuntimeError('Encoding failure or repaired SQL comparison changed source files.')
            if expected:
                if result.stdout or b'UTF-8' not in result.stderr or b'Traceback' in result.stderr:
                    raise RuntimeError('Invalid encoding emitted partial comparison output.')
            elif result.stderr or json.loads(result.stdout) != {'python_count': 1, 'sqlite_count': 1, 'match': True}:
                raise RuntimeError('Repaired CSV did not restore the SQL comparison.')
        result = subprocess.run([sys.executable, str(script), '--json'], cwd=folder, capture_output=True, text=True, timeout=15)
        if result.returncode or json.loads(result.stdout)['python_count'] != 4:
            raise RuntimeError('Default sample was resolved relative to the caller instead of the script.')
        for content in ('name,city,age\nAna,Paris,20\n', 'name,age,city\nAna,20\n', 'name,age,city\nAna,20,Paris,extra\n', 'name,age,city\nAna,20,"unfinished\n'):
            path.write_text(content, encoding='utf-8')
            before = path.read_bytes()
            result = subprocess.run([sys.executable, str(script), str(path), '--json'], cwd=folder, capture_output=True, text=True, timeout=15)
            if result.returncode != 1 or result.stdout or not result.stderr or 'Traceback' in result.stderr:
                raise RuntimeError('Invalid SQL example schema or rows emitted a successful comparison.')
            if path.read_bytes() != before or list(Path(folder).iterdir()) != [path]:
                raise RuntimeError('Invalid SQL input changed files or persisted a database.')

        for arguments, expected in ((['--help'], 0), (['--delimiter', 'pipe'], 2), (['--max-rows', 'many'], 2)):
            before = path.read_bytes()
            result = subprocess.run([sys.executable, str(script), *arguments], cwd=folder, capture_output=True, text=True, timeout=15)
            if result.returncode != expected or 'Traceback' in result.stderr:
                raise RuntimeError('SQL argument handling returned an unexpected status.')
            if expected == 0 and (not result.stdout or result.stderr):
                raise RuntimeError('SQL help was not available from an unrelated directory.')
            if expected == 2 and (result.stdout or 'error:' not in result.stderr):
                raise RuntimeError('SQL usage failure emitted comparison output.')
            if path.read_bytes() != before or list(Path(folder).iterdir()) != [path]:
                raise RuntimeError('SQL argument handling changed files.')

        path.write_text('name,age,city\n"Robert\'); DROP TABLE people;--",020,"Paris, France"\n"Robert\'); DROP TABLE people;--",020,"Paris, France"\n', encoding="utf-8")
        before = path.read_bytes()
        result = subprocess.run([sys.executable, str(script), str(path), '--json'], cwd=folder, capture_output=True, text=True, timeout=15)
        if result.returncode or result.stderr or json.loads(result.stdout) != {'python_count': 2, 'sqlite_count': 2, 'match': True} or path.read_bytes() != before or list(Path(folder).iterdir()) != [path]:
            raise RuntimeError('SQL-looking quoted text changed the row-count comparison or persisted a database.')

        names = set(Path(folder).iterdir())
        for source in (Path(folder) / 'missing.csv', Path(folder)):
            result = subprocess.run([sys.executable, str(script), str(source), '--json'], cwd=folder, capture_output=True, text=True, timeout=5)
            if result.returncode != 1 or result.stdout or not result.stderr or 'Traceback' in result.stderr or set(Path(folder).iterdir()) != names:
                raise RuntimeError('Invalid SQL source path emitted a comparison or persisted files.')
        if hasattr(os, 'mkfifo'):
            fifo = Path(folder) / 'source.pipe'
            os.mkfifo(fifo)
            names.add(fifo)
            result = subprocess.run([sys.executable, str(script), str(fifo), '--json'], cwd=folder, capture_output=True, text=True, timeout=5)
            if result.returncode != 1 or result.stdout or 'regular file' not in result.stderr or set(Path(folder).iterdir()) != names:
                raise RuntimeError('SQL FIFO source blocked or persisted a comparison database.')

    print('CSV/SQLite command smoke passed; temporary inputs removed.')


if __name__ == '__main__':
    main()
