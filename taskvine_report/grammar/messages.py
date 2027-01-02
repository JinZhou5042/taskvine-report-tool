"""The one table of TaskVine debug messages.

Every rule names one message, where it stands in the log, its exact text, and what becomes of every field.  The C
scanner and the Python reference engine are both driven by this table, so a new message needs one new rule and nothing
else.

Where a message stands
    plain   the text right after "vine: ", "tcp: ", "notice: " and so on
    rx      after "rx from HOST (ADDRESS): "
    tx      after "tx to HOST (ADDRESS): ", where every line of a message is taken on its own
    about   after "HOST (ADDRESS) ", a manager remark about one worker
    dns     after "dns: "

Field types in a pattern
    i  whole number      f  decimal number      s  one word      x  any text, also several lines
    w  a worker address, stored as the number of the connection it names at that moment
    _  matched but not stored

A field ends where the text that follows it in the pattern begins for the first time.  The last text of a pattern has to
stand at the end of the message.  Leading blanks of a message are dropped, and {{ and }} stand for braces.

What becomes of a field, given by keyword
    "table.column"   the fact it ends up in, several are separated by commas
    "= message"      it repeats what another message already says
    "- reason"       it is not used, and why
The keyword _ does the same for a message as a whole.
"""

from typing import NamedTuple


class Rule(NamedTuple):
    kind: str  # event table the message goes to
    where: str
    pattern: str
    use: dict  # field name -> what becomes of it, "_" for the message itself
    opens: str  # "worker": a new connection starts.  "block": the next lines belong to this message
    into: str  # the open block whose fields this message fills
    closes: str  # the open block that ends here
    follows: str  # raw text of a given length comes next, for this field of the block, "-" drops it


RULES = []


def rule(kind, where, pattern, opens="", into="", closes="", follows="", **use):
    RULES.append(Rule(kind, where, pattern, use, opens, into, closes, follows))


def same(kind, where, pattern, message, **use):
    """A message that only repeats another one."""
    rule(kind, where, pattern, _="= " + message, **use)


# One rule is one line where it fits, and else its fields begin on the next one.  ruff leaves this part alone.
# fmt: off

# ---------------------------------------------------------------------------------------------------------------------
# The run

rule("manager_start", "plain", "manager start", _="run.start_epoch, run.start_seen")
rule("manager_start", "plain", "manager start on port {port:i} with data port {data_port:_}",
     port="run.port", data_port="- internal port")
rule("manager_end", "plain", "manager end", _="run.duration_s, run.complete")
rule("listening", "plain", "Manager is listening on port {port:i}.", port="run.port")
rule("listening_tcp", "plain", "listening on port {port:_}", _="run.start_seen", port="= listening")
rule("version", "plain", "TaskVine version {version:x}", version="run.version")
rule("built", "plain", "Built by {text:x}", text="run.build")
rule("system", "plain", "System: {text:x}", text="run.system")
rule("configuration", "plain", "Configuration: {text:x}", text="run.build")
rule("timezone", "plain", "manager timezone at startup: local_time={local:x} tz_abbr={name:s} tz_offset={offset:s}",
     local="= the time stamp of the line", name="run.timezone", offset="run.utc_offset_s")
rule("timezone_unknown", "plain", "manager timezone at startup unavailable (localtime_r failed).", _="notices.text")
rule("perf_sample", "plain", "workers connections -- known: {known:i}, connecting: {connecting:i}",
     known="checks.ok", connecting="- connections that did not say yet what they are")
rule("setting", "plain", "Using default disconnect slow workers factor for '{category:x}'.", category="notices.text")
rule("setting", "plain", "Enabling disconnect slow workers for '{category:x}': {factor:f}",
     category="notices.text", factor="notices.text")
rule("setting", "plain", "Disabling disconnect slow workers for '{category:x}'.", category="notices.text")
for _text in ("Peer Transfers enabled", "Peer Transfers disabled", "Recovery tasks enabled", "Recovery tasks disabled",
              "Proportional resources enabled", "Proportional resources disabled",
              "External recovery handling enabled"):
    rule("setting_flag", "plain", _text, _="notices.text")
rule("setting_flag", "plain", "Setting replica placement policy to {policy:x}", policy="notices.text")
rule("log_path", "plain", "log enabled and is being written to {path:_}",
     path="- the only log this product reads is debug")
rule("log_path", "plain", "transactions log enabled and is being written to {path:_}",
     path="- the only log this product reads is debug")
rule("log_path", "plain", "graph log enabled and is being written to {path:_}",
     path="- the only log this product reads is debug")
rule("application", "plain", "APPLICATION {text:x}", text="notices.text")
rule("wait_for_workers", "plain", "Target number of workers reached ({count:i}).", count="notices.text")
rule("round_summary", "plain",
     "round summary: seconds={seconds:f} rounds={rounds:i} round_max_us={max_us:i} step={step:s} step_us={step_us:i}",
     seconds="rounds.seconds", rounds="rounds.rounds", max_us="rounds.longest_s", step="rounds.step",
     step_us="rounds.step_s")

# Object counters at the end of the manager
rule("counters", "plain", "object  created   ref_added  deleted", _="- header of the counters")
rule("counters", "plain", "-----------------------------------", _="- header of the counters")
for _name in ("workers", "replicas", "mounts", "files", "tasks"):
    rule("counters", "plain", _name + " {text:_} ok",
         text="- memory accounting of the manager itself, for TaskVine developers")
    rule("counters", "plain", _name + " {text:_} leaked {count:_}",
         text="- memory accounting of the manager itself, for TaskVine developers",
         count="- memory accounting of the manager itself, for TaskVine developers")
    rule("counters", "plain", _name + " {text:_} total",
         text="- memory accounting of the manager itself, for TaskVine developers")

# ---------------------------------------------------------------------------------------------------------------------
# Worker connections

rule("connected", "plain", "worker {worker:w} connected",
     opens="worker", worker="sessions.address", _="sessions.connected")
same("accepted", "plain", "accepted connection from {ip:_} port {port:_}", "connected",
     ip="= connected", port="= connected")
rule("hello", "rx", "taskvine {protocol:i} {host:s} {os:s} {arch:s} {version:s}",
     protocol="sessions.protocol", host="sessions.host", os="workers.os", arch="workers.arch",
     version="workers.version")
