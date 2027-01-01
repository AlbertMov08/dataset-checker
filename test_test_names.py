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

class UnreadableTestGuardTests(unittest.TestCase):
    def test_invalid_source_is_a_failed_check_without_a_traceback(self):
        import io
        from contextlib import redirect_stderr
        from unittest.mock import patch
        from tools.check_test_names import main
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_broken.py"
            for data in (b"def test_broken(:", b"\xff"):
                path.write_bytes(data)
                error = io.StringIO()
                with patch("tools.check_test_names.test_paths", return_value=[path]), redirect_stderr(error):
                    self.assertEqual(main(), 1)
                self.assertIn("could not inspect tests", error.getvalue())
                self.assertNotIn("Traceback", error.getvalue())

class AssignedTestGuardTests(unittest.TestCase):
    def test_assignments_cannot_silently_erase_previously_defined_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_example.py"
            for assignment in ("test_one = None", "test_one: object = None", "test_one, other = None, None"):
                path.write_text("class Suite:\n def test_one(self): pass\n " + assignment + "\n")
                messages = list(duplicates(path))
                self.assertEqual(len(messages), 1)
                self.assertIn("test_one replaces line 2", messages[0])

    def test_attribute_updates_do_not_replace_the_class_binding(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_example.py"
            path.write_text("class Suite: pass\nSuite.metadata = None\n")
            self.assertEqual(list(duplicates(path)), [])

    def test_annotation_without_a_value_does_not_erase_a_test(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_example.py"
            path.write_text("class Suite:\n def test_one(self): pass\n test_one: object\n")
            self.assertEqual(list(duplicates(path)), [])


class RemovedTestGuardTests(unittest.TestCase):
    def test_deletions_and_imports_cannot_erase_test_definitions(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_example.py"
            for statement in ("del test_one", "import os as test_one", "from os import path as test_one"):
                path.write_text("def test_one(): pass\n" + statement + "\n")
                self.assertEqual(len(list(duplicates(path))), 1)
            path.write_text("class Suite: pass\ndel Suite.metadata\nimport os\n")
            self.assertEqual(list(duplicates(path)), [])


class PythonSourceEncodingTests(unittest.TestCase):
    def test_python_source_encodings_are_understood_before_checking_duplicates(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_encoded.py"
            for data in (b"\xef\xbb\xbfdef test_one(): pass\ndef test_one(): pass\n",
                         b"# coding: latin-1\n# caf\xe9\ndef test_one(): pass\ndef test_one(): pass\n"):
                path.write_bytes(data)
                self.assertEqual(len(list(duplicates(path))), 1)


class ConditionalTestBindingTests(unittest.TestCase):
    def test_control_flow_cannot_hide_replacements_of_direct_test_definitions(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_branch.py"
            for statement in ("if True:\n test_one = None", "try:\n del test_one\nexcept NameError:\n pass",
                              "for test_one in []:\n pass", "with context() as test_one:\n pass"):
                path.write_text("def test_one(): pass\n" + statement + "\n")
                self.assertTrue(list(duplicates(path)), statement)

    def test_function_local_names_do_not_replace_module_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_local.py"
            path.write_text("def test_one(): pass\nif True:\n def helper():\n  test_one = None\n")
            self.assertEqual(list(duplicates(path)), [])


class AdditionalBindingTests(unittest.TestCase):
    def test_exception_targets_augmented_assignments_and_match_bodies(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_bindings.py"
            for statement in ("try:\n pass\nexcept Exception as test_one:\n pass",
                              "test_one += 1",
                              "match value:\n case 1:\n  test_one = None"):
                path.write_text("def test_one(): pass\n" + statement + "\n")
                self.assertTrue(list(duplicates(path)), statement)

    def test_exception_target_in_another_function_is_local(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_local_exception.py"
            path.write_text("def test_one(): pass\ndef helper():\n try:\n  pass\n except Exception as test_one:\n  pass\n")
            self.assertEqual(list(duplicates(path)), [])


class DirectTestEntryTests(unittest.TestCase):
    def test_late_definitions_cannot_be_silently_skipped_by_direct_execution(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_direct.py"
            path.write_text('import unittest\nif __name__ == "__main__":\n unittest.main()\nclass LateTests(unittest.TestCase): pass\n')
            self.assertTrue(any("direct test entry" in message for message in duplicates(path)))
            path.write_text('import unittest\nclass Tests(unittest.TestCase): pass\nif __name__ == "__main__":\n unittest.main()\n')
            self.assertEqual(list(duplicates(path)), [])


class MatchCaptureTests(unittest.TestCase):
    def test_pattern_captures_cannot_replace_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_match.py"
            for pattern in ("test_one", "[ *test_one ]", "{**test_one}", "int() as test_one"):
                path.write_text("def test_one(): pass\nmatch value:\n case " + pattern + ":\n  pass\n")
                self.assertTrue(list(duplicates(path)), pattern)


class NamedExpressionTests(unittest.TestCase):
    def test_assignment_expressions_cannot_erase_test_bindings(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_walrus.py"
            for statement in ("if (test_one := None): pass", "result = (test_one := None)"):
                path.write_text("def test_one(): pass\n" + statement + "\n")
                self.assertTrue(list(duplicates(path)), statement)
            path.write_text("def test_one(): pass\nhelper = lambda: (test_one := None)\n")
            self.assertEqual(list(duplicates(path)), [])


class ReversedEntryTests(unittest.TestCase):
    def test_reversed_entry_guard_and_import_only_conditions(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_entry.py"
            path.write_text('if "__main__" == __name__:\n run()\nclass Late: pass\n')
            self.assertTrue(list(duplicates(path)))
            path.write_text('if __name__ != "__main__":\n setup()\nclass Tests: pass\n')
            self.assertEqual(list(duplicates(path)), [])


class DefinitionHeaderBindingTests(unittest.TestCase):
    def test_header_assignment_before_its_own_definition_does_not_remove_the_test(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_own_header.py"
            path.write_text("def test_one(value=(test_one := None)): pass\n")
            self.assertEqual(list(duplicates(path)), [])


    def test_eager_definition_headers_cannot_replace_existing_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_headers.py"
            for statement in ("def helper(value=(test_one := None)): pass",
                              "async def helper(*, value=(test_one := None)): pass",
                              "@(test_one := decorate)\ndef helper(): pass",
                              "class Helper((test_one := Base)): pass",
                              "class Helper(metaclass=(test_one := Meta)): pass"):
                path.write_text("def test_one(): pass\n" + statement + "\n")
                self.assertTrue(list(duplicates(path)), statement)
            path.write_text("def test_one(): pass\ndef helper():\n test_one = None\n")
            self.assertEqual(list(duplicates(path)), [])


class MissingTestSuiteTests(unittest.TestCase):
    def test_empty_discovery_is_a_failed_check(self):
        import io
        from contextlib import redirect_stderr
        from unittest.mock import patch
        from tools.check_test_names import main
        error = io.StringIO()
        with patch("tools.check_test_names.test_paths", return_value=[]), redirect_stderr(error):
            self.assertEqual(main(), 1)
        self.assertIn("no test source files found", error.getvalue())


class AnnotationBindingTests(unittest.TestCase):
    def test_evaluated_annotations_cannot_erase_test_functions(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_annotations.py"
            for header in ("value: (test_one := int)", "/, value: (test_one := int)",
                           "*values: (test_one := int)", "*, value: (test_one := int)",
                           "**values: (test_one := int)"):
                # A positional-only separator requires a preceding argument.
                header = "first, " + header if header.startswith("/") else header
                path.write_text("def test_one(): pass\ndef helper(" + header + "): pass\n")
                self.assertTrue(list(duplicates(path)), header)
            path.write_text("def test_one(): pass\ndef helper() -> (test_one := int): pass\n")
            self.assertTrue(list(duplicates(path)))
            path.write_text("def helper(value: int) -> int: pass\n")
            self.assertEqual(list(duplicates(path)), [])
