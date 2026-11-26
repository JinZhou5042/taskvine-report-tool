"""The CSV contract between the parser and the report."""

import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from taskvine_report.vine_parse import csv_contract as C
from taskvine_report.vine_parse.parse import main
from taskvine_report.vine_report.metric_registry import METRIC_SPECS
from taskvine_report.vine_report.routes.dashboard import _data_quality

FIXTURES = Path(__file__).parent / "fixtures" / "producer-logs"


def _number(value):
    try:
        float(value)
        return True
    except ValueError:
        return False


class CsvContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tempdir = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tempdir.name)
        cls.runs = []
        for name in ("fork-vault-reads", "upstream-library"):
            shutil.copytree(FIXTURES / name, cls.root / name)
            with mock.patch("taskvine_report.vine_parse.parse.check_pip_updates"):
                code = main(["--logs-dir", str(cls.root), "--templates", name])
            assert code in (0, 2), code
            cls.runs.append(cls.root / name)

    @classmethod
    def tearDownClass(cls):
        cls.tempdir.cleanup()

    def test_every_registry_artifact_is_declared(self):
        for spec in METRIC_SPECS.values():
            artifact = C.artifact(spec.artifact)
            self.assertIsNotNone(artifact, f"{spec.id}: {spec.artifact} is not in the CSV contract")
            fields = [spec.x_field, spec.y_field, spec.lookup_field, *spec.extra_fields,
                      *(column for _, column in spec.series_columns)]
            for field in fields:
                if field is None or artifact.wide:
                    continue
                if spec.x_field == field and field == "time" and "time" not in artifact.column_names:
                    continue
                self.assertIn(field, artifact.column_names, f"{spec.id}: {field}")

    def test_parsed_csvs_match_their_declared_columns(self):
        for run in self.runs:
            csv_dir = run / "csv-files"
            produced = {path.name for path in csv_dir.glob("*.csv")}
            for name in produced:
                artifact = C.artifact(name)
                self.assertIsNotNone(artifact, f"{run.name}: {name} is not declared")
                with (csv_dir / name).open(newline="", encoding="utf-8") as handle:
                    reader = csv.DictReader(handle)
                    self.assertEqual(artifact.check_header(reader.fieldnames or []), [], f"{run.name}/{name}")
                    for row in reader:
                        for column, kind in artifact.columns:
                            value = row.get(column)
                            if kind in (C.INT, C.FLOAT) and value not in (None, ""):
                                self.assertTrue(_number(value), f"{run.name}/{name}:{column}={value!r}")
            missing = [a.name for a in C.ARTIFACTS.values() if a.always and a.name not in produced]
            self.assertEqual(missing, [], run.name)

    def test_manifest_records_the_contract_version(self):
        for run in self.runs:
            manifest = json.loads((run / "csv-files" / "parse-manifest.json").read_text())
            self.assertEqual(manifest[C.MANIFEST_KEY], C.CSV_CONTRACT_VERSION)
            quality = _data_quality(run)
            self.assertIsNone(quality["csv_contract"]["problem"])
            self.assertNotIn("csv_contract_version_mismatch", quality["reasons"])

    def test_contract_mismatch_is_reported_as_partial(self):
        run = self.root / "mismatch"
        shutil.copytree(self.runs[0], run)
        path = run / "csv-files" / "parse-manifest.json"
        manifest = json.loads(path.read_text())
        manifest[C.MANIFEST_KEY] = C.CSV_CONTRACT_VERSION + 1
        path.write_text(json.dumps(manifest))
        diagnostics = run / "vine-logs" / "parse-diagnostics.json"
        data = json.loads(diagnostics.read_text())
        data["status"] = "PASS"
        diagnostics.write_text(json.dumps(data))
        quality = _data_quality(run)
        self.assertEqual(quality["status"], "PARTIAL")
        self.assertIn("csv_contract_version_mismatch", quality["reasons"])
        self.assertIn("re-parse", quality["csv_contract"]["problem"])
        self.assertIsNone(C.check_manifest({C.MANIFEST_KEY: C.CSV_CONTRACT_VERSION}))
        self.assertIn("before", C.check_manifest({}))


if __name__ == "__main__":
    unittest.main()
