"""The command vine_report.

It shows what a log says as pages, and can also print it, only parse logs, or write figures.
"""

import argparse
import errno
import getpass
import os
import signal
import socket
import sys

from . import threads

# The libraries make one thread for each core of the machine unless this is set before they are loaded, which is too
# much for a login node that many people share
threads.limit()

STOPPED = 130  # the exit code of a program that Ctrl C has ended
try:
    from . import __version__, export
    from .formatting import duration, some
    from .old_options import stop_at_old_options
    from .store import LogError, open_log
    from .summary import summary
    from .terminal import complain, logs_at, near, say
except KeyboardInterrupt:  # the libraries take a moment to load
    print("Stopped", file=sys.stderr)
    sys.exit(STOPPED)

USAGE = """
  vine_report [PATH] [--port PORT] [--host HOST]     pages for a browser
  vine_report [PATH ...] --summary                   the conclusions in the terminal
  vine_report [PATH ...] --parse [--again]           only parse the logs
  vine_report [PATH ...] --export [options]          figures and csv files"""
ABOUT = """Say what TaskVine debug logs show.  The pages stand at the address that is printed.  A log that was
not parsed yet is parsed first.  The results go into .vine-report beside vine-logs, and vine-logs stays
as it is."""
EXAMPLES = """examples
  vine_report RUN                                                 the pages of a run, or of all runs in a folder
  vine_report RUN --summary                                       what stands out, in the terminal
  vine_report RUN --parse                                         only parse the logs
  vine_report RUN --export                                        all figures as PDF, one column wide, in RUN/figures
  vine_report RUN --export -f timeline,progress -w two            two figures over both columns
  vine_report RUN --export -f timeline --from 1h --to 2h30min     a part of the run
  vine_report RUN --export -f times:waiting --where category=hist waiting times of one category
  vine_report RUN --export -f timeline,what-happened --hide idle  two figures without their idle cores
  vine_report RUN --export --csv                                  only the numbers of all figures, as csv files
  vine_report RUN --export --tables tasks,attempts                whole lists, with a row for each task and each attempt
  vine_report --export --list                                     all figures with the old charts that they replace
"""


WAYS = ("summary", "parse", "export")


def parse(paths, again=False):
    """Parses every log at the given paths.  Returns 1 when one of them did not work."""
    logs, broken = logs_at(paths)
    for log in logs:
        try:
            parsed = open_log(log, again)
        except LogError as error:
            complain(f"{log}\n  {error}")
            broken += 1
            continue
        say(log)
        for run in parsed.meta["runs"]:
            say(f"  {some(run['tasks'], 'task')} in {duration(run['duration_s'])}.  {run['headline']}")
    return 1 if broken else 0


def port(text):
    if not text.isdecimal() or not 1 <= int(text) <= 65535:
        raise argparse.ArgumentTypeError(f"{text} is no port, choose one from 1 to 65535")
    return int(text)


def report(argv=None):
    """The command.  Returns its exit code."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        return answer(sys.argv[1:] if argv is None else argv)
    except LogError as error:
        complain(error)
        return 1
    except KeyboardInterrupt:
        complain("Stopped")
        return STOPPED
    finally:  # words that wait, as those of --help, can meet a closed pipe too
        say(end="")
        say(stream=sys.stderr, end="")


def only_once(*_):
    """What Ctrl C does.  More of them do not disturb while what is not complete is removed."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    raise KeyboardInterrupt


