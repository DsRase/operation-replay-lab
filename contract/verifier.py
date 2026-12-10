import csv
import errno
import hashlib
import io
import json
import os
import stat
from pathlib import Path

from contract.merge import fold

_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def verify_attempts(operation, workspace, attempts, allowed_tools):
    events = []
    for index, attempt in enumerate(attempts):
        event = _verified_event(workspace, attempt, allowed_tools)
        event["eventId"] = attempt.get("eventId") or f"verify-{index}-{event['attemptId']}"
        event["sequence"] = attempt["sequence"] if type(attempt.get("sequence")) is int else index
        event["generation"] = attempt["generation"] if type(attempt.get("generation")) is int else 0
        events.append(event)
    return fold(operation, events)


def inspect(workspace, relative_path, requirements, before_read=None, attempt_id=None, generation=None):
    checks = []
    try:
        normalized, location = _locate(workspace, relative_path)
    except _Rejected as rejected:
        checks.append({"name": rejected.check, "status": "failed"})
        return {"ok": False, "proof": None, "checks": checks, "errorCode": rejected.code, "path": None}

    if not location.exists():
        checks.append({"name": "exists", "status": "failed"})
        return {"ok": False, "proof": None, "checks": checks, "errorCode": "NOT_FOUND", "path": normalized}

    if before_read is not None:
        before_read(location)

    try:
        raw = _read_handle(location)
    except _Rejected as rejected:
        checks.append({"name": rejected.check, "status": "failed"})
        return {
            "ok": False,
            "proof": None,
            "checks": checks,
            "errorCode": rejected.code,
            "path": normalized,
        }

    checks.append({"name": "exists", "status": "passed"})
    if len(raw) <= 0:
        checks.append({"name": "bytes", "status": "failed"})
        return {"ok": False, "proof": None, "checks": checks, "errorCode": "EMPTY", "path": normalized}
    checks.append({"name": "bytes", "status": "passed"})

    content_ok, content_checks = _content(raw, requirements)
    checks.extend(content_checks)
    if not content_ok:
        return {"ok": False, "proof": None, "checks": checks, "errorCode": "CONTENT", "path": normalized}

    digest = hashlib.sha256(raw).hexdigest()
    checks.append({"name": "sha256", "status": "passed"})
    proof = {"path": normalized, "sha256": digest, "bytes": len(raw), "checks": checks}
    if isinstance(attempt_id, str) and attempt_id:
        proof["attemptId"] = attempt_id
    if type(generation) is int:
        proof["generation"] = generation
    return {
        "ok": True,
        "proof": proof,
        "checks": checks,
        "errorCode": None,
        "path": normalized,
    }


def _verified_event(workspace, attempt, allowed_tools):
    event = {
        "attemptId": attempt["attemptId"],
        "tool": attempt["tool"],
        "state": attempt["state"],
        "operationId": attempt["operationId"],
        "chatId": attempt["chatId"],
        "taskId": attempt["taskId"],
    }
    if attempt.get("targetPath"):
        event["targetPath"] = attempt["targetPath"]
    if attempt.get("errorCode"):
        event["errorCode"] = attempt["errorCode"]
    if attempt["state"] in ("failed", "cancelled", "running"):
        return event
    if attempt["tool"] not in allowed_tools:
        event["state"] = "failed"
        event["errorCode"] = "UNKNOWN_ADAPTER"
        return event
    generation = attempt["generation"] if type(attempt.get("generation")) is int else 0
    report = inspect(
        workspace,
        attempt.get("targetPath", ""),
        attempt.get("requirements") or {},
        before_read=attempt.get("before_read"),
        attempt_id=attempt["attemptId"],
        generation=generation,
    )
    if report["path"]:
        event["targetPath"] = report["path"]
    if not report["ok"]:
        event["state"] = "failed"
        event["errorCode"] = report["errorCode"]
        return event
    event["state"] = "succeeded"
    event["proof"] = report["proof"]
    return event


