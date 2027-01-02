# <img src="https://raw.githubusercontent.com/JinZhou5042/taskvine-report-tool/main/taskvine_report/web/logo.svg" alt="" width="40"> TaskVine Report Tool

This tool reads the debug log of a [TaskVine](https://ccl.cse.nd.edu/software/taskvine/) run and shows what stands out in it. It states facts, says how much core time each of them touches, and shows the lines of the log behind them. What the log does not say it does not guess.

![The page Overview, with what every core did](https://raw.githubusercontent.com/JinZhou5042/taskvine-report-tool/main/imgs/overview.png)

## Install

You need Python 3.10 or newer on Linux or macOS.

```bash
pip install taskvine-report-tool
```

The log is read by a small scanner in C. Where there is no package for your system and no C compiler, the same work is done in Python. The results are the same, and a log of 90 MB then takes about 25 seconds and not 2.

## Use

TaskVine writes the log to `vine-run-info/<time>/vine-logs/debug`, or below the folder that you gave to the manager as `run_info_path`. Give `vine_report` that log behind `--debug-logs`, or as many logs as you like. The folder of a run works too, and so does a folder with many runs below it. In a folder it finds every `vine-logs/debug`, and every other file called `debug` that has the lines of a TaskVine log. New runs in it appear on the pages by themselves.

```bash
vine_report --debug-logs run1/vine-logs/debug run2/vine-logs/debug   # pages in the browser, at http://localhost:9122
vine_report --debug-logs run1/vine-logs/debug --summary              # what stands out, in the terminal
vine_report --debug-logs FOLDER --parse                              # only read all logs, so that their pages open at once later
vine_report --debug-logs run1/vine-logs/debug --export               # figures for a paper as PDF, in run1/figures
```

The older commands are part of it now. `vine_parse` is `vine_report --parse`, and `vine_export` is `vine_report --export`.

A log is read when you open it for the first time, so `--parse` is never needed. `vine_report --help` shows all options, and `vine_report --export --list` all figures.

```bash
vine_report --debug-logs RUN --export -f timeline,idle-cores -w two        # two figures over both columns of a paper
vine_report --debug-logs RUN --export -f timeline --from 1h --to 2h   # a part of the run
vine_report --debug-logs RUN --export -f run-overview --hide idle    # without a line, by its word in the legend
vine_report --debug-logs RUN --export --csv                           # only the numbers behind the figures, as csv files
vine_report --debug-logs RUN --export --csv --format pdf              # the numbers and the figures
vine_report --debug-logs RUN --export --tables all                    # only the lists of tasks, attempts, workers, files and more
```

A file about a part of the run has the part in its name, as in `timeline-3600-to-7200s.pdf`, so it does not replace the one of the whole run. The last three columns of a csv file, `of_run`, `of_range` and `of_filter`, say in each row what the file is about. They are columns and no comment, since many programs cannot read a csv file with a comment. A picture has the same in the information of the file, and shows it in small letters when you add `--title`.

The exit code is 0 when everything was made, 1 when a log or a figure that you named is missing, 2 when the command cannot be understood, and 130 after Ctrl C. A figure that you did not name and that has nothing to show is listed, and the code stays 0.

## On another machine

The pages can only be reached from the machine where `vine_report` runs, since they have no login. When that is the head node of a cluster, run this on your own computer and then open http://localhost:9122 there.

```bash
ssh -L 9122:localhost:9122 you@head.node
```

Nothing is loaded from the internet, neither by the server nor by the pages.

## What each page answers

| Page | Questions |
|---|---|
| Overview | How the tasks ended, what every core did, where the core time went, what the manager spent its time on, and the key findings |
| Tasks | How attempts ended and with which reason in the log, what the state was while tasks waited, and how long things took |
| Workers | When workers came and went, how long tasks took on each machine, how connections ended, and how much of their disks the files took |
| Files | What was moved, from where and how fast, which files had no copy left, and what the recovery tasks took |
| Compare Runs | What is different between two runs |

The menus of Tasks, Workers and Files end with tables of every task, attempt, queue wait, worker, connection, library, file and transfer. They can be searched and sorted, and each row leads to its lines of the log.

Drag over the axis at the top, and all pages show only that part of the run. In every chart over time Ctrl and the wheel zoom in and out around the pointer, and a drag moves what is shown. In Task Execution Details the rows grow too, until each core and each attempt can be seen. A double click or two fingers zoom in as well, and Whole run at the top goes back. Click on a chart to see the state of the cluster at that moment, and click on a task, a worker or a file, in a chart or in a list, to see its details with the lines of the log. The address of a page has everything that you chose, so it can be sent to someone else.

![The page Tasks](https://raw.githubusercontent.com/JinZhou5042/taskvine-report-tool/main/imgs/tasks.png)

![The page Workers](https://raw.githubusercontent.com/JinZhou5042/taskvine-report-tool/main/imgs/workers.png)

![The page Files](https://raw.githubusercontent.com/JinZhou5042/taskvine-report-tool/main/imgs/data.png)

![Two runs beside each other](https://raw.githubusercontent.com/JinZhou5042/taskvine-report-tool/main/imgs/compare.png)

![Figures of vine_report with the option export](https://raw.githubusercontent.com/JinZhou5042/taskvine-report-tool/main/imgs/export.png)

## What is read and what is written

The file `debug` is read, together with its older parts when TaskVine has split it. When TaskVine has written a file `performance` beside it, the card Manager Time on the page Overview shows from it what the manager spent its time on. It is the only thing that comes from this file, and everything else comes from `debug`. The logs `transactions` and `taskgraph` are never read. Nothing is ever written into `vine-logs`.

The results are kept in the folder `.vine-report` beside `vine-logs`. You can delete it at any time, and the log is read again when you need it. A log that has grown is read again when you open it. When you cannot write beside a log, copy the log to a folder of your own. A log that somebody else has read before can be opened without that.

A log that was cut off, that has damaged lines, or that belongs to a manager that is still running can be read as well. You then see the run up to the moment at which you opened it, and a reload goes on from there. The pages say what is missing. What the log does not say is shown as unknown.

## Help

When a number does not fit the log, please open an [issue](https://github.com/cooperative-computing-lab/taskvine-report-tool/issues) with the output of `vine_report --debug-logs RUN --summary` and the version of TaskVine.

How the numbers are defined stands in [docs/contract.md](https://github.com/JinZhou5042/taskvine-report-tool/blob/main/docs/contract.md), how a chart is added in [docs/pages.md](https://github.com/JinZhou5042/taskvine-report-tool/blob/main/docs/pages.md), how the code is laid out in [docs/develop.md](https://github.com/JinZhou5042/taskvine-report-tool/blob/main/docs/develop.md), and how the package is tested and built in [BUILD_DEPLOY_GUIDE.md](https://github.com/JinZhou5042/taskvine-report-tool/blob/main/BUILD_DEPLOY_GUIDE.md).

The license is the GNU General Public License, version 2 only (GPL-2.0-only), see `COPYING`. The pages use parts of [D3](https://d3js.org), and their notices are in `taskvine_report/web/vendor`.
