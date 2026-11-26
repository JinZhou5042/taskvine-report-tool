"""Read-only product dashboard APIs built from generated report CSV files."""

from __future__ import annotations

import csv
import json
import math
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request
import polars as pl
from taskvine_report.vine_report.chart_service import cache_occupancy_peak_bytes
from taskvine_report.vine_report.explorer_service import file_records, worker_records
from taskvine_report.vine_parse import csv_contract as C


dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")
API_VERSION = "1"


class DashboardAPIError(Exception):
    """A stable, client-facing Dashboard API error."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dashboard_bp.errorhandler(DashboardAPIError)
def _handle_api_error(error: DashboardAPIError):
    return jsonify({"error": {"code": error.code, "message": error.message}}), error.status


@dashboard_bp.after_request
def _dashboard_headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-TaskVine-API-Version"] = API_VERSION
    return response


def _run_dir(folder: str) -> Path:
    bound = getattr(g, "run_snapshot", None)
    if bound is not None and bound.run_id == folder:
        return Path(bound.runtime_template)
    try:
        return Path(current_app.config["SNAPSHOT_STORE"].refresh(folder).runtime_template)
    except Exception as error:
        from taskvine_report.vine_report.run_store import RunStoreError
        if isinstance(error, RunStoreError):
            raise DashboardAPIError(error.code, error.message, error.status) from error
        raise


def _runs() -> list[str]:
    return current_app.config["RUN_CATALOG"].list_runs()


def _coerce(value: str):
    value = (value or "").strip()
    if not value:
        return None
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        try:
            number = float(value)
            return int(number) if number.is_integer() else number
        except ValueError:
            return value


def _metadata(csv_dir: Path) -> dict:
    result = {}
    with (csv_dir / C.METADATA).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            result[row["key"]] = _coerce(row["value"])
    return result


def _numeric_values(path: Path, column: str) -> list[float]:
    if not path.is_file():
        return []
    values = []
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        for row in csv.DictReader(handle):
            try:
                value = float(row.get(column, ""))
            except (TypeError, ValueError):
                continue
            if math.isfinite(value):
                values.append(value)
    return values


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    low = math.floor(index)
    high = math.ceil(index)
    if low == high:
        return ordered[low]
    return ordered[low] * (high - index) + ordered[high] * (index - low)


def _series_stats(path: Path, column: str) -> dict:
    values = _numeric_values(path, column)
    if not values:
        return {"mean": None, "p50": None, "p95": None, "max": None}
    return {
        "mean": sum(values) / len(values),
        "p50": _percentile(values, 0.5),
        "p95": _percentile(values, 0.95),
        "max": max(values),
    }


def _max_series_value(path: Path, column: str) -> float | None:
    values = _numeric_values(path, column)
    return max(values) if values else None


def _summary_stamp(csv_dir: Path) -> tuple:
    names = (
        C.METADATA, C.TASK_EXECUTION_TIME, C.TASK_RESPONSE_TIME,
        C.WORKER_CONCURRENCY, C.WORKER_LIFETIME,
        C.FILE_TRANSFERRED_SIZE, C.FILE_CREATED_SIZE,
        C.WORKER_STORAGE_CONSUMPTION,
        C.METRIC_CONTRACTS, C.METRIC_TASK_LATENCY,
        C.METRIC_TASK_THROUGHPUT, C.METRIC_WORKER_CAPACITY,
        C.METRIC_TRANSFER_THROUGHPUT,
    )
    csv_stamp = tuple(
        (name, (csv_dir / name).stat().st_mtime_ns if (csv_dir / name).exists() else 0)
        for name in names
    )
    diagnostics = csv_dir.parent / "vine-logs" / "parse-diagnostics.json"
    manifest = csv_dir / "parse-manifest.json"
    return csv_stamp + (
        ("parse-diagnostics.json", diagnostics.stat().st_mtime_ns if diagnostics.exists() else 0),
        ("parse-manifest.json", manifest.stat().st_mtime_ns if manifest.exists() else 0),
    )


def _metric_contracts(csv_dir: Path) -> dict:
    path = csv_dir / C.METRIC_CONTRACTS
    if not path.is_file():
        return {}
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        return {row.get("metric_id"): row for row in csv.DictReader(handle)}


def _validated_metric_summary(csv_dir: Path) -> dict | None:
    """Return independently validated KPI groups for a contracted report."""
    contracts = _metric_contracts(csv_dir)
    if not contracts:
        return None

    attempts = []
    task_pass = all(contracts.get(key, {}).get("status") == "PASS" for key in ("task-throughput", "task-latency"))
    task_path = csv_dir / C.METRIC_TASK_LATENCY
    if task_pass and task_path.is_file():
        with task_path.open(newline="", encoding="utf-8", errors="replace") as handle:
            for row in csv.DictReader(handle):
                try:
                    task_id = int(row["task_id"])
                    attempt = int(row["attempt"])
                except (KeyError, TypeError, ValueError):
                    continue
                attempts.append((task_id, attempt, row))
    else:
        task_pass = False
    final_by_task = {}
    for task_id, attempt, row in attempts:
        if task_id not in final_by_task or attempt > final_by_task[task_id][0]:
            final_by_task[task_id] = (attempt, row)
    successful = sum(row.get("outcome") == "SUCCESS" for _, row in final_by_task.values()) if task_pass else None
    total = len(final_by_task) if task_pass else None

    # Timing KPIs describe the work that succeeded; failed attempts are counted separately.
    succeeded = [row for _, _, row in attempts if row.get("outcome") == "SUCCESS"]
    execution = [_number_or_none(row.get("execution_seconds")) for row in succeeded]
    queue = [_number_or_none(row.get("queue_seconds")) for row in succeeded]
    execution = [value for value in execution if value is not None]
    queue = [value for value in queue if value is not None]
    failed_attempts = sum(row.get("outcome") != "SUCCESS" for _, _, row in attempts)
    busy_all = sum(_number_or_none(row.get("execution_seconds")) or 0 for _, _, row in attempts)
    busy_failed = sum(
        _number_or_none(row.get("execution_seconds")) or 0 for _, _, row in attempts if row.get("outcome") != "SUCCESS"
    )
    capacity = csv_dir / C.METRIC_WORKER_CAPACITY
    transfer = csv_dir / C.METRIC_TRANSFER_THROUGHPUT
    transfer_pass = contracts.get("transfer-throughput", {}).get("status") == "PASS" and transfer.is_file()
    transferred_bytes = None
    if transfer_pass:
        transferred_bytes = 0.0
        with transfer.open(newline="", encoding="utf-8", errors="replace") as handle:
            for row in csv.DictReader(handle):
                transferred_bytes += (_number_or_none(row.get("input_bytes")) or 0)
                transferred_bytes += (_number_or_none(row.get("output_bytes")) or 0)
    capacity_pass = contracts.get("worker-capacity", {}).get("status") == "PASS" and capacity.is_file()
    return {
        "total_tasks": total,
        "total_attempts": len(attempts) if task_pass else None,
        "failed_attempts": failed_attempts if task_pass else None,
        "wasted_execution_fraction": busy_failed / busy_all if task_pass and busy_all > 0 else None,
        "wasted_execution_seconds": busy_failed if task_pass else None,
        **(_scheduler_pressure(csv_dir) if capacity_pass else {}),
        "worker_loss": _worker_loss(csv_dir),
        "successful_tasks": successful,
        "unsuccessful_tasks": total - successful if task_pass else None,
        "success_rate": successful / total if task_pass and total else None,
        "execution": _values_stats(execution) if task_pass else _values_stats([]),
        "response": _values_stats(queue) if task_pass else _values_stats([]),
        "peak_active_workers": _max_series_value(capacity, "active_workers") if capacity_pass else None,
        "transferred_mb": transferred_bytes / (1024 * 1024) if transferred_bytes is not None else None,
        "metric_contracts": {
            key: {
                "status": contract["status"],
                "coverage": _number_or_none(contract.get("coverage")),
                "semantics_version": int(contract.get("semantics_version") or 1),
            }
            for key, contract in contracts.items()
        },
    }


def _cache_contract_ok(csv_dir: Path) -> bool:
    contracts = _metric_contracts(csv_dir)
    if not contracts:
        return True
    return contracts.get("worker-cache-occupancy", {}).get("status") == "PASS"


def _read_steps(path: Path, columns: tuple[str, ...]) -> list[tuple]:
    rows = []
    if not path.is_file():
        return rows
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        for row in csv.DictReader(handle):
            values = tuple(_number_or_none(row.get(column)) for column in ("time", *columns))
            if values[0] is not None:
                rows.append(values)
    rows.sort(key=lambda item: item[0])
    return rows


def _scheduler_pressure(csv_dir: Path) -> dict:
    """Time-weighted core occupancy and the share of time tasks queued while cores sat idle."""
    capacity = _read_steps(csv_dir / C.METRIC_WORKER_CAPACITY, ("total_cores", "committed_cores"))
    pressure = _read_steps(csv_dir / C.METRIC_WORKFLOW_PRESSURE, ("queued",))
    if not capacity:
        return {}
    events = sorted({row[0] for row in capacity} | {row[0] for row in pressure})
    ci = pi = 0
    total = committed = queued = 0.0
    span = occupied = idle_queued = 0.0
    for index, time in enumerate(events):
        while ci < len(capacity) and capacity[ci][0] <= time:
            total, committed = capacity[ci][1] or 0.0, capacity[ci][2] or 0.0
            ci += 1
        while pi < len(pressure) and pressure[pi][0] <= time:
            queued = pressure[pi][1] or 0.0
            pi += 1
        if index + 1 >= len(events) or total <= 0:
            continue
        width = events[index + 1] - time
        ratio = min(1.0, committed / total)
        span += width
        occupied += ratio * width
        if queued > 0 and ratio < 0.5:
            idle_queued += width
    if span <= 0:
        return {}
    return {"mean_core_occupancy": occupied / span, "idle_while_queued_fraction": idle_queued / span}


def _worker_loss(csv_dir: Path) -> dict | None:
    path = csv_dir / C.METRIC_WORKER_CHURN
    if not path.is_file():
        return None
    counts: dict[str, float] = {}
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        for row in csv.DictReader(handle):
            counts[row.get("reason") or ""] = counts.get(row.get("reason") or "", 0.0) + (_number_or_none(row.get("count")) or 0)
    sessions = counts.get("CONNECTED", 0.0)
    lost = sum(value for reason, value in counts.items() if reason in {"FAILURE", "XFER_ERRORS", "FAST_ABORT"})
    if not sessions:
        return None
    return {"sessions": int(sessions), "lost": int(lost), "fraction": lost / sessions}


def _number_or_none(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _values_stats(values: list[float]) -> dict:
    if not values:
        return {"mean": None, "p50": None, "p95": None, "max": None}
    return {
        "mean": sum(values) / len(values),
        "p50": _percentile(values, 0.5),
        "p95": _percentile(values, 0.95),
        "max": max(values),
    }


def _data_quality(run_dir: Path) -> dict:
    diagnostics_path = run_dir / "vine-logs" / "parse-diagnostics.json"
    manifest_path = run_dir / "csv-files" / "parse-manifest.json"
    if not diagnostics_path.is_file():
        return {
            "status": "UNKNOWN",
            "diagnostics_available": False,
            "manifest_available": manifest_path.is_file(),
            "reasons": ["parse_diagnostics_missing"],
        }
    try:
        with diagnostics_path.open(encoding="utf-8") as handle:
            diagnostics = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {
            "status": "UNKNOWN",
            "diagnostics_available": False,
            "manifest_available": manifest_path.is_file(),
            "reasons": ["parse_diagnostics_unreadable"],
        }

    source = diagnostics.get("source", {})
    compatibility = diagnostics.get("compatibility", {})
    status = diagnostics.get("status", "UNKNOWN")
    reasons = list(diagnostics.get("partial_reasons", []))
    contract = _csv_contract_check(manifest_path)
    if contract["problem"] is not None:
        reasons.append(contract["reason"])
        if status == "PASS":
            status = "PARTIAL"
    return {
        "status": status,
        "csv_contract": contract,
        "diagnostics_available": True,
        "manifest_available": manifest_path.is_file(),
        "parser_contract_version": diagnostics.get("parser_contract_version"),
        "source_format": source.get("format"),
        "source_adapter": source.get("adapter"),
        "source_sha256": source.get("sha256"),
        "format_fingerprint_sha256": source.get("format_fingerprint_sha256"),
        "handled_lines": source.get("handled_lines"),
        "unhandled_lines": source.get("unhandled_lines"),
        "protocol_candidate_unhandled_lines": source.get("protocol_candidate_unhandled_lines"),
        "timezone_evidence": compatibility.get("timezone"),
        "reasons": reasons,
    }


def _csv_contract_check(manifest_path: Path) -> dict:
    """Compare the run's CSV contract version with the one this report reads."""
    result = {"expected": C.CSV_CONTRACT_VERSION, "found": None, "problem": None, "reason": None}
    if not manifest_path.is_file():
        return result
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        result.update(problem="the parse manifest is unreadable", reason="parse_manifest_unreadable")
        return result
    if not isinstance(manifest, dict):
        manifest = {}
    result["found"] = manifest.get(C.MANIFEST_KEY)
    problem = C.check_manifest(manifest)
    if problem is not None:
        result.update(problem=problem, reason="csv_contract_version_mismatch")
    return result


