"""Run declarative cases against the supplied local mock."""
import argparse
import csv
import json
import io
import re
import sys
import tempfile
import asyncio
import copy
import uuid
import time
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from replay_adapters import (MockAdapter, UnavailableAdapter, IDS, operation_result,
                             validate_result, relative_path, seconds, StopController,
                             AdapterExecutionError)
from replay_evidence import (write_json, seal_raw, verify_raw, report, bundle, new_evaluation)



@dataclass
class ArtifactExpectation:
    """Describe the checks for one output file."""
    path: str
    minBytes: int = 1
    csvRows: list | None = None
    contains: list = field(default_factory=list)
    zipMembers: list = field(default_factory=list)
    xmlContains: dict = field(default_factory=dict)
    slideCount: int | None = None


@dataclass
class Expectation:
    """Describe the expected operation result."""
    state: object = None
    assistantMessage: object = None
    errorCodes: list = field(default_factory=list)
    artifacts: list | None = None
    fields: frozenset = frozenset()

    @classmethod
    def from_json(cls, data):
        """Validate and parse expectations from JSON data."""
        if not isinstance(data, dict):
            raise ValueError("expected must be an object")
        data = dict(data)
        data.pop("semanticStatus", None)  # Legacy input never overrides semantic evaluation.
        unknown = set(data) - {"state", "assistantMessage", "errorCodes", "artifacts"}
        if unknown:
            raise ValueError(f"unknown expected fields: {sorted(unknown)}")
        if not isinstance(data.get("artifacts", []), list) or not isinstance(data.get("errorCodes", []), list):
            raise ValueError("expected artifacts and errorCodes must be arrays")
        artifacts = []
        for item in data.get("artifacts", []):
            if not isinstance(item, dict):
                raise ValueError("artifact expectation must be an object")
            unknown = set(item) - {"path", "minBytes", "csvRows", "contains", "zipMembers", "xmlContains", "slideCount"}
            if unknown:
                raise ValueError(f"unknown artifact fields: {sorted(unknown)}")
            if not isinstance(item.get("path"), str) or not item["path"]:
                raise ValueError("artifact path must be a non-empty string")
            if type(item.get("minBytes", 1)) is not int or item.get("minBytes", 1) < 0:
                raise ValueError("minBytes must be a non-negative integer")
            for key in ("contains", "zipMembers"):
                if not isinstance(item.get(key, []), list) or any(not isinstance(s, str) for s in item.get(key, [])):
                    raise ValueError(f"{key} must be an array of strings")
            xml = item.get("xmlContains", {})
            if not isinstance(xml, dict) or any(not isinstance(k, str) or not isinstance(v, list) or
                    any(not isinstance(s, str) for s in v) for k, v in xml.items()):
                raise ValueError("xmlContains must map member names to arrays of strings")
            if "csvRows" in item and (not isinstance(item["csvRows"], list) or
                    any(not isinstance(row, list) or any(not isinstance(value, str) for value in row)
                        for row in item["csvRows"])):
                raise ValueError("csvRows must be an array of arrays of strings")
            if "slideCount" in item and (type(item["slideCount"]) is not int or item["slideCount"] < 0):
                raise ValueError("slideCount must be a non-negative integer")
            artifacts.append(ArtifactExpectation(**item))
        return cls(data.get("state"), data.get("assistantMessage"), data.get("errorCodes", []),
                   artifacts if "artifacts" in data else None, frozenset(data))


@dataclass
class Observation:
    """Hold the relevant fields returned by the executor."""
    state: object
    assistant_message: object
    paths: set
    error_codes: set

    @classmethod
    def from_json(cls, data):
        """Parse an executor response at the JSON boundary."""
        return cls(data.get("state"), data.get("assistantMessage"),
                   {item.get("path") for item in data.get("artifacts", [])},
                   {error.get("code") for error in data.get("errors", [])})

