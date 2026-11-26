"""Golden tests over real parsed runs.

Each run's raw vine-logs are copied into a temp dir, parsed with vine_parse, and
key outputs are compared to tests/golden/<run>.json. The real runs live outside
the repo; the test skips when they are absent.

    UPDATE_GOLDEN=1 python -m pytest tests/test_golden.py   # regenerate
    RUN_SLOW=1 ...                                          # include slow runs
    TASKVINE_GOLDEN_LOGS=/path/to/logs ...                  # override run root
"""

import csv
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from taskvine_report.vine_parse import parse as vine_parse
from taskvine_report.vine_report.report import create_app

GOLDEN_DIR = Path(__file__).parent / "golden"
LOGS_ROOT = Path(os.environ.get(
    "TASKVINE_GOLDEN_LOGS",
    Path(__file__).resolve().parents[1] / "logs",
))
if not LOGS_ROOT.is_dir():
    LOGS_ROOT = Path("/users/jzhou24/taskvine-report-tool/logs")

# (run name, slow). Both parse in under ~1 minute today.
RUNS = [
    ("lpc_logs", False),
    ("trijet_1000to1500_71510", False),
]

METADATA_KEYS = (
    "total_workers", "total_tasks", "total_library_tasks", "total_all_tasks",
    "task_status_counts", "successful_tasks", "unsuccessful_tasks",
    "recovery_tasks", "dispatched_tasks", "undispatched_tasks", "failed_tasks",
    "recovery_successful", "recovery_unsuccessful", "total_files",
    "manager_start_time", "manager_end_time", "manager_duration",
)

SUMMARY_KEYS = (
    "total_tasks", "total_attempts", "total_all_tasks", "library_tasks",
    "successful_tasks", "unsuccessful_tasks", "workers", "files",
    "peak_active_workers",
)


def _round(value):
    if isinstance(value, float):
        return round(value, 3)
    return value


def _csv_row_counts(csv_dir: Path) -> dict:
    counts = {}
    csv.field_size_limit(sys.maxsize)
    for path in sorted(csv_dir.glob("*.csv")):
        with path.open(newline="", encoding="utf-8") as handle:
            counts[path.name] = max(sum(1 for _ in csv.reader(handle)) - 1, 0)
    return counts


def _metadata(csv_dir: Path) -> dict:
    with (csv_dir / "metadata.csv").open(newline="", encoding="utf-8") as handle:
        rows = {row["key"]: row["value"] for row in csv.DictReader(handle)}
    out = {}
    for key in METADATA_KEYS:
        if key not in rows:
            continue
        raw = rows[key]
        try:
            value = float(raw)
            out[key] = int(value) if value.is_integer() else round(value, 3)
        except ValueError:
            out[key] = raw
    return out


def _summarize(root: Path, run: str) -> dict:
    csv_dir = root / run / "csv-files"
    app = create_app(str(root))
    app.testing = True
    response = app.test_client().get("/api/dashboard/summary", query_string={"folder": run})
    assert response.status_code == 200, response.get_data(as_text=True)[:500]
    summary = response.json
    return {
        "csv_row_counts": _csv_row_counts(csv_dir),
        "metadata": _metadata(csv_dir),
        "summary": {key: _round(summary.get(key)) for key in SUMMARY_KEYS},
        "data_quality_status": summary["data_quality"]["status"],
        "recovery": summary["recovery"],
    }


@pytest.mark.parametrize("run,slow", RUNS, ids=[name for name, _ in RUNS])
def test_golden_run(run, slow, tmp_path, monkeypatch):
    source = LOGS_ROOT / run / "vine-logs"
    if not source.is_dir():
        pytest.skip(f"real run not available: {source}")
    if slow and os.environ.get("RUN_SLOW") != "1":
        pytest.skip("slow golden run; set RUN_SLOW=1")
    golden_path = GOLDEN_DIR / f"{run}.json"
    update = os.environ.get("UPDATE_GOLDEN") == "1"
    if not update and not golden_path.is_file():
        pytest.fail(f"missing {golden_path}; run with UPDATE_GOLDEN=1")

    shutil.copytree(source, tmp_path / run / "vine-logs")
    monkeypatch.setattr(vine_parse, "check_pip_updates", lambda: None)
    status = vine_parse.main(["--logs-dir", str(tmp_path), "--templates", run])
    assert status in (0, 2), f"vine_parse exited with {status}"

    actual = _summarize(tmp_path, run)
    if update:
        GOLDEN_DIR.mkdir(exist_ok=True)
        golden_path.write_text(json.dumps(actual, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return
    expected = json.loads(golden_path.read_text(encoding="utf-8"))
    assert actual == expected