def _finding(
    severity: str,
    title: str,
    detail: str,
    metric: str,
    observed: float | None = None,
    operator: str | None = None,
    threshold: float | None = None,
):
    evidence = {"metric": metric, "observed": observed}
    if operator is not None:
        evidence.update({"operator": operator, "threshold": threshold})
    return {
        "severity": severity,
        "title": title,
        "detail": detail,
        "evidence": evidence,
    }


def _fmt_duration(seconds: float) -> str:
    seconds = float(seconds)
    if seconds < 1:
        return f"{seconds * 1000:.3g} ms"
    if seconds < 60:
        return f"{seconds:.3g} s"
    if seconds < 3600:
        return f"{seconds / 60:.3g} min"
    if seconds < 86400:
        return f"{seconds / 3600:.3g} h"
    return f"{seconds / 86400:.3g} d"


SEVERITY_ORDER = {"critical": 0, "warning": 1, "neutral": 2, "positive": 3}
MAX_FINDINGS = 6


def _build_findings(summary: dict) -> list[dict]:
    findings = []
    # data quality is shown by the header badge, not repeated here

    rate = summary["success_rate"]
    if rate is not None and rate < 0.8:
        findings.append(_finding(
            "critical", "Low success rate",
            f"{rate * 100:.1f}% of application tasks succeeded.",
            "success_rate", rate, "lt", 0.8,
        ))
    elif rate is not None and rate < 0.98:
        findings.append(_finding(
            "warning", "Some tasks failed",
            f"{100 - rate * 100:.1f}% of application tasks did not succeed.",
            "success_rate", rate, "lt", 0.98,
        ))

    attempts = summary.get("total_attempts") or 0
    failed = summary.get("failed_attempts")
    if failed is not None and attempts:
        share = failed / attempts
        if share > 0.2:
            findings.append(_finding(
                "critical" if share > 0.5 else "warning", "Many attempts failed",
                f"{failed:,} of {attempts:,} attempts failed ({share * 100:.0f}%).",
                "failed_attempt_fraction", share, "gt", 0.2,
            ))

    wasted = summary.get("wasted_execution_fraction")
    if wasted is not None and wasted > 0.1:
        findings.append(_finding(
            "warning", "Compute spent on failed attempts",
            f"{wasted * 100:.0f}% of execution time ({_fmt_duration(summary['wasted_execution_seconds'])}) "
            "went to attempts that did not succeed.",
            "wasted_execution_fraction", wasted, "gt", 0.1,
        ))

    loss = summary.get("worker_loss")
    if loss and loss["sessions"] >= 5 and loss["fraction"] > 0.2:
        findings.append(_finding(
            "warning", "Workers lost",
            f"{loss['lost']:,} of {loss['sessions']:,} worker sessions ended by failure or transfer errors.",
            "worker_loss_fraction", loss["fraction"], "gt", 0.2,
        ))

    idle = summary.get("idle_while_queued_fraction")
    if idle is not None and idle > 0.1:
        findings.append(_finding(
            "warning", "Idle cores while tasks waited",
            f"For {idle * 100:.0f}% of the run, tasks were queued while under half of the cores were committed.",
            "idle_while_queued_fraction", idle, "gt", 0.1,
        ))

    execution = summary["timing"]["execution"]
    response = summary["timing"]["response"]
    if execution["p50"] and execution["p95"] and execution["p95"] > 30 and execution["p95"] > execution["p50"] * 5:
        findings.append(_finding(
            "warning", "Long execution tail",
            f"p95 execution time is {_fmt_duration(execution['p95'])}, "
            f"{execution['p95'] / execution['p50']:.0f}x the median ({_fmt_duration(execution['p50'])}).",
            "execution_p95_to_p50_ratio", execution["p95"] / execution["p50"], "gt", 5,
        ))
    if response["mean"] and execution["mean"] and response["mean"] > 10 and response["mean"] > execution["mean"]:
        findings.append(_finding(
            "warning", "Waiting longer than running",
            f"Mean wait before running ({_fmt_duration(response['mean'])}) is longer than mean execution "
            f"({_fmt_duration(execution['mean'])}).",
            "response_to_execution_ratio", response["mean"] / execution["mean"], "gt", 1,
        ))

    recovery = summary["recovery"]
    if recovery["total"]:
        recovery_rate = recovery["successful"] / recovery["total"]
        if recovery_rate < 0.95:
            findings.append(_finding(
                "warning", "Recovery tasks failed",
                f"{recovery['successful']:,} of {recovery['total']:,} recovery tasks succeeded ({recovery_rate * 100:.1f}%).",
                "recovery_rate", recovery_rate, "lt", 0.95,
            ))

    if not findings:
        findings.append(_finding(
            "positive", "No issues",
            f"{rate * 100:.1f}% of application tasks succeeded."
            if rate is not None else "No issues found.",
            "data_available",
        ))
    findings.sort(key=lambda item: SEVERITY_ORDER.get(item["severity"], 9))
    return findings[:MAX_FINDINGS]

