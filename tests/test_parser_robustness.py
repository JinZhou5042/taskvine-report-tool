"""Regression tests for debug-log robustness of the TaskVine log parser."""

import tempfile
import unittest
from pathlib import Path

from taskvine_report.vine_parse.data_parser import DataParser, PROBE_LINK_RE, WRONG_PASSWORD_RE
from taskvine_report.vine_parse.manager_info import ManagerInfo
from taskvine_report.vine_parse.metric_facts import _bucket_rows, _debug_status_outcome
from taskvine_report.vine_parse.worker_info import WorkerInfo


ADDR = "10.0.0.1:9000"
HOST = "w1.example.org"


def line(clock, text, pid=100):
    return f"2026/08/19 {clock} vine_manager[{pid}]{text}\n"


def run_head(pid=100, clock="12:00:00.00"):
    return (
        line(clock, "vine: manager timezone at startup: local_time=2026-08-19 12:00:00 "
             "tz_abbr=UTC tz_offset=+0000", pid)
        + line(clock, "tcp: listening on port 9123", pid)
        + line(clock, "vine: manager start", pid)
    )


def connect(addr=ADDR, pid=100, clock="12:00:01.00"):
    return line(clock, f"vine: worker {addr} connected", pid) + "".join(
        line(clock, text, pid) for text in (
            f"vine: rx from {HOST} ({addr}): resources", "vine: cores 4", "vine: memory 4096",
            "vine: disk 1000", "vine: gpus 0", "vine: end",
        )
    )


def task_lifecycle(task_id=1, pid=100, cmd="python run.py"):
    return (
        connect(pid=pid)
        + line("12:00:02.00", f"vine: Task {task_id} state change: INITIAL (0) to READY (1)", pid)
        + line("12:00:03.00", f"vine: tx to {HOST} ({ADDR}): task {task_id}", pid)
        + line("12:00:03.00", f"vine: tx to {HOST} ({ADDR}): cores 1", pid)
        + line("12:00:03.00", f"vine: tx to {HOST} ({ADDR}): end", pid)
        + line("12:00:03.00", f"vine: {HOST} ({ADDR}) busy on '{cmd}'", pid)
        + line("12:00:03.00", f"vine: Task {task_id} state change: READY (1) to RUNNING (2)", pid)
    )


def complete(task_id=1, pid=100):
    return (
        line("12:00:05.00", f"vine: rx from {HOST} ({ADDR}): complete 0 0 0 0 "
             f"1787140803123456 1787140804654321 0 {task_id}", pid)
        + line("12:00:05.00", f"vine: Task {task_id} state change: RUNNING (2) to WAITING_RETRIEVAL (3)", pid)
    )


