#!/usr/bin/env python3
"""Run the example TaskVine workloads against real installs, parse their debug logs, and check the result.

For each workload in examples/workloads the runner

1. starts the workload with the Python and vine_worker of one TaskVine install.  The workload starts and SIGKILLs its
   own workers by PID, and the runner kills any PID left in its pid file afterwards,
2. parses the debug log with this checkout,
3. compares the fact tables with what the workload recorded about itself (<name>.expected.json) and with the
   transactions log, which only this checker reads.  The product never does.

An install is given as LABEL=PREFIX, for example upstream=/opt/conda/envs/ndcctools.  The label vine-graph marks the
fork.  A workload with a "# producers: vine-graph" line runs only there.  A workload with a "# scale: large" line runs
only with --scale large or all.

Example:
  python scripts/run_examples.py --install upstream=/opt/conda/envs/ndcctools --out /tmp/vine-examples
"""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKLOADS = ROOT / "examples" / "workloads"


def tag(path, name, default):
    match = re.search(rf"^# {name}:\s*(\S+)$", path.read_text(), re.MULTILINE)
    return match.group(1) if match else default


def kill_pids(pid_file):
    for line in pid_file.read_text().split() if pid_file.exists() else []:
        try:
            os.kill(int(line), signal.SIGKILL)
        except ProcessLookupError:
            pass


def run_workload(out, label, prefix, workload, port, timeout):
    """Run one workload and keep only its vine-logs directory and what it recorded."""
    root = out / label
    name = workload.stem
    scratch = root / f"{name}.scratch"
    for stale in (root / name, scratch):
        if stale.exists():
            shutil.rmtree(str(stale.resolve()))
    for suffix in ("expected.json", "pids", "workload.log"):
        (root / f"{name}.{suffix}").unlink(missing_ok=True)
    scratch.mkdir(parents=True)
    env = dict(
        os.environ,
        PATH=f"{prefix}/bin:{os.environ['PATH']}",
        PYTHONPATH=str(WORKLOADS),
        VINE_EX_PORT=str(port),
        VINE_EX_WORKER=f"{prefix}/bin/vine_worker",
        VINE_EX_RUN_ROOT=str(root),
        VINE_EX_TEMPLATE=name,
        VINE_EX_PRODUCER=label,
        TMPDIR=str(scratch),
        PYTHONDONTWRITEBYTECODE="1",
    )
    started = time.time()
    with open(root / f"{name}.workload.log", "w") as log:
        process = subprocess.Popen(
            [f"{prefix}/bin/python", str(workload)],
            cwd=scratch,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            code = "timeout"
            process.wait()
    kill_pids(root / f"{name}.pids")
    shutil.rmtree(str(scratch.resolve()), ignore_errors=True)
    if (root / name).exists():
        for child in (root / name).iterdir():
            if child.name != "vine-logs" and child.is_dir() and not child.is_symlink():
                shutil.rmtree(str(child.resolve()), ignore_errors=True)
    return code, time.time() - started


def one(args, label, prefix, workload, port):
    code, seconds = run_workload(Path(args.out), label, prefix, workload, port, args.timeout)
    root = Path(args.out) / label
    expected_path = root / f"{workload.stem}.expected.json"
    expected = json.loads(expected_path.read_text()) if expected_path.exists() else {}
    problems = []
    if code != 0 and not (code == -signal.SIGKILL and expected.get("manager_killed")):
        problems.append(f"workload exit {code}, see {root / (workload.stem + '.workload.log')}")
    if not args.run_only:
        sys.path.insert(0, str(ROOT))
        from tests.producer_check import check_run

        problems += check_run(root / workload.stem, expected)
    return seconds, problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--install", action="append", required=True, metavar="LABEL=PREFIX")
    parser.add_argument("--out", default="/tmp/vine-examples")
    parser.add_argument("--only", nargs="*", default=[], help="workload names to run")
    parser.add_argument("--scale", choices=["quick", "large", "all"], default="quick")
    parser.add_argument("--port-base", type=int, default=9700)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=150, help="seconds before a workload is killed")
    parser.add_argument("--run-only", action="store_true", help="make the logs without checking them")
    args = parser.parse_args(argv)
    jobs = []
    for item in args.install:
        label, prefix = item.split("=", 1)
        for path in sorted(WORKLOADS.glob("[!_]*.py")):
            wanted = path.stem in args.only if args.only else args.scale in ("all", tag(path, "scale", "quick"))
            if wanted and tag(path, "producers", label) == label:
                jobs.append((label, prefix, path))
    failed = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        futures = [(job, pool.submit(one, args, *job, args.port_base + i % 100)) for i, job in enumerate(jobs)]
        for (label, _, path), future in futures:
            seconds, problems = future.result()
            failed += bool(problems)
            print(
                f"{'FAIL' if problems else 'ok':4} {label:10} {path.stem:26} {seconds:5.1f}s  {'; '.join(problems)}",
                flush=True,
            )
    print(f"{len(jobs)} runs, {failed} failed")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
