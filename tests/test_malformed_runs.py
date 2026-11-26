"""The report server must answer malformed runs with JSON errors, never a 500.

Each case derives a run from a small producer fixture, damages it, runs the
real parser (which may fail or report PARTIAL), and then sweeps the dashboard,
v1, and legacy chart endpoints. Parser-level truncation behavior itself is
covered elsewhere; these tests only care about what the server does next.
"""

import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from src.vine_parse import parse as vine_parse
from src.vine_report.report import create_app

FIXTURE = Path(__file__).parent / "fixtures" / "producer-logs" / "fork-max-retries" / "vine-logs"

LEGACY_CHARTS = (
    "task-execution-time", "task-response-time", "task-retrieval-time",
    "task-concurrency", "task-completion-percentiles", "task-dependencies",
    "task-dependents", "task-execution-details", "task-subgraphs",
    "worker-concurrency", "worker-lifetime", "worker-storage-consumption",
    "worker-executing-tasks", "worker-waiting-retrieval-tasks",
    "worker-incoming-transfers", "worker-outgoing-transfers",
    "file-sizes", "file-created-size", "file-transferred-size",
    "file-retention-time", "file-concurrent-replicas",
)


def _truncate(path: Path, keep: float = 0.5):
    data = path.read_bytes()
    # Cut mid-line on purpose.
    path.write_bytes(data[: int(len(data) * keep) + 3])


def _garbage(path: Path):
    lines = path.read_bytes().splitlines(keepends=True)
    noise = [b"\x00\xff\xfe not a log line\n", b"1234 TASK\n", b"\n", b"%%%% \t\t ???\n"]
    mixed = []
    for index, line in enumerate(lines):
        mixed.append(line)
        if index % 7 == 0:
            mixed.append(noise[index % len(noise)])
    path.write_bytes(b"".join(mixed))


DAMAGE = {
    "truncated-debug": lambda logs: _truncate(logs / "debug"),
    "truncated-transactions": lambda logs: _truncate(logs / "transactions"),
    "empty-transactions": lambda logs: (logs / "transactions").write_bytes(b""),
    "missing-debug": lambda logs: (logs / "debug").unlink(),
    "garbage-lines": lambda logs: (_garbage(logs / "debug"), _garbage(logs / "transactions")),
}


class MalformedRunServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tempdir = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tempdir.name)
        original = vine_parse.check_pip_updates
        vine_parse.check_pip_updates = lambda: None
        try:
            for name, damage in DAMAGE.items():
                logs = cls.root / name / "vine-logs"
                shutil.copytree(FIXTURE, logs)
                damage(logs)
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    try:
                        vine_parse.main(["--logs-dir", str(cls.root), "--templates", name])
                    except SystemExit:
                        pass
        finally:
            vine_parse.check_pip_updates = original
        # A run directory that was never parsed: raw logs only, no csv-files.
        shutil.copytree(FIXTURE, cls.root / "no-csv-files" / "vine-logs")
        # A csv-files directory with nothing in it.
        (cls.root / "empty-csv-files" / "vine-logs").mkdir(parents=True)
        (cls.root / "empty-csv-files" / "csv-files").mkdir()

        cls.app = create_app(str(cls.root))
        cls.app.testing = True
        cls.client = cls.app.test_client()
        cls.runs = sorted([*DAMAGE, "no-csv-files", "empty-csv-files"])

    @classmethod
    def tearDownClass(cls):
        cls.tempdir.cleanup()

    def assert_clean(self, url, **query):
        response = self.client.get(url, query_string=query or None)
        body = response.get_data(as_text=True)
        self.assertLess(response.status_code, 500, f"{url} {query} -> {response.status_code}: {body[:400]}")
        self.assertNotIn("Traceback", body, url)
        self.assertTrue(response.is_json, f"{url} returned {response.mimetype}")
        if response.status_code >= 400:
            self.assertIn("error", response.json, url)
        return response

    def test_run_listings_answer(self):
        self.assert_clean("/api/dashboard/runs")
        self.assert_clean("/api/v1/runs")
        diagnostics = self.client.get("/api/v1/diagnostics")
        self.assertEqual(diagnostics.status_code, 200)

    def test_dashboard_endpoints_answer_cleanly(self):
        for run in self.runs:
            with self.subTest(run=run):
                self.assert_clean("/api/dashboard/summary", folder=run)
                for view in ("tasks", "files", "workers"):
                    self.assert_clean(f"/api/dashboard/{view}", folder=run)

    def test_parsed_damaged_runs_report_quality(self):
        for run in DAMAGE:
            with self.subTest(run=run):
                response = self.assert_clean("/api/dashboard/summary", folder=run)
                if response.status_code == 200:
                    self.assertIn(
                        response.json["data_quality"]["status"],
                        {"PASS", "PARTIAL", "FAIL", "UNKNOWN"},
                    )
        missing = self.client.get("/api/dashboard/summary", query_string={"folder": "missing-debug"})
        if missing.status_code == 200:
            self.assertNotEqual(missing.json["data_quality"]["status"], "PASS")

    def test_v1_endpoints_answer_cleanly(self):
        for run in self.runs:
            with self.subTest(run=run):
                descriptor = self.assert_clean(f"/api/v1/runs/{run}")
                self.assert_clean(f"/api/v1/runs/{run}/watch")
                if descriptor.status_code != 200:
                    continue
                revision = descriptor.json["revision"]
                base = f"/api/v1/runs/{run}/revisions/{revision}"
                for view in ("summary", "tasks", "files", "workers"):
                    self.assert_clean(f"{base}/{view}")
                for chart in LEGACY_CHARTS:
                    self.assert_clean(f"{base}/charts/{chart.replace('-', '_')}")

    def test_legacy_chart_endpoints_answer_cleanly(self):
        for run in self.runs:
            for chart in LEGACY_CHARTS:
                with self.subTest(run=run, chart=chart):
                    self.assert_clean(f"/api/{chart}", folder=run)


if __name__ == "__main__":
    unittest.main()