@lru_cache(maxsize=64)
def _cached_summary(csv_dir_string: str, stamp: tuple, run_id: str) -> dict:
    del stamp
    csv_dir = Path(csv_dir_string)
    meta = _metadata(csv_dir)
    total = int(meta.get("total_tasks") or 0)
    successful = int(meta.get("successful_tasks") or 0)
    unsuccessful = int(meta.get("unsuccessful_tasks") or 0)
    duration = float(meta.get("manager_duration") or 0)
    validated = _validated_metric_summary(csv_dir)
    if validated is not None:
        total = validated["total_tasks"]
        successful = validated["successful_tasks"]
        unsuccessful = validated["unsuccessful_tasks"]

    summary = {
        "run": run_id,
        "data_quality": _data_quality(csv_dir.parent),
        "start_time": meta.get("manager_start_time"),
        "end_time": meta.get("manager_end_time"),
        "duration_seconds": duration,
        "total_tasks": total,
        "total_attempts": validated["total_attempts"] if validated is not None else total,
        "failed_attempts": (validated or {}).get("failed_attempts"),
        "wasted_execution_fraction": (validated or {}).get("wasted_execution_fraction"),
        "wasted_execution_seconds": (validated or {}).get("wasted_execution_seconds"),
        "mean_core_occupancy": (validated or {}).get("mean_core_occupancy"),
        "idle_while_queued_fraction": (validated or {}).get("idle_while_queued_fraction"),
        "worker_loss": (validated or {}).get("worker_loss"),
        "total_all_tasks": int(meta.get("total_all_tasks") or (total or 0)),
        "library_tasks": int(meta.get("total_library_tasks") or 0),
        "successful_tasks": successful,
        "unsuccessful_tasks": unsuccessful,
        "success_rate": successful / total if total else None,
        "workers": int(meta.get("total_workers") or 0),
        "files": int(meta.get("total_files") or 0),
        "throughput_tasks_per_second": successful / duration if successful is not None and duration else None,
        "recovery": {
            "total": int(meta.get("recovery_tasks") or 0),
            "successful": int(meta.get("recovery_successful") or 0),
            "unsuccessful": int(meta.get("recovery_unsuccessful") or 0),
        },
        "timing": {
            "execution": validated["execution"] if validated is not None else _series_stats(csv_dir / C.TASK_EXECUTION_TIME, "Execution Time"),
            "response": validated["response"] if validated is not None else _series_stats(csv_dir / C.TASK_RESPONSE_TIME, "Response Time"),
            "worker_lifetime": _series_stats(csv_dir / C.WORKER_LIFETIME, "LifeTime (s)"),
        },
        "peak_active_workers": validated["peak_active_workers"] if validated is not None else _max_series_value(
            csv_dir / C.WORKER_CONCURRENCY, "Active Workers (count)"
        ),
        "transferred_mb": validated["transferred_mb"] if validated is not None else _max_series_value(
            csv_dir / C.FILE_TRANSFERRED_SIZE, "cumulative_size_mb"
        ),
        "manager_io_mb": validated["transferred_mb"] if validated is not None else None,
        "replicated_mb": _max_series_value(csv_dir / C.FILE_TRANSFERRED_SIZE, "cumulative_size_mb"),
        "created_mb": _max_series_value(
            csv_dir / C.FILE_CREATED_SIZE, "cumulative_size_mb"
        ),
        # Peak cache is shown only when its source passed validation.
        "peak_storage_mb": (
            lambda peak: peak / 2**20 if peak is not None else None
        )(cache_occupancy_peak_bytes(csv_dir)) if _cache_contract_ok(csv_dir) else None,
    }
    summary["metric_contracts"] = validated["metric_contracts"] if validated is not None else {}
    summary["findings"] = _build_findings(summary)
    return summary


