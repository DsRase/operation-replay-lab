"""Сборка handoff после отдельной проверки. Не запускает приложение или тесты."""
import argparse
import datetime as dt
import difflib
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
START = "6242626"
USER_BASELINE = "efe22e0e669b51c31ab2f666bc98a4cbbbc99fe7"
ORIGINAL_BASELINE = "32a4244"
MARIA = "0370d0730715d4787ebfd5793adeff07ae6c0923"
PACK_SHA = "d807859398e687da2c39b9c9dfa3e3d0bca89dead2acbfff6e2d388dc690edf3"
DOCS = [
    "00_START_HERE_RU.md", "01_PROBLEM_AND_BASELINE_RU.md", "02_ARCHITECTURE_RU.md",
    "03_BUILD_AND_RUN_RU.md", "04_TEST_PLAN_RU.md", "05_RESULTS_RU.md",
    "06_SECURITY_AND_PRIVACY_RU.md", "07_LIMITATIONS_RU.md",
    "CASE_SCHEMA.md", "ADAPTER_CONTRACT.md", "LIMITATIONS.md", "THIRD_PARTY.md",
    "REPORT_RU.md", "README.md",
]
ROOT_SOURCE = ["run_replay.py", "demo_corruption.py", "replay.py", "fixtures.py",
               "mock_api.py", "operation_result.py", "test_operation_result.py",
               "cases.json", "PACK.json"]
EXCLUDE = {".git", ".venv", "venv", "node_modules", "__pycache__", ".cache",
           ".pytest_cache", ".mypy_cache"}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def safe_read(path):
    relative = path.relative_to(ROOT)
    current = ROOT
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"Ссылка запрещена: {relative}")
    if not path.is_file():
        raise ValueError(f"Не обычный файл: {relative}")
    if any(part in EXCLUDE or part.startswith(".env") for part in relative.parts):
        raise ValueError(f"Запрещённый путь: {relative}")
    if path.suffix.lower() in {".pem", ".key", ".pfx", ".p12", ".pyc"}:
        raise ValueError(f"Запрещённый тип: {relative}")
    return path.read_bytes()


def tree(folder, suffixes=None):
    base = ROOT / folder
    if not base.is_dir() or base.is_symlink():
        raise ValueError(f"Нет обычного каталога: {folder}")
    for directory, dirs, names in os.walk(base, followlinks=False):
        for name in list(dirs):
            path = Path(directory) / name
            if name in EXCLUDE:
                dirs.remove(name)
            elif path.is_symlink():
                raise ValueError(f"Ссылка запрещена: {path.relative_to(ROOT)}")
        for name in sorted(names):
            path = Path(directory) / name
            if path.suffix == ".pyc":
                continue
            if suffixes is not None and path.suffix not in suffixes:
                raise ValueError(f"Неожиданный файл в исходниках: {path.relative_to(ROOT)}")
            yield path.relative_to(ROOT).as_posix()


def inputs():
    names = set(DOCS + ROOT_SOURCE + [".gitignore", "tools/build_handoff.py",
                                     "handoff/verification.template.json"])
    for folder, suffixes in [("replay", {".py", ".json", ".csv"}),
                             ("contract", {".py"}), ("contracts", {".json"}),
                             ("tests", {".py"}), ("evidence/baseline", None),
                             ("evidence/final", None)]:
        names.update(tree(folder, suffixes))
    for folder in ("evidence/runs", "evidence/corruption"):
        if (ROOT / folder).exists():
            names.update(tree(folder))
    required = set(DOCS + ROOT_SOURCE + [
        ".gitignore", "tools/build_handoff.py", "handoff/verification.template.json",
        "replay/runner.py", "replay/replay_adapters.py", "replay/replay_evidence.py",
        "replay/cases.json", "contracts/operation-result-v1.schema.json",
        "contracts/operation-event-v2-proposal.schema.json", "contract/merge.py",
        "contract/verifier.py", "tests/test_replay_lifecycle.py",
    ])
    missing = {name for name in required if name not in names or not (ROOT / name).is_file()}
    if missing:
        raise ValueError(f"Нет обязательных payload-файлов: {', '.join(sorted(missing))}")
    for name in names:
        path = Path(name)
        if path.suffix.lower() == ".md" and name not in DOCS:
            if not (name.startswith("evidence/") and path.name == "report.md"):
                raise ValueError(f"Markdown не предусмотрен ТЗ: {name}")
    return {name: safe_read(ROOT / name) for name in sorted(names)}