def answer(argv):
    """Opens the pages of a log or of all logs in a folder, or does what --summary, --parse or --export say instead."""
    p = argparse.ArgumentParser(
        prog="vine_report",
        usage=USAGE,
        description=ABOUT,
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    p.add_argument(
        "paths",
        nargs="*",
        metavar="PATH",
        help=(
            "a debug log, a run directory, or a folder with runs below it, by default this folder.  The pages "
            "take only one"
        ),
    )
    p.add_argument("-v", "--version", action="version", version=f"%(prog)s {__version__}")
    instead = p.add_argument_group("instead of the pages").add_mutually_exclusive_group()
    instead.add_argument(
        "--summary", action="store_true", help="print the conclusions and the main numbers of each run"
    )
    instead.add_argument(
        "--parse", action="store_true", help="only parse the logs, so that their pages open at once later"
    )
    instead.add_argument(
        "--export", action="store_true", help="write figures for a paper, or their numbers as csv files"
    )
    pages, parsing, exporting = (
        p.add_argument_group(title) for title in ("options of the pages", "options of --parse", "options of --export")
    )
    # The options of each way to use the command.  None or False means that an option was not written, so the defaults
    # are filled in later
    of_pages = [
        pages.add_argument("--port", type=port, help="port of the pages, by default 9122"),
        pages.add_argument(
            "--host",
            help="address to listen on, by default 127.0.0.1, which only this machine can reach.  There is no login",
        ),
    ]
    of_parse = [parsing.add_argument("--again", action="store_true", help="parse also what has a result already")]
    of_export = export.add_options(exporting)
    stop_at_old_options(p, argv)
    args, unknown = p.parse_known_intermixed_args(argv)
    if unknown:
        name = unknown[0].partition("=")[0]
        p.error(f"There is no option {name}{near(name, p._option_string_actions)}")
    for_pages = not (args.summary or args.parse or args.export)
    for options, on, where in (
        (of_pages, for_pages, "the pages"),
        (of_parse, args.parse, "--parse"),
        (of_export, args.export, "--export"),
    ):
        for option in options:
            if not on and getattr(args, option.dest) not in (None, False):
                more = (
                    ".  To keep the summary in a file, write > and its name behind the command" if args.summary else ""
                )
                p.error(f"{option.option_strings[-1]} goes with {where}{more * (option.dest == 'out')}")
    paths = args.paths or ["."]
    if paths[0] in WAYS and not os.path.exists(paths[0]):
        p.error(f"There is no folder {paths[0]}.  Did you mean --{paths[0]}")
    for path in paths:
        if path and not os.path.lexists(path) and os.sep not in path and (known := near(path, WAYS, "--")):
            p.error(f"There is nothing at {path}{known}")
    if not for_pages and signal.getsignal(signal.SIGINT) is signal.default_int_handler:
        signal.signal(signal.SIGINT, only_once)
    if args.parse:
        return parse(paths, args.again)
    if args.export:
        return export.write(args, paths)
    if args.summary:
        return print_summary(paths)
    if len(paths) > 1:
        p.error("the pages take only one path.  Name one run, or the folder that holds all of them")
    return show_pages(paths[0], args.host or "127.0.0.1", args.port or 9122)


def print_summary(paths):
    """Prints what every log at the given paths says.  Returns 1 when one of them did not work."""
    logs, broken = logs_at(paths)
    for log in logs:
        try:
            parsed = open_log(log)
        except LogError as error:
            complain(error if str(log) in str(error) else f"{log}\n  {error}")
            broken += 1
            continue
        for number, facts in enumerate(parsed.runs, 1):
            name = f"{log}" + (f", run {number} of {len(parsed.runs)}" if len(parsed.runs) > 1 else "")
            if not say("\n".join(summary(facts, name)) + "\n"):
                return 1 if broken else 0  # nobody reads the next ones either
    return 1 if broken else 0


def address_for_ssh():
    """user@machine, with the user of this machine, who can have another name on the machine of the browser."""
    try:
        return f"{getpass.getuser()}@{socket.gethostname()}"
    except (OSError, KeyError):  # this user has no name here.  Before Python 3.13 it is a KeyError
        return socket.gethostname()


def show_pages(path, host, port):
    from .server import create_app, make_server

    logs, empty = logs_at([path])
    if empty:
        return 1
    if len(logs) == 1:  # the only one is ready when the page opens
        open_log(logs[0])
    try:
        server = make_server(create_app(path, host), host, port)
    except OSError as error:
        if error.errno == errno.EADDRNOTAVAIL:
            complain(f"This machine does not have the address {host}.  Choose another one with --host")
            return 1
        complain(f"Port {port} cannot be used, {error.strerror}.  Choose another one with --port")
        return 1
    except ValueError:  # so says the server about a name that no machine has
        complain(f"There is no address {host} to listen on.  Choose another one with --host")
        return 1
    name = "localhost" if host in ("127.0.0.1", "0.0.0.0") else f"[{host}]" if ":" in host else host
    say(f"{some(len(logs), 'run')} at http://{name}:{port}")
    if host == "127.0.0.1":
        say(f"From another machine, first run  ssh -L {port}:localhost:{port} {address_for_ssh()}")
    say("Ctrl C stops the server")
    server.run()
    return 0
