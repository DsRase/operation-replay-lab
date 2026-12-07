from pathlib import Path
from zipfile import BadZipFile, ZipFile


def mechanical_signal(case, observed, workspace=None):
    expected = case.get("expected", {})
    problems = []
    for key in ("state", "assistantMessage"):
        if key in expected and observed.get(key) != expected[key]:
            problems.append(key)
    errors = {item.get("code") for item in observed.get("errors", [])}
    if not set(expected.get("errorCodes", [])) <= errors:
        problems.append("errorCodes")
    root = Path(workspace).resolve() if workspace else None
    observed_paths = {item.get("path") for item in observed.get("artifacts", [])}
    for spec in expected.get("artifacts", []):
        relative = spec["path"]
        if relative not in observed_paths or root is None:
            problems.append("artifact:" + relative)
            continue
        path = (root / relative).resolve()
        try:
            path.relative_to(root)
            raw = path.read_bytes()
        except (OSError, ValueError):
            problems.append("artifact:" + relative)
            continue
        if len(raw) < spec.get("minBytes", 1):
            problems.append("bytes:" + relative)
        searchable = raw
        if spec.get("zipMembers"):
            try:
                with ZipFile(path) as archive:
                    if not set(spec["zipMembers"]) <= set(archive.namelist()):
                        problems.append("members:" + relative)
                    searchable = b"\n".join(archive.read(name) for name in archive.namelist())
            except BadZipFile:
                problems.append("zip:" + relative)
        for token in spec.get("contains", []):
            if token.encode() not in searchable:
                problems.append("content:" + relative + ":" + token)
    return {"signal": "pass" if not problems else "fail", "problems": problems,
            "semanticEvaluation": expected.get("semanticStatus", "not_evaluated")}

