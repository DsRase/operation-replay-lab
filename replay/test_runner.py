import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from runner import check, run

HERE = Path("replay")


class ReplayTests(unittest.TestCase):
    def test_six_cases_and_separate_runs(self):
        """Six cases and separate runs."""
        with tempfile.TemporaryDirectory() as output:
            first, results = run(HERE / "cases.json", output)
            second, _ = run(HERE / "cases.json", output)
            self.assertNotEqual(first, second)
            self.assertEqual(len(results), 6)
            self.assertTrue(all(result["signal"] == "pass" for result in results))
            self.assertTrue((first / "case-001" / "artifacts" / "result.csv").is_file())
            self.assertEqual(json.loads((first / "case-004" / "observed.json").read_text())["state"], "cancelled")

    def test_csv_positive_corrupted_empty_and_missing(self):
        """Csv positive corrupted empty and missing."""
        case = {"expected": {"artifacts": [{"path": "test.csv", "csvRows": [["product", "price"], ["apple", "100"]]}]}}
        observed = {"artifacts": [{"path": "test.csv"}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.csv"
            path.write_bytes((HERE / "fixtures" / "correct.csv").read_bytes())
            self.assertEqual(check(case, observed, folder)["signal"], "pass")
            path.write_bytes((HERE / "fixtures" / "corrupted.csv").read_bytes())
            result = check(case, observed, folder)
            self.assertEqual(result["signal"], "fail")
            self.assertIn("100", result["problems"][0])
            self.assertIn("200", result["problems"][0])
            path.write_bytes(b"")
            self.assertEqual(check(case, observed, folder)["signal"], "fail")
            path.unlink()
            self.assertEqual(check(case, observed, folder)["signal"], "fail")

    def test_workspace_escape_rejected(self):
        """Workspace escape rejected."""
        case = {"expected": {"artifacts": [{"path": "../outside.csv"}]}}
        with tempfile.TemporaryDirectory() as folder:
            result = check(case, {"artifacts": [{"path": "../outside.csv"}]}, folder)
            self.assertEqual(result["signal"], "fail")

    def test_unknown_and_empty_expectations(self):
        """Unknown and empty expectations."""
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(check({"expected": {}}, {}, folder)["signal"], "not_evaluated")
            with self.assertRaises(ValueError):
                check({"expected": {"typo": True}}, {}, folder)
            with self.assertRaises(ValueError):
                check({"expected": {"artifacts": [{"path": "a", "typo": 1}]}}, {}, folder)

    def test_multiline_csv(self):
        """Multiline csv."""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a.csv").write_text('"first\nsecond",42\n', encoding="utf-8")
            case = {"expected": {"artifacts": [{"path": "a.csv", "csvRows": [["first\nsecond", "42"]]}]}}
            self.assertEqual(check(case, {"artifacts": [{"path": "a.csv"}]}, folder)["signal"], "pass")

    def test_invalid_csv_rows_rejected(self):
        for value in (None, "rows", [None], [[None]], [[1]]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                check({"expected": {"artifacts": [{"path": "a.csv", "csvRows": value}]}}, {}, ".")

    def test_invalid_slide_count_rejected(self):
        for value in (None, True, -1, 1.5, "1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                check({"expected": {"artifacts": [{"path": "a.pptx", "slideCount": value}]}}, {}, ".")

    def test_xml_and_slide_count_without_zip_members(self):
        """Xml and slide count without zip members."""
        with tempfile.TemporaryDirectory() as folder:
            with ZipFile(Path(folder) / "a.pptx", "w") as archive:
                archive.writestr("ppt/slides/slide1.xml", "<p><r>Off</r><r>line</r></p>")
            observed = {"artifacts": [{"path": "a.pptx"}]}
            spec = {"path": "a.pptx", "slideCount": 1, "xmlContains": {"ppt/slides/slide1.xml": ["Offline"]}}
            self.assertEqual(check({"expected": {"artifacts": [spec]}}, observed, folder)["signal"], "pass")
            spec["slideCount"] = 2
            self.assertEqual(check({"expected": {"artifacts": [spec]}}, observed, folder)["signal"], "fail")

    def test_invalid_cases_produce_summary(self):
        """Invalid cases produce summary."""
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "cases.json"
            source.write_text(json.dumps([None, {"mock": None, "expected": {}},
                                          {"mock": {}, "expected": None},
                                          {"mock": {}, "expected": {}, "typo": 1}]))
            run_dir, results = run(source, folder)
            self.assertEqual([item["signal"] for item in results], ["fail"] * 4)
            self.assertTrue((run_dir / "summary.json").exists())
            source.write_text("[]")
            run_dir, results = run(source, folder)
            self.assertEqual(results[0]["signal"], "fail")
            self.assertTrue((run_dir / "summary.json").exists())


if __name__ == "__main__":
    unittest.main()
