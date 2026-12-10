"""Builder regressions using temporary input trees; no final evidence or ZIP build."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import build_handoff


class HandoffInputTests(unittest.TestCase):
    def put(self, root, name, raw=b"synthetic"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)

    def test_tree_keeps_root_siblings_nested_files_and_ignores_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            wanted = {"replay/runner.py", "replay/cases.json", "replay/a/first.py",
                      "replay/a/deep/second.py", "replay/b/other.py"}
            for name in wanted | {"replay/__pycache__/ignored.py", "replay/a/stale.pyc"}:
                self.put(root, name)
            (root / "replay/z-empty").mkdir()
            with patch.object(build_handoff, "ROOT", root):
                self.assertEqual(set(build_handoff.tree("replay", {".py", ".json"})), wanted)

    def test_tree_rejects_unexpected_file_in_nonlast_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.put(root, "replay/unexpected.txt")
            self.put(root, "replay/nested/valid.py")
            with patch.object(build_handoff, "ROOT", root):
                with self.assertRaisesRegex(ValueError, "replay/unexpected.txt"):
                    list(build_handoff.tree("replay", {".py"}))

    def test_inputs_require_core_payload_and_keep_all_recursive_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            names = set(build_handoff.DOCS + build_handoff.ROOT_SOURCE + [
                ".gitignore", "tools/build_handoff.py", "handoff/verification.template.json",
                "replay/runner.py", "replay/replay_adapters.py", "replay/replay_evidence.py",
                "replay/cases.json", "replay/fixtures/nested/data.csv",
                "contract/merge.py", "contract/verifier.py",
                "contracts/operation-result-v1.schema.json",
                "contracts/operation-event-v2-proposal.schema.json",
                "tests/test_replay_lifecycle.py", "tests/nested/regression.py",
                "evidence/baseline/nested/original.log", "evidence/final/nested/check.log"])
            for name in names:
                self.put(root, name, name.encode())
            with patch.object(build_handoff, "ROOT", root):
                self.assertEqual(build_handoff.inputs(), {n: n.encode() for n in names})
                (root / "replay/runner.py").unlink()
                (root / "contracts/operation-result-v1.schema.json").unlink()
                with self.assertRaisesRegex(ValueError, "Нет обязательных payload-файлов") as error:
                    build_handoff.inputs()
                self.assertIn("replay/runner.py", str(error.exception))
                self.assertIn("contracts/operation-result-v1.schema.json", str(error.exception))


if __name__ == "__main__":
    unittest.main()