rule("other_client", "rx", "manager_status", _="- a status query, not a worker")
rule("other_client", "rx", "{name:_}_status", name="- a status query, not a worker")
rule("other_client", "rx", "GET {path:_}", path="- a status query, not a worker")
rule("project_name", "rx", "name", opens="block", _="- the worker asks for the project name, part of the hello")
rule("project_name", "tx", "{project:_}",
     into="project_name", closes="project_name", project="- the project name, sent once to a worker that asks for it")
same("welcome", "about",
     "running CCTools version {version:_} on {os:_} (operating system) with architecture {arch:_} is ready", "hello",
     version="= hello", os="= hello", arch="= hello")
same("worker_count", "plain", "{count:_} workers are connected in total now", "connected", count="= connected")
same("worker_count", "plain", "{count:_} workers connected in total now", "removed", count="= removed")
rule("worker_id", "rx", "info worker-id {name:s}", name="workers.name")
rule("lease_end", "rx", "info worker-end-time {end:i}", end="sessions.lease_end")
rule("factory", "rx", "info from-factory {name:s}", name="sessions.factory")
rule("transfer_port", "rx", "transfer-port {port:i}", port="sessions.transfer_port")
rule("transfer_hostport", "rx", "transfer-hostport {host:s} {port:i}",
     host="sessions.transfer_host", port="sessions.transfer_port")
rule("transfer_port_failed", "rx", "info transfer_port_bind_failed", _="= the notice that follows")
rule("worker_warning", "plain", "Worker {host:_} ({worker:w}) could not bind transfer port; peer transfers disabled.",
     host="= hello", worker="notices.session")
rule("feature", "rx", "feature {name:s}", name="sessions.features")
same("feature_found", "plain", "Feature found: {name:_}", "feature", name="= feature")
rule("resources", "rx", "resources", opens="block", _="heartbeats.answered")
rule("resources", "plain", "cores {cores:f}", into="resources", cores="sessions.cores")
rule("resources", "plain", "memory {memory:f}", into="resources", memory="sessions.memory_mb")
rule("resources", "plain", "disk {disk:f}", into="resources", disk="sessions.disk_mb")
rule("resources", "plain", "gpus {gpus:f}", into="resources", gpus="sessions.gpus")
rule("resources", "plain", "workers {workers:_}", into="resources", workers="- always 1 for a worker")
rule("resources", "plain", "tag {tag:i}", into="resources", tag="attempts.seen_at_worker")
rule("resources", "plain", "end", into="resources", closes="resources", _="- end of the block")
same("transfer_host_told", "tx", "manager_transfer_port {port:_}", "manager_start", port="- internal port")

# Heartbeats
rule("check", "tx", "check", _="heartbeats.asked")
same("check_sent", "plain", "Sent keepalive check to worker {host:_} ({address:_})", "check",
     host="= check", address="= check")
rule("alive", "rx", "alive", _="heartbeats.answered")

# Why a worker leaves
rule("idle_request", "rx", "info idle-disconnect-request {seconds:i}", seconds="sessions.idle_timeout_s")
rule("leave_reason", "plain", "Accepting disconnect request from worker {host:_} ({worker:w}).",
     host="= hello", worker="sessions.left_reason")
rule("leave_refused", "plain",
     "Rejecting disconnect request from worker {host:_} ({worker:w}). Has unique file {file:s}",
     host="= hello", worker="notices.session", file="notices.text")
rule("leave_xfer", "plain",
     "Releasing worker {role:s} because of repeated {worker:w} transfer failures: {bad:i}/{total:i}",
     role="sessions.kicked_as", worker="sessions.left_reason", bad="notices.text", total="notices.text")
rule("leave_xfer", "plain", "Releasing worker {worker:w} because {bad:i} transfers from it failed in a row and it "
                            "sent nothing since the last one started",
     worker="sessions.left_reason", bad="notices.text")
for _text in ("hasn't answered a check on its probe link for more than {seconds:i} s",
              "took {what:_}no data for {seconds:i} s",
              "its control queue took and sent no data for {seconds:i} s, though it answers on its probe link"):
    rule("leave_silent", "plain", "Removing worker {host:_} ({worker:w}): " + _text,
         host="= hello", worker="sessions.left_reason", seconds="notices.text", what="- in or out")
rule("lost", "plain", "Removing worker {host:_} ({worker:w}): its link failed",
     host="= hello", worker="sessions.left_reason")
rule("leave_silent", "plain",
     "Removing worker {host:_} ({worker:w}): hasn't responded to keepalive check for more than {seconds:i} s",
     host="= hello", worker="sessions.left_reason", seconds="notices.text")
rule("leave_no_hello", "plain",
     "Removing worker {host:_} ({worker:w}): hasn't sent its initialization in more than {seconds:i} s",
     host="= hello", worker="sessions.left_reason", seconds="notices.text")
rule("leave_slow", "plain", "Removing worker {host:_} ({worker:w}): takes too long to execute the current task - "
                            "{task_s:f} s (average task execution time by other workers is {average_s:f} s)",
     host="= hello", worker="sessions.left_reason", task_s="notices.text", average_s="notices.text")
rule("leave_forsaking", "plain", "Disconnecting worker that keeps forsaking tasks {host:_} ({worker:w}).",
     host="= hello", worker="sessions.left_reason")
rule("leave_unreachable", "plain", "Failed to send keepalive check to worker {host:_} ({worker:w}).",
     host="= hello", worker="sessions.left_reason")
rule("leave_evicted", "plain", "Intentionally evicting worker {host:s}", host="notices.text")
rule("leave_draining", "plain", "draining worker {host:_} ({worker:w}) as max-workers ({limit:i}) has been reached.",
     host="= hello", worker="sessions.left_reason", limit="notices.text")
rule("leave_vacating", "rx", "info vacating {signal:i}", signal="sessions.left_reason")
rule("leave_disk_error", "rx", "info disk_error {disk:f}", disk="sessions.left_reason")
rule("leave_disk_full", "rx", "info disk_exhausted {disk:f}", disk="sessions.left_reason")
rule("leave_memory_full", "rx", "info memory_exhausted {memory:f}", memory="sessions.left_reason")
rule("leave_wall_time", "rx", "info wall_time_exhausted {seconds:i}", seconds="sessions.left_reason")
rule("leave_bad_message", "plain", "Invalid message from worker {host:_} ({worker:w}): {text:x}",
     host="= hello", worker="sessions.left_reason", text="notices.text")
