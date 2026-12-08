import re

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def fold(operation, events):
    attempts = []
    errors = []
    objects = {}
    seen = set()
    cancelled = False

    for event in events:
        if cancelled or not _same_operation(operation, event) or not _well_formed(event):
            continue
        if event["attemptId"] in seen:
            continue
        seen.add(event["attemptId"])
        attempts.append(_attempt(event))
        if event.get("errorCode"):
            errors.append({"code": event["errorCode"], "stage": "write"})
        if event.get("state") == "cancelled":
            cancelled = True
            continue
        path = event.get("targetPath")
        if not path:
            continue
        slot = objects.setdefault(path, {"proven": False, "artifact": None})
        if _proof_ok(event.get("proof"), path):
            proof = event["proof"]
            slot["proven"] = True
            slot["artifact"] = {
                "path": path,
                "sha256": proof["sha256"],
                "bytes": proof["bytes"],
            }
        elif event.get("state") in ("failed", "succeeded"):
            slot["rejected"] = True

    attempts.sort(key=lambda item: item["attemptId"])
    errors.sort(key=lambda item: (item["code"], item["stage"]))
    artifacts = [
        objects[path]["artifact"]
        for path in sorted(objects)
        if objects[path]["proven"]
    ]
    checks = [
        {"name": path, "status": "passed" if objects[path]["proven"] else "failed"}
        for path in sorted(objects)
    ]
    proven = [path for path in objects if objects[path]["proven"]]
    missing = [path for path in objects if not objects[path]["proven"]]

    if cancelled:
        state, mechanical = "cancelled", "not_evaluated"
        artifacts = []
        checks = []
    elif not attempts:
        state, mechanical = "running", "not_evaluated"
        checks = []
    elif proven and not missing:
        state, mechanical = "succeeded", "passed"
    elif proven and missing:
        state, mechanical = "partial", "failed"
    else:
        state, mechanical = "failed", "failed"

    return {
        "operationId": operation["operationId"],
        "chatId": operation["chatId"],
        "taskId": operation["taskId"],
        "state": state,
        "attempts": attempts,
        "artifacts": artifacts,
        "errors": errors,
        "mechanicalVerification": {"status": mechanical, "checks": checks},
        "semanticStatus": "not_evaluated",
    }


def _same_operation(operation, event):
    return (
        event.get("operationId") == operation["operationId"]
        and event.get("chatId") == operation["chatId"]
        and event.get("taskId") == operation["taskId"]
    )


def _well_formed(event):
    return all(
        isinstance(event.get(key), str) and event[key]
        for key in ("attemptId", "tool", "state")
    )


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


def _proof_ok(proof, target):
    if not isinstance(proof, dict) or proof.get("path") != target:
        return False
    if not isinstance(proof.get("bytes"), int) or proof["bytes"] <= 0:
        return False
    if _SHA256.fullmatch(proof.get("sha256") or "") is None:
        return False
    checks = proof.get("checks")
    if not isinstance(checks, list) or not checks:
        return False
    return all(isinstance(item, dict) and item.get("status") == "passed" for item in checks)
