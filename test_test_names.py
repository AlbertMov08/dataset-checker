import tempfile
import unittest
from pathlib import Path
from tools.check_test_names import duplicates, test_paths


class TestNameGuardTests(unittest.TestCase):
    def test_discovery_keeps_nested_project_tests_and_excludes_installed_packages(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            paths = [root / "test_root.py", root / "tests/unit/test_nested.py", root / ".venv/lib/test_vendor.py"]
            for path in paths:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("pass")
            self.assertEqual(test_paths(root), sorted(paths[:2]))

    def test_replaced_methods_classes_and_async_functions_are_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_example.py"
            path.write_text("class Suite:\n def test_one(self): pass\n async def test_one(self): pass\nclass Suite: pass\n")
            messages = list(duplicates(path))
            self.assertEqual(len(messages), 2)
            self.assertTrue(any("Suite replaces line 1" in item for item in messages))
            self.assertTrue(any("test_one replaces line 2" in item for item in messages))

    def test_independent_classes_can_reuse_method_names(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_example.py"
            path.write_text("class One:\n def test_one(self): pass\nclass Two:\n def test_one(self): pass\n")
            self.assertEqual(list(duplicates(path)), [])
