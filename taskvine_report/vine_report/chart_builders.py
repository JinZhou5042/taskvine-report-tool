"""Registry of custom chart builders served by /api/v1/.../charts/<chart_id>.

Each builder is a plain function that takes the request query arguments, reads
the request-pinned run snapshot, and returns a JSON-serializable dict or raises
ChartBuildError.
"""

from taskvine_report.vine_report.routes.file_concurrent_replicas import get_file_concurrent_replicas
from taskvine_report.vine_report.routes.file_created_size import get_file_created_size
from taskvine_report.vine_report.routes.file_retention_time import get_file_retention_time
from taskvine_report.vine_report.routes.file_sizes import get_file_sizes
from taskvine_report.vine_report.routes.file_transferred_size import get_file_transferred_size
from taskvine_report.vine_report.routes.task_completion_percentiles import get_task_completion_percentiles
from taskvine_report.vine_report.routes.task_concurrency import get_task_concurrency
from taskvine_report.vine_report.routes.task_dependencies import get_task_dependencies
from taskvine_report.vine_report.routes.task_dependents import get_task_dependents
from taskvine_report.vine_report.routes.task_execution_details import get_task_execution_details
from taskvine_report.vine_report.routes.task_execution_time import get_task_execution_time
from taskvine_report.vine_report.routes.task_response_time import get_task_response_time
from taskvine_report.vine_report.routes.task_retrieval_time import get_task_retrieval_time
from taskvine_report.vine_report.routes.task_subgraphs import get_task_subgraphs
from taskvine_report.vine_report.routes.worker_concurrency import get_worker_concurrency
from taskvine_report.vine_report.routes.worker_executing_tasks import get_worker_executing_tasks
from taskvine_report.vine_report.routes.worker_lifetime import get_worker_lifetime
from taskvine_report.vine_report.routes.worker_storage_consumption import get_worker_storage_consumption
from taskvine_report.vine_report.routes.worker_transfers import (
    get_worker_incoming_transfers,
    get_worker_outgoing_transfers,
)
from taskvine_report.vine_report.routes.worker_waiting_retrieval_tasks import get_worker_waiting_retrieval_tasks


CHART_BUILDERS = {
    "task-execution-details": get_task_execution_details,
    "task-execution-time": get_task_execution_time,
    "task-concurrency": get_task_concurrency,
    "task-response-time": get_task_response_time,
    "task-retrieval-time": get_task_retrieval_time,
    "task-completion-percentiles": get_task_completion_percentiles,
    "task-dependencies": get_task_dependencies,
    "task-dependents": get_task_dependents,
    "task-subgraphs": get_task_subgraphs,
    "worker-storage-consumption": get_worker_storage_consumption,
    "worker-concurrency": get_worker_concurrency,
    "worker-incoming-transfers": get_worker_incoming_transfers,
    "worker-outgoing-transfers": get_worker_outgoing_transfers,
    "worker-executing-tasks": get_worker_executing_tasks,
    "worker-waiting-retrieval-tasks": get_worker_waiting_retrieval_tasks,
    "worker-lifetime": get_worker_lifetime,
    "file-concurrent-replicas": get_file_concurrent_replicas,
    "file-sizes": get_file_sizes,
    "file-transferred-size": get_file_transferred_size,
    "file-created-size": get_file_created_size,
    "file-retention-time": get_file_retention_time,
}