def _summary(folder: str) -> dict:
    csv_dir = _run_dir(folder) / "csv-files"
    try:
        return _cached_summary(str(csv_dir), _summary_stamp(csv_dir), folder)
    except DashboardAPIError:
        raise
    except (OSError, csv.Error, KeyError, TypeError, ValueError, pl.exceptions.PolarsError) as error:
        raise DashboardAPIError(
            "run_data_invalid", "run data could not be read", 422
        ) from error


@dashboard_bp.route("/runs")
def runs():
    return jsonify({"runs": _runs()})


@dashboard_bp.route("/summary")
def summary():
    bound = getattr(g, "run_snapshot", None)
    folder = request.args.get("folder") or (bound.run_id if bound else "")
    return jsonify(_summary(folder))


@dashboard_bp.route("/compare")
def compare():
    requested = [item.strip() for item in request.args.get("folders", "").split(",") if item.strip()]
    folders = list(dict.fromkeys(requested))
    return jsonify(_comparison(folders))


def _comparison(folders: list[str]) -> dict:
    if len(folders) < 2:
        raise DashboardAPIError("invalid_parameter", "at least two runs are required")
    if len(folders) > 4:
        raise DashboardAPIError("invalid_parameter", "at most four runs can be compared")
    return _comparison_from_summaries([_summary(folder) for folder in folders])


