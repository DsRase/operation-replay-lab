def fold(operation, events):
    attempts = []
    errors = []
    objects = {}
    cancelled = False

    for event in events:
        if not _same_operation(operation, event):
            continue
        attempts.append(_attempt(event))
        if event.get("errorCode"):
            errors.append({"code": event["errorCode"], "stage": "write"})
        if event.get("state") == "cancelled":
            cancelled = True
            continue
        path = event.get("targetPath")
        if path is None:
            continue
        slot = objects.setdefault(path, {"proven": False, "artifact": None})
        if _proof_ok(event.get("proof")):
            proof = event["proof"]
            slot["proven"] = True
            slot["artifact"] = {
                "path": proof["path"],
                "sha256": proof["sha256"],
                "bytes": proof["bytes"],
            }
        elif event.get("state") in ("failed", "succeeded"):
            slot["rejected"] = True

    proven = [slot for slot in objects.values() if slot["proven"]]
    rejected = [slot for slot in objects.values() if not slot["proven"]]
    artifacts = [slot["artifact"] for slot in proven]
    checks = []
    for slot in proven:
        checks.append({"name": slot["artifact"]["path"], "status": "passed"})
    for path, slot in objects.items():
        if not slot["proven"]:
            checks.append({"name": path, "status": "failed"})

    if not attempts:
        state, mechanical = "running", "not_evaluated"
        checks = []
    elif cancelled and not objects:
        state, mechanical = "cancelled", "not_evaluated"
        checks = []
    elif proven and not rejected:
        state, mechanical = "succeeded", "passed"
    elif proven and rejected:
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


def _proof_ok(proof):
    if not isinstance(proof, dict):
        return False
    if not isinstance(proof.get("bytes"), int) or proof["bytes"] <= 0:
        return False
    return all(item.get("status") == "passed" for item in proof.get("checks", []))