# A library writes its own log to its standard output, each line with a time stamp in this form.  When the library dies,
# such a line can reach the manager in place of a message.  The manager repeats it as an invalid message and drops the
# worker, so the notice and the reason of the leave come from that next line.
rule("library_output", "rx", "{month:i}/{day:i}/{year:i} {hour:i}:{minute:i}:{second:f} {text:_}",
     month="- clock of the library", day="- clock of the library", year="- clock of the library",
     hour="- clock of the library", minute="- clock of the library", second="- clock of the library",
     text="= leave_bad_message")
rule("lost", "plain", "Failed to read from worker {host:_} ({worker:w})", host="= hello", worker="sessions.left_reason")
rule("exit", "tx", "exit", _="sessions.left_reason")
rule("release", "tx", "release", _="sessions.left_reason")
rule("marked", "plain", "worker {host:_} ({worker:w}) marked for removal", host="= hello", worker="sessions.left")
rule("removed", "plain", "worker {host:_} ({worker:w}) removed", host="= hello", worker="sessions.left")
same("removed_table", "plain", "Removing instances of worker from transfer table", "removed")
rule("removed_table", "plain", "Removed {count:_} transfers of worker {worker:_} from the transfer table",
     _="= removed", count="- the open transfers of a session end with it", worker="= removed")
same("disconnected", "plain", "disconnected from {ip:_} port {port:_}", "removed", ip="= removed", port="= removed")
rule("rejected", "plain",
     "rejecting worker ({worker:w}) as it uses protocol {theirs:i}. The manager is using protocol {ours:i}.",
     worker="notices.session", theirs="notices.text", ours="notices.text")
rule("rejected_password", "plain", "worker {worker:w} presented the wrong password", worker="notices.session")
rule("rejected_password", "plain", "worker ({worker:w}) is attempting to use a password, but I do not have one.",
     worker="notices.session")
rule("authenticating", "plain", "worker {worker:_} authenticating", worker="- part of the hello")
rule("authenticating", "plain", "worker {worker:_} completed ssl connection", worker="- part of the hello")
rule("rejected_ssl", "plain", "worker {worker:w} failed ssl connection", worker="notices.session")
_PROBE = "- the second link of a worker, only used to see if it is alive"
rule("probe_link", "plain", "worker {host:_} ({worker:_}) {text:_} its probe link{rest:_}",
     host="= hello", worker=_PROBE, text=_PROBE, rest=_PROBE)
rule("probe_link", "plain", "probe link {text:_}", text=_PROBE)
rule("probe_link", "plain", "tx probe to {text:_}", text=_PROBE)
rule("probe_link", "plain", "rx probe from {text:_}", text=_PROBE)
rule("probe_link", "plain", "Sent a check on the probe link of worker {text:_}", text=_PROBE)
rule("probe_link", "plain", "Failed to send a check on the probe link of worker {text:_}", text=_PROBE)
rule("probe_link", "rx", "probe {name:_}", name=_PROBE)
rule("probe_link", "rx", "info response-timeout {seconds:_}", seconds=_PROBE)
rule("probe_link", "rx", "info connect-back {number:_}", number=_PROBE)
rule("worker_rounds", "plain", "round-stats: worker={worker:w} host={host:_} rounds={rounds:i} "
                               "round_max_us={max_us:i} step={step:s} step_us={step_us:i} window_us={window_us:i}",
     worker="rounds.session", host="= hello", rounds="rounds.rounds", max_us="rounds.longest_s", step="rounds.step",
     step_us="rounds.step_s", window_us="rounds.seconds")
rule("version_mismatch", "plain", "Warning: potential worker version mismatch: worker {host:_} ({worker:w}) is "
                                  "version {theirs:s}, and manager is version {ours:s}",
     host="= hello", worker="notices.session", theirs="notices.text", ours="run.version")
rule("blocked", "plain", "Blocking host {host:s} by {seconds:i} seconds (blocked {times:i} times).",
     host="notices.text", seconds="notices.text", times="notices.text")
rule("blocked", "plain", "Blocking host {host:s} indefinitely.", host="notices.text")
rule("unblocked", "plain", "Clearing hostname {host:s} from blocklist.", host="notices.text")
rule("factory_trimmed", "plain", "Trimmed {count:i} workers from {name:s}", count="notices.text", name="notices.text")
rule("recalling", "plain", "Recalling worker {host:_}'s temp files",
     host="- replication after a loss, its copies are read from the transfers")

# A worker that forgets its state on request, vine-graph branch
rule("state_lost", "plain", "Losing the state of worker {host:_} ({worker:w}) on request",
     host="= hello", worker="notices.session")
rule("state_lost_done", "plain", "worker {host:_} ({worker:w}) lost its state", host="= hello", worker="replicas.end")
rule("state_lost_talk", "tx", "lose {number:_}", number="- part of the simulated loss")
rule("state_lost_talk", "rx", "lost {number:_}", number="- part of the simulated loss")
rule("state_lost_talk", "tx", "connect-back {text:_}", text="- part of the vault")

# ---------------------------------------------------------------------------------------------------------------------
# Task descriptions

rule("task", "tx", "task {task:i}", opens="block", task="attempts.task", _="attempts.dispatched")
rule("mini_task", "tx", "mini_task {source:s} {file:s} {level:i} {size:_} {mode:_}",
     opens="block", source="files.path", file="files.name", level="files.cache_level", size="- not known before it ran",
     mode="- file permission bits")
for _block in ("task", "mini_task"):
    rule(_block, "tx", "cmd {length:_}", into=_block, follows="command", length="= the command text")
    rule(_block, "tx", "end", into=_block, closes=_block, _="= the state change that follows")
    rule(_block, "tx", "category {category:x}", into=_block, category="tasks.category")
    rule(_block, "tx", "cores {cores:f}", into=_block, cores="attempts.cores")
    rule(_block, "tx", "gpus {gpus:f}", into=_block, gpus="attempts.gpus")
    rule(_block, "tx", "memory {memory:f}", into=_block, memory="attempts.memory_mb")
    rule(_block, "tx", "disk {disk:f}", into=_block, disk="attempts.disk_mb")
    rule(_block, "tx", "end_time {end_time:f}", into=_block, end_time="tasks.end_time")
    rule(_block, "tx", "wall_time {wall_time:f}", into=_block, wall_time="tasks.wall_time_limit_s")
    rule(_block, "tx", "env {length:_}",
         into=_block, follows="-", length="- environment of the command, may hold secrets")
    rule(_block, "tx", "groupid {group:_}", into=_block, group="- a scheduling hint")
    rule(_block, "tx", "needs_library {needs_library:s}", into=_block, needs_library="tasks.library")
    rule(_block, "tx", "provides_library {provides_library:s}", into=_block, provides_library="tasks.library")
    rule(_block, "tx", "function_slots {slots:i}", into=_block, slots="attempts.slots")
    rule(_block, "tx", "func_exec_mode {mode:i}", into=_block, mode="libraries.mode")
    rule(_block, "tx", "library_pool {pool:i}", into=_block, pool="- group of the program for its libraries")
