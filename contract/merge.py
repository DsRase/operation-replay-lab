import re

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ATTEMPT_STATES = {"running", "succeeded", "failed", "cancelled"}


def fold(operation, events):
    attempts = {}
    generations = {}
    errors = []
    objects = {}
    seen_ids = set()
    cancelled = False
    diagnostic = False

    ordered = sorted(enumerate(events), key=lambda item: _sort_key(item[1], item[0]))
    for _, event in ordered:
        if cancelled or not _same_operation(operation, event):
            continue
        problem = _problem(event)
        if problem:
            diagnostic = True
            errors.append({"code": problem, "stage": "validate"})
            continue
        event_id = event["eventId"]
        if event_id in seen_ids:
            continue
        seen_ids.add(event_id)
        current = attempts.get(event["attemptId"])
        if current is not None:
            if generations[event["attemptId"]] != event["generation"]:
                diagnostic = True
                errors.append({"code": "CONFLICTING_ATTEMPT", "stage": "validate"})
                continue
            if not _compatible(current, event):
                diagnostic = True
                errors.append({"code": "CONFLICTING_ATTEMPT", "stage": "validate"})
                continue
        if current is None:
            attempts[event["attemptId"]] = _attempt(event)
            generations[event["attemptId"]] = event["generation"]
        else:
            current["state"] = event["state"]
            if event.get("targetPath"):
                current["targetPath"] = event["targetPath"]
            if event.get("errorCode"):
                current["errorCode"] = event["errorCode"]
        if event.get("errorCode"):
            errors.append({"code": event["errorCode"], "stage": "write"})
        if event["state"] == "cancelled":
            cancelled = True
            objects.clear()
            continue
        _apply_path(event, objects)

    attempt_list = sorted(attempts.values(), key=lambda item: item["attemptId"])
    errors.sort(key=lambda item: (item["code"], item["stage"]))
    artifacts = [
        objects[path]["artifact"]
        for path in sorted(objects)
        if objects[path]["status"] == "proven"
    ]
    checks = [
        {
            "name": path,
            "status": "passed" if objects[path]["status"] == "proven" else "failed",
        }
        for path in sorted(objects)
        if objects[path]["status"] != "open"
    ]
    proven = [path for path in objects if objects[path]["status"] == "proven"]
    failed = [path for path in objects if objects[path]["status"] == "failed"]
    open_paths = [path for path in objects if objects[path]["status"] == "open"]

    if cancelled:
        state, mechanical = "cancelled", "not_evaluated"
        artifacts = []
        checks = []
    elif diagnostic:
        state, mechanical = "failed", "failed"
    elif not attempt_list:
        state, mechanical = "running", "not_evaluated"
        checks = []
    elif proven and not failed and not open_paths:
        state, mechanical = "succeeded", "passed"
    elif proven and failed:
        state, mechanical = "partial", "failed"
    elif failed:
        state, mechanical = "failed", "failed"
    else:
        state, mechanical = "running", "not_evaluated"
        checks = []

    return {
        "operationId": operation["operationId"],
        "chatId": operation["chatId"],
        "taskId": operation["taskId"],
        "state": state,
        "attempts": attempt_list,
        "artifacts": artifacts,
        "errors": errors,
        "mechanicalVerification": {"status": mechanical, "checks": checks},
        "semanticStatus": "not_evaluated",
    }


def _sort_key(event, index):
    sequence = event.get("sequence")
    if type(sequence) is int:
        return (0, sequence, str(event.get("eventId") or ""), index)
    return (1, index, "", index)


def _same_operation(operation, event):
    return (
        event.get("operationId") == operation["operationId"]
        and event.get("chatId") == operation["chatId"]
        and event.get("taskId") == operation["taskId"]
    )


def _problem(event):
    event_id = event.get("eventId")
    if not isinstance(event_id, str) or not event_id:
        return "MALFORMED_EVENT"
    if type(event.get("sequence")) is not int:
        return "MALFORMED_EVENT"
    if type(event.get("generation")) is not int:
        return "MALFORMED_EVENT"
    for key in ("attemptId", "tool", "state"):
        value = event.get(key)
        if not isinstance(value, str) or not value:
            return "MALFORMED_EVENT"
    if "targetPath" in event and not isinstance(event["targetPath"], str):
        return "MALFORMED_EVENT"
    if event["state"] not in _ATTEMPT_STATES:
        return "INVALID_STATE"
    return None


def _compatible(previous, event):
    if previous["state"] != "running":
        return False
    if event["state"] not in ("succeeded", "failed", "cancelled"):
        return False
    if previous["tool"] != event["tool"]:
        return False
    old_path = previous.get("targetPath")
    new_path = event.get("targetPath")
    return not old_path or not new_path or old_path == new_path


def _attempt(event):
    attempt = {
        "attemptId": event["attemptId"],
        "tool": event["tool"],
        "state": event["state"],
    }
    if event.get("targetPath"):
        attempt["targetPath"] = event["targetPath"]
    if event.get("errorCode"):
        attempt["errorCode"] = event["errorCode"]
    return attempt


def _apply_path(event, objects):
    path = event.get("targetPath")
    if not isinstance(path, str) or not path:
        return
    slot = objects.setdefault(path, {"status": "open", "artifact": None})
    if _proof_ok(event.get("proof"), path, event):
        proof = event["proof"]
        slot["status"] = "proven"
        slot["artifact"] = {
            "path": path,
            "sha256": proof["sha256"],
            "bytes": proof["bytes"],
        }
        return
    if event["state"] in ("failed", "succeeded") and slot["status"] != "proven":
        slot["status"] = "failed"
        slot["artifact"] = None


def _proof_ok(proof, target, event):
    if not isinstance(proof, dict) or proof.get("path") != target:
        return False
    if proof.get("attemptId") != event.get("attemptId"):
        return False
    if proof.get("generation") != event.get("generation"):
        return False
    if type(proof.get("bytes")) is not int or proof["bytes"] <= 0:
        return False
    if _SHA256.fullmatch(proof.get("sha256") or "") is None:
        return False
    checks = proof.get("checks")
    if not isinstance(checks, list) or not checks:
        return False
    return all(isinstance(item, dict) and item.get("status") == "passed" for item in checks)