@dataclass
class Case:
    """Hold a parsed case and its executor input."""
    id: str | None
    mock: dict
    expected: Expectation
    source: dict = field(default_factory=dict)

    @classmethod
    def from_json(cls, data):
        """Validate a case at the JSON boundary."""
        if not isinstance(data, dict):
            raise ValueError("case must be an object")
        unknown = set(data) - {"id", "request", "mock", "expected", "model", "chatId", "timeoutSeconds", "stopAfterSeconds", "retry"}
        if unknown:
            raise ValueError(f"unknown case fields: {sorted(unknown)}")
        if not isinstance(data.get("mock"), dict):
            raise ValueError("mock must be an object")
        if not isinstance(data.get("expected"), dict):
            raise ValueError("expected must be an object")
        if not isinstance(data.get("model", {}), dict):
            raise ValueError("model must be an object")
        if "chatId" in data and (not isinstance(data["chatId"], str) or not data["chatId"]):
            raise ValueError("chatId must be a non-empty string")
        seconds(data.get("timeoutSeconds", 30), "timeoutSeconds")
        if "stopAfterSeconds" in data:
            seconds(data["stopAfterSeconds"], "stopAfterSeconds")
        retry = data.get("retry", {})
        if not isinstance(retry, dict) or set(retry) - {"seeds", "on"}:
            raise ValueError("retry supports seeds and on only")
        seeds = retry.get("seeds", [])
        if not isinstance(seeds, list) or any(type(seed) is not int for seed in seeds):
            raise ValueError("retry seeds must be explicit integers")
        initial = data.get("model", {}).get("seed", 0)
        if type(initial) is not int or len(set([initial] + seeds)) != len(seeds) + 1:
            raise ValueError("every retry must use an explicit different integer seed")
        outcomes = retry.get("on", ["timeout", "tool_error", "adapter_error", "failed"])
        if not isinstance(outcomes, list) or set(outcomes) - {"timeout", "tool_error", "adapter_error", "failed", "cancelled"}:
            raise ValueError("invalid retry outcomes")
        return cls(data.get("id"), data["mock"], Expectation.from_json(data["expected"]), data)


def safe_path(root, relative):
    """Reject paths that escape the artifact workspace."""
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or "\\" in relative or re.match(r"^[A-Za-z]:", relative):
        raise ValueError(f"invalid relative path: {relative!r}")
    return relative_path(root, relative)