class ParserRobustnessTest(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)

    def tearDown(self):
        self.tempdir.cleanup()

    def parse(self, debug_text, name="run", transactions_text=None):
        run = self.root / name
        (run / "vine-logs").mkdir(parents=True)
        (run / "vine-logs" / "debug").write_text(debug_text, encoding="utf-8")
        if transactions_text is not None:
            (run / "vine-logs" / "transactions").write_text(transactions_text, encoding="utf-8")
        parser = DataParser(str(run))
        parser.parse_logs()
        return parser

    def test_truncated_last_line_is_dropped_and_marks_run_partial(self):
        text = run_head() + task_lifecycle() + line("12:00:05.00", f"vine: rx from {HOST} ({ADDR}): complete 40")
        text = text.rstrip("\n")
        parser = self.parse(text)
        self.assertEqual(parser.diagnostics.data["status"], "PARTIAL")
        self.assertIn("truncated_last_line", parser.diagnostics.data["partial_reasons"])
        self.assertEqual(parser.skipped_records["truncated_last_line"], 1)
        self.assertIn((1, 1), parser.tasks)

    def test_truncated_complete_inside_the_log_still_fails(self):
        text = run_head() + task_lifecycle() + line("12:00:05.00", f"vine: rx from {HOST} ({ADDR}): complete 40")
        text += line("12:00:06.00", "vine: manager end")
        with self.assertRaises(Exception):
            self.parse(text)

    def test_exhausted_resources_is_recognized_before_worker_resources(self):
        text = run_head() + task_lifecycle() + line(
            "12:00:04.00", f"vine: Task 1 exhausted resources on {HOST} ({ADDR}): cores 2 > 1"
        )
        parser = self.parse(text)
        self.assertTrue(parser.tasks[(1, 1)].exhausted_resources)
        self.assertEqual(parser.diagnostics.data["handler_counts"].get("exhausted_resources"), 1)
        # Only the six records of the resources report itself.
        self.assertEqual(parser.diagnostics.data["handler_counts"].get("worker_resources"), 6)

    def test_user_command_text_does_not_select_another_handler(self):
        text = (
            run_head()
            + task_lifecycle(cmd="python run.py --mode complete 3 state change: put")
            + complete()
            + line("12:00:06.00", "notice: Submitted recovery task 1 (python run.py --mode complete 3) "
                   "to re-create lost temporary file temp-rnd-abc.")
        )
        parser = self.parse(text)
        counts = parser.diagnostics.data["handler_counts"]
        self.assertEqual(counts.get("busy_on"), 1)
        self.assertEqual(counts.get("recovery_task"), 1)
        self.assertEqual(counts.get("complete"), 1)
        task = parser.tasks[(1, 1)]
        self.assertTrue(task.is_recovery_task)
        self.assertIn("temp-rnd-abc", task.output_files)
        self.assertFalse(hasattr(parser, "_resort_debug_handlers"))

    def test_ipv6_worker_addresses(self):
        cases = {
            f"{HOST} (10.1.2.3:9000)": ("10.1.2.3", 9000),
            "[fe80::1]:9000": ("fe80::1", 9000),
            f"{HOST} ([2001:db8::5]:7)": ("2001:db8::5", 7),
            "(fe80::1:9000)": ("fe80::1", 9000),
            "workerip://[2001:db8::5]:4000": ("2001:db8::5", 4000),
            "workerip://10.1.2.3:4000": ("10.1.2.3", 4000),
        }
        for text, expected in cases.items():
            self.assertEqual(WorkerInfo.extract_ip_port_from_string(text), expected, text)
        self.assertEqual(
            WRONG_PASSWORD_RE.search("vine: worker [fe80::1]:9000 presented the wrong password").group(1),
            "[fe80::1]:9000",
        )
        match = PROBE_LINK_RE.search("vine: worker h ([fe80::1]:9000) opened its probe link from [fe80::1]:9001")
        self.assertEqual(match.group(2), "[fe80::1]:9001")

    def test_ipv6_worker_session_is_parsed(self):
        v6 = "[2001:db8::7]:9000"
        text = run_head() + (
            connect(v6)
            + line("12:00:02.00", "vine: Task 1 state change: INITIAL (0) to READY (1)")
            + line("12:00:03.00", f"vine: tx to {HOST} ({v6}): task 1")
            + line("12:00:03.00", f"vine: tx to {HOST} ({v6}): end")
            + line("12:00:03.00", f"vine: {HOST} ({v6}) busy on 'x'")
            + line("12:00:03.00", "vine: Task 1 state change: READY (1) to RUNNING (2)")
        )
        parser = self.parse(text)
        self.assertEqual(parser.tasks[(1, 1)].worker_entry, ("2001:db8::7", 9000, 1))

    def test_only_the_last_appended_manager_run_is_parsed(self):
        first = run_head(pid=100, clock="11:00:00.00") + task_lifecycle(task_id=7, pid=100)
        second = run_head(pid=200, clock="12:00:00.00") + task_lifecycle(task_id=1, pid=200)
        parser = self.parse(first + second)
        self.assertEqual(sorted(parser.tasks), [(1, 1)])
        self.assertEqual(parser.manager_pid, 200)
        self.assertEqual(parser.manager.time_start, 1787140800.0)
        self.assertEqual(parser.diagnostics.data["manager_runs_in_debug"], 2)

    def test_manager_run_matching_the_transactions_start_is_parsed(self):
        first = run_head(pid=100, clock="11:00:00.00") + task_lifecycle(task_id=7, pid=100)
        second = run_head(pid=200, clock="12:00:00.00") + task_lifecycle(task_id=1, pid=200)
        transactions = (
            "# time manager_pid MANAGER manager_pid START|END time_from_origin\n"
            "1787137200000000 100 MANAGER 100 START 0\n"
        )
        parser = self.parse(first + second, transactions_text=transactions)
        self.assertEqual(sorted(parser.tasks), [(7, 1)])
        self.assertEqual(parser.manager_pid, 100)
        self.assertEqual(parser.manager.time_start, 1787137200.0)
        selection = parser.diagnostics.data["manager_run_selection"]
        self.assertEqual((selection["index"], selection["method"]), (0, "transactions_pid"))

    def test_unmatched_transactions_start_falls_back_to_the_last_run(self):
        first = run_head(pid=100, clock="11:00:00.00") + task_lifecycle(task_id=7, pid=100)
        second = run_head(pid=200, clock="12:00:00.00") + task_lifecycle(task_id=1, pid=200)
        transactions = "1787140800000000 999 MANAGER 999 START 0\n"
        parser = self.parse(first + second, name="nomatch", transactions_text=transactions)
        self.assertEqual(sorted(parser.tasks), [(1, 1)])
        self.assertEqual(parser.manager_pid, 200)
        self.assertEqual(parser.diagnostics.data["manager_run_selection"]["method"], "last")

    def test_time_bounds_ignore_other_processes_and_pre_start_local_time(self):
        text = (
            line("06:00:00.00", "tcp: listening on port 9123")   # local time, before the clock is fixed
            + run_head()
            + task_lifecycle()
            + line("12:00:09.00", "tcp: connecting to 129.74.152.177 port 9098", pid=101)
            + line("12:00:04.00", "vine: 1 workers are connected in total now")
        )
        parser = self.parse(text)
        self.assertEqual(parser.manager.time_start, 1787140800.0)
        self.assertEqual(parser.manager.current_max_time, 1787140804.0)
        self.assertEqual(parser.other_process_records, 1)

    def test_current_max_time_never_decreases(self):
        manager = ManagerInfo()
        for value in (5.0, 9.0, 3.0):
            manager.set_current_max_time(value)
        self.assertEqual(manager.current_max_time, 9.0)

    def test_protocol_inconsistencies_are_skipped_and_counted(self):
        text = run_head() + task_lifecycle() + (
            line("12:00:04.00", f"vine: {HOST} (10.9.9.9:1): puturl http://x/f file-a 0 100 0777 t-1")
            + line("12:00:04.00", f"vine: tx to {HOST} ({ADDR}): kill 1 2")
            + line("12:00:04.00", f"vine: rx from {HOST} ({ADDR}): cache-update file-zzz 1 1 10 0 0 0 t-9")
            + line("12:00:04.00", f"vine: Unable to transfer a READY replica from a (1.1.1.1:1) to b ({ADDR}) for file f")
            + line("12:00:04.00", "vine: Skipping worker source after recent failure : 1.1.1.1")
        )
        parser = self.parse(text)
        counts = parser.diagnostics.data["parser_counts"]
        self.assertEqual(counts["skipped_records"]["puturl_unknown_destination"], 1)
        self.assertEqual(counts["skipped_records"]["kill_malformed"], 1)
        self.assertEqual(counts["skipped_records"]["cache_update_unknown_file"], 1)
        self.assertEqual(counts["notices"]["ready_replica_transfer_unavailable"], 1)
        self.assertEqual(counts["notices"]["worker_source_skipped_after_failure"], 1)

    def test_worker_times_keep_microseconds(self):
        parser = self.parse(run_head() + task_lifecycle() + complete())
        task = parser.tasks[(1, 1)]
        self.assertAlmostEqual(task.time_worker_start, 1787140803.123456, places=6)
        self.assertAlmostEqual(task.time_worker_end, 1787140804.654321, places=6)

    def test_debug_success_maps_to_transaction_success(self):
        self.assertEqual(_debug_status_outcome("successful"), "SUCCESS")
        self.assertEqual(_debug_status_outcome("unsuccessful-max-retries"), "MAX_RETRIES")

    def test_last_rate_bucket_uses_its_actual_width(self):
        rows = _bucket_rows([(0.5, {"n": 1.0}), (10.2, {"n": 2.0})], 0.0, 10.5, ["n"], max_points=4)
        self.assertEqual([row["bucket_seconds"] for row in rows], [3.0, 3.0, 3.0, 1.5])
        self.assertEqual(rows[-1]["n"], 2.0)


if __name__ == "__main__":
    unittest.main()
