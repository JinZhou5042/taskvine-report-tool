"""The binary timeline keeps every drawable bar, exactly, in paint order."""

import csv
import json
import random
import tempfile
import unittest
from pathlib import Path

import numpy as np

from taskvine_report.vine_report.routes.task_execution_details import (
    BARS_MAGIC, KIND_TASK, KIND_WORKER, NO_TYPE, build_bars, load_timeline,
)

HEADER = [
    "record_type", "task_id", "task_try_id", "worker_entry", "worker_id", "core_id",
    "cores_requested", "is_recovery_task", "input_files", "output_files",
    "num_input_files", "num_output_files", "task_status", "category", "when_ready",
    "when_running", "time_worker_start", "time_worker_end", "execution_time",
    "when_waiting_retrieval", "when_retrieved", "when_failure_happens", "when_done",
    "unsuccessful_checkbox_name", "hash", "time_connected", "time_disconnected",
    "cores", "memory_mb", "disk_mb", "gpus",
]


def decode(payload):
    assert payload[:4] == BARS_MAGIC
    meta_len = int.from_bytes(payload[4:8], "little")
    meta = json.loads(payload[8:8 + meta_len])
    base = (8 + meta_len + 7) // 8 * 8
    cols = {
        c["name"]: np.frombuffer(payload, dtype=np.dtype(c["dtype"]), count=c.get("length", meta["count"]), offset=base + c["offset"])
        for c in meta["columns"]
    }
    return meta, cols


class TimelineBarsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "task_execution_details.csv"
        rnd = random.Random(7)
        self.rows = []
        for w in (1, 2):
            self.rows.append(["worker", "", "", f"w{w}", w, "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "",
                              "", f"h{w}", "[0.0, 50.0]", "[40.0, 90.0]", 4, 1, 1, 0])
        self.expected_success = []
        self.expected_failure = []
        for i in range(1, 501):
            w, c = rnd.randint(1, 2), rnd.randint(1, 4)
            s = round(rnd.uniform(0, 80), 2)
            recovery = rnd.random() < 0.1
            if rnd.random() < 0.8:
                a, b, e = s + 0.01, s + round(rnd.uniform(0, 5), 2), None
                e = b + 0.03
                # some phases are empty (end == start) and must be dropped, never widened
                if i % 17 == 0:
                    a = s
                self.rows.append(["successful_tasks", i, 1, f"w{w}", w, c, 1, recovery, f"in{i}", f"out{i}", 1, 1, 0, "x",
                                  s - 1, s, a, b, b - a, e, e + 0.1, "", e + 0.2, "", "", "", "", "", "", "", ""])
                self.expected_success.append((i, w, c, recovery, [(s, a), (a, b), (b, e)]))
            else:
                f = s + round(rnd.uniform(0.01, 3), 2)
                self.rows.append(["unsuccessful_tasks", i, 2, f"w{w}", w, c, 1, recovery, "", "", 0, 0, 8, "x",
                                  s - 1, s, "", "", f - s, "", "", f, f, "unsuccessful-signal", "", "", "", "", "", "", ""])
                self.expected_failure.append((i, w, c, recovery, (s, f)))
        with self.path.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(HEADER)
            writer.writerows(self.rows)

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_bar_is_kept_exactly_in_paint_order(self):
        timeline = load_timeline(self.path)
        meta, cols = decode(build_bars(timeline))
        types = meta["types"]
        bands = timeline.y_domain

        expected = []
        for w in (1, 2):
            for start, end in ((0.0, 40.0), (50.0, 90.0)):
                expected.append((KIND_WORKER, start, end, f"{w}-4", "workers", NO_TYPE, 0))
        for task, w, c, recovery, (s, f) in self.expected_failure:
            expected.append((KIND_TASK, s, f, f"{w}-{c}", "unsuccessful-signal",
                             "recovery-unsuccessful" if recovery else NO_TYPE, task))
        names = ["successful-committing-to-worker", "successful-executing-on-worker", "successful-retrieving-to-manager"]
        for task, w, c, recovery, phases in self.expected_success:
            for name, (s, e) in zip(names, phases):
                if e > s:
                    expected.append((KIND_TASK, s, e, f"{w}-{c}", name,
                                     "recovery-successful" if recovery else NO_TYPE, task))

        self.assertEqual(meta["count"], len(expected))
        for n, (kind, s, e, band, type_, rtype, task) in enumerate(expected):
            self.assertEqual(cols["kind"][n], kind)
            self.assertEqual(cols["start"][n], s)          # bit-exact float64
            self.assertEqual(cols["end"][n], e)
            self.assertEqual(bands[cols["band"][n]], band)
            self.assertEqual(types[cols["type"][n]], type_)
            self.assertEqual(NO_TYPE if cols["rtype"][n] == NO_TYPE else types[cols["rtype"][n]], rtype)
            if kind == KIND_TASK:
                self.assertEqual(cols["task"][n], task)
                row = timeline.tasks.row(int(cols["ref"][n]), named=True)
                self.assertEqual(row["task_id"], task)

    def test_failed_before_successful_and_no_downsampling(self):
        timeline = load_timeline(self.path)
        self.assertEqual(timeline.tasks.height, 500)
        _, cols = decode(build_bars(timeline))
        task_ids = set(int(t) for t, k in zip(cols["task"], cols["kind"]) if k == KIND_TASK)
        self.assertEqual(task_ids, {t[0] for t in self.expected_success} | {t[0] for t in self.expected_failure})

    def test_hit_index_groups_by_band_sorted_by_start_with_running_reach(self):
        timeline = load_timeline(self.path)
        meta, cols = decode(build_bars(timeline))
        order, offsets, reach = cols["hit_order"], cols["hit_offsets"], cols["hit_reach"]
        tasks = [i for i in range(meta["count"]) if cols["kind"][i] == KIND_TASK]
        self.assertEqual(sorted(order.tolist()), tasks)
        self.assertEqual(cols["hit_workers"].tolist(), [i for i in range(meta["count"]) if cols["kind"][i] == KIND_WORKER])
        self.assertEqual(len(offsets), meta["bands"] + 1)
        for b in range(meta["bands"]):
            group = order[offsets[b]:offsets[b + 1]].tolist()
            self.assertTrue(all(cols["band"][i] == b for i in group))
            self.assertEqual(group, sorted(group, key=lambda i: (cols["start"][i], i)))
            running = -np.inf
            for j, i in enumerate(group):
                running = max(running, cols["end"][i])
                self.assertEqual(reach[offsets[b] + j], running)

    def test_disk_cache_round_trip_is_identical(self):
        from taskvine_report.vine_report.routes.task_execution_details import (
            _read_cached_timeline, _write_cached_timeline,
        )
        timeline = load_timeline(self.path)
        cached_dir = Path(self.tmp.name) / "cache" / "timeline"
        cached_dir.parent.mkdir()
        _write_cached_timeline(cached_dir, timeline)
        cached = _read_cached_timeline(cached_dir)
        self.assertIsNotNone(cached)
        self.assertEqual(build_bars(cached), build_bars(timeline))
        self.assertTrue(cached.tasks.equals(timeline.tasks))
        self.assertEqual((cached.workers, cached.y_domain, cached.y_tick_values, cached.packed, cached.successful_count),
                         (timeline.workers, timeline.y_domain, timeline.y_tick_values, timeline.packed, timeline.successful_count))


if __name__ == "__main__":
    unittest.main()
