"""The CSV contract between the parser (vine_parse) and the report (vine_report).

Every artifact the parser writes into ``csv-files/`` is declared here with its
file name and the columns it must carry.  The parser writes its file names
from these constants and records ``CSV_CONTRACT_VERSION`` in the parse
manifest; the report reads the same constants and checks the version of each
run it loads.

Bump ``CSV_CONTRACT_VERSION`` whenever a declared file is renamed or removed,
or a declared column is renamed, removed, or changes meaning.  Adding a new
artifact or a new trailing column that readers ignore does not need a bump.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

CSV_CONTRACT_VERSION = 2
MANIFEST_KEY = "csv_contract_version"

# Column types: "str", "int", "float" (numeric, may be empty), "bool" (0/1 or
# True/False), "any" (free form, e.g. JSON-ish lists).
STR, INT, FLOAT, BOOL, ANY = "str", "int", "float", "bool", "any"


@dataclass(frozen=True, slots=True)
class CsvArtifact:
    name: str
    columns: tuple[tuple[str, str], ...]
    # Wide artifacts carry one extra column per worker after the declared ones.
    wide: bool = False
    # Whether the parser writes the file for every run.
    always: bool = True
    # Columns where any one of the alternatives must appear (unit-suffixed).
    one_of: tuple[tuple[str, ...], ...] = ()

    @property
    def column_names(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.columns)

    def check_header(self, header: Iterable[str]) -> list[str]:
        """Problems with a header row; empty when it satisfies the contract."""
        header = list(header)
        present = set(header)
        problems = [f"missing column {name!r}" for name in self.column_names if name not in present]
        for group in self.one_of:
            if not present.intersection(group):
                problems.append(f"missing one of columns {list(group)!r}")
        if not self.wide and not self.one_of:
            extra = [name for name in header if name not in set(self.column_names)]
            if extra:
                problems.append(f"undeclared columns {extra!r}")
        return problems


def _a(name, columns, **kwargs):
    return CsvArtifact(name, tuple(columns), **kwargs)


# File names --------------------------------------------------------------
METADATA = "metadata.csv"
TIME_DOMAIN = "time_domain.csv"
FILE_CONCURRENT_REPLICAS = "file_concurrent_replicas.csv"
FILE_CREATED_SIZE = "file_created_size.csv"
FILE_TRANSFERRED_SIZE = "file_transferred_size.csv"
FILE_RETENTION_TIME = "file_retention_time.csv"
FILE_SIZES = "file_sizes.csv"
FILE_REPLICA_ACTIVATION_INTERVALS = "file_replica_activation_intervals.csv"
CACHE_RESIDENCY = "cache_residency.csv"
CACHE_RESIDENCY_PARQUET = "cache_residency.parquet"
CHECKPOINT_TRANSFERS = "checkpoint_transfers.csv"
TRANSFER_CLASSES = "transfer_classes.csv"
TASK_EXECUTION_TIME = "task_execution_time.csv"
TASK_RESPONSE_TIME = "task_response_time.csv"
TASK_RETRIEVAL_TIME = "task_retrieval_time.csv"
TASK_DEPENDENCIES = "task_dependencies.csv"
TASK_DEPENDENTS = "task_dependents.csv"
TASK_COMPLETION_PERCENTILES = "task_completion_percentiles.csv"
TASK_CONCURRENCY = "task_concurrency.csv"
TASK_CONCURRENCY_RECOVERY_ONLY = "task_concurrency_recovery_only.csv"
TASK_EXECUTION_DETAILS = "task_execution_details.csv"
TASK_SUBGRAPHS = "task_subgraphs.csv"
WORKER_CONCURRENCY = "worker_concurrency.csv"
WORKER_LIFETIME = "worker_lifetime.csv"
WORKER_EXECUTING_TASKS = "worker_executing_tasks.csv"
WORKER_WAITING_RETRIEVAL_TASKS = "worker_waiting_retrieval_tasks.csv"
WORKER_INCOMING_TRANSFERS = "worker_incoming_transfers.csv"
WORKER_OUTGOING_TRANSFERS = "worker_outgoing_transfers.csv"
WORKER_STORAGE_CONSUMPTION = "worker_storage_consumption.csv"
WORKER_STORAGE_CONSUMPTION_PERCENTAGE = "worker_storage_consumption_percentage.csv"
METRIC_CONTRACTS = "metric_contracts.csv"
METRIC_WORKFLOW_PRESSURE = "metric_workflow_pressure.csv"
METRIC_RETRY_PRESSURE = "metric_retry_pressure.csv"
METRIC_TASK_THROUGHPUT = "metric_task_throughput.csv"
METRIC_TASK_LATENCY = "metric_task_latency.csv"
METRIC_FAILURE_TIMELINE = "metric_failure_timeline.csv"
METRIC_WORKER_CHURN = "metric_worker_churn.csv"
METRIC_TRANSFER_THROUGHPUT = "metric_transfer_throughput.csv"
METRIC_WORKER_CAPACITY = "metric_worker_capacity.csv"
METRIC_WORKER_CACHE_OCCUPANCY = "metric_worker_cache_occupancy.csv"
METRIC_WORKER_CACHE_OCCUPANCY_QUALITY = "metric_worker_cache_occupancy_quality.csv"

_TIMELINE_WIDE = (("time", FLOAT),)
_TIMELINE_WIDE_PCT = (("time", FLOAT), ("workflow_completion_percentage", FLOAT))
_CUMULATIVE = (("time", FLOAT), ("cumulative_size_mb", FLOAT))

ARTIFACTS: dict[str, CsvArtifact] = {a.name: a for a in (
    _a(METADATA, (("key", STR), ("value", ANY))),
    _a(TIME_DOMAIN, (("MIN_TIME", FLOAT), ("MAX_TIME", FLOAT))),
    _a(FILE_CONCURRENT_REPLICAS, (("file_idx", INT), ("file_name", STR), ("max_simul_replicas", INT))),
    _a(FILE_CREATED_SIZE, _CUMULATIVE),
    _a(FILE_TRANSFERRED_SIZE, _CUMULATIVE),
    _a(FILE_RETENTION_TIME, (("file_idx", INT), ("file_name", STR), ("retention_time", FLOAT))),
    _a(FILE_SIZES, (("file_idx", INT), ("file_name", STR)),
       one_of=(("file_size", "file_size_bytes", "file_size_kb", "file_size_mb", "file_size_gb", "file_size_tb"),)),
    _a(FILE_REPLICA_ACTIVATION_INTERVALS, (
        ("filename", STR), ("replica_idx", INT), ("source_worker", STR), ("time_stage_in", FLOAT),
        ("time_stage_out", FLOAT), ("time_activation", FLOAT)), always=False),
    _a(CACHE_RESIDENCY, (
        ("residency_id", STR), ("file_id", STR), ("file_name", STR), ("worker_id", STR),
        ("transfer_id", STR), ("size_bytes", FLOAT), ("start_time", FLOAT), ("end_time", FLOAT),
        ("start_epoch", FLOAT), ("end_epoch", FLOAT), ("start_evidence", STR), ("end_reason", STR),
        ("end_observed", BOOL), ("right_censored", BOOL))),
    _a(CHECKPOINT_TRANSFERS, (
        ("checkpoint_id", STR), ("file_name", STR), ("source", STR), ("source_worker", STR),
        ("size_bytes", FLOAT), ("inline", BOOL), ("required", BOOL), ("urgent", BOOL),
        ("connect_back", BOOL), ("outcome", STR), ("start_time", FLOAT), ("end_time", FLOAT))),
    _a(TRANSFER_CLASSES, (("transfer_class", STR), ("count", INT), ("bytes", FLOAT))),
    _a(TASK_EXECUTION_TIME, (("Global Index", INT), ("Execution Time", FLOAT), ("Task ID", INT),
                             ("Task Try ID", INT), ("Ran to Completion", BOOL))),
    _a(TASK_RESPONSE_TIME, (("Global Index", INT), ("Response Time", FLOAT), ("Task ID", INT),
                            ("Task Try ID", INT), ("Was Dispatched", BOOL))),
    _a(TASK_RETRIEVAL_TIME, (("Global Index", INT), ("Retrieval Time", FLOAT), ("Task ID", INT),
                             ("Task Try ID", INT))),
    _a(TASK_DEPENDENCIES, (("Global Index", INT), ("Dependency Count", INT))),
    _a(TASK_DEPENDENTS, (("Global Index", INT), ("Dependent Count", INT))),
    _a(TASK_COMPLETION_PERCENTILES, (("Percentile", FLOAT), ("Completion Time", FLOAT)), always=False),
    _a(TASK_CONCURRENCY, _TIMELINE_WIDE_PCT + tuple(
        (name, INT) for name in ("Waiting", "Committing", "Executing", "Retrieving", "Done"))),
    _a(TASK_CONCURRENCY_RECOVERY_ONLY, _TIMELINE_WIDE_PCT + tuple(
        (name, INT) for name in ("Waiting", "Committing", "Executing", "Retrieving", "Done")), always=False),
    _a(TASK_EXECUTION_DETAILS, tuple((name, ANY) for name in (
        "record_type", "task_id", "task_try_id", "worker_entry", "worker_id", "core_id",
        "cores_requested", "is_recovery_task", "input_files", "output_files", "num_input_files",
        "num_output_files", "task_status", "category", "when_ready", "when_running",
        "time_worker_start", "time_worker_end", "execution_time", "when_waiting_retrieval",
        "when_retrieved", "when_failure_happens", "when_done", "unsuccessful_checkbox_name",
        "hash", "time_connected", "time_disconnected", "cores", "memory_mb", "disk_mb", "gpus"))),
    _a(TASK_SUBGRAPHS, (("subgraph_id", INT), ("task_id", INT), ("task_execution_time", FLOAT),
                        ("failure_count", INT), ("recovery_count", INT), ("input_files", ANY),
                        ("output_files", ANY)), always=False),
    _a(WORKER_CONCURRENCY, (("time", FLOAT), ("Active Workers (count)", INT))),
    _a(WORKER_LIFETIME, (("ID", INT), ("Worker IP Port", STR), ("LifeTime (s)", FLOAT))),
    _a(WORKER_EXECUTING_TASKS, _TIMELINE_WIDE, wide=True, always=False),
    _a(WORKER_WAITING_RETRIEVAL_TASKS, _TIMELINE_WIDE, wide=True, always=False),
    _a(WORKER_INCOMING_TRANSFERS, _TIMELINE_WIDE, wide=True),
    _a(WORKER_OUTGOING_TRANSFERS, _TIMELINE_WIDE, wide=True),
    _a(WORKER_STORAGE_CONSUMPTION, _TIMELINE_WIDE_PCT, wide=True),
    _a(WORKER_STORAGE_CONSUMPTION_PERCENTAGE, _TIMELINE_WIDE_PCT, wide=True),
    _a(METRIC_CONTRACTS, (("metric_id", STR), ("semantics_version", INT), ("status", STR),
                          ("source", STR), ("coverage", FLOAT), ("unit", STR), ("inclusion", STR),
                          ("exclusions", STR), ("caveat", STR), ("status_reason", STR))),
    _a(METRIC_WORKFLOW_PRESSURE, (("time", FLOAT), ("queued", INT), ("executing", INT), ("retrieving", INT))),
    _a(METRIC_RETRY_PRESSURE, (("time", FLOAT), ("bucket_seconds", FLOAT), ("first_attempts", INT),
                               ("retries", INT), ("first_attempt_rate_per_second", FLOAT),
                               ("retry_rate_per_second", FLOAT))),
    _a(METRIC_TASK_THROUGHPUT, (("time", FLOAT), ("bucket_seconds", FLOAT), ("successful", INT),
                                ("failed", INT), ("success_rate_per_second", FLOAT),
                                ("failure_rate_per_second", FLOAT))),
    _a(METRIC_TASK_LATENCY, (("task_id", INT), ("attempt", INT), ("category", STR), ("outcome", STR),
                             ("queue_seconds", FLOAT), ("execution_seconds", FLOAT),
                             ("retrieval_seconds", FLOAT))),
    _a(METRIC_FAILURE_TIMELINE, (("time", FLOAT), ("status", STR), ("count", INT))),
    _a(METRIC_WORKER_CHURN, (("time", FLOAT), ("bucket_seconds", FLOAT), ("reason", STR),
                             ("count", INT), ("events_per_second", FLOAT))),
    _a(METRIC_TRANSFER_THROUGHPUT, (("time", FLOAT), ("bucket_seconds", FLOAT), ("input_bytes", FLOAT),
                                    ("output_bytes", FLOAT), ("peer_bytes", FLOAT),
                                    ("input_bytes_per_second", FLOAT), ("output_bytes_per_second", FLOAT),
                                    ("peer_bytes_per_second", FLOAT))),
    _a(METRIC_WORKER_CAPACITY, (("time", FLOAT), ("active_workers", INT), ("tasks_running", INT),
                                ("total_cores", FLOAT), ("committed_cores", FLOAT),
                                ("core_occupancy_ratio", FLOAT))),
    _a(METRIC_WORKER_CACHE_OCCUPANCY, (("time", FLOAT), ("worker_id", STR), ("delta_bytes", FLOAT),
                                       ("file_id", STR), ("file_name", STR), ("residency_id", STR),
                                       ("reason", STR), ("evidence", STR))),
    _a(METRIC_WORKER_CACHE_OCCUPANCY_QUALITY, (
        ("eligible_residencies", INT), ("projected_residencies", INT), ("right_censored", INT),
        ("coverage", FLOAT), ("performance_samples", INT), ("median_relative_error", FLOAT),
        ("peak_relative_error", FLOAT))),
)}

# Non-CSV outputs that sit beside the CSVs and are listed in the manifest.
AUXILIARY_OUTPUTS = (CACHE_RESIDENCY_PARQUET,)


def artifact(name: str) -> CsvArtifact | None:
    return ARTIFACTS.get(name)


def manifest_fields() -> dict[str, Any]:
    """Fields the parser records in the parse manifest."""
    return {MANIFEST_KEY: CSV_CONTRACT_VERSION}


def check_manifest(manifest: Mapping[str, Any] | None) -> str | None:
    """A human-readable problem with a run's contract version, or None when it matches."""
    if manifest is None:
        return None
    version = manifest.get(MANIFEST_KEY)
    if version is None:
        return (f"the run was parsed before the CSV contract was versioned; "
                f"re-parse it to produce CSV contract version {CSV_CONTRACT_VERSION}")
    if version != CSV_CONTRACT_VERSION:
        return (f"the run's CSV files follow CSV contract version {version}, but this report "
                f"reads version {CSV_CONTRACT_VERSION}; re-parse the run with the current parser")
    return None
