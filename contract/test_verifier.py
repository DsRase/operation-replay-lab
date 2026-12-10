import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from contract.verifier import inspect, verify_attempts

OPERATION = {"operationId": "op-1", "chatId": "chat-1", "taskId": "task-1"}
ALLOWED = ["write_file", "save_table", "export_notes"]


def _ids(**extra):
    event = dict(OPERATION)
    event.update(extra)
    return event


def _write(root, relative, payload):
    path = Path(root) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


class VerifierTest(unittest.TestCase):
    def test_csv_json_and_txt_use_requested_fields(self):
        with tempfile.TemporaryDirectory() as root:
            _write(root, "orders.csv", b"product,amount\nCoffee,3\n")
            _write(root, "order.json", b'{"product": "Coffee", "amount": 3}')
            _write(root, "notes.txt", b"start of notes then end of notes\n")
            csv_report = inspect(root, "orders.csv", {"kind": "csv", "fields": ["product", "amount"]})
            json_report = inspect(root, "order.json", {"kind": "json", "fields": ["product", "amount"]})
            txt_report = inspect(root, "notes.txt", {"kind": "txt", "contains": ["start of notes", "end of notes"]})
            self.assertTrue(csv_report["ok"])
            self.assertTrue(json_report["ok"])
            self.assertTrue(txt_report["ok"])
            raw = Path(root, "orders.csv").read_bytes()
            self.assertEqual(csv_report["proof"]["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(csv_report["proof"]["bytes"], len(raw))

            _write(root, "cities.csv", b"city,population\nMoscow,13\n")
            other = inspect(root, "cities.csv", {"kind": "csv", "fields": ["city", "population"]})
            self.assertTrue(other["ok"])
            wrong_order = inspect(root, "orders.csv", {"kind": "csv", "fields": ["amount", "product"]})
            self.assertFalse(wrong_order["ok"])
            self.assertEqual(wrong_order["errorCode"], "CONTENT")

    def test_missing_content_and_empty_file_are_not_success(self):
        with tempfile.TemporaryDirectory() as root:
            _write(root, "orders.csv", b"product\nCoffee\n")
            _write(root, "order.json", b'{"product": "Coffee"}')
            _write(root, "notes.txt", b"start of notes only\n")
            _write(root, "empty.csv", b"")
            self.assertEqual(inspect(root, "orders.csv", {"kind": "csv", "fields": ["product", "amount"]})["errorCode"], "CONTENT")
            self.assertEqual(inspect(root, "order.json", {"kind": "json", "fields": ["product", "amount"]})["errorCode"], "CONTENT")
            self.assertEqual(inspect(root, "notes.txt", {"kind": "txt", "contains": ["start of notes", "end of notes"]})["errorCode"], "CONTENT")
            empty = inspect(root, "empty.csv", {"kind": "csv", "fields": ["product"]})
            self.assertFalse(empty["ok"])
            self.assertEqual(empty["errorCode"], "EMPTY")
            self.assertIsNone(empty["proof"])

    def test_fail_then_success_partial_and_cancel_permutations(self):
        with tempfile.TemporaryDirectory() as root:
            _write(root, "orders.csv", b"product,amount\nCoffee,3\n")
            _write(root, "notes.txt", b"saved note text\n")
            requirements = {"kind": "csv", "fields": ["product", "amount"]}
            fail_then_success = verify_attempts(OPERATION, root, [
                _ids(attemptId="a1", tool="save_table", state="failed", targetPath="orders.csv", errorCode="NO_PROJECT"),
                _ids(attemptId="a2", tool="write_file", state="succeeded", targetPath="orders.csv", requirements=requirements),
            ], ALLOWED)
            self.assertEqual(fail_then_success["state"], "succeeded")
            self.assertIn("NO_PROJECT", [item["code"] for item in fail_then_success["errors"]])
            self.assertEqual([item["path"] for item in fail_then_success["artifacts"]], ["orders.csv"])
            self.assertEqual(fail_then_success["semanticStatus"], "not_evaluated")
            self.assertNotIn("assistantMessage", fail_then_success)

            late_fail = verify_attempts(OPERATION, root, [
                _ids(attemptId="b1", tool="export_notes", state="succeeded", targetPath="orders.csv", requirements=requirements),
                _ids(attemptId="b2", tool="save_table", state="failed", targetPath="orders.csv", errorCode="LATE_WRITE_FAILED"),
            ], ALLOWED)
            self.assertEqual(late_fail["state"], "succeeded")
            self.assertIn("LATE_WRITE_FAILED", [item["code"] for item in late_fail["errors"]])
            self.assertEqual(late_fail["semanticStatus"], "not_evaluated")

            partial = verify_attempts(OPERATION, root, [
                _ids(attemptId="c1", tool="write_file", state="succeeded", targetPath="notes.txt", requirements={"kind": "txt", "contains": ["saved note text"]}),
                _ids(attemptId="c2", tool="write_file", state="succeeded", targetPath="missing.txt", requirements={"kind": "txt", "contains": ["second file"]}),
            ], ALLOWED)
            self.assertEqual(partial["state"], "partial")
            self.assertEqual([item["path"] for item in partial["artifacts"]], ["notes.txt"])
            self.assertIn("NOT_FOUND", [item["code"] for item in partial["errors"]])

            stopped = verify_attempts(OPERATION, root, [
                _ids(attemptId="d1", tool="stop", state="cancelled"),
                _ids(attemptId="d2", tool="write_file", state="succeeded", targetPath="orders.csv", requirements=requirements),
            ], ALLOWED)
            self.assertEqual(stopped["state"], "cancelled")
            self.assertEqual(stopped["artifacts"], [])
            self.assertNotIn("assistantMessage", stopped)

    def test_same_files_do_not_depend_on_order_or_tool_name(self):
        with tempfile.TemporaryDirectory() as root:
            _write(root, "left.txt", b"text from left file\n")
            _write(root, "right.txt", b"text from right file\n")
            forward = verify_attempts(OPERATION, root, [
                _ids(attemptId="a1", tool="write_file", state="succeeded", targetPath="left.txt", requirements={"kind": "txt", "contains": ["text from left file"]}),
                _ids(attemptId="a2", tool="export_notes", state="succeeded", targetPath="right.txt", requirements={"kind": "txt", "contains": ["text from right file"]}),
            ], ALLOWED)
            backward = verify_attempts(OPERATION, root, [
                _ids(attemptId="a2", tool="save_table", state="succeeded", targetPath="right.txt", requirements={"kind": "txt", "contains": ["text from right file"]}),
                _ids(attemptId="a1", tool="write_file", state="succeeded", targetPath="left.txt", requirements={"kind": "txt", "contains": ["text from left file"]}),
            ], ALLOWED)
            self.assertEqual(forward["state"], "succeeded")
            self.assertEqual(
                [item["path"] for item in forward["artifacts"]],
                [item["path"] for item in backward["artifacts"]],
            )
            self.assertEqual(forward["mechanicalVerification"]["status"], backward["mechanicalVerification"]["status"])
            self.assertEqual(forward["semanticStatus"], "not_evaluated")

    def test_path_spellings_of_one_file_are_one_object(self):
        with tempfile.TemporaryDirectory() as root:
            _write(root, "item.txt", b"one shared file\n")
            Path(root, "sub").mkdir()
            result = verify_attempts(OPERATION, root, [
                _ids(attemptId="a1", tool="write_file", state="succeeded", targetPath="./item.txt", requirements={"kind": "txt", "contains": ["one shared file"]}),
                _ids(attemptId="a2", tool="export_notes", state="succeeded", targetPath="sub/../item.txt", requirements={"kind": "txt", "contains": ["one shared file"]}),
            ], ALLOWED)
            self.assertEqual(result["state"], "succeeded")
            self.assertEqual([item["path"] for item in result["artifacts"]], ["item.txt"])

    def test_outside_workspace_is_rejected(self):
        with tempfile.TemporaryDirectory() as parent:
            root = Path(parent) / "workspace"
            root.mkdir()
            outside = Path(parent) / "secret.txt"
            outside.write_bytes(b"secret outside workspace\n")
            report = inspect(root, "../secret.txt", {"kind": "txt", "contains": ["secret outside workspace"]})
            self.assertFalse(report["ok"])
            self.assertEqual(report["errorCode"], "OUTSIDE_WORKSPACE")
            self.assertIsNone(report["proof"])

    def test_unknown_adapter_cannot_write(self):
        with tempfile.TemporaryDirectory() as root:
            _write(root, "notes.txt", b"file already on disk\n")
            result = verify_attempts(OPERATION, root, [
                _ids(attemptId="a1", tool="format_disk", state="succeeded", targetPath="notes.txt", requirements={"kind": "txt", "contains": ["file already on disk"]}),
            ], ALLOWED)
            self.assertEqual(result["state"], "failed")
            self.assertEqual(result["artifacts"], [])
            self.assertIn("UNKNOWN_ADAPTER", [item["code"] for item in result["errors"]])
            self.assertEqual(result["semanticStatus"], "not_evaluated")

    def test_file_gone_between_stat_and_read_is_not_success(self):
        with tempfile.TemporaryDirectory() as root:
            _write(root, "notes.txt", b"file about to disappear\n")

            def delete(path):
                os.remove(path)

            report = inspect(root, "notes.txt", {"kind": "txt", "contains": ["file about to disappear"]}, before_read=delete)
            self.assertFalse(report["ok"])
            self.assertEqual(report["errorCode"], "GONE")
            self.assertIsNone(report["proof"])

    def test_running_does_not_claim_existing_file(self):
        with tempfile.TemporaryDirectory() as root:
            _write(root, "notes.txt", b"old leftover file\n")
            result = verify_attempts(OPERATION, root, [
                _ids(
                    attemptId="a1",
                    tool="write_file",
                    state="running",
                    targetPath="notes.txt",
                    generation=2,
                    requirements={"kind": "txt", "contains": ["old leftover file"]},
                ),
            ], ALLOWED)
            self.assertEqual(result["state"], "running")
            self.assertEqual(result["artifacts"], [])
            self.assertEqual(result["attempts"][0]["state"], "running")
            self.assertEqual(result["mechanicalVerification"]["status"], "not_evaluated")
            self.assertEqual(result["semanticStatus"], "not_evaluated")

    def test_symlink_swap_between_stat_and_read_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            notes = Path(root) / "notes.txt"
            notes.write_bytes(b"original notes text\n")
            other = Path(root) / "other.txt"
            other.write_bytes(b"file behind symlink\n")

            def swap(path):
                os.remove(path)
                try:
                    os.symlink(other, path)
                except OSError as error:
                    self.skipTest(f"not_evaluated: file symlink stand unavailable ({error.errno})")

            report = inspect(
                root,
                "notes.txt",
                {"kind": "txt", "contains": ["original notes text"]},
                before_read=swap,
            )
            self.assertFalse(report["ok"])
            self.assertEqual(report["errorCode"], "SYMLINK")
            self.assertIsNone(report["proof"])

    def test_reparse_point_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            real = Path(root) / "real"
            real.mkdir()
            (real / "notes.txt").write_bytes(b"file behind junction\n")
            link = Path(root) / "link"
            try:
                created = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(link), str(real)],
                    capture_output=True,
                    text=True,
                )
            except (FileNotFoundError, OSError):
                self.skipTest("not_evaluated: reparse point stand unavailable")
            if created.returncode != 0:
                self.skipTest("not_evaluated: reparse point stand unavailable")
            report = inspect(root, "link/notes.txt", {"kind": "txt", "contains": ["file behind junction"]})
            self.assertFalse(report["ok"])
            self.assertEqual(report["errorCode"], "SYMLINK")
            self.assertIsNone(report["proof"])

    def test_file_symlink_stand(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target.txt"
            link = Path(root) / "link.txt"
            target.write_bytes(b"file behind symlink\n")
            try:
                os.symlink(target, link)
            except OSError as error:
                self.skipTest(f"not_evaluated: file symlink stand unavailable ({error.errno})")
            report = inspect(root, "link.txt", {"kind": "txt", "contains": ["file behind symlink"]})
            self.assertFalse(report["ok"])
            self.assertEqual(report["errorCode"], "SYMLINK")