def _read_handle(path):
    if _is_reparse(path):
        raise _Rejected("SYMLINK", "symlink")
    flags = os.O_RDONLY
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(str(path), flags)
    except FileNotFoundError as error:
        raise _Rejected("GONE", "exists") from error
    except OSError as error:
        if error.errno in (getattr(errno, "ELOOP", -1), getattr(errno, "EMLINK", -1)):
            raise _Rejected("SYMLINK", "symlink") from error
        raise _Rejected("GONE", "exists") from error
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise _Rejected("SYMLINK", "symlink")
        attributes = getattr(info, "st_file_attributes", 0)
        if attributes & _REPARSE:
            raise _Rejected("SYMLINK", "symlink")
        if _is_reparse(path):
            raise _Rejected("SYMLINK", "symlink")
        try:
            path_info = path.lstat()
        except OSError as error:
            raise _Rejected("GONE", "exists") from error
        if getattr(info, "st_ino", 0) and getattr(path_info, "st_ino", 0):
            if (info.st_ino, info.st_dev) != (path_info.st_ino, path_info.st_dev):
                raise _Rejected("GONE", "exists")
        chunks = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _locate(workspace, relative_path):
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise _Rejected("OUTSIDE_WORKSPACE", "boundary")
    raw = Path(relative_path)
    if raw.is_absolute() or raw.drive:
        raise _Rejected("OUTSIDE_WORKSPACE", "boundary")
    root = Path(workspace).resolve()
    current = root
    parts = []
    for part in raw.parts:
        if part in ("", "."):
            continue
        if part == "..":
            if not parts:
                raise _Rejected("OUTSIDE_WORKSPACE", "boundary")
            parts.pop()
            current = current.parent
            continue
        parts.append(part)
        current = current / part
        if _is_reparse(current):
            raise _Rejected("SYMLINK", "symlink")
        try:
            current.relative_to(root)
        except ValueError:
            raise _Rejected("OUTSIDE_WORKSPACE", "boundary") from None
    try:
        current.relative_to(root)
    except ValueError:
        raise _Rejected("OUTSIDE_WORKSPACE", "boundary") from None
    return "/".join(parts), current


def _is_reparse(path):
    try:
        info = path.lstat()
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & _REPARSE)


def _content(raw, requirements):
    kind = requirements.get("kind")
    if kind == "csv":
        return _csv(raw, requirements.get("fields") or [])
    if kind == "json":
        return _json(raw, requirements.get("fields") or [])
    if kind == "txt":
        return _txt(raw, requirements.get("contains") or [])
    return False, [{"name": "kind", "status": "failed"}]


def _csv(raw, fields):
    try:
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8"))))
    except UnicodeError:
        return False, [{"name": "csv", "status": "failed"}]
    if len(rows) < 2 or not _in_order(rows[0], fields):
        return False, [{"name": "csv", "status": "failed"}]
    return True, [{"name": "csv", "status": "passed"}]


def _json(raw, fields):
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return False, [{"name": "json", "status": "failed"}]
    if not isinstance(value, dict) or any(field not in value for field in fields):
        return False, [{"name": "json", "status": "failed"}]
    return True, [{"name": "json", "status": "passed"}]


def _txt(raw, tokens):
    try:
        text = raw.decode("utf-8")
    except UnicodeError:
        return False, [{"name": "txt", "status": "failed"}]
    cursor = 0
    for token in tokens:
        found = text.find(token, cursor)
        if found < 0:
            return False, [{"name": "txt", "status": "failed"}]
        cursor = found + len(token)
    return True, [{"name": "txt", "status": "passed"}]


def _in_order(header, fields):
    start = 0
    for field in fields:
        if field not in header[start:]:
            return False
        start = header.index(field, start) + 1
    return True


class _Rejected(Exception):
    def __init__(self, code, check):
        self.code = code
        self.check = check