rule("task_input", "tx", "infile {file:s} {name:s} {flags:_}",
     into="*", file="task_files.file", name="task_files.name", flags="- mount flags, they do not change what happened")
rule("task_output", "tx", "outfile {file:s} {name:s} {flags:_}",
     into="*", file="task_files.file", name="task_files.name", flags="- mount flags, they do not change what happened")
same("task_tx", "about", "busy on '{command:_}'", "task", command="= the command of the task")
rule("task_send_failed", "plain", "Failed to send task {task:i} to worker {host:_} ({worker:w}).",
     task="tasks.reason, attempts.reason", host="= hello", worker="notices.session")
same("batch", "plain", "Sent batch of {count:_} tasks to worker {host:_}", "task", count="= task", host="= task")

# ---------------------------------------------------------------------------------------------------------------------
# Task states and results

rule("state", "plain", "Task {task:i} state change: {old:s} ({from_state:i}) to {new:s} ({to_state:i})",
     task="tasks.task", old="attempts.dispatched, attempts.end, waits.start",
     from_state="attempts.dispatched, attempts.end, waits.start", new="attempts.dispatched, attempts.end, waits.start",
     to_state="attempts.dispatched, attempts.end, waits.start")
rule("complete", "rx",
     "complete {result:i} {exit_code:i} {stdout_bytes:i} {inline:_} {exec_start:i} {exec_end:i} {sandbox:i} {task:i}",
     result="attempts.result_code", exit_code="attempts.exit_code", stdout_bytes="attempts.stdout_bytes",
     inline="- stdout bytes sent with this message, part of stdout_bytes", exec_start="attempts.exec_start",
     exec_end="attempts.exec_end", sandbox="attempts.sandbox_mb", task="attempts.task")
rule("tasks_running", "rx", "info tasks_running {count:_}", count="- function calls and libraries together")
rule("done_in", "about", "done in {seconds:_} total tasks {count:i} average {average:_}",
     _="attempts.result", seconds="- from the start of the sending to the end of the fetching",
     count="checks.ok", average="- a mean of the manager")
rule("kill", "tx", "kill {task:i}", task="attempts.reason")
rule("available_results", "rx", "available_results", _="- a hint to fetch results, the complete message follows")
rule("send_results", "tx", "send_results {count:_}", count="- asks for the complete messages that follow")
same("reading_results", "plain", "Reading result(s) from {host:_} ({worker:_})", "complete",
     host="= complete", worker="= complete")
rule("recovery", "plain", "Submitted recovery task {task:i} ({command:_}) to re-create lost temporary file {file:s}.",
     task="tasks.kind", command="= the command of the task", file="tasks.recovers")
rule("node", "plain", "submitted node {node:i} as task {task:i}", node="tasks.node", task="tasks.node")
rule("node_note", "plain", "node {node:i} {text:x}", node="notices.text", text="notices.text")
rule("node_note", "plain", "completed node {node:i} without a task", node="notices.text")
rule("node_released", "plain", "removed node {node:_}", node="- the program took it out of the graph")
rule("run_note", "plain", "looked for lost outputs in {us:i} us: {count:i} nodes will read some",
     us="notices.text", count="notices.text")
rule("run_note", "plain", "going on from {directory:x}, where earlier runs completed {count:i} tasks",
     directory="notices.text", count="notices.text")
rule("run_note", "plain", "the run is stuck: {text:x}", text="notices.text")
rule("run_note", "plain", "vine_graph run failed: {text:x}", text="notices.text")
rule("run_note", "plain", "{node:x}; it waits for a larger Worker", node="notices.text")
rule("run_note", "plain",
     "{text:x} (printed once, for a task that the program does not hold; its progress counts them all)",
     text="notices.text")
rule("node_released", "plain", "released node {node:_}", node="- end of a graph node, the task states say it already")

_REASON = "tasks.reason, attempts.reason"
rule("reason_end_time", "plain", "task {task:i} has exceeded its end time", task=_REASON)
rule("reason_no_library", "plain", 'task {task:i} does not match any submitted library named "{library:s}"',
     task=_REASON, library="notices.text")
rule("reason_too_many_slots", "plain",
     "function call {task:i} needs {slots:i} slots, but every instance of library {library:s} has {has:i} slots",
     task=_REASON, slots="notices.text", library="notices.text", has="notices.text")
rule("reason_input_missing", "plain", "task {task:i} has an input that keeps failing at its origin", task=_REASON)
rule("reason_retries", "plain", "task {task:i} has used all its retries", task=_REASON)
rule("reason_fixed_location", "plain", "task {task:i} does not have a needed fixed location input file", task=_REASON)
rule("reason_fixed_location", "plain", "Missing fixed_location dependencies for task: {task:i}", task=_REASON)
rule("reason_exhausted", "plain", "Task {task:i} exhausted resources on {host:_} ({worker:w}): {limits:x}",
     task=_REASON, host="= hello", worker="= the session of the attempt", limits="attempts.detail")
rule("reason_exhausted", "plain",
     "Task {task:i} exhausted resources on {host:_} ({worker:w}), but not resource usage was available.",
     task=_REASON, host="= hello", worker="= the session of the attempt")
rule("exhausted_final", "plain", "Task {task:i} failed given max resource exhaustion.", task="notices.task")
rule("exhausted_retry", "plain", "Task {task:i} resubmitted using new resource allocation.", task="notices.task")
rule("reason_sandbox", "plain", "Task {task:i} exhausted disk sandbox on {host:_} ({worker:w}).",
     task=_REASON, host="= hello", worker="= the session of the attempt")
rule("exhausted_final", "plain", "Task {task:i} failed given max disk limit for sandbox.", task="notices.task")
rule("reason_slow", "plain", "Task {task:i} is taking too long. Removing from worker.", task=_REASON)
rule("lost_worker_try", "plain", "task {task:i} lost worker {host:_} ({worker:w}): {used:i} of {limit:i} tries used",
     task="attempts.reason", host="= hello", worker="= the session of the attempt",
     used="- a count of the manager, which leaves out some attempts", limit="tasks.max_tries")
