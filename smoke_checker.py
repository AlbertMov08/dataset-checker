"""Check the CSV pipe and report publication without retaining fixtures."""
import json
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
    print("CSV pipeline smoke passed; temporary report removed.")


if __name__ == "__main__":
    main()
