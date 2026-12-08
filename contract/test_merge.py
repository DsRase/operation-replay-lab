import unittest

from contract.merge import fold

OPERATION = {"operationId": "op-1", "chatId": "chat-1", "taskId": "task-1"}


def proven(path, attempt_id, tool):
    return {
        "attemptId": attempt_id,
        "tool": tool,
        "targetPath": path,
        "state": "succeeded",
        "operationId": OPERATION["operationId"],
        "chatId": OPERATION["chatId"],
        "taskId": OPERATION["taskId"],
        "proof": {
            "path": path,
            "sha256": "ab" * 32,
            "bytes": 20,
            "checks": [{"name": "nonempty", "status": "passed"}],
        },
    }


def failed(path, attempt_id, tool, error_code):
    return {
        "attemptId": attempt_id,
        "tool": tool,
        "targetPath": path,
        "state": "failed",
        "errorCode": error_code,
        **OPERATION,
    }


class TestMerge(unittest.TestCase):
    def test_fail_then_proven_success_keeps_the_error(self):
        events = [
            failed("report.csv", "a1", "save_table_plan", "NO_PROJECT"),
            proven("report.csv", "a2", "write_file"),
        ]
        result = fold(OPERATION, events)
        self.assertEqual(result["state"], "succeeded")
        self.assertIn("NO_PROJECT", [item["code"] for item in result["errors"]])
        self.assertEqual([item["path"] for item in result["artifacts"]], ["report.csv"])
        self.assertEqual(result["mechanicalVerification"]["status"], "passed")
        self.assertEqual(result["semanticStatus"], "not_evaluated")
        self.assertNotIn("assistantMessage", result)

    def test_one_proven_and_one_failed_is_partial(self):
        events = [
            proven("report.csv", "a1", "write_file"),
            failed("first.txt", "a2", "export_notes", "SECOND_WRITE_FAILED"),
        ]
        result = fold(OPERATION, events)
        self.assertEqual(result["state"], "partial")
        self.assertEqual([item["path"] for item in result["artifacts"]], ["report.csv"])
        self.assertIn("SECOND_WRITE_FAILED", [item["code"] for item in result["errors"]])
        self.assertEqual(result["mechanicalVerification"]["status"], "failed")
        self.assertEqual(result["semanticStatus"], "not_evaluated")
        self.assertNotIn("assistantMessage", result)

    def test_stop_is_cancelled(self):
        events = [{
            "attemptId": "a1",
            "tool": "stop",
            "state": "cancelled",
            **OPERATION,
        }]
        result = fold(OPERATION, events)
        self.assertEqual(result["state"], "cancelled")
        self.assertEqual(result["semanticStatus"], "not_evaluated")
        self.assertEqual(result["mechanicalVerification"]["status"], "not_evaluated")
        self.assertNotIn("assistantMessage", result)

    def test_foreign_operation_is_ignored(self):
        event = proven("notes.txt", "a1", "export_table")
        event["operationId"] = "op-other"
        result = fold(OPERATION, [event])
        self.assertEqual(result["state"], "running")
        self.assertEqual(result["attempts"], [])
        self.assertEqual(result["artifacts"], [])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["semanticStatus"], "not_evaluated")

    def test_late_failure_keeps_proven_artifact(self):
        events = [
            proven("slides.pptx", "a1", "write_file"),
            failed("slides.pptx", "a2", "save_table_plan", "LATE_WRITE_FAILED"),
        ]
        result = fold(OPERATION, events)
        self.assertEqual(result["state"], "succeeded")
        self.assertEqual([item["path"] for item in result["artifacts"]], ["slides.pptx"])
        self.assertIn("LATE_WRITE_FAILED", [item["code"] for item in result["errors"]])
        self.assertEqual(result["mechanicalVerification"]["status"], "passed")
        self.assertEqual(result["semanticStatus"], "not_evaluated")

    def test_success_claim_without_proof_is_failed(self):
        without_proof = {
            "attemptId": "a1",
            "tool": "write_file",
            "state": "succeeded",
            "targetPath": "empty.txt",
            **OPERATION,
        }
        result = fold(OPERATION, [without_proof])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["artifacts"], [])
        self.assertEqual(result["mechanicalVerification"]["status"], "failed")
        self.assertEqual(result["semanticStatus"], "not_evaluated")

        zero_bytes = proven("empty.txt", "a1", "write_file")
        zero_bytes["proof"]["bytes"] = 0
        result = fold(OPERATION, [zero_bytes])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["artifacts"], [])
        self.assertEqual(result["mechanicalVerification"]["status"], "failed")

    def test_tool_rename_and_order_do_not_change_outcome(self):
        forward = fold(OPERATION, [
            proven("report.csv", "a1", "write_file"),
            failed("first.txt", "a2", "export_notes", "SECOND_WRITE_FAILED"),
        ])
        backward = fold(OPERATION, [
            failed("first.txt", "a2", "other_writer", "SECOND_WRITE_FAILED"),
            proven("report.csv", "a1", "save_table_plan"),
        ])
        self.assertEqual(forward["state"], "partial")
        self.assertEqual(backward["state"], forward["state"])
        self.assertEqual(
            [item["path"] for item in backward["artifacts"]],
            [item["path"] for item in forward["artifacts"]],
        )
        self.assertEqual(
            [item["code"] for item in backward["errors"]],
            [item["code"] for item in forward["errors"]],
        )
        self.assertEqual(forward["mechanicalVerification"]["status"], "failed")
        self.assertEqual(
            backward["mechanicalVerification"]["status"],
            forward["mechanicalVerification"]["status"],
        )

    def test_empty_checks_and_bad_sha_are_not_proof(self):
        event = proven("report.csv", "a1", "write_file")
        event["proof"]["checks"] = []
        event["proof"]["sha256"] = "not-a-sha"
        result = fold(OPERATION, [event])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["artifacts"], [])
        self.assertEqual(result["mechanicalVerification"]["status"], "failed")
        self.assertEqual(result["semanticStatus"], "not_evaluated")

    def test_proof_path_must_match_target(self):
        event = proven("report.csv", "a1", "write_file")
        event["proof"]["path"] = "other.csv"
        result = fold(OPERATION, [event])
        self.assertEqual(result["artifacts"], [])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["mechanicalVerification"]["status"], "failed")

    def test_malformed_event_does_not_raise(self):
        result = fold(OPERATION, [{
            "tool": "write_file",
            "targetPath": "report.csv",
            **OPERATION,
        }])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["attempts"], [])
        self.assertEqual(result["artifacts"], [])
        self.assertIn("MALFORMED_EVENT", [item["code"] for item in result["errors"]])
        self.assertEqual(result["mechanicalVerification"]["status"], "failed")

    def test_serialized_result_does_not_depend_on_attempt_order(self):
        forward = fold(OPERATION, [
            proven("report.csv", "a1", "write_file"),
            failed("first.txt", "a2", "export_notes", "SECOND_WRITE_FAILED"),
        ])
        backward = fold(OPERATION, [
            failed("first.txt", "a2", "export_notes", "SECOND_WRITE_FAILED"),
            proven("report.csv", "a1", "write_file"),
        ])
        self.assertEqual(backward, forward)

    def test_conflicting_duplicate_attempt_is_diagnosed(self):
        result = fold(OPERATION, [
            failed("report.csv", "a1", "write_file", "NO_PROJECT"),
            proven("notes.txt", "a1", "export_notes"),
        ])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["artifacts"], [])
        self.assertEqual([item["attemptId"] for item in result["attempts"]], ["a1"])
        self.assertIn("NO_PROJECT", [item["code"] for item in result["errors"]])
        self.assertIn("CONFLICTING_ATTEMPT", [item["code"] for item in result["errors"]])
        self.assertEqual(result["mechanicalVerification"]["status"], "failed")

    def test_contradictory_events_of_one_attempt_are_diagnosed(self):
        result = fold(OPERATION, [
            proven("report.csv", "a1", "write_file"),
            failed("report.csv", "a1", "write_file", "LATE_WRITE_FAILED"),
        ])
        self.assertEqual(result["state"], "failed")
        self.assertIn("CONFLICTING_ATTEMPT", [item["code"] for item in result["errors"]])
        self.assertNotIn("LATE_WRITE_FAILED", [item["code"] for item in result["errors"]])
        self.assertEqual([item["attemptId"] for item in result["attempts"]], ["a1"])
        self.assertEqual(result["mechanicalVerification"]["status"], "failed")

    def test_cancel_is_final(self):
        result = fold(OPERATION, [
            {
                "attemptId": "a1",
                "tool": "stop",
                "state": "cancelled",
                **OPERATION,
            },
            proven("report.csv", "a2", "write_file"),
        ])
        self.assertEqual(result["state"], "cancelled")
        self.assertEqual(result["artifacts"], [])
        self.assertEqual(result["mechanicalVerification"]["status"], "not_evaluated")

    def test_running_then_succeeded_updates_the_attempt(self):
        running = {
            "attemptId": "a1",
            "tool": "write_file",
            "state": "running",
            "targetPath": "report.csv",
            **OPERATION,
        }
        result = fold(OPERATION, [running, proven("report.csv", "a1", "write_file")])
        self.assertEqual(result["state"], "succeeded")
        self.assertEqual([item["attemptId"] for item in result["attempts"]], ["a1"])
        self.assertEqual(result["attempts"][0]["state"], "succeeded")
        self.assertEqual([item["path"] for item in result["artifacts"]], ["report.csv"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["mechanicalVerification"]["status"], "passed")

    def test_running_then_cancelled_updates_the_attempt(self):
        running = {
            "attemptId": "a1",
            "tool": "write_file",
            "state": "running",
            "targetPath": "report.csv",
            **OPERATION,
        }
        cancelled = {
            "attemptId": "a1",
            "tool": "write_file",
            "state": "cancelled",
            "targetPath": "report.csv",
            **OPERATION,
        }
        result = fold(OPERATION, [running, cancelled])
        self.assertEqual(result["state"], "cancelled")
        self.assertEqual(result["attempts"][0]["state"], "cancelled")
        self.assertEqual(result["artifacts"], [])
        self.assertEqual(result["mechanicalVerification"]["status"], "not_evaluated")

    def test_exact_duplicate_is_ignored(self):
        event = proven("report.csv", "a1", "write_file")
        result = fold(OPERATION, [event, dict(event)])
        self.assertEqual(result["state"], "succeeded")
        self.assertEqual([item["attemptId"] for item in result["attempts"]], ["a1"])
        self.assertEqual([item["path"] for item in result["artifacts"]], ["report.csv"])
        self.assertEqual(result["errors"], [])

    def test_bool_bytes_are_not_proof(self):
        event = proven("report.csv", "a1", "write_file")
        event["proof"]["bytes"] = True
        result = fold(OPERATION, [event])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["artifacts"], [])
        self.assertEqual(result["mechanicalVerification"]["status"], "failed")

    def test_list_target_path_does_not_raise(self):
        result = fold(OPERATION, [{
            "attemptId": "a1",
            "tool": "write_file",
            "state": "succeeded",
            "targetPath": ["report.csv"],
            **OPERATION,
        }])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["artifacts"], [])
        self.assertEqual(result["attempts"], [])
        self.assertIn("MALFORMED_EVENT", [item["code"] for item in result["errors"]])

    def test_unknown_state_is_rejected(self):
        result = fold(OPERATION, [{
            "attemptId": "a1",
            "tool": "write_file",
            "state": "BANANA",
            "targetPath": "report.csv",
            **OPERATION,
        }])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["attempts"], [])
        self.assertIn("INVALID_STATE", [item["code"] for item in result["errors"]])
        self.assertEqual(result["mechanicalVerification"]["status"], "failed")
