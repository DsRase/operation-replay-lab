"""Run declarative cases against the supplied local mock."""
import argparse
import csv
import json
import io
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from mock_api import execute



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

    @classmethod
    def from_json(cls, data):
        """Validate a case at the JSON boundary."""
        if not isinstance(data, dict):
            raise ValueError("case must be an object")
        unknown = set(data) - {"id", "request", "mock", "expected"}
        if unknown:
            raise ValueError(f"unknown case fields: {sorted(unknown)}")
        if not isinstance(data.get("mock"), dict):
            raise ValueError("mock must be an object")
        if not isinstance(data.get("expected"), dict):
            raise ValueError("expected must be an object")
        return cls(data.get("id"), data["mock"], Expectation.from_json(data["expected"]))


def safe_path(root, relative):
    """Reject paths that escape the artifact workspace."""
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or "\\" in relative or re.match(r"^[A-Za-z]:", relative):
        raise ValueError(f"invalid relative path: {relative!r}")
    path = (root / relative).resolve()
    if path == root or not path.is_relative_to(root):
        raise ValueError(f"path outside workspace: {relative}")
    return path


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
            if len(raw) < spec.minBytes:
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


def write_json(path, data):
    """Save data as readable JSON."""
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(cases_path, output):
    """Execute cases and save a separate evidence directory."""
    cases = json.loads(Path(cases_path).read_text(encoding="utf-8"))
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=output))
    results = []
    if not isinstance(cases, list) or not cases:
        results.append({"id": None, "signal": "fail", "problems": ["cases must be a non-empty JSON array"],
                        "semanticEvaluation": "not_evaluated", "officeRender": "not_evaluated"})
        cases = []
    for index, case in enumerate(cases, 1):
        case_dir = run_dir / f"case-{index:03d}"
        workspace = case_dir / "artifacts"
        workspace.mkdir(parents=True)
        write_json(case_dir / "case.json", case)
        try:
            parsed = Case.from_json(case)
            for artifact in parsed.mock.get("artifacts", []):
                safe_path(workspace.resolve(), artifact["path"])
            observed = execute(case, workspace)
            write_json(case_dir / "observed.json", observed)
            result = check(parsed, observed, workspace)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            result = {"signal": "fail", "problems": [f"runner/mock error: {exc}"],
                      "semanticEvaluation": "not_evaluated", "officeRender": "not_evaluated"}
        write_json(case_dir / "check.json", result)
        results.append({"id": case.get("id") if isinstance(case, dict) else None, **result})
    write_json(run_dir / "summary.json", results)
    return run_dir, results


def main():
    """Parse command-line arguments and report case results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", default="replay/cases.json")
    parser.add_argument("--output", default="evidence/runs")
    args = parser.parse_args()
    path, results = run(args.cases, args.output)
    for result in results:
        print(f"{result['id']}: {result['signal']}")
        for problem in result["problems"]:
            print(f"  {problem}")
    print(f"Evidence: {path}")
    return int(any(result["signal"] != "pass" for result in results))


if __name__ == "__main__":
    sys.exit(main())
