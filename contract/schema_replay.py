"""Structural replay against local JSON Schema files without extra packages.

Full draft/2020-12 engines (e.g. jsonschema) are optional. This module checks the
fields our fold/verifier emit so a clean machine can validate without pip install.
"""

from pathlib import Path
import json

_ROOT = Path(__file__).resolve().parents[1]
_RESULT_SCHEMA = _ROOT / "contracts" / "operation-result-v1.schema.json"
_EVENT_SCHEMA = _ROOT / "contracts" / "operation-event-v2-proposal.schema.json"

_RESULT_STATES = {"running", "succeeded", "partial", "failed", "cancelled"}
_ATTEMPT_STATES = {"running", "succeeded", "failed", "cancelled"}
_MECHANICAL = {"not_evaluated", "passed", "failed"}
_SEMANTIC = {"not_evaluated", "human_pass", "human_fail", "reader_pass", "reader_fail"}
_SHA = __import__("re").compile(r"^[0-9a-f]{64}$")


def load_result_schema():
    return json.loads(_RESULT_SCHEMA.read_text(encoding="utf-8"))


def load_event_schema():
    return json.loads(_EVENT_SCHEMA.read_text(encoding="utf-8"))


def validate_operation_result(document):
    errors = []
    if not isinstance(document, dict):
        return ["result must be an object"]
    for key in (
        "operationId",
        "chatId",
        "taskId",
        "state",
        "attempts",
        "artifacts",
        "errors",
        "mechanicalVerification",
        "semanticStatus",
    ):
        if key not in document:
            errors.append(f"missing {key}")
    if document.get("state") not in _RESULT_STATES:
        errors.append("invalid state")
    if document.get("semanticStatus") not in _SEMANTIC:
        errors.append("invalid semanticStatus")
    if "assistantMessage" in document:
        errors.append("assistantMessage is not allowed")
    mechanical = document.get("mechanicalVerification")
    if not isinstance(mechanical, dict):
        errors.append("mechanicalVerification must be an object")
    else:
        if mechanical.get("status") not in _MECHANICAL:
            errors.append("invalid mechanicalVerification.status")
        if not isinstance(mechanical.get("checks"), list):
            errors.append("mechanicalVerification.checks must be a list")
    if not isinstance(document.get("attempts"), list):
        errors.append("attempts must be a list")
    else:
        for index, attempt in enumerate(document["attempts"]):
            errors.extend(_attempt_errors(attempt, index))
    if not isinstance(document.get("artifacts"), list):
        errors.append("artifacts must be a list")
    else:
        for index, artifact in enumerate(document["artifacts"]):
            errors.extend(_artifact_errors(artifact, index))
    if not isinstance(document.get("errors"), list):
        errors.append("errors must be a list")
    else:
        for index, item in enumerate(document["errors"]):
            if not isinstance(item, dict) or "code" not in item or "stage" not in item:
                errors.append(f"errors[{index}] needs code and stage")
    return errors


def validate_operation_event(event):
    errors = []
    if not isinstance(event, dict):
        return ["event must be an object"]
    for key in (
        "eventId",
        "sequence",
        "generation",
        "attemptId",
        "tool",
        "state",
        "operationId",
        "chatId",
        "taskId",
    ):
        if key not in event:
            errors.append(f"missing {key}")
    if type(event.get("sequence")) is not int:
        errors.append("sequence must be int")
    if type(event.get("generation")) is not int:
        errors.append("generation must be int")
    if event.get("state") not in _ATTEMPT_STATES:
        errors.append("invalid event state")
    if "targetPath" in event and not isinstance(event["targetPath"], str):
        errors.append("targetPath must be a string")
    proof = event.get("proof")
    if proof is not None:
        errors.extend(_proof_errors(proof, event))
    return errors


def _attempt_errors(attempt, index):
    errors = []
    if not isinstance(attempt, dict):
        return [f"attempts[{index}] must be an object"]
    for key in ("attemptId", "tool", "state"):
        if key not in attempt:
            errors.append(f"attempts[{index}] missing {key}")
    if attempt.get("state") not in _ATTEMPT_STATES:
        errors.append(f"attempts[{index}] invalid state")
    return errors


def _artifact_errors(artifact, index):
    errors = []
    if not isinstance(artifact, dict):
        return [f"artifacts[{index}] must be an object"]
    for key in ("path", "sha256", "bytes"):
        if key not in artifact:
            errors.append(f"artifacts[{index}] missing {key}")
    if _SHA.fullmatch(artifact.get("sha256") or "") is None:
        errors.append(f"artifacts[{index}] bad sha256")
    if type(artifact.get("bytes")) is not int or artifact["bytes"] < 0:
        errors.append(f"artifacts[{index}] bad bytes")
    return errors


def _proof_errors(proof, event):
    errors = []
    if not isinstance(proof, dict):
        return ["proof must be an object"]
    for key in ("path", "sha256", "bytes", "checks", "attemptId", "generation"):
        if key not in proof:
            errors.append(f"proof missing {key}")
    if proof.get("attemptId") != event.get("attemptId"):
        errors.append("proof.attemptId must match event.attemptId")
    if proof.get("generation") != event.get("generation"):
        errors.append("proof.generation must match event.generation")
    if _SHA.fullmatch(proof.get("sha256") or "") is None:
        errors.append("proof bad sha256")
    if type(proof.get("bytes")) is not int or proof["bytes"] < 1:
        errors.append("proof bad bytes")
    if not isinstance(proof.get("checks"), list) or not proof["checks"]:
        errors.append("proof.checks must be a non-empty list")
    return errors