rule("short_run", "plain", "Task {task:i} ran for a very short time and exited with code {exit_code:i}.",
     task="notices.task", exit_code="= complete")
for _text in ("This usually means that the task's command is not an executable,",
              "or that the worker's scratch directory is on a no-exec partition.",
              "This usually means that the task's command could not be found, or that",
              "it uses a shared library not available at the worker, or that",
              "it uses a version of the glibc different than the one at the worker.",
              "This usually means that the task's command had a segmentation fault,",
              "either because it has a memory access error (segfault), or because",
              "it uses a version of a shared library different from the one at the worker."):
    rule("short_run_help", "plain", _text, _="- explains the message before it")
rule("unknown_completion", "plain",
     "Unknown task completion from worker {host:_} ({worker:w}): no task {task:i} assigned to worker. Ignoring result.",
     host="= hello", worker="notices.session", task="notices.task")
rule("submitted_twice", "plain", "vine_submit: {text:x}", text="notices.text")
rule("not_found", "plain", "Task with id {task:i} is not found in manager.", task="notices.task")
rule("not_found", "plain", "Task with tag {tag:x} is not found in manager.", tag="notices.text")
rule("lost_output", "plain", "Failed to receive output from worker {host:_} ({worker:w}).",
     host="= hello", worker="notices.session")

# Why tasks wait
rule("unfit", "plain", "There are tasks that cannot fit any currently connected worker:", _="notices.text")
rule("unfit_detail", "plain", "{count:i} waiting task(s) need more than {limit:x}",
     count="notices.text", limit="notices.text")
rule("unfit_detail", "plain", "{count:i} waiting function call(s) need up to {limit:x}",
     count="notices.text", limit="notices.text")
rule("unfit_detail", "plain", "{count:i} waiting task(s) read up to {limit:x}",
     count="notices.text", limit="notices.text")
rule("reason_input_lost", "plain", "task {task:i} needs temp file {file:s}, which was lost",
     task=_REASON, file="notices.text")
rule("waits_for_file", "plain", "task {task:i} has no ready transfer source for temp {file:s}",
     task="notices.task", file="notices.text")
rule("held_alone", "plain", "task {task:i} was charged a lost worker and waits for {worker:s} to run nothing else",
     task="notices.task", worker="notices.text")

# ---------------------------------------------------------------------------------------------------------------------
# Libraries

rule("library_update", "rx", "info library-update {task:i} {state:i}",
     task="libraries.library", state="libraries.started")
rule("library_failed", "plain", "Task {task:i} library {library:s} failed",
     task="libraries.end_reason", library="= the library of the task")
rule("library_failed_on", "plain", "Library {library:s} failed on worker {host:_} ({worker:w}){hint:_}",
     hint="- where to look", library="= the message before it", host="= hello", worker="= the message before it")
rule("library_log", "plain", ", check the library log file {path:_}", path="- a file of the manager machine")
rule("library_log", "plain", ", enable watch-library-logfiles for debug", _="- a hint for the reader of the log")
rule("library_given_up", "plain",
     "library {library:s} has reached the maximum failure count {count:i}, it has been removed",
     library="notices.text", count="notices.text")
rule("library_removed", "plain", "All instances and the template for library {library:s} have been removed",
     library="notices.text")
rule("library_corrupt", "plain", "Library {task:i} update message is corrupt.", task="notices.task")

# ---------------------------------------------------------------------------------------------------------------------
# Files at workers

_KIND = "files.kind, replicas.source"
rule("cache_update", "rx",
     "cache-update {file:s} {type:i} {level:i} {size:i} {mtime:_} {transfer_us:i} {start_us:i} {transfer:s}",
     file="replicas.file", type=_KIND, level="files.cache_level", size="replicas.bytes",
     mtime="- modification time of the original", transfer_us="transfers.seconds", start_us="transfers.started",
     transfer="replicas.transfer")
rule("cache_invalid", "rx", "cache-invalid {file:s} {length:_} {transfer:s}",
     file="transfers.result", length="= the error text", transfer="transfers.result")
# Without the name of a transfer the file was in the cache of the worker and is not valid any more
rule("cache_broken", "rx", "cache-invalid {file:s} {length:_}", file="notices.text", length="= the error text")
rule("invalidated", "about", "invalidated {file:s} with error: {error:x}",
     file="= cache_invalid", error="transfers.error, notices.text")
rule("unlink", "tx", "unlink {file:s}", file="replicas.end")
rule("needs_file", "about", "needs file {path:x} as {name:_}", path="files.path", name="= task_input")
same("needs_buffer", "about", "needs buffer as {name:_}", "put", name="= task_input")
same("needs_buffer", "about", "needs fetched temp file as {name:_}", "put", name="= task_input")
rule("mini_source", "about", "will produce {name:_} via mini task", name="= mini_task")
same("will_get", "about", "will get {name:_} from url {url:_}", "puturl", name="= task_input", url="= puturl")
same("will_use", "about", "will use temp file {name:_}", "task_input", name="= task_input")

# Sends of the manager
rule("put", "tx", "put {file:s} {level:i} {size:i}",
     file="transfers.file", level="files.cache_level", size="transfers.bytes", _="transfers.started")
rule("put", "tx", "put {file:s} {level:i} {size:i} {type:i}",
     file="transfers.file", level="files.cache_level", size="transfers.bytes", type="files.kind", _="transfers.started")
rule("put_item", "tx", "file {name:s} {size:_} {mode:_} {mtime:_}",
     name="= put", size="= put", mode="- file permission bits", mtime="- modification time")
rule("put_item", "tx", "dir {name:s} {mode:_} {mtime:_}",
     name="= put", mode="- file permission bits", mtime="- modification time")
rule("put_item", "tx", "end", _="- end of a directory")
rule("put_item", "tx", "symlink {name:s} {length:_}", name="= put", length="= put")
rule("received", "about", "received {megabytes:_} MB in {seconds:f}s ({speed:_}) average {average:_}",
     megabytes="= put", seconds="transfers.seconds", speed="= size over time", average="= size over time")
rule("put_failed", "about", "failed to send {name:x} ({bytes:i} bytes sent).",
     name="transfers.error", bytes="transfers.error")
rule("send_estimate", "about", "using {source:_} average transfer rate of {speed:_} MB/s",
     source="- how the manager set its own time limit", speed="- how the manager set its own time limit")