def _comparison_from_summaries(summaries: list[dict]) -> dict:
    """Compare already-resolved summaries without reopening mutable run data."""
    baseline = summaries[0]
    keys = (
        "duration_seconds", "success_rate", "total_tasks", "workers",
        "throughput_tasks_per_second", "transferred_mb", "replicated_mb", "peak_storage_mb",
    )
    rows = []
    for item in summaries:
        deltas = {}
        for key in keys:
            base_value = baseline.get(key)
            value = item.get(key)
            deltas[key] = (
                (value - base_value) / abs(base_value)
                if value is not None and base_value not in (None, 0) else None
            )
        rows.append({"summary": item, "delta_from_baseline": deltas})
    return {"baseline": baseline["run"], "runs": rows}


def _task_value(row: dict, key: str, cast=float):
    raw = row.get(key)
    if raw in (None, ""):
        return None
    try:
        return cast(float(raw)) if cast is int else cast(raw)
    except (TypeError, ValueError):
        return None


def _explorer_pagination():
    query = request.args.get("query", "").strip().lower()
    if len(query) > 200:
        raise DashboardAPIError("invalid_parameter", "query must be at most 200 characters")
    try:
        limit = min(max(int(request.args.get("limit", 50)), 1), 200)
        offset = max(int(request.args.get("offset", 0)), 0)
    except ValueError as error:
        raise DashboardAPIError("invalid_parameter", "limit and offset must be integers") from error
    return query, limit, offset


