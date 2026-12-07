import unittest
import json
from pathlib import Path
import tempfile

from operation_result import Attempt, OperationResult
from mock_api import execute
from replay import mechanical_signal


class ResultTest(unittest.TestCase):
    def test_later_success_is_not_hidden_by_earlier_failure(self):
        value = OperationResult("operation-1", "chat-1", "task-1")
        value.add(Attempt("first", False, error_code="NO_PROJECT"))
        value.add(Attempt("second", True, artifact="result.csv"))
        self.assertEqual(value.status, "succeeded")
        self.assertEqual(value.successful_artifacts, ["result.csv"])

    def test_foreign_task_event_is_not_accepted(self):
        value = OperationResult("operation-1", "chat-1", "task-1")
        self.assertFalse(value.accepts_event("chat-2", "task-1"))
        self.assertFalse(value.accepts_event("chat-1", "task-2"))
        self.assertEqual(value.semantic_status, "not_evaluated")

    def test_replay_does_not_claim_semantic_pass(self):
        result = mechanical_signal({"expected": {}}, {})
        self.assertEqual(result["semanticEvaluation"], "not_evaluated")

    def test_six_declarative_cases_have_mechanical_evidence(self):
        cases = json.loads(Path(__file__).with_name("cases.json").read_text())
        self.assertEqual(len(cases), 6)
        with tempfile.TemporaryDirectory() as temporary:
            for case in cases:
                workspace = Path(temporary) / case["id"]
                observed = execute(case, workspace)
                self.assertEqual(mechanical_signal(case, observed, workspace)["signal"], "pass")


if __name__ == "__main__":
    unittest.main()

