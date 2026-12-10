"""Local, cancellable adapter boundary. No transport or product endpoint is assumed."""
import asyncio
import hashlib
import json
import math
from pathlib import Path
from typing import Protocol

from fixtures import fixture
from replay_evidence import write_json


IDS = ("chatId", "taskId", "operationId")
SCHEMA = Path(__file__).resolve().parents[1] / "contracts/operation-result-v1.schema.json"


def relative_path(root, name):
    # Refuse symlinks even when their current destination happens to be inside root.
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise ValueError("invalid artifact path")
    parts = Path(name).parts
    if Path(name).is_absolute() or any(p in ("..", ".") for p in parts):
        raise ValueError("artifact outside workspace")
    root = Path(root).resolve()
    target = root
    for part in parts:
        target = target / part
        if target.is_symlink():
            raise ValueError("symlink artifact")
    if target == root or not target.resolve().is_relative_to(root):
        raise ValueError("artifact outside workspace")
    return target


def validate_json(value, schema, location="result"):
    """Validate the subset used by the unchanged, supplied OperationResult v1 schema."""
    import re
    kind = schema.get("type")
    valid = {"object": isinstance(value, dict), "array": isinstance(value, list),
             "string": isinstance(value, str), "integer": type(value) is int,
             "boolean": type(value) is bool}
    if kind and not valid.get(kind, False):
        raise ValueError(f"{location}: expected {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{location}: invalid enum value")
    if isinstance(value, dict):
        if set(schema.get("required", [])) - value.keys():
            raise ValueError(f"{location}: missing required fields")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False and value.keys() - props.keys():
            raise ValueError(f"{location}: unknown fields")
        for key in value.keys() & props.keys():
            validate_json(value[key], props[key], f"{location}.{key}")
    elif isinstance(value, list):
        for item in value:
            validate_json(item, schema.get("items", {}), location + "[]")
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            raise ValueError(f"{location}: empty string")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            raise ValueError(f"{location}: invalid pattern")
    elif type(value) is int and value < schema.get("minimum", value):
        raise ValueError(f"{location}: below minimum")


def validate_result(result, identity):
    validate_json(result, json.loads(SCHEMA.read_text(encoding="utf-8")))
    if any(result[key] != identity[key] for key in IDS):
        raise ValueError("OperationResult identity mismatch")
    if result["state"] == "running":
        raise ValueError("adapter returned a non-terminal result")
    return result


def operation_result(identity, state, artifacts=(), errors=()):
    """Construct an unevaluated v1 result; lifecycle detail lives outside v1."""
    return {**identity, "state": state, "attempts": [], "artifacts": list(artifacts),
            "errors": list(errors), "mechanicalVerification": {
                "status": "not_evaluated", "checks": []}, "semanticStatus": "not_evaluated"}


class Adapter(Protocol):
    name: str

    async def execute(self, request, workspace, emit):
        """Return JSON {operationResult, assistantMessage, response}.

        request contains request/model/identity/mock. Emit JSON events with all three
        causal IDs. Cancellation MUST finish cleanup before propagating CancelledError;
        do not detach tasks, threads, subprocesses or external operations.
        """
        ...


class OperationResultAdapter:
    """Connect a supplied async JSON producer (including Maria's producer), not classes.

    The producer owns its tool execution/merge and cancellation. The harness independently
    checks bytes and declarative expectations, never trusts producer verification as an oracle.
    """
    name = "operation-result-v1"

    def __init__(self, producer):
        self.producer = producer

    async def execute(self, request, workspace, emit):
        # Validation is performed by the runner *after* retaining the exact payload.
        return await self.producer(request, workspace, emit)


class AdapterExecutionError(Exception):
    """Keep producer response metadata separate from an integration failure."""

    def __init__(self, error, envelope):
        super().__init__(str(error))
        self.error = error
        self.envelope = envelope


class MariaContractAdapter(OperationResultAdapter):
    """Optional bridge to the supplied contract.verifier JSON function.

    attempts_producer is an async capability returning {attempts, response,
    assistantMessage}. No foreign implementation is vendored into replay.
    """
    name = "maria-operation-result-v1"

    def __init__(self, attempts_producer, allowed_tools):
        super().__init__(attempts_producer)
        self.allowed_tools = frozenset(allowed_tools)

    async def execute(self, request, workspace, emit):
        payload = json.loads(json.dumps(await self.producer(request, workspace, emit), allow_nan=False))
        # workspace is raw/artifacts; persist the complete JSON before any verifier work.
        write_json(Path(workspace).parent / "producer-response.json", payload)
        envelope = {}
        try:
            envelope = {"assistantMessage": payload.get("assistantMessage", False),
                        "response": payload.get("response"), "sourceAttempts": payload.get("attempts")}
            attempts = json.loads(json.dumps(payload["attempts"], allow_nan=False))
            for event in attempts:
                emit(event)
            # Import only at explicit integration time; mock/r8-unavailable need no contract/.
            from contract.verifier import verify_attempts
            result = verify_attempts(request["identity"], workspace, attempts, self.allowed_tools)
            return {**envelope, "operationResult": result}
        except Exception as exc:
            raise AdapterExecutionError(exc, envelope) from exc


class StopController:
    """In-process user Stop capability, scoped to the complete causal identity."""
    def __init__(self):
        self._active = {}

    @property
    def active(self):
        return [dict(zip(IDS, key)) for key in self._active]

    def register(self, identity):
        event = asyncio.Event()
        self._active[tuple(identity[k] for k in IDS)] = event
        return event

    def unregister(self, identity):
        self._active.pop(tuple(identity[k] for k in IDS), None)

    def stop(self, *, chatId, taskId, operationId):
        event = self._active.get((chatId, taskId, operationId))
        if event is None:
            return False
        event.set()
        return True


class UnavailableAdapter:
    name = "r8-unavailable"

    async def execute(self, request, workspace, emit):
        return {"availability": "not_evaluated", "reason": "No authorized r8 adapter/API supplied"}


def seconds(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite non-negative number")
    return value


class MockAdapter:
    name = "local-mock"

    async def execute(self, request, workspace, emit):
        mock = dict(request["mock"])
        overrides = mock.get("bySeed", {})
        if not isinstance(overrides, dict):
            raise ValueError("bySeed must be an object keyed by seed")
        mock.update(overrides.get(str(request["model"]["seed"]), {}))
        identity = request["identity"]
        delay = seconds(mock.get("delaySeconds", 0), "delaySeconds")
        await asyncio.sleep(delay)
        if mock.get("raiseError"):
            raise RuntimeError(str(mock["raiseError"]))
        artifacts = []
        for spec in mock.get("artifacts", []):
            await asyncio.sleep(seconds(spec.get("delaySeconds", 0), "artifact delaySeconds"))
            target = relative_path(workspace, spec["path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            if not spec.get("missing", False):
                raw = spec["text"].encode("utf-8") if "text" in spec else fixture(spec["fixture"])
                with target.open("xb") as stream:
                    stream.write(raw)
            else:
                raw = b""
            artifacts.append({"path": spec["path"], "bytes": len(raw),
                              "sha256": hashlib.sha256(raw).hexdigest()})
            emit({**identity, "type": "artifact", "path": spec["path"]})
        for event in mock.get("events", []):
            emit(event)
        state = mock.get("state", "succeeded")
        return {"operationResult": operation_result(identity, state, artifacts, mock.get("errors", [])),
                "assistantMessage": bool(mock.get("assistantMessage", False)),
                "response": mock.get("response")}