def _entity_page(items, query, limit, offset, searchable):
    matched = [item for item in items if not query or query in searchable(item).lower()]
    page = matched[offset:offset + limit]
    return {
        "items": page,
        "matched": len(matched),
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(page) < len(matched),
    }


def _explorer_sort(items, fields):
    sort_by = request.args.get("sort")
    order = request.args.get("order", "asc")
    if sort_by is None:
        return items
    if sort_by not in fields or order not in {"asc", "desc"}:
        raise DashboardAPIError("invalid_parameter", "sort field or order is not supported")

    accessor = fields[sort_by]
    present, missing = [], []
    for item in items:
        value = accessor(item)
        (missing if value is None else present).append((item, value))

    def key(entry):
        value = entry[1]
        return value.casefold() if isinstance(value, str) else value

    present.sort(key=key, reverse=order == "desc")
    return tuple(item for item, _ in present + missing)


@dashboard_bp.route("/tasks")
def tasks():
    bound = getattr(g, "run_snapshot", None)
    folder = request.args.get("folder") or (bound.run_id if bound else "")
    run_dir = _run_dir(folder)
    query, limit, offset = _explorer_pagination()
    status = request.args.get("status", "all")
    if status not in {"all", "successful", "unsuccessful"}:
        raise DashboardAPIError("invalid_parameter", "status is not supported")
    rows = []
    path = run_dir / "csv-files" / C.TASK_EXECUTION_DETAILS
    if not path.is_file():
        raise DashboardAPIError("run_data_unavailable", "task details are unavailable", 422)
    try:
        with path.open(newline="", encoding="utf-8", errors="replace") as handle:
            for row in csv.DictReader(handle):
                record_type = row.get("record_type", "")
                if record_type not in ("successful_tasks", "unsuccessful_tasks"):
                    continue
                is_success = record_type == "successful_tasks"
                if status == "successful" and not is_success:
                    continue
                if status == "unsuccessful" and is_success:
                    continue
                searchable = " ".join((
                    row.get("task_id", ""), row.get("category", ""),
                    row.get("worker_entry", ""), row.get("input_files", ""),
                    row.get("output_files", ""),
                )).lower()
                if query and query not in searchable:
                    continue
                rows.append({
                    "task_id": _task_value(row, "task_id", int),
                    "try_id": _task_value(row, "task_try_id", int),
                    "status": "successful" if is_success else "unsuccessful",
                    "status_code": _task_value(row, "task_status", int),
                    "category": row.get("category") or "Uncategorized",
                    "worker": row.get("worker_entry") or None,
                    "cores": _task_value(row, "cores_requested", int),
                    "execution_seconds": _task_value(row, "execution_time"),
                    "ready_at": _task_value(row, "when_ready"),
                    "running_at": _task_value(row, "when_running"),
                    "done_at": _task_value(row, "when_done"),
                    "input_files": row.get("input_files") or "",
                    "output_files": row.get("output_files") or "",
                    "is_recovery": str(row.get("is_recovery_task", "")).lower() == "true",
                })
        rows.sort(key=lambda item: item["execution_seconds"] or -1, reverse=True)
        rows = _explorer_sort(rows, {
            "task_id": lambda item: (
                item["task_id"], item["try_id"] if item["try_id"] is not None else 0
            ) if item["task_id"] is not None else None,
            "status": lambda item: item["status"],
            "category": lambda item: item["category"],
            "worker": lambda item: item["worker"],
            "cores": lambda item: item["cores"],
            "execution_seconds": lambda item: item["execution_seconds"],
        })
        page = rows[offset:offset + limit]
        return jsonify({
            "tasks": page,
            "matched": len(rows),
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(page) < len(rows),
        })
    except (OSError, csv.Error) as error:
        raise DashboardAPIError("run_data_invalid", "task details could not be read", 422) from error