rule("send_estimate", "about", "will try up to {seconds:_} seconds to transfer this {megabytes:_} MB file.",
     seconds="- the time limit, a miss shows as a failed transfer", megabytes="= the size")

# Fetches of a worker from another worker or from a url
for _name in ("puturl", "puturl_now"):
    rule(_name, "tx", _name + " {url:s} {file:s} {level:i} {size:i} {mode:_} {transfer:s}",
         url="transfers.source_session, transfers.route", file="transfers.file", level="files.cache_level",
         size="transfers.bytes", mode="- file permission bits", transfer="transfers.requested", _="transfers.purpose")
    rule(_name, "tx", _name + " {url:s} {file:s} {level:i} {size:i} {type:i} {mode:_} {transfer:s}",
         url="transfers.source_session, transfers.route", file="transfers.file", level="files.cache_level",
         size="transfers.bytes", type="files.kind", mode="- file permission bits", transfer="transfers.requested",
         _="transfers.purpose")
same("replicating", "plain", "replicating {file:_} from {source:_} to {dest:_}", "puturl_now",
     file="= puturl_now", source="= puturl_now", dest="= puturl_now")
rule("replicas_needed", "plain", "Found {count:_} workers holding {file:_}, {needed:_} replicas needed",
     count="- a plan, the copies follow", file="- a plan, the copies follow", needed="- a plan, the copies follow")
rule("source_skipped", "plain", "Skipping worker source after recent failure : {host:s}", host="source_skips.host")
rule("fetch_failed", "plain", "Unable to transfer a READY replica from {source_host:_} ({source:w}) to {dest_host:_} "
                              "({dest:w}) for file {file:s}",
     source_host="= hello", source="transfers.source_session", dest_host="= hello", dest="= cache_invalid",
     file="= cache_invalid")
rule("failure_count", "plain",
     "Setting transfer failure ({streak:_},{bad:_}/{total:_}) timestamp on {role:_} worker: {host:_}",
     streak="= counted from the transfers", bad="= counted from the transfers", total="= counted from the transfers",
     role="= counted from the transfers", host="= counted from the transfers")
rule("origin_failing", "plain", "{path:x} failed {times:i} times in a row at its origin, so tasks that need it "
                                "return as input missing, and the last error was {error:x}",
     path="notices.text", times="notices.text", error="notices.text")
rule("fetched_unreadable", "plain", "temp file {file:s} could not be read from {source:x}",
     file="notices.text", source="notices.text")
rule("already_there", "plain", "cannot {what:s} {file:s} at {address:_}. Already at worker.",
     what="notices.text", file="notices.text", address="= the session of the line before")
rule("already_there", "plain", "cannot put mini_task {file:s} at {address:_}. Already at worker.",
     file="notices.text", address="= the session of the line before")

# Fetches of the manager from a worker
for _name in ("get", "getfile"):
    rule("get", "tx", _name + " {file:s}", file="transfers.file", _="transfers.started")
rule("sending_back", "about", "sending back {file:s} to {path:x}", file="= get", path="files.path")
rule("get_header", "rx", "file {name:s} {size:i} {mode:_} {mtime:_}",
     name="transfers.file", size="transfers.bytes", mode="- file permission bits", mtime="- modification time")
rule("get_header", "rx", "dir {name:s} {mode:_} {mtime:_}",
     name="= get", mode="- file permission bits", mtime="- modification time")
rule("get_header", "rx", "symlink {name:s} {length:_}", name="= get", length="= get")
rule("get_header", "rx", "end", _="- end of a directory")
rule("get_error", "rx", "error {name:s} {code:i}", name="transfers.file", code="transfers.error")
same("receiving_file", "plain", "Receiving file {path:_} (size: {size:_} bytes) from {address:_} ({host:_}) ...",
     "get_header",
     path="= sending_back", size="= get_header", address="= get_header", host="= get_header")
same("receiving_file", "plain", "Receiving buffer {path:_} (size: {size:_} bytes) from {address:_} ({host:_}) ...",
     "get_header",
     path="= sending_back", size="= get_header", address="= get_header", host="= get_header")
rule("get_done", "about", "sent {megabytes:_} MB in {seconds:f}s ({speed:_}) average {average:_}",
     megabytes="= get_header", seconds="transfers.seconds", speed="= size over time", average="= size over time")
rule("get_failed", "about", "failed to return output {file:s} to {path:_}",
     file="transfers.result", path="= sending_back")
rule("get_failed", "plain", "{worker:w} ({host:_}) failed to return output {file:s} to {path:_}",
     worker="= get", host="= hello", file="transfers.result", path="= sending_back")
rule("get_unreadable", "plain", "{host:_} ({worker:w}): could not access requested file {file:s} ({error:x})",
     host="= hello", worker="= get_error", file="= get_error", error="transfers.error")
rule("get_unreadable", "plain", "{host:_} ({worker:w}): could not access buffer {file:s} ({error:x})",
     host="= hello", worker="= get_error", file="= get_error", error="transfers.error")

# Standard output of tasks
rule("send_stdout", "tx", "send_stdout {task:i}", task="transfers.task", _="transfers.started")
rule("stdout_header", "rx", "stdout {task:i} {size:i}", task="transfers.task", size="transfers.bytes")
rule("stdout_start", "plain",
     "Receiving stdout of task {task:i} (size: {size:i} bytes) from {address:_} ({host:_}) ...",
     task="transfers.task", size="transfers.bytes", address="= complete", host="= complete")
same("stdout_done", "plain", "Retrieved {size:_} bytes from {host:_} ({worker:w})", "stdout_start",
     size="= stdout_start", host="= hello", worker="= stdout_start")
same("stdout_done", "plain", "Retrieved {size:_} bytes of stdout of task {task:i} from {host:_} ({worker:w})",
     "complete",
     size="= complete", task="= complete", host="= hello", worker="= complete")
rule("stdout_cut", "plain", "Dropping the remaining {bytes:i} bytes of the stdout of task {task:i} since stdout "
                            "length is limited to {limit:i} bytes.",
     bytes="notices.text", task="notices.task", limit="notices.text")
rule("stdout_short", "plain",
     "Failure: actual received stdout size ({actual:i} bytes) is different from expected ({expected:i} bytes).",
     actual="notices.text", expected="notices.text")
rule("watch_update", "rx", "update {task:_} {path:_} {offset:_} {length:_}",
     task="- live view of a running task", path="- live view of a running task", offset="- live view of a running task",
     length="- live view of a running task")

