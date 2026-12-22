"""Exercise file-based CSV/SQLite comparisons from an unrelated directory."""
import json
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
        result = subprocess.run([sys.executable, str(script), '--json'], cwd=folder, capture_output=True, text=True, timeout=15)
        if result.returncode or json.loads(result.stdout)['python_count'] != 4:
            raise RuntimeError('Default sample was resolved relative to the caller instead of the script.')
    print('CSV/SQLite command smoke passed; temporary inputs removed.')


if __name__ == '__main__':
    main()
