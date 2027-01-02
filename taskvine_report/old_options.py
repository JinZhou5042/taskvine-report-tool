"""Options of the versions up to 2026.8 that are gone, each with what to do now.

A call with one of them stops with exit code 2.
"""

import os

PATHS = "Write the debug logs, or the folders that hold them, as in  vine_report --debug-logs logs/run1"
FOLDERS = "Folders are searched by themselves"
ALL_DATA = "Nothing is left out any more, so there is no size to choose"
RESULTS = "The results of a parse are stored in .vine-report by themselves"
WIDTH = "The height follows from the figure.  Use --export with --width"
REMOVED = {
    "--templates": PATHS,
    "--logs-dir": PATHS,
    "--debug-file": PATHS,
    "-R": FOLDERS,
    "--recursive": FOLDERS,
    "--threads": "The number of threads is up to 8, and fewer on a machine that is in use",
    "--downsample-points": ALL_DATA,
    "--downsample-task-bars": ALL_DATA,
    "--downsampling": ALL_DATA,
    "--downsample-task-count": ALL_DATA,
    "--downsample-point-count": ALL_DATA,
    "--max-tasks": ALL_DATA,
    "--checkpoint-pkl-files": RESULTS,
    "--load-pkl-files": RESULTS,
    "--debug": "Errors say what happened by themselves",
    "--doctor": "Every parse checks its log.  Use --summary, which says what does not hold",
    "--timezone-offset": "The time zone is found from the log",
    "--png-dir": "Use --export with --out FOLDER, and --format png for pictures in png",
    "--sections": "Use --export with --figures, and see the names with --export --list",
    "--height": WIDTH,
    "--content-width-percent": WIDTH,
    "gc": "There are no snapshots to clean up any more.  Old results of a log are removed when it is parsed again",
}


def stop_at_old_options(parser, argv):
    """Ends the program when the call has an option that is gone."""
    for place, word in enumerate(argv):
        if word == "--":
            return
        name = word.split("=")[0]
        if name in REMOVED and (name[0] == "-" or place == 0 and not os.path.exists(name)):
            parser.error(f"{name} is gone.  {REMOVED[name]}")
