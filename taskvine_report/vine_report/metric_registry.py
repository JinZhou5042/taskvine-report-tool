"""Single declarative registry for metric semantics and presentation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any
from taskvine_report.vine_parse import csv_contract as C


@dataclass(frozen=True, slots=True)
class MetricSpec:
    id: str
    title: str
    description: str
    group: str
    renderer: str
    artifact: str
    x_field: str = "time"
    y_field: str | None = None
    mode: str = "single"
    x_unit: str = "count"
    y_unit: str = "count"
    curve: str = "linear"
    time_linked: bool = False
    time_origin: str = "debug"
    temporal_policy: str | None = None
    visible: bool = True
    source: str = "debug"
    inclusion: str = "observed records"
    exclusions: str = "missing values"
    semantic_version: int = 1
    series_columns: tuple[tuple[str, str], ...] = ()
    excluded_columns: tuple[str, ...] = ()
    extra_fields: tuple[str, ...] = ()
    lookup_field: str | None = None
    value_scale: float = 1.0
    quality_policy: str = "show_partial"
    options: dict[str, Any] = field(default_factory=dict)

    def catalog_entry(self) -> dict[str, Any]:
        item = asdict(self)
        for key in (
            "artifact", "x_field", "y_field", "series_columns",
            "excluded_columns", "extra_fields", "lookup_field", "value_scale",
        ):
            item.pop(key, None)
        return item


def _m(id, title, description, group, renderer, artifact, **kwargs):
    if kwargs.get("mode") == "source":
        kwargs.setdefault("time_origin", "manager")
    return MetricSpec(id, title, description, group, renderer, artifact, **kwargs)


_SPECS = [
    _m("task-execution-details", "Task Execution Timeline",
       "Each task attempt on its worker core, over time.",
       "tasks", "task_timeline", C.TASK_EXECUTION_DETAILS, mode="custom", x_unit="seconds",
       y_unit="worker_core", time_linked=True),
    _m("workflow-pressure", "Workflow Pressure",
       "Attempts in each state. Total cores is dashed.",
       "tasks", "line", C.METRIC_WORKFLOW_PRESSURE, mode="source", x_unit="seconds",
       y_unit="count", curve="step", time_linked=True, temporal_policy="state",
       source="transactions+debug-classification",
       series_columns=(("Queued", "queued"), ("Executing", "executing"), ("Retrieving", "retrieving")),
       options={"x_label": "Runtime", "y_label": "Active attempts",
                "companions": [{"metric": "worker-capacity", "series": "Total cores", "dashed": True}]}),
    _m("retry-pressure", "Retry Pressure",
       "Attempts started per interval, first attempts vs. retries.",
       "tasks", "line", C.METRIC_RETRY_PRESSURE, mode="source", x_unit="seconds",
       y_unit="attempts_per_second", curve="step", time_linked=True, temporal_policy="bucket_zero", visible=False,
       source="transactions+debug-classification",
       series_columns=(("First attempts", "first_attempt_rate_per_second"), ("Retries", "retry_rate_per_second")),
       options={"x_label": "Runtime", "y_label": "Attempts started", "stacked": True}),
    _m("task-throughput", "Task Throughput",
       "Per interval.",
       "tasks", "line", C.METRIC_TASK_THROUGHPUT, mode="source", x_unit="seconds",
       y_unit="attempts_per_second", curve="step", time_linked=True,
       temporal_policy="bucket_zero",
       source="transactions+debug-classification",
       series_columns=(("Successful", "success_rate_per_second"), ("Failed", "failure_rate_per_second")),
       options={"x_label": "Runtime", "y_label": "Attempts", "lines": True,
                "companions": [{"metric": "retry-pressure", "series": "Retries", "label": "Retries started"}]}),
    _m("task-latency", "Task Latency Distribution",
       "Per attempt. Queue: ready to running. Retrieval: done on worker to output at manager.",
       "tasks", "cdf", C.METRIC_TASK_LATENCY, mode="source", x_unit="seconds", y_unit="ratio",
       source="transactions+debug-classification",
       series_columns=(("Queue", "queue_seconds"), ("Execution", "execution_seconds"), ("Retrieval", "retrieval_seconds")),
       options={"x_label": "Duration (log scale)", "y_label": "Attempts at or below"}),
    _m("failure-timeline", "Failure Timeline",
       "Per interval.",
       "tasks", "grouped", C.METRIC_FAILURE_TIMELINE, mode="source", x_unit="seconds", y_unit="count",
       curve="step", time_linked=True, source="transactions+debug-classification",
       temporal_policy="bucket_zero",
       options={"group": "status", "value": "count", "x_label": "Runtime", "y_label": "Failed attempts", "stacked": True}),
    _m("task-concurrency", "Task Concurrency",
       "Tasks in each state.",
       "tasks", "line", C.TASK_CONCURRENCY, mode="columns", x_unit="seconds", y_unit="count",
       curve="step", time_linked=True, temporal_policy="state", visible=False,
       series_columns=(("Waiting", "Waiting"), ("Committing", "Committing"), ("Executing", "Executing"),
                       ("Retrieving", "Retrieving"), ("Done", "Done"))),
    _m("task-response-time", "Task Response Time",
       "Time from ready to running (or to failure before dispatch).",
       "tasks", "scatter", C.TASK_RESPONSE_TIME, x_field="Global Index", y_field="Response Time",
       mode="grouped_points", x_unit="count", y_unit="seconds", visible=False,
       extra_fields=("Task ID", "Task Try ID", "Was Dispatched"),
       options={"group_index": 4, "groups": {"1": "Dispatched", "0": "Undispatched"}, "views": ["distribution", "items"], "default_view": "distribution",
                "x_label": "Attempt (in submission order)", "y_label": "Response time",
                "distribution": {"value_label": "Response time (ready to running)", "entity_plural": "attempts"}}),
    _m("task-execution-time", "Task Execution Time",
       "Per attempt, measured on the worker.",
       "tasks", "scatter", C.TASK_EXECUTION_TIME, x_field="Global Index", y_field="Execution Time",
       mode="grouped_points", x_unit="count", y_unit="seconds",
       extra_fields=("Task ID", "Task Try ID", "Ran to Completion"),
       options={"group_index": 4, "groups": {"1": "Ran to completion", "0": "Failed"}, "views": ["distribution", "items"], "default_view": "distribution",
                "x_label": "Attempt (in submission order)", "y_label": "Execution time",
                "distribution": {"value_label": "Execution time on worker", "entity_plural": "attempts"}}),
    _m("task-retrieval-time", "Task Retrieval Time",
       "Time from task done on the worker to output at the manager.",
       "tasks", "scatter", C.TASK_RETRIEVAL_TIME, x_field="Global Index", y_field="Retrieval Time",
       mode="points", x_unit="count", y_unit="seconds", extra_fields=("Task ID", "Task Try ID"), visible=False,
       options={"views": ["distribution", "items"], "default_view": "distribution", "x_label": "Attempt (in submission order)", "y_label": "Retrieval time",
                "distribution": {"value_label": "Retrieval time (worker done to output at manager)",
                                 "entity_plural": "attempts"}}),
    _m("task-completion-percentiles", "Task Completion Percentiles",
       "Time at which each percentage of tasks had completed.",
       "tasks", "line", C.TASK_COMPLETION_PERCENTILES, x_field="Completion Time", y_field="Percentile",
       x_unit="seconds", y_unit="percent", time_linked=True, temporal_policy="state",
       options={"x_label": "Runtime", "y_label": "Tasks completed"}),
    _m("task-dependencies", "Task Dependencies",
       "Number of upstream producer tasks per task.",
       "tasks", "scatter", C.TASK_DEPENDENCIES, x_field="Global Index", y_field="Dependency Count",
       mode="points", x_unit="count", y_unit="count", visible=False,
       options={"views": ["distribution", "items"], "default_view": "distribution", "x_label": "Task", "y_label": "Upstream tasks",
                "distribution": {"value_label": "Upstream producer tasks", "entity_plural": "tasks"}}),
    _m("task-dependents", "Task Dependents",
       "Number of downstream consumer tasks per task.",
       "tasks", "scatter", C.TASK_DEPENDENTS, x_field="Global Index", y_field="Dependent Count",
       mode="points", x_unit="count", y_unit="count", visible=False,
       options={"views": ["distribution", "items"], "default_view": "distribution", "x_label": "Task", "y_label": "Downstream tasks",
                "distribution": {"value_label": "Downstream consumer tasks", "entity_plural": "tasks"}}),
    _m("task-subgraphs", "Task Subgraphs",
       "Connected task groups, from input/output files.",
       "tasks", "task_subgraphs", C.TASK_SUBGRAPHS, mode="custom", visible=False),
    _m("worker-concurrency", "Worker Concurrency",
       "Workers connected to the manager.",
       "workers", "line", C.WORKER_CONCURRENCY, y_field="Active Workers (count)", x_unit="seconds",
       y_unit="count", curve="step", time_linked=True, temporal_policy="state",
       options={"x_label": "Runtime", "y_label": "Connected workers", "series_name": "Connected workers"}),
    _m("worker-capacity", "Worker Capacity",
       "Total cores is dashed.",
       "workers", "line", C.METRIC_WORKER_CAPACITY, mode="source", x_unit="seconds", y_unit="count",
       curve="step", time_linked=True, source="performance",
       temporal_policy="state",
       series_columns=(("Total cores", "total_cores"), ("Committed cores", "committed_cores"),
                       ("Running tasks", "tasks_running")),
       options={"x_label": "Runtime", "y_label": "Cores / tasks"}),
    _m("core-occupancy", "Core Occupancy",
       "Committed cores / total cores. Not CPU utilization.",
       "workers", "line", C.METRIC_WORKER_CAPACITY, mode="source", x_unit="seconds",
       y_unit="ratio", curve="step", time_linked=True, temporal_policy="state", source="performance", visible=False,
       series_columns=(("Scheduler occupancy", "core_occupancy_ratio"),),
       options={"x_label": "Runtime", "y_label": "Scheduler occupancy"}),
    _m("worker-churn", "Worker Joins and Leaves",
       "Per interval. Joins plot up, leaves down.",
       "workers", "grouped", C.METRIC_WORKER_CHURN, mode="source", x_unit="seconds",
       y_unit="events_per_second", curve="step", time_linked=True, temporal_policy="bucket_zero", source="transactions",
       options={"group": "reason", "value": "events_per_second", "x_label": "Runtime", "y_label": "Workers",
                "diverging": {"up": ["CONNECTED"]}}),
    _m("worker-storage-consumption", "Worker Cache Occupancy",
       "Sum across all workers.",
       "workers", "line", C.METRIC_WORKER_CACHE_OCCUPANCY, mode="cache_occupancy", x_unit="seconds",
       y_unit="bytes", curve="step", time_linked=True,
       temporal_policy="state",
       source="debug-cache-lifecycle+performance-reconciliation",
       inclusion="cache-update to cache-invalid/unlink residencies",
       exclusions="sandbox,temp,logs,filesystem-overhead",
       options={"views": ["total", "by-worker"], "default_view": "total", "default_series_limit": 24,
                "x_label": "Runtime", "y_label": "Cached payload", "series_name": "All workers"}),
    _m("worker-executing-tasks", "Executing Tasks by Worker",
       "Darker means more tasks.",
       "workers", "line", C.WORKER_EXECUTING_TASKS, mode="wide", x_unit="seconds", y_unit="count",
       curve="step", time_linked=True, temporal_policy="state", excluded_columns=("workflow_completion_percentage",),
       options={"views": ["heatmap", "lines"], "default_view": "heatmap", "default_series_limit": 24, "x_label": "Runtime", "y_label": "Executing tasks", "row_label": "Worker",
                "value_label": "executing tasks"}),
    _m("worker-waiting-retrieval-tasks", "Waiting Retrieval by Worker",
       "Darker means more tasks.",
       "workers", "line", C.WORKER_WAITING_RETRIEVAL_TASKS, mode="wide", x_unit="seconds", y_unit="count",
       curve="step", time_linked=True, temporal_policy="state", visible=False, excluded_columns=("workflow_completion_percentage",),
       options={"views": ["heatmap", "lines"], "default_view": "heatmap", "default_series_limit": 24, "x_label": "Runtime", "y_label": "Tasks waiting retrieval", "row_label": "Worker",
                "value_label": "tasks waiting retrieval"}),
    _m("worker-lifetime", "Worker Lifetime",
       "Connect to disconnect, per session.",
       "workers", "scatter", C.WORKER_LIFETIME, x_field="ID", y_field="LifeTime (s)", mode="points",
       x_unit="count", y_unit="seconds", lookup_field="Worker IP Port",
       options={"views": ["distribution", "items"], "default_view": "distribution", "x_label": "Worker session", "y_label": "Lifetime",
                "distribution": {"value_label": "Session lifetime", "entity_plural": "worker sessions"}}),
    _m("worker-incoming-transfers", "Incoming Transfers",
       "Darker means more transfers.",
       "transfers", "line", C.WORKER_INCOMING_TRANSFERS, mode="wide", x_unit="seconds", y_unit="count",
       curve="step", time_linked=True, temporal_policy="state", excluded_columns=("workflow_completion_percentage",),
       options={"views": ["heatmap", "lines"], "default_view": "heatmap", "default_series_limit": 24, "x_label": "Runtime", "y_label": "Incoming transfers", "row_label": "Worker",
                "value_label": "incoming transfers"}),
    _m("worker-outgoing-transfers", "Outgoing Transfers",
       "Darker means more transfers.",
       "transfers", "line", C.WORKER_OUTGOING_TRANSFERS, mode="wide", x_unit="seconds", y_unit="count",
       curve="step", time_linked=True, temporal_policy="state", excluded_columns=("workflow_completion_percentage",),
       options={"views": ["heatmap", "lines"], "default_view": "heatmap", "default_series_limit": 24, "x_label": "Runtime", "y_label": "Outgoing transfers", "row_label": "Worker",
                "value_label": "outgoing transfers"}),
    _m("transfer-throughput", "Transfer Throughput",
       "Input: manager to worker. Output: worker to manager. Peer: worker to worker.",
       "transfers", "line", C.METRIC_TRANSFER_THROUGHPUT, mode="source", x_unit="seconds",
       y_unit="bytes_per_second", curve="step", time_linked=True, source="transactions",
       temporal_policy="bucket_zero",
       series_columns=(("Input", "input_bytes_per_second"), ("Output", "output_bytes_per_second"),
                       ("Peer", "peer_bytes_per_second")),
       options={"x_label": "Runtime", "y_label": "Throughput", "lines": True}),
    _m("file-sizes", "File Sizes",
       "One count per file.",
       "files", "scatter", C.FILE_SIZES, x_field="file_idx", mode="points", x_unit="count", y_unit="bytes",
       lookup_field="file_name", options={"value_fields": {"file_size_mb": 2**20, "file_size_kb": 2**10}, "views": ["distribution", "items"], "default_view": "distribution",
                                         "x_label": "File", "y_label": "Size",
                                         "distribution": {"value_label": "File size", "entity_plural": "files"}}),
    _m("file-concurrent-replicas", "Peak Replicas",
       "Most copies of a file held on workers at once.",
       "files", "scatter", C.FILE_CONCURRENT_REPLICAS, x_field="file_idx", y_field="max_simul_replicas",
       mode="points", x_unit="count", y_unit="count", lookup_field="file_name",
       options={"views": ["distribution", "items"], "default_view": "distribution", "x_label": "File", "y_label": "Peak replicas",
                "distribution": {"value_label": "Peak simultaneous replicas", "entity_plural": "files"}}),
    _m("file-retention-time", "File Retention Time",
       "Time from a file's first stage-in to its last removal.",
       "files", "scatter", C.FILE_RETENTION_TIME, x_field="file_idx", y_field="retention_time",
       mode="points", x_unit="count", y_unit="seconds", lookup_field="file_name",
       options={"views": ["distribution", "items"], "default_view": "distribution", "x_label": "File", "y_label": "Retention time",
                "distribution": {"value_label": "Retention time", "entity_plural": "files"}}),
    _m("file-transferred-size", "Cumulative Data",
       "Replicated: every replica created on a worker. Distinct: each file counted once.",
       "files", "line", C.FILE_TRANSFERRED_SIZE, y_field="cumulative_size_mb", x_unit="seconds",
       y_unit="bytes", curve="step", time_linked=True, temporal_policy="state", value_scale=2**20,
       options={"x_label": "Runtime", "y_label": "Data", "series_name": "Replicated", "end_label": True,
                "companions": [{"metric": "file-created-size", "label": "Distinct"}]}),
    _m("file-created-size", "Cumulative Data Created",
       "Cumulative size of distinct files.",
       "files", "line", C.FILE_CREATED_SIZE, y_field="cumulative_size_mb", x_unit="seconds",
       y_unit="bytes", curve="step", time_linked=True, temporal_policy="state", value_scale=2**20, visible=False,
       options={"x_label": "Runtime", "y_label": "Data created", "series_name": "Data created",
                "end_label": True}),
]

METRIC_SPECS = {spec.id: spec for spec in _SPECS}


def metric_spec(metric_id: str) -> MetricSpec | None:
    return METRIC_SPECS.get(metric_id)


def metric_catalog() -> list[dict[str, Any]]:
    return [spec.catalog_entry() for spec in METRIC_SPECS.values()]


def standard_metric_ids() -> tuple[str, ...]:
    return tuple(spec.id for spec in _SPECS if spec.mode not in {"source", "custom"})