# Files at the manager
rule("file_delete", "plain", "vine_file_delete: deleting {path:x} on reference count took: {seconds:_}s",
     path="files.deleted", seconds="- always about a millisecond")
rule("file_delete_twice", "plain", "vine_file_delete: prevented multiple-free of file: {path:x}", path="notices.text")
rule("file_changed", "plain", "input file {path:x} was modified by someone in the middle of the workflow! Workers "
                              "may use different versions of the file.",
     path="notices.text")
rule("file_missing", "plain", "input file {path:x} couldn't be accessed: {error:x}",
     path="notices.text", error="notices.text")
rule("file_cacheable", "plain",
     "File {path:x} is not marked as a cachable file, but it is used by more than one task. Marking as cachable.",
     path="notices.text")
rule("manager_disk", "plain", "Could not receive file {path:x}, not enough disk space ({bytes:i} bytes needed)",
     path="notices.text", bytes="notices.text")
rule("manager_disk", "plain", "Could not write file {path:x}: {error:x}", path="notices.text", error="notices.text")
rule("url_check", "plain", "fetching headers for url {url:_}", url="- lookup of a cache name")
rule("url_check", "plain", "using checksum method {method:_} for url {url:_}",
     method="- lookup of a cache name", url="- lookup of a cache name")
rule("url_check_failed", "plain", "invalid URL properties {value:_} for url {url:x}",
     value="- internal code", url="notices.text")
rule("url_check_failed", "plain", "Unable to fetch properties of url {url:x}! Continuing optimistically..",
     url="notices.text")

# The vault of the vine-graph branch keeps copies of outputs at the manager
rule("send_url", "tx", "sendurl {file:s} {url:_} {transfer:s}",
     file="transfers.file", url="- the vault of this manager", transfer="transfers.requested", _="transfers.purpose")
rule("send_url_done", "rx", "sent {transfer:s} {code:i}", transfer="transfers.ended", code="transfers.result")
same("send_url_failed", "about", "could not send a file to a url: curl exit status {code:_}", "send_url_done",
     code="= send_url_done")
rule("vault_asks", "plain", "vault asks for {file:s} of {size:i} bytes", file="= send_url", size="transfers.bytes")
rule("vault_asks", "plain", "vault asks for {file:s} of {size:i} bytes, which the program reads",
     file="= send_url", size="transfers.bytes")
rule("vault_stored", "plain", "vault stored {file:s}", file="transfers.ended")
rule("vault_failed", "plain", "vault did not get {file:s}", file="transfers.result")
rule("vault_gives_up", "plain", "vault gives up {file:s}", file="transfers.ended")
rule("vault_note", "plain", "vault hit in the shared tier: task {task:_} file {file:_}",
     task="= puturl from the manager", file="= puturl from the manager")
rule("vault_note", "about", "needs vault file {file:_} as {name:_}", file="= put", name="= task_input")
rule("vault_note", "plain", "vault entry {text:_}", text="- where the manager keeps a copy")
rule("vault_note", "plain", "vault: {text:_}", text="- where the manager keeps a copy")
rule("vault_note", "tx", "vault-store {text:_}", text="- a worker writes to shared storage by itself")
rule("vault_note", "rx", "vault-stored {text:_}", text="- a worker writes to shared storage by itself")
rule("vault_note", "plain", "the vault{text:x}", text="notices.text")
rule("vault_note", "plain",
     "the port range has no free port for the copies of outputs, so workers must reach port {port:i}",
     port="notices.text")
rule("vault_note", "plain", "checkpoint cut {text:x}", text="notices.text")
rule("vault_note", "plain", "large outputs complete faster than the vault anchors them {text:x}", text="notices.text")
rule("vault_note", "plain", "checkpoint-sync: {text:x}", text="notices.text")
rule("checkpoint_failed", "plain", "checkpoint {file:s}: Failed {text:_}",
     file="transfers.result", text="- which file of the manager")
rule("checkpoint_failed", "plain", "checkpoint {file:s}: cancelled {text:_}",
     file="transfers.result", text="- the reason")
rule("checkpoint_failed", "plain", "checkpoint {file:s}: its Worker did not connect back", file="transfers.result")
rule("vault_note", "plain", "checkpoint connected back: {file:_}", file="= checkpoint_start")
rule("vault_note", "plain", "checkpoint of {file:_} wait{text:_}",
     file="- a plan, the transfer follows", text="- a plan, the transfer follows")
rule("vault_note", "plain", "abandoning the transfer of {file:_} from removed worker {source:_} to {dest:_}",
     file="= removed", source="= removed", dest="= removed")
rule("vault_hit", "plain", "vault hit: task {task:_} file {file:_}",
     task="= puturl from the manager", file="= puturl from the manager")
rule("checkpoint_queued", "plain", "checkpoint queued: {file:_} node {node:_} runtime_us={text:_}",
     file="- a plan, the transfer follows", node="- a plan, the transfer follows",
     text="- a plan, the transfer follows")
rule("checkpoint_waits", "plain", "checkpoint waits for readers: {file:_} node {node:_} readers={count:_}",
     file="- a plan, the transfer follows", node="- a plan, the transfer follows",
     count="- a plan, the transfer follows")
rule("checkpoint_withdrawn", "plain", "checkpoint withdrawn: {file:_}", file="- a plan that was dropped")
rule("checkpoint_start", "plain", "checkpoint started: {file:s} from {source:s} size={size:i} {text:_}",
     file="transfers.file", source="transfers.source_session", size="transfers.bytes", text="- state of the vault")
rule("checkpoint_end", "plain", "checkpoint complete: {file:s} {text:_}",
     file="transfers.ended", text="- state of the vault")
rule("checkpoint_failed", "plain", "checkpoint failed: {file:s} {text:_}",
     file="transfers.result", text="- state of the vault")
rule("checkpoint_failed", "plain", "checkpoint cancelled: {file:s} {text:_}",
     file="transfers.result", text="- state of the vault")
rule("vault_note", "plain", "checkpoint temp-{file:_}: {text:_}",
     file="- a plan, the transfer follows", text="- a plan, the transfer follows")
rule("inline_get", "tx", "inline-get {file:_} {limit:_}", file="= checkpoint_start", limit="- internal limit")
rule("inline_get", "rx", "inline-data {file:_} {size:_} {mode:_}",
     file="= checkpoint_start", size="= checkpoint_start", mode="- file permission bits")
