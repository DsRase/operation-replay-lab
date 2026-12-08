"""Save the positive and deliberately damaged CSV checks for inspection."""
import tempfile
from pathlib import Path
from runpy import run_path

runner = run_path("replay/runner.py")
check, write_json = runner["check"], runner["write_json"]

root = Path("replay")
output = Path("evidence/corruption")
output.mkdir(parents=True, exist_ok=True)
run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=output))
case = {"expected": {"artifacts": [{"path": "result.csv", "csvRows": [["product", "price"], ["apple", "100"]]}]}}
observed = {"artifacts": [{"path": "result.csv"}]}
write_json(run_dir / "case.json", case)
write_json(run_dir / "observed.json", observed)
for name in ("correct", "corrupted"):
    folder = run_dir / name
    folder.mkdir()
    (folder / "result.csv").write_bytes((root / "fixtures" / f"{name}.csv").read_bytes())
    result = check(case, observed, folder)
    write_json(folder / "check.json", result)
    print(name, result["signal"], *result["problems"])
print("Evidence:", run_dir)
