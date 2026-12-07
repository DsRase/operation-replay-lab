from pathlib import Path

from fixtures import fixture


def execute(case, workspace):
    root = Path(workspace).resolve()
    root.mkdir(parents=True, exist_ok=True)
    mock = case["mock"]
    artifacts = []
    for spec in mock.get("artifacts", []):
        target = (root / spec["path"]).resolve()
        target.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(fixture(spec["fixture"]))
        artifacts.append({"path": spec["path"]})
    return {
        "state": mock["state"],
        "assistantMessage": bool(mock.get("assistantMessage")),
        "artifacts": artifacts,
        "errors": list(mock.get("errors", [])),
    }