rule("link_talk", "plain", "tx: {text:_}",
     text="- transfer between the vault and a worker, reported by the vault lines")
rule("link_talk", "plain", "rx: {text:_}",
     text="- transfer between the vault and a worker, reported by the vault lines")

# ---------------------------------------------------------------------------------------------------------------------
# Resource monitor and categories

rule("allocation", "plain", "Updating first allocation '{category:x}':",
     category="- the measured limits follow without a task number")
rule("allocation", "plain", "From max resources '{category:x}':",
     category="- the measured limits follow without a task number")
rule("allocation", "plain", "{{{text:_}}}", text="- limits of a category, not tied to a task")
rule("monitor", "plain", "monitoring process: {pid:_}", pid="- the monitor of the manager itself")
rule("monitor_found", "plain", "locating resource monitor executable...", _="attempts.reason")
rule("monitor", "plain", "shellcode {text:_}", text="- setup of the resource monitor")
rule("monitor", "plain", "command exec: {text:_}", text="- setup of the resource monitor")
rule("monitor", "plain", "trying executable {text:_}", text="- setup of the resource monitor")

# ---------------------------------------------------------------------------------------------------------------------
# Catalog, name lookup, and links

_CATALOG = "- traffic with the catalog server, not part of the run"
rule("catalog", "plain", "Advertising manager status to the catalog server(s) at {hosts:_} ...", hosts=_CATALOG)
rule("catalog", "plain", "sending update via {text:_}", text=_CATALOG)
rule("catalog", "plain", "compressed update message {text:_}", text=_CATALOG)
rule("catalog", "plain", "connecting to {ip:_} port {port:_}", ip=_CATALOG, port=_CATALOG)
rule("catalog", "plain", "made connection to {ip:_} port {port:_}", ip=_CATALOG, port=_CATALOG)
rule("catalog", "plain", "connection to {text:_} failed{rest:_}", text=_CATALOG, rest=_CATALOG)
rule("catalog", "dns", "looking up name {name:_}", name=_CATALOG)
rule("catalog", "dns", "looking up addr {name:_}", name=_CATALOG)
rule("catalog", "dns", "{name:_} is {ip:_}", name=_CATALOG, ip=_CATALOG)
rule("catalog", "plain", "Sending resource description to manager:", _=_CATALOG)
rule("catalog", "plain", "unable to contact catalog{text:_}", text=_CATALOG)
rule("catalog", "plain", "Retrieving factory info from catalog server(s) at {hosts:_} ...", hosts=_CATALOG)
rule("catalog", "plain", "Failed to retrieve factory info from catalog server(s) at {hosts:_}.", hosts=_CATALOG)
rule("catalog", "dns", "couldn't look up {text:_}", text=_CATALOG)
rule("catalog", "plain", "failed to connect to {text:_}", text=_CATALOG)
rule("catalog", "plain", "querying catalog {text:_}", text=_CATALOG)
_PASSWORD = "- the password check of a worker"
for _text in ("sending challenge data", "receiving peer's challenge data", "sending my response",
              "getting peer's response", "peer did not send correct response", "peer did not accept my response",
              "peer sent correct response", "peer accepted my response"):
    rule("password", "plain", _text, _=_PASSWORD)
rule("ssl", "plain", "accepting ssl state for {text:_}", text="- encryption of a link")
rule("ssl", "plain", "setting certificate and key", _="- encryption of a link")
rule("ssl", "plain", "deleting context from {text:_}", text="- encryption of a link")
rule("ssl", "plain", "clearing state from {text:_}", text="- encryption of a link")
rule("staging_deleted", "plain", "deleting {path:_}", path="- cleanup at the end of the manager")
rule("exposed", "plain", "warning: {text:x}", text="notices.text")

# ---------------------------------------------------------------------------------------------------------------------
# Things that went wrong at the manager, worth a line in the list of notices
for _text in ("could not", "Could not", "couldn't", "Couldn't", "unable to", "Unable to", "Cannot", "cannot",
              "Failed to", "Warning:", "Error:", "Invalid", "invalid", "Unknown", "unexpected data",
              "skipping unusual file:", "Received item size", "Cache name could not",
              "vine_current_transfers_set_failure:", "vine_task_delete:"):
    rule("manager_error", "plain", _text + " {text:x}", text="notices.text")
rule("manager_error", "plain", "{host:_} ({worker:w}): sent invalid response to {text:x}",
     host="= hello", worker="notices.session", text="notices.text")
rule("manager_error", "plain", "Could no {text:x}", text="notices.text")
rule("manager_error", "plain", "worker {host:_} ({worker:w}) sent {text:x}",
     host="= hello", worker="notices.session", text="notices.text")
rule("manager_error", "plain", "task {task:i} at worker {host:_} found in illegal state {text:x}",
     task="notices.task", host="= hello", text="notices.text")
rule("manager_error", "plain",
     "{function:s}: transfer record for file {file:s} with id {id:_} is found, but {side:_} worker is null",
     function="notices.text", file="notices.text", id="- number of the transfer",
     side="- source or destination, in the text")
rule("manager_error", "plain", "unexpected file type: {text:x}", text="notices.text")
for _text in ("invalid null argument.", "unsupported output file type", "context_file cannot be null",
              "monitor_snapshot_file cannot be null"):
    rule("manager_error", "plain", "{function:s}: " + _text, function="notices.text")
rule("manager_error", "plain", "{function:s}: invalid remote name {name:x}: cannot start with a slash.",
     function="notices.text", name="notices.text")
rule("last_task", "plain", "Final task received from worker {host:_}, shutting down.",
     host="- the end of a worker that was told to leave")
rule("setup", "plain", "truncating watched output file {path:_}", path="- setup of a run")
rule("setup", "plain", "Assigned task to group {group:_}", group="- a scheduling hint")
rule("setup", "plain", "Create task with group {group:_}", group="- a scheduling hint")
rule("setup", "plain", "Sending project name to worker ({worker:_})", worker="= project_name")
rule("transfer_table", "plain", "-----------------TRANSFER-TABLE--------------------",
     _="- a dump for TaskVine developers")
rule("transfer_table", "plain", "-----------------END-------------------------------",
     _="- a dump for TaskVine developers")
rule("transfer_table", "plain", "{transfer:s} : source: {text:_} url: {url:_}",
     transfer="- a dump for TaskVine developers", text="- a dump for TaskVine developers",
     url="- a dump for TaskVine developers")