def environment():
    cpu = platform.processor() or None
    if Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    ram = None
    try:
        ram = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (ValueError, OSError, AttributeError):
        pass
    versions = {"python": sys.version, "git": git("--version").decode().strip()}
    for name in ("node", "pwsh"):
        executable = shutil.which(name)
        versions[name] = (subprocess.check_output([executable, "--version"]).decode().strip()
                          if executable else None)
    return {"os": platform.platform(), "architecture": platform.machine(), "cpu": cpu,
            "logical_cpus": os.cpu_count(), "ram_bytes": ram, "gpu": "not_evaluated",
            "versions": versions, "python_executable_sha256": sha(Path(sys.executable).read_bytes()),
            "dependencies": {"external_python_packages": [], "runtime": "Python stdlib",
                             "supported_python": "3.10–3.12"}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verification", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    now = dt.datetime.now().astimezone()
    payload = inputs()
    review_bytes = args.verification.read_bytes()
    review = json.loads(review_bytes)
    expected_hashes = {name: sha(raw) for name, raw in payload.items()}
    reviewed_hashes = review.get("reviewed_files")
    if not isinstance(reviewed_hashes, dict) or not reviewed_hashes or any(
            not isinstance(name, str) or not isinstance(digest, str)
            or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest)
            for name, digest in reviewed_hashes.items()):
        raise ValueError("Нужен reviewed_files с SHA-256 исходно проверенного snapshot")
    review_changes = {
        name: {"reviewed_sha256": reviewed_hashes.get(name), "current_sha256": expected_hashes.get(name)}
        for name in sorted(set(reviewed_hashes) | set(expected_hashes))
        if reviewed_hashes.get(name) != expected_hashes.get(name)
    }
    if review.get("completed") is not True or type(review.get("privacy_confirmed")) is not bool:
        raise ValueError("Нужна завершённая запись проверки и явный boolean privacy_confirmed")
    statuses = review.get("statuses", {})
    required = {"portable_tests", "mock_run", "corruption", "clean_unpack", "r8", "office_render", "semantic"}
    if set(statuses) != required or any(x not in {"pass", "fail", "not_evaluated"} for x in statuses.values()):
        raise ValueError("Неверные статусы проверки")
    for name in ("r8", "office_render", "semantic"):
        if statuses[name] != "not_evaluated":
            raise ValueError(f"Для текущей поставки {name} должен быть not_evaluated")
    checks = review.get("checks", [])
    if not isinstance(checks, list) or not review.get("reviewer"):
        raise ValueError("Нужны reviewer и список checks")
    for capability in required - {"r8", "office_render", "semantic"}:
        items = [item for item in checks if item.get("capability") == capability]
        if not items:
            raise ValueError(f"Нет записи проверки {capability}")
        for item in items:
            if not item.get("command") or not item.get("observed"):
                raise ValueError("Нужны точная команда и наблюдение")
            log = item.get("log")
            if log not in payload or not log.startswith("evidence/final/"):
                raise ValueError("Лог проверки должен быть в evidence/final/")
            if item.get("log_sha256") != sha(payload[log]):
                raise ValueError(f"Не совпал SHA лога: {log}")
    for name in ("unittest.log", "unittest-exit.txt", "environment.txt"):
        if not payload.get("evidence/baseline/" + name):
            raise ValueError("Нужен исходный пользовательский baseline")
    if not any(n.startswith("evidence/final/") and n.endswith((".html", ".md")) for n in payload):
        raise ValueError("Нужен фактический пример отчёта в evidence/final/")
    maria_names = git("ls-tree", "-r", "--name-only", MARIA, "contract",
                      "contracts/operation-event-v2-proposal.schema.json").decode().splitlines()
    for name in maria_names:
        if payload.get(name) != git("show", f"{MARIA}:{name}"):
            raise ValueError(f"Изменён импорт Маши: {name}")
    v1 = "contracts/operation-result-v1.schema.json"
    if payload[v1] != git("show", f"{START}:{v1}"):
        raise ValueError("v1 schema изменена")
    for name in ("cases.json", "fixtures.py", "mock_api.py", "operation_result.py", "replay.py", "test_operation_result.py", "PACK.json"):
        if payload[name] != git("show", f"{START}:{name}"):
            raise ValueError(f"Starter изменён: {name}")
    baseline_names = git("ls-tree", "-r", "--name-only", USER_BASELINE, "evidence/baseline").decode().splitlines()
    if set(baseline_names) != {n for n in payload if n.startswith("evidence/baseline/")}:
        raise ValueError("Состав baseline отличается от исходного состояния пользователя")
    for name in baseline_names:
        if payload.get(name) != git("show", f"{USER_BASELINE}:{name}"):
            raise ValueError(f"Baseline отличается от сохранённого пользователем: {name}")
    original_commit = git("rev-parse", ORIGINAL_BASELINE).decode().strip()
    original_names = git("ls-tree", "-r", "--name-only", original_commit, "evidence/baseline").decode().splitlines()
    original_baseline = {name: git("show", f"{original_commit}:{name}") for name in original_names}
    original_pack = ROOT.parent / "operation-replay-lab.zip"
    pack_observed = sha(original_pack.read_bytes()) if original_pack.is_file() else None
    if pack_observed is not None and pack_observed != PACK_SHA:
        raise ValueError("SHA исходного ZIP не совпал")
    head = git("rev-parse", "HEAD").decode().strip()
    status = git("status", "--porcelain=v1", "--untracked-files=all").decode()
    tracked = set(git("ls-files", "-z").decode().rstrip("\0").split("\0"))
    tracked_payload = sorted(tracked.intersection(payload))
    patch = git("diff", "--binary", START, "--", *tracked_payload)
    # Новые файлы в patch; бинарные bytes доступны в самом snapshot и manifest.
    untracked = sorted(set(payload) - tracked)
    for name in untracked:
        raw = payload[name]
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        patch += "".join(difflib.unified_diff([], text.splitlines(keepends=True),
                                              fromfile="/dev/null", tofile="b/" + name)).encode()
    archive = {name: payload[name] for name in DOCS}
    for name in ROOT_SOURCE:
        archive["source/runner/" + name] = payload[name]
    for name, raw in payload.items():
        if name.startswith(("replay/", "contract/", "contracts/", "tests/")):
            archive["source/runner/" + name] = raw
        if name.startswith("tests/"):
            archive[name] = raw
        if name.startswith("replay/fixtures/"):
            archive["fixtures/" + name.removeprefix("replay/fixtures/")] = raw
        if name.startswith("evidence/"):
            archive[name] = raw
        if name.startswith(("tools/", "handoff/")):
            archive[name] = raw
    archive["source/cases/cases.json"] = payload["replay/cases.json"]
    archive["expected/cases.json"] = payload["replay/cases.json"]
    archive["fixtures/fixtures.py"] = payload["fixtures.py"]
    archive["patches/source-from-start.patch"] = patch
    archive["patches/untracked-files.json"] = encode({n: sha(payload[n]) for n in untracked})
    archive["evidence/final/verification.json"] = review_bytes
    # Историческая копия только из Git; пользовательские evidence не переписываются.
    original_prefix = "evidence/original-baseline/" + original_commit + "/"
    for name, raw in original_baseline.items():
        archive[original_prefix + name.removeprefix("evidence/baseline/")] = raw
    archive["evidence/baseline-provenance.json"] = encode({
        "user_baseline_commit": USER_BASELINE, "original_baseline_commit": original_commit,
        "original_copy_prefix": original_prefix,
        "meaning": "Baseline пользователя включает поздний GPU-блок; original — неизменные bytes раннего commit. Это не новый прогон.",
        "files": {name: {"user_sha256": sha(payload[name]) if name in payload else None,
                         "original_sha256": sha(original_baseline[name]) if name in original_baseline else None,
                         "same": payload.get(name) == original_baseline.get(name)}
                  for name in sorted(set(baseline_names) | set(original_names))},
    })
    archive["evidence/measurements/environment.json"] = encode(environment())
    archive["evidence/logs/git-status.txt"] = status.encode()
    archive["COMMITS.txt"] = git("log", "--format=%H %P %s") + b"\nSTATUS\n" + status.encode()
    metadata = {
        "fio": "Вадим Гутник", "task": "Воспроизводимый regression replay Плика",
        "fio_note": "Отчество в исходном задании не указано",
        "date": now.date().isoformat(), "built_at": now.isoformat(),
        "source_codepack_sha256": PACK_SHA, "observed_codepack_sha256": pack_observed,
        "git": {"head_commit": head, "final_commit": None if status else head,
                "dirty": bool(status), "status": status, "start": git("rev-parse", START).decode().strip(),
                "meaning": "ZIP содержит working tree; HEAD не описывает uncommitted изменения"},
        "maria_source": {"branch": "origin/mnones/feature-operation-result", "sha": MARIA,
                         "files": {n: sha(payload[n]) for n in maria_names}},
        "environment": json.loads(archive["evidence/measurements/environment.json"]),
        "commands": {"build": "python3.12 tools/build_handoff.py --verification handoff/verification.json --output-dir dist",
                     "tests": "cd source/runner && python3.12 -m unittest discover -v",
                     "replay": "cd source/runner && python3.12 run_replay.py --cases ../cases/cases.json --output ../../evidence/reproduced"},
        "changed_files_from_start": git("diff", "--name-status", START, "--", *tracked_payload).decode().splitlines(),
        "untracked_files": untracked, "current_input_sha256": expected_hashes,
        "reviewed_input_sha256": reviewed_hashes,
        "verification_snapshot": {"matches_current_inputs": not review_changes,
                                  "changes_since_review": review_changes,
                                  "current_code_verification": "not_evaluated" if review_changes else "see_recorded_statuses",
                                  "meaning": "statuses относятся к исходно проверенному snapshot; изменения после проверки не означают PASS"},
        "baseline_provenance": "evidence/baseline-provenance.json",
        "recorded_packaging": review.get("packaging"),
        "recorded_packaging_note": "Исторический результат builder; создание этого ZIP не является повторной проверкой или clean-unpack PASS",
        "statuses": statuses, "status_counts": {s: list(statuses.values()).count(s) for s in ("pass", "fail", "not_evaluated")},
        "limitations": ["Linux portable mock; нативная интеграция не проверена", "r8 not_evaluated",
                        "Office render not_evaluated", "semantic not_evaluated", "ZIP не обещает детерминизм модели"],
        "privacy": {"confirmed_by_reviewer": review["privacy_confirmed"],
                    "confirmation_matches_current_inputs": review["privacy_confirmed"] and not review_changes,
                    "note": review.get("privacy_note"),
                    "scope": "Решение reviewer относится к reviewed_input_sha256; исходные evidence сохранены без редактуры",
                    "automatic_secret_absence_proof": False},
    }
    archive["handoff.json"] = encode(metadata)
    archive["manifest.sha256.json"] = encode({n: {"sha256": sha(raw), "bytes": len(raw)} for n, raw in sorted(archive.items())})
    # Нет самохеширования: manifest покрывает всё кроме себя, ZIP digest печатается.
    output = args.output_dir.resolve()
    if not output.is_dir():
        raise ValueError("Сначала создайте output-dir")
    destination = output / f"Гутник_PLIC_{now.date().isoformat()}.zip"
    if inputs() != payload or git("rev-parse", "HEAD").decode().strip() != head:
        raise ValueError("Входные файлы или HEAD изменились во время сборки")
    try:
        with destination.open("xb") as stream:
            with ZipFile(stream, "w", compression=ZIP_DEFLATED) as bundle:
                for name, raw in sorted(archive.items()):
                    info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                    info.compress_type = ZIP_DEFLATED
                    info.external_attr = 0o100644 << 16
                    bundle.writestr(info, raw)
    except FileExistsError:
        raise ValueError("Итоговый ZIP уже существует; перезапись запрещена") from None
    print(destination)
    print("SHA-256:", sha(destination.read_bytes()))


if __name__ == "__main__":
    main()