def check(case, observed, workspace):
    """Compare an operation result and its files with expectations."""
    root = Path(workspace).resolve()
    expected = case.expected if isinstance(case, Case) else Expectation.from_json(case.get("expected", {}))
    actual = Observation.from_json(observed)
    if not expected.fields:
        return {"signal": "not_evaluated", "problems": ["no expectations specified"],
                "semanticEvaluation": "not_evaluated", "officeRender": "not_evaluated"}
    problems = []
    for key, value in (("state", actual.state), ("assistantMessage", actual.assistant_message)):
        if key in expected.fields and value != getattr(expected, key):
            problems.append(f"{key}: expected {getattr(expected, key)!r}, got {value!r}")
    for code in expected.errorCodes:
        if code not in actual.error_codes:
            problems.append(f"missing error code: {code}")
    if expected.artifacts == [] and actual.paths:
        problems.append(f"expected no artifacts, got {sorted(actual.paths)}")
    for spec in expected.artifacts or []:
        name = spec.path
        try:
            path = safe_path(root, name)
            if name not in actual.paths:
                raise ValueError("not reported in artifacts")
            raw = path.read_bytes()
            metadata = next((item for item in observed.get("artifacts", []) if item.get("path") == name), {})
            if "sha256" in metadata and metadata["sha256"] != hashlib.sha256(raw).hexdigest():
                problems.append(f"{name}: reported sha256 does not match artifact bytes")
            if "bytes" in metadata and metadata["bytes"] != len(raw):
                problems.append(f"{name}: reported size does not match artifact bytes")
            if len(raw) < max(1, spec.minBytes):
                raise ValueError(f"too small: {len(raw)} bytes")
            if spec.csvRows is not None:
                rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True))
                if rows != spec.csvRows:
                    problems.append(f"{name}: expected CSV rows {spec.csvRows!r}, got {rows!r}")
            if (spec.zipMembers or spec.slideCount is not None or spec.xmlContains):
                with ZipFile(path) as archive:
                    missing = set(spec.zipMembers) - set(archive.namelist())
                    if missing:
                        raise ValueError(f"missing package members: {sorted(missing)}")
                    if spec.slideCount is not None:
                        slides = [name for name in archive.namelist() if re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", name)]
                        if len(slides) != spec.slideCount:
                            problems.append(f"{name}: expected {spec.slideCount} slides, got {len(slides)}")
                    for member in spec.zipMembers:
                        if member.endswith(".xml"):
                            ElementTree.fromstring(archive.read(member))
                    for member, tokens in spec.xmlContains.items():
                        document = ElementTree.fromstring(archive.read(member))
                        paragraphs = [element for element in document.iter() if element.tag.rsplit("}", 1)[-1] == "p"]
                        content = "\n".join("".join(paragraph.itertext()) for paragraph in paragraphs) if paragraphs else "".join(document.itertext())
                        for token in tokens:
                            if token not in content:
                                problems.append(f"{name}: missing text {token!r} in {member}")
            for token in spec.contains:
                if token.encode("utf-8") not in raw:
                    problems.append(f"{name}: missing text {token!r}")
        except (OSError, ValueError, UnicodeError, csv.Error, BadZipFile, KeyError, ElementTree.ParseError) as exc:
            problems.append(f"{name}: {exc}")
    return {"signal": "fail" if problems else "pass", "problems": problems,
            "semanticEvaluation": "not_evaluated", "officeRender": "not_evaluated"}


async def execute_attempt(case, folder, adapter, seed, chat_id, control):
    raw = folder / "raw"
    workspace = raw / "artifacts"
    workspace.mkdir(parents=True)
    identity = {"chatId": chat_id, "taskId": str(uuid.uuid4()), "operationId": str(uuid.uuid4())}
    model = {**case.source.get("model", {}), "seed": seed}
    request = {"request": case.source.get("request"), "model": model,
               "identity": identity, "mock": copy.deepcopy(case.mock)}
    write_json(raw / "request.json", request)
    events = []
    started = time.monotonic()

    def emit(event):
        # Snapshot mutable producer data immediately; rejected foreign events remain evidence.
        event = json.loads(json.dumps(event, allow_nan=False))
        accepted = isinstance(event, dict) and all(event.get(k) == identity[k] for k in IDS)
        events.append({"sequence": len(events), "elapsedSeconds": time.monotonic() - started,
                       "accepted": accepted, "event": event})

    emit({**identity, "type": "started"})
    stop_event = control.register(identity)
    task = asyncio.create_task(adapter.execute(request, workspace, emit))
    stop_waiter = asyncio.create_task(stop_event.wait())
    timeout = case.source.get("timeoutSeconds", 30)
    stop = case.source.get("stopAfterSeconds")
    deadline = timeout if stop is None else min(timeout, stop)
    outcome = None
    envelope = None
    try:
        done, _ = await asyncio.wait({task, stop_waiter}, timeout=deadline,
                                     return_when=asyncio.FIRST_COMPLETED)
        if task not in done:
            scheduled_stop = stop is not None and stop < timeout
            if scheduled_stop and stop_waiter not in done:
                control.stop(**identity)
            outcome = "cancelled" if stop_waiter in done or scheduled_stop else "timeout"
            emit({**identity, "type": "stop_requested" if outcome == "cancelled" else "timeout"})
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                emit({**identity, "type": "cleanup_error", "error": str(exc)})
            code = "USER_STOP" if outcome == "cancelled" else "TIMEOUT"
            envelope = {"operationResult": operation_result(identity,
                        "cancelled" if outcome == "cancelled" else "failed",
                        errors=[{"code": code, "stage": "lifecycle"}]),
                        "assistantMessage": False, "response": None}
        else:
            envelope = task.result()
            write_json(raw / "adapter-response.json", envelope)
            if not isinstance(envelope, dict):
                raise ValueError("adapter envelope must be an object")
            if envelope.get("availability") == "not_evaluated":
                outcome = "unavailable"
            else:
                if type(envelope.get("assistantMessage")) is not bool or "response" not in envelope:
                    raise ValueError("adapter envelope requires assistantMessage boolean and exact response")
                result = validate_result(envelope["operationResult"], identity)
                outcome = ("tool_error" if result["state"] == "failed" and result["errors"]
                           else result["state"])
    except Exception as exc:
        outcome = "adapter_error"
        retained = (exc.envelope if isinstance(exc, AdapterExecutionError)
                    else envelope if isinstance(envelope, dict) else {})
        error = exc.error if isinstance(exc, AdapterExecutionError) else exc
        diagnostic = {"type": type(error).__name__, "message": str(error)}
        write_json(raw / "adapter-error.json", diagnostic)
        envelope = {**retained, "operationResult": operation_result(identity, "failed", errors=[
            {"code": "ADAPTER_ERROR", "stage": "adapter"}]),
            "assistantMessage": retained.get("assistantMessage", False),
            "response": retained.get("response"), "adapterError": diagnostic}
    finally:
        control.unregister(identity)
        stop_waiter.cancel()
        try:
            await stop_waiter
        except asyncio.CancelledError:
            pass
        if not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
    emit({**identity, "type": "finished", "outcome": outcome})
    write_json(raw / "events.json", events)
    write_json(raw / "response.json", envelope)
    observed = {**envelope.get("operationResult", {}),
                "assistantMessage": envelope.get("assistantMessage", False)}
    write_json(raw / "observed.json", observed)
    write_json(raw / "lifecycle.json", {**identity, "outcome": outcome, "seed": seed,
                                       "adapter": adapter.name})
    return outcome


def evaluate(run_dir, expectations=None):
    """Create a fresh evaluation snapshot; reject tampered raw before reading it."""
    root = Path(run_dir).resolve()
    verify_raw(root)
    override = None
    if expectations is not None:
        override = json.loads(Path(expectations).read_text(encoding="utf-8"))
        if not isinstance(override, list) or len(override) != len(list(root.glob("case-*"))):
            raise ValueError("reevaluation needs one case per original case in original order")
    folder = new_evaluation(root)
    results = []
    for index, case_dir in enumerate(sorted(root.glob("case-*"))):
        source = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
        invalid = case_dir / "invalid.json"
        if invalid.exists():
            write_json(folder / (case_dir.name + ".json"), source)
            results.append(json.loads(invalid.read_text(encoding="utf-8")))
            continue
        if override is not None:
            source = {**source, "expected": override[index]["expected"]}
        write_json(folder / (case_dir.name + ".json"), source)
        for attempt_index, attempt in enumerate(sorted(case_dir.glob("attempt-*")), 1):
            raw = attempt / "raw"
            observed = json.loads((raw / "observed.json").read_text(encoding="utf-8"))
            lifecycle = json.loads((raw / "lifecycle.json").read_text(encoding="utf-8"))
            try:
                checked = check(Case.from_json(source), observed, raw / "artifacts")
            except (ValueError, TypeError, KeyError) as exc:
                checked = {"signal": "fail", "problems": [str(exc)]}
            if lifecycle["outcome"] == "unavailable":
                checked = {"signal": "not_evaluated", "problems": ["authorized adapter unavailable"]}
            if lifecycle["outcome"] == "adapter_error":
                checked["signal"] = "fail"
                checked["problems"].append("adapter execution or JSON contract failed")
            results.append({"id": source.get("id"), "attempt": attempt_index,
                            "rawPath": raw.relative_to(root).as_posix(), **checked,
                            **lifecycle, "semanticEvaluation": "not_evaluated", "officeRender": "not_evaluated"})
    empty = root / "invalid.json"
    if empty.exists():
        results.append(json.loads(empty.read_text(encoding="utf-8")))
    report(folder, results)
    return folder, results


async def run_async(cases_path, output, adapter=None, control=None):
    adapter = adapter or MockAdapter()
    control = control or StopController()
    cases = json.loads(Path(cases_path).read_text(encoding="utf-8"))
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="run-", dir=output))
    write_json(root / "input.json", cases)
    failure = lambda message, id=None: {"id": id, "signal": "fail", "problems": [message],
        "semanticEvaluation": "not_evaluated", "officeRender": "not_evaluated"}
    if not isinstance(cases, list) or not cases:
        write_json(root / "invalid.json", failure("cases must be a non-empty JSON array"))
        cases = []
    # Each chat is sequential, different chats run concurrently. No shared task state.
    chats = {}
    for index, source in enumerate(cases, 1):
        folder = root / f"case-{index:03d}"
        folder.mkdir()
        write_json(folder / "case.json", source)
        try:
            parsed = Case.from_json(source)
            chat_id = source.get("chatId", f"chat-{index:03d}")
            chats.setdefault(chat_id, []).append((parsed, folder))
        except (ValueError, TypeError, KeyError) as exc:
            write_json(folder / "invalid.json", failure(str(exc), source.get("id") if isinstance(source, dict) else None))

    async def run_chat(chat_id, entries):
        for case, folder in entries:
            seeds = [case.source.get("model", {}).get("seed", 0)] + case.source.get("retry", {}).get("seeds", [])
            retry_on = case.source.get("retry", {}).get("on", ["timeout", "tool_error", "adapter_error", "failed"])
            for index, seed in enumerate(seeds, 1):
                outcome = await execute_attempt(case, folder / f"attempt-{index:03d}", adapter, seed, chat_id, control)
                if outcome in {"succeeded", "partial", "cancelled"} or outcome not in retry_on:
                    break

    await asyncio.gather(*(run_chat(chat_id, entries) for chat_id, entries in chats.items()))
    seal_raw(root)
    _, results = evaluate(root)
    # Read-only compatibility views for day-one consumers; authoritative input is raw/.
    for folder in root.glob("case-*"):
        first = folder / "attempt-001" / "raw"
        if first.exists():
            import shutil
            shutil.copytree(first / "artifacts", folder / "artifacts")
            write_json(folder / "observed.json", json.loads((first / "observed.json").read_text(encoding="utf-8")))
        matching = [r for r in results if r.get("rawPath", "").startswith(folder.name + "/")]
        write_json(folder / "check.json", matching or json.loads((folder / "invalid.json").read_text(encoding="utf-8")))
    write_json(root / "summary.json", results)
    bundle(root)
    return root, results


def run(cases_path, output, adapter=None):
    return asyncio.run(run_async(cases_path, output, adapter))


def main():
    """Parse command-line arguments and report case results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", default="replay/cases.json")
    parser.add_argument("--output", default="evidence/runs")
    parser.add_argument("--adapter", choices=["mock", "r8"], default="mock")
    parser.add_argument("--reevaluate", metavar="RUN_DIRECTORY")
    parser.add_argument("--expectations", help="replacement cases JSON for reevaluation only")
    args = parser.parse_args()
    if args.reevaluate:
        path, results = evaluate(args.reevaluate, args.expectations)
    else:
        if args.expectations:
            parser.error("--expectations requires --reevaluate")
        path, results = run(args.cases, args.output,
                            UnavailableAdapter() if args.adapter == "r8" else MockAdapter())
    for result in results:
        print(f"{result['id']}: {result['signal']}")
        for problem in result["problems"]:
            print(f"  {problem}")
    print(f"Evidence: {path}")
    return int(any(result["signal"] == "fail" for result in results))


if __name__ == "__main__":
    sys.exit(main())
