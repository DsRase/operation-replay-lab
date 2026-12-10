"""Append-only evidence snapshots, integrity manifests and escaped static reports."""
import hashlib
import html
import json
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def write_json(path, data):
    path = Path(path)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inventory(root, paths):
    result = {}
    for path in sorted(paths):
        if path.is_symlink():
            raise ValueError("symlink in evidence")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = {"bytes": path.stat().st_size, "sha256": file_hash(path)}
    return result


def raw_files(root):
    return [p for p in root.rglob("*") if "raw" in p.relative_to(root).parts or
            (p.name in {"input.json", "case.json", "invalid.json"} and
             "evaluations" not in p.relative_to(root).parts)]


def seal_raw(root):
    files = raw_files(root)
    write_json(root / "raw-manifest.json", inventory(root, files))
    for path in files:
        if path.is_file():
            path.chmod(0o444)


def verify_raw(root):
    expected = json.loads((root / "raw-manifest.json").read_text(encoding="utf-8"))
    if inventory(root, raw_files(root)) != expected:
        raise ValueError("raw evidence integrity mismatch (changed, missing or extra files)")


def report(folder, results):
    write_json(folder / "summary.json", results)
    lines = ["# Replay evidence", "", "Mechanical signals only; no overall quality score.",
             "Semantic evaluation, Office render and unavailable r8: not_evaluated.", ""]
    sections = []
    for item in results:
        label = f"{item.get('id')} / attempt {item.get('attempt', 1)}"
        details = [f"Mechanical: {item['signal']}",
                   f"Lifecycle: {item.get('outcome', 'invalid_case')}",
                   f"Seed: {item.get('seed')}", "Semantic: not_evaluated", "Office render: not_evaluated"]
        details += item.get("problems", [])
        if item.get("rawPath"):
            details.append("Raw evidence: " + item["rawPath"])
        # Model text is never interpreted as HTML or Markdown.
        lines += ["## " + html.escape(label.replace("\n", " ")), "", "```text", *[
            str(d).replace("```", "'''" ) for d in details], "```", ""]
        sections.append("<section><h2>" + html.escape(label) + "</h2><pre>" +
                        html.escape("\n".join(details)) + "</pre></section>")
    with (folder / "report.md").open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))
    with (folder / "report.html").open("x", encoding="utf-8") as stream:
        stream.write('<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
                     'content="default-src \'none\'; style-src \'unsafe-inline\'">'
                     '<title>Replay evidence</title><style>body{font:16px sans-serif;max-width:70rem;'
                     'margin:2rem auto}pre{white-space:pre-wrap}section{border-top:1px solid #888}</style>'
                     '<h1>Replay evidence</h1><p>Mechanical signals only. No overall quality score. '
                     'Semantic / Office render / unavailable r8: not_evaluated.</p>' + "".join(sections))


def bundle(root):
    # Called once after initial evaluation. Later reevaluations are independent snapshots.
    files = [p for p in root.rglob("*") if p.is_file()]
    write_json(root / "manifest.json", inventory(root, files))
    with ZipFile(root / "evidence.zip", "x", ZIP_DEFLATED) as archive:
        for path in sorted(files + [root / "manifest.json"]):
            archive.write(path, path.relative_to(root).as_posix())
    with (root / "evidence.zip.sha256").open("x", encoding="ascii") as stream:
        stream.write(file_hash(root / "evidence.zip") + "  evidence.zip\n")


def new_evaluation(root):
    parent = root / "evaluations"
    parent.mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="eval-", dir=parent))
