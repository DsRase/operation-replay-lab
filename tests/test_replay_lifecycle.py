"""Portable acceptance tests. Written for a separate verification stage, not run here."""
import asyncio
import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "replay"))
from runner import run, run_async, evaluate, check
from replay_adapters import (MockAdapter, OperationResultAdapter, UnavailableAdapter,
                             operation_result, StopController, MariaContractAdapter)


def case(**changes):
    value = {"id": "arbitrary", "request": {"messages": [{"role": "user", "content": "synthetic"}]},
             "model": {"name": "mock", "seed": 13, "temperature": 0.2},
             "mock": {"state": "succeeded", "assistantMessage": True, "response": "exact response"},
             "expected": {"state": "succeeded", "assistantMessage": True, "artifacts": []}}
    value.update(changes)
    return value


class HarnessTests(unittest.TestCase):
    def run_cases(self, folder, cases, adapter=None):
        source = Path(folder) / "cases.json"
        source.write_text(json.dumps(cases), encoding="utf-8")
        return run(source, folder, adapter)

    def test_timeout_stop_and_tool_error_are_distinct(self):
        with tempfile.TemporaryDirectory() as folder:
            root, results = self.run_cases(folder, [
                case(timeoutSeconds=0.005, mock={"delaySeconds": 0.1}, expected={"state": "failed", "errorCodes": ["TIMEOUT"]}),
                case(stopAfterSeconds=0.005, mock={"delaySeconds": 0.1}, expected={"state": "cancelled", "errorCodes": ["USER_STOP"]}),
                case(mock={"state": "failed", "errors": [{"code": "WRITE_FAILED", "stage": "write"}]},
                     expected={"state": "failed", "errorCodes": ["WRITE_FAILED"]})])
            self.assertEqual([r["outcome"] for r in results], ["timeout", "cancelled", "tool_error"])
            self.assertEqual([r["signal"] for r in results], ["pass"] * 3)
            events = json.loads((root / "case-002/attempt-001/raw/events.json").read_text())
            stop = next(e["event"] for e in events if e["event"]["type"] == "stop_requested")
            self.assertTrue(all(stop[k] == results[1][k] for k in ("chatId", "taskId", "operationId")))

    def test_explicit_user_stop_requires_all_ids_and_leaves_other_chat_running(self):
        async def scenario(source, folder):
            control = StopController()
            task = asyncio.create_task(run_async(source, folder, control=control))
            for _ in range(1000):
                if len(control.active) == 2:
                    break
                await asyncio.sleep(0)
            self.assertEqual(len(control.active), 2)
            identity = next(x for x in control.active if x["chatId"] == "one")
            self.assertFalse(control.stop(**{**identity, "taskId": "foreign"}))
            self.assertTrue(control.stop(**identity))
            root, results = await task
            self.assertEqual([x["outcome"] for x in results], ["cancelled", "succeeded"])
            self.assertFalse(control.stop(**identity))
            self.assertEqual(control.active, [])
            return root

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "cases.json"
            source.write_text(json.dumps([case(chatId="one", mock={"delaySeconds": 0.1},
                 expected={"state": "cancelled"}), case(chatId="two", mock={"delaySeconds": 0.05})]))
            asyncio.run(scenario(source, folder))

    def test_cancellation_cleanup_precedes_evidence_and_no_late_write(self):
        class CleanupAdapter:
            name = "cleanup-test"
            cleaned = False

            async def execute(self, request, workspace, emit):
                try:
                    await asyncio.sleep(10)
                    (workspace / "late.txt").write_text("must not happen")
                finally:
                    await asyncio.sleep(0)
                    self.cleaned = True

        with tempfile.TemporaryDirectory() as folder:
            adapter = CleanupAdapter()
            root, results = self.run_cases(folder, [case(timeoutSeconds=0.001)], adapter)
            self.assertTrue(adapter.cleaned)
            self.assertEqual(results[0]["outcome"], "timeout")
            self.assertFalse(list(root.rglob("late.txt")))

    def test_chats_overlap_stop_is_scoped_foreign_event_is_retained_and_rejected(self):
        class BarrierAdapter(MockAdapter):
            def __init__(self):
                self.entered = set()
                self.both = asyncio.Event()
                self.cleaned = []

            async def execute(self, request, workspace, emit):
                chat = request["identity"]["chatId"]
                self.entered.add(chat)
                if len(self.entered) == 2:
                    self.both.set()
                try:
                    await self.both.wait()
                    if chat == "slow":
                        await asyncio.sleep(10)
                    emit({**request["identity"], "chatId": "foreign", "type": "artifact"})
                    return await super().execute(request, workspace, emit)
                finally:
                    self.cleaned.append(chat)

        with tempfile.TemporaryDirectory() as folder:
            adapter = BarrierAdapter()
            _, results = self.run_cases(folder, [case(chatId="slow", stopAfterSeconds=0.05,
                expected={"state": "cancelled"}), case(chatId="fast", timeoutSeconds=1)], adapter)
            self.assertEqual([r["outcome"] for r in results], ["cancelled", "succeeded"])
            self.assertEqual(set(adapter.cleaned), {"slow", "fast"})
            self.assertNotEqual(results[0]["taskId"], results[1]["taskId"])
            root = Path(folder)
            events_file = next(root.glob("run-*/case-002/attempt-001/raw/events.json"))
            events = json.loads(events_file.read_text())
            self.assertTrue(any(not e["accepted"] and e["event"]["chatId"] == "foreign" for e in events))

    def test_retry_explicit_seed_preserves_failed_attempt(self):
        with tempfile.TemporaryDirectory() as folder:
            root, results = self.run_cases(folder, [case(retry={"seeds": [29]}, mock={
                "state": "failed", "bySeed": {"29": {"state": "succeeded", "assistantMessage": True}}})])
            self.assertEqual([r["seed"] for r in results], [13, 29])
            self.assertEqual([r["outcome"] for r in results], ["failed", "succeeded"])
            self.assertEqual([r["signal"] for r in results], ["fail", "pass"])
            requests = [json.loads(p.read_text()) for p in sorted(root.glob("case-*/attempt-*/raw/request.json"))]
            self.assertEqual(requests[0]["request"], case()["request"])
            self.assertEqual(requests[1]["model"], {"name": "mock", "temperature": 0.2, "seed": 29})
            self.assertNotEqual(requests[0]["identity"]["operationId"], requests[1]["identity"]["operationId"])
            _, rejected = self.run_cases(folder, [case(retry={"seeds": [13]})])
            self.assertEqual(rejected[0]["signal"], "fail")

    def test_terminal_results_with_historical_errors_are_not_retried(self):
        for state in ("succeeded", "partial", "cancelled"):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as folder:
                root, results = self.run_cases(folder, [case(
                    retry={"seeds": [29], "on": ["tool_error", "cancelled"]},
                    mock={"state": state, "errors": [{"code": "OLD_FAILURE", "stage": "write"}]},
                    expected={"state": state, "errorCodes": ["OLD_FAILURE"]})])
                self.assertEqual([r["outcome"] for r in results], [state])
                self.assertEqual(results[0]["signal"], "pass")
                self.assertEqual(len(list(root.glob("case-001/attempt-*"))), 1)

    def test_failed_tool_result_still_retries_with_a_new_seed(self):
        with tempfile.TemporaryDirectory() as folder:
            _, results = self.run_cases(folder, [case(retry={"seeds": [29]}, mock={
                "state": "failed", "errors": [{"code": "WRITE_FAILED", "stage": "write"}],
                "bySeed": {"29": {"state": "succeeded", "errors": []}}})])
            self.assertEqual([r["outcome"] for r in results], ["tool_error", "succeeded"])
            self.assertEqual([r["seed"] for r in results], [13, 29])

    def test_reevaluation_preserves_raw_bundle_and_detects_tampering(self):
        with tempfile.TemporaryDirectory() as folder:
            root, _ = self.run_cases(folder, [case()])
            before = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
            replacement = Path(folder) / "new.json"
            replacement.write_text(json.dumps([case(expected={"state": "failed"})]))
            evaluation, results = evaluate(root, replacement)
            self.assertEqual(results[0]["signal"], "fail")
            self.assertTrue((evaluation / "report.html").exists())
            for name, raw in before.items():
                self.assertEqual((root / name).read_bytes(), raw)
            manifest = json.loads((root / "manifest.json").read_text())
            for name, entry in manifest.items():
                self.assertEqual(hashlib.sha256((root / name).read_bytes()).hexdigest(), entry["sha256"])
            with ZipFile(root / "evidence.zip") as archive:
                self.assertIn("manifest.json", archive.namelist())
                self.assertIn("case-001/attempt-001/raw/request.json", archive.namelist())
            target = root / "case-001/attempt-001/raw/observed.json"
            target.chmod(0o644)
            target.write_text("{}")
            with self.assertRaisesRegex(ValueError, "integrity"):
                evaluate(root)

    def test_hidden_content_checks_do_not_use_mock_as_expected(self):
        hidden = case(id="unseen-839", mock={"state": "succeeded", "artifacts": [
            {"path": "different/numbers.csv", "text": 'item,count\npear,719\n'}]}, expected={
                "artifacts": [{"path": "different/numbers.csv", "csvRows": [["item", "count"], ["pear", "719"]]}]})
        with tempfile.TemporaryDirectory() as folder:
            _, results = self.run_cases(folder, [hidden])
            self.assertEqual(results[0]["signal"], "pass")
            hidden["mock"]["artifacts"][0]["text"] = "item,count\npear,718\n"
            _, results = self.run_cases(folder, [hidden])
            self.assertEqual(results[0]["signal"], "fail")
            for spec in ({"text": ""}, {"text": "valid", "missing": True}):
                hidden["mock"]["artifacts"][0] = {"path": "different/numbers.csv", **spec}
                _, results = self.run_cases(folder, [hidden])
                self.assertEqual(results[0]["signal"], "fail")

    def test_office_corrupted_missing_empty_and_required_blocks(self):
        from fixtures import fixture
        for extension, member, token in (("docx", "word/document.xml", "Results"),
                                         ("pptx", "ppt/slides/slide1.xml", "Offline Plic")):
            with self.subTest(extension=extension), tempfile.TemporaryDirectory() as folder:
                name = "hidden." + extension
                path = Path(folder) / name
                source = {"expected": {"artifacts": [{"path": name, "zipMembers": [member],
                    "xmlContains": {member: [token]}}]}}
                observed = {"artifacts": [{"path": name}]}
                path.write_bytes(fixture(extension))
                self.assertEqual(check(source, observed, folder)["signal"], "pass")
                with ZipFile(path, "w") as archive:
                    archive.writestr(member, "<p>wrong content</p>")
                self.assertEqual(check(source, observed, folder)["signal"], "fail")
                for raw in (b"", b"not a zip"):
                    path.write_bytes(raw)
                    self.assertEqual(check(source, observed, folder)["signal"], "fail")
                path.unlink()
                self.assertEqual(check(source, observed, folder)["signal"], "fail")

    def test_unavailable_plain_answer_and_escaped_report(self):
        with tempfile.TemporaryDirectory() as folder:
            root, results = self.run_cases(folder, [case(id="<script>alert(1)</script>")])
            self.assertEqual(results[0]["semanticEvaluation"], "not_evaluated")
            html = next(root.glob("evaluations/*/report.html")).read_text()
            self.assertNotIn("<script>", html)
            self.assertIn("&lt;script&gt;", html)
            _, unavailable = self.run_cases(folder, [case()], UnavailableAdapter())
            self.assertEqual(unavailable[0]["signal"], "not_evaluated")
            self.assertEqual(unavailable[0]["outcome"], "unavailable")

    def test_json_producer_v1_accepted_foreign_or_invalid_result_rejected(self):
        async def producer(request, workspace, emit):
            return {"operationResult": operation_result(request["identity"], "succeeded"),
                    "assistantMessage": True, "response": "unchanged JSON producer response"}

        async def foreign(request, workspace, emit):
            envelope = await producer(request, workspace, emit)
            envelope["operationResult"]["taskId"] = "wrong-task"
            return envelope

        with tempfile.TemporaryDirectory() as folder:
            _, results = self.run_cases(folder, [case()], OperationResultAdapter(producer))
            self.assertEqual(results[0]["signal"], "pass")
            root, results = self.run_cases(folder, [case()], OperationResultAdapter(foreign))
            self.assertEqual(results[0]["outcome"], "adapter_error")
            self.assertEqual(results[0]["signal"], "fail")
            # Preserve the actual invalid payload rather than silently replacing raw.
            original = json.loads((root / "case-001/attempt-001/raw/adapter-response.json").read_text())
            self.assertEqual(original["operationResult"]["taskId"], "wrong-task")

    def test_adapter_exception_and_no_file_not_hidden_by_good_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            _, results = self.run_cases(folder, [case(mock={"raiseError": "synthetic tool crash"})])
            self.assertEqual(results[0]["outcome"], "adapter_error")
            _, results = self.run_cases(folder, [case(expected={"artifacts": [{"path": "absent.csv"}]})])
            self.assertEqual(results[0]["signal"], "fail")

    def test_optional_maria_bridge_does_not_replace_exact_csv_expectation(self):
        try:
            from contract.verifier import verify_attempts
        except ImportError:
            self.skipTest("integrator has not supplied Maria's contract module")

        async def producer(request, workspace, emit):
            (workspace / "data.csv").write_text("item,count\npear,718\n", encoding="utf-8")
            return {"attempts": [{**request["identity"], "attemptId": "write-one", "tool": "csv",
                "state": "succeeded", "targetPath": "data.csv", "eventId": "event-one",
                "sequence": 0, "generation": 0, "requirements": {"kind": "csv", "fields": ["item", "count"]}}],
                "assistantMessage": True, "response": "file written"}

        with tempfile.TemporaryDirectory() as folder:
            _, results = self.run_cases(folder, [case(expected={"artifacts": [
                {"path": "data.csv", "csvRows": [["item", "count"], ["pear", "719"]]}]})],
                MariaContractAdapter(producer, {"csv"}))
            self.assertEqual(results[0]["outcome"], "succeeded")
            self.assertEqual(results[0]["signal"], "fail")

    def test_maria_recovered_write_retains_history_without_retry(self):
        async def producer(request, workspace, emit):
            (workspace / "recovered.txt").write_text("recovered value", encoding="utf-8")
            common = {**request["identity"], "tool": "txt", "targetPath": "recovered.txt"}
            return {"attempts": [
                {**common, "attemptId": "old", "state": "failed", "errorCode": "WRITE_FAILED",
                 "eventId": "old-event", "sequence": 0, "generation": 0},
                {**common, "attemptId": "new", "state": "succeeded", "eventId": "new-event",
                 "sequence": 1, "generation": 1, "requirements": {"kind": "txt", "contains": ["value"]}}],
                "assistantMessage": True, "response": {"text": "recovered"}}

        with tempfile.TemporaryDirectory() as folder:
            root, results = self.run_cases(folder, [case(retry={"seeds": [29]}, expected={
                "state": "succeeded", "errorCodes": ["WRITE_FAILED"],
                "artifacts": [{"path": "recovered.txt", "contains": ["recovered value"]}]})],
                MariaContractAdapter(producer, {"txt"}))
            self.assertEqual([r["outcome"] for r in results], ["succeeded"])
            self.assertEqual(results[0]["signal"], "pass")
            raw = root / "case-001/attempt-001/raw"
            payload = json.loads((raw / "producer-response.json").read_text())
            response = json.loads((raw / "response.json").read_text())
            self.assertEqual(response["sourceAttempts"], payload["attempts"])
            self.assertEqual(response["response"], payload["response"])
            self.assertEqual(len(response["operationResult"]["errors"]), 1)

    def test_maria_verifier_failure_preserves_full_payload_before_verification(self):
        produced = {}

        async def producer(request, workspace, emit):
            produced.update({"attempts": [{**request["identity"], "attemptId": "one", "tool": "txt",
                "state": "succeeded", "targetPath": "any.txt", "requirements": {"kind": "txt"}}],
                "assistantMessage": True, "response": {"text": "точный ответ", "values": [1, None]},
                "extraMetadata": {"keep": [False, "original"]}})
            return produced

        def broken_verifier(identity, workspace, attempts, allowed_tools):
            saved = Path(workspace).parent / "producer-response.json"
            self.assertEqual(json.loads(saved.read_text()), produced)
            attempts[0]["requirements"]["kind"] = "mutated"
            raise RuntimeError("synthetic verifier failure")

        with tempfile.TemporaryDirectory() as folder, patch(
                "contract.verifier.verify_attempts", side_effect=broken_verifier) as verifier:
            root, results = self.run_cases(folder, [case()], MariaContractAdapter(producer, {"txt"}))
            verifier.assert_called_once()
            self.assertEqual(results[0]["outcome"], "adapter_error")
            self.assertEqual(results[0]["signal"], "fail")
            raw = root / "case-001/attempt-001/raw"
            self.assertEqual(json.loads((raw / "producer-response.json").read_text()), produced)
            response = json.loads((raw / "response.json").read_text())
            self.assertEqual(response["sourceAttempts"], produced["attempts"])
            self.assertEqual(response["response"], produced["response"])
            self.assertTrue(response["assistantMessage"])
            self.assertEqual(json.loads((raw / "adapter-error.json").read_text()), {
                "type": "RuntimeError", "message": "synthetic verifier failure"})
            manifest = json.loads((root / "raw-manifest.json").read_text())
            for name in ("producer-response.json", "adapter-error.json"):
                relative = "case-001/attempt-001/raw/" + name
                self.assertEqual(manifest[relative]["sha256"], hashlib.sha256((raw / name).read_bytes()).hexdigest())

    def test_maria_malformed_attempt_is_retained_when_verifier_rejects_it(self):
        payload = {"attempts": [{"unexpected": "missing required attempt fields"}],
                   "assistantMessage": False, "response": ["unchanged"], "extra": 17}

        async def producer(request, workspace, emit):
            return payload

        with tempfile.TemporaryDirectory() as folder:
            root, results = self.run_cases(folder, [case()], MariaContractAdapter(producer, {"txt"}))
            self.assertEqual(results[0]["outcome"], "adapter_error")
            raw = root / "case-001/attempt-001/raw"
            self.assertEqual(json.loads((raw / "producer-response.json").read_text()), payload)
            response = json.loads((raw / "response.json").read_text())
            self.assertEqual(response["sourceAttempts"], payload["attempts"])
            self.assertEqual(response["response"], payload["response"])
            self.assertEqual(response["adapterError"]["type"], "KeyError")


if __name__ == "__main__":
    unittest.main()
