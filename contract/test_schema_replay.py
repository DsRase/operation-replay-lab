import json
import unittest
from pathlib import Path

from contract.merge import fold
from contract.schema_replay import (
    load_event_schema,
    load_result_schema,
    validate_operation_event,
    validate_operation_result,
)

OPERATION = {"operationId": "op-1", "chatId": "chat-1", "taskId": "task-1"}
_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "events"


def _proven(path, attempt_id, tool, sequence=1):
    return {
        "eventId": f"e-{attempt_id}-{sequence}-ok",
        "sequence": sequence,
        "generation": 1,
        "attemptId": attempt_id,
        "tool": tool,
        "targetPath": path,
        "state": "succeeded",
        **OPERATION,
        "proof": {
            "path": path,
            "sha256": "ab" * 32,
            "bytes": 20,
            "checks": [{"name": "nonempty", "status": "passed"}],
            "attemptId": attempt_id,
            "generation": 1,
        },
    }


def _failed(path, attempt_id, tool, error_code, sequence=1):
    return {
        "eventId": f"e-{attempt_id}-{sequence}-fail",
        "sequence": sequence,
        "generation": 1,
        "attemptId": attempt_id,
        "tool": tool,
        "targetPath": path,
        "state": "failed",
        "errorCode": error_code,
        **OPERATION,
    }


class SchemaReplayTest(unittest.TestCase):
    def test_schemas_are_present_and_versioned(self):
        result_schema = load_result_schema()
        event_schema = load_event_schema()
        self.assertEqual(result_schema["$id"], "plic.practice.operation-result.v1")
        self.assertIn("eventId", event_schema["required"])
        self.assertIn("sequence", event_schema["required"])
        self.assertIn("generation", event_schema["required"])

    def test_fold_results_match_result_schema_shape(self):
        cases = [
            fold(OPERATION, [
                _proven("report.csv", "a1", "write_file", sequence=1),
                _failed("first.txt", "a2", "export_notes", "SECOND_WRITE_FAILED", sequence=2),
            ]),
            fold(OPERATION, [_proven("report.csv", "a1", "write_file", sequence=1)]),
            fold(OPERATION, [{
                "eventId": "e-stop-1",
                "sequence": 1,
                "generation": 1,
                "attemptId": "a1",
                "tool": "stop",
                "state": "cancelled",
                **OPERATION,
            }]),
            fold(OPERATION, []),
        ]
        for result in cases:
            errors = validate_operation_result(result)
            self.assertEqual(errors, [], msg=errors)
            self.assertEqual(result["semanticStatus"], "not_evaluated")
            self.assertNotIn("assistantMessage", result)

    def test_raw_event_fixtures_match_event_proposal(self):
        paths = sorted(_FIXTURES.glob("*.json"))
        self.assertGreaterEqual(len(paths), 2)
        for path in paths:
            event = json.loads(path.read_text(encoding="utf-8"))
            errors = validate_operation_event(event)
            self.assertEqual(errors, [], msg=f"{path.name}: {errors}")

    def test_late_foreign_task_does_not_close_current_operation(self):
        current = [_proven("report.csv", "a1", "write_file", sequence=1)]
        late_foreign = {
            "eventId": "e-foreign-late",
            "sequence": 2,
            "generation": 1,
            "attemptId": "a9",
            "tool": "write_file",
            "targetPath": "report.csv",
            "state": "failed",
            "errorCode": "FOREIGN_LATE",
            "operationId": "op-1",
            "chatId": "chat-1",
            "taskId": "task-other",
        }
        before = fold(OPERATION, current)
        after = fold(OPERATION, current + [late_foreign])
        self.assertEqual(before["state"], "succeeded")
        self.assertEqual(after, before)
        self.assertEqual(validate_operation_result(after), [])
        self.assertNotIn("FOREIGN_LATE", [item["code"] for item in after["errors"]])
