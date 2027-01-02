"""Serves copies of some small logs for the browser tests, so that nothing is written beside the originals."""

import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from taskvine_report.cli import report  # noqa: E402
from tests.logs import INVENTED, PUBLIC, copied  # noqa: E402
from tests.simulate import Log, busy_manager, performance_log  # noqa: E402
from tests.test_insights import slow_machine  # noqa: E402

RUNS = {
    "恢复 one": INVENTED / "killed-worker",
    "stopped": INVENTED / "killed-manager",
    "<img src=x onerror=window.hacked=1>": PUBLIC / "fork-lose-worker",
    "twice": INVENTED / "two-managers",
}

with tempfile.TemporaryDirectory() as folder:
    for name, source in RUNS.items():
        copied(source, pathlib.Path(folder) / name)
    log, troubled = Log(), pathlib.Path(folder) / "troubled"  # a run with problems
    troubled.mkdir()
    log.write(troubled, slow_machine(log), True)
    (troubled / "vine-logs" / "performance").write_text(performance_log(busy_manager(602)))
    empty, nobody = Log(), pathlib.Path(folder) / "nobody"  # tasks, and no worker ever
    nobody.mkdir()
    for task in (1, 2, 3):
        empty.submit(1, task)
    empty.write(nobody, 30)
    broken = pathlib.Path(folder) / "broken" / "vine-logs"
    broken.mkdir(parents=True)
    (broken / "debug").write_text("nothing of TaskVine\n")
    sys.exit(report(["--debug-logs", folder, "--port", sys.argv[1]]))