@dashboard_bp.route("/files")
def files():
    bound = getattr(g, "run_snapshot", None)
    folder = request.args.get("folder") or (bound.run_id if bound else "")
    csv_dir = _run_dir(folder) / "csv-files"
    query, limit, offset = _explorer_pagination()
    kind = request.args.get("kind", "all")
    allowed = {"all", "input", "intermediate", "output", "unreferenced"}
    if kind not in allowed:
        raise DashboardAPIError("invalid_parameter", "file kind is not supported")
    try:
        items = file_records(str(csv_dir))
    except (OSError, csv.Error) as error:
        raise DashboardAPIError("run_data_invalid", "file details could not be read", 422) from error
    if not items:
        raise DashboardAPIError("run_data_unavailable", "file details are unavailable", 422)
    if kind != "all":
        items = tuple(item for item in items if item["kind"] == kind)
    items = _explorer_sort(items, {
        "file_name": lambda item: item["file_name"],
        "kind": lambda item: item["kind"],
        "size_bytes": lambda item: item["size_bytes"],
        "retention_seconds": lambda item: item["retention_seconds"],
        "max_replicas": lambda item: item["max_replicas"],
        "task_references": lambda item: item["producer_tasks_count"] + item["consumer_tasks_count"],
    })
    data = _entity_page(items, query, limit, offset, lambda item: " ".join((
        item["file_name"], str(item["file_id"] or ""),
        " ".join(map(str, item["producer_tasks"])),
        " ".join(map(str, item["consumer_tasks"])),
        " ".join(item["source_workers"]),
    )))
    return jsonify({"entity": "files", **data})


@dashboard_bp.route("/workers")
def workers():
    bound = getattr(g, "run_snapshot", None)
    folder = request.args.get("folder") or (bound.run_id if bound else "")
    csv_dir = _run_dir(folder) / "csv-files"
    query, limit, offset = _explorer_pagination()
    status = request.args.get("status", "all")
    if status not in {"all", "productive", "issues", "idle"}:
        raise DashboardAPIError("invalid_parameter", "worker status is not supported")
    try:
        items = worker_records(str(csv_dir))
    except (OSError, csv.Error) as error:
        raise DashboardAPIError("run_data_invalid", "worker details could not be read", 422) from error
    if not items:
        raise DashboardAPIError("run_data_unavailable", "worker details are unavailable", 422)
    if status != "all":
        items = tuple(item for item in items if item["status"] == status)
    items = _explorer_sort(items, {
        "worker": lambda item: item["worker"],
        "status": lambda item: item["status"],
        "tasks": lambda item: item["tasks"],
        "success_rate": lambda item: item["success_rate"],
        "lifetime_seconds": lambda item: item["lifetime_seconds"],
        "peak_cache_bytes": lambda item: item["peak_cache_bytes"],
    })
    data = _entity_page(items, query, limit, offset, lambda item: " ".join((
        item["worker"], str(item["worker_id"] or ""),
        " ".join(item["categories"]), " ".join(item["files_cached"]),
    )))
    return jsonify({"entity": "workers", **data})
