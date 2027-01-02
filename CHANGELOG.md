# Changelog

## 2027.1.1 - 2027-01-01

The tool was written again from the start. It has new pages, one command and a new parser.

### New

- The report says in words what stands out, how much core time each finding touches, and which lines of the log show it. `vine_report --debug-logs RUN --summary` prints this in the terminal.
- The logs are given behind `--debug-logs`, any number of them, as files or as folders with runs.
- Everything comes from the debug log, but for the card Manager Time. Every line of the log is known or is counted as unknown, and the numbers are checked against each other.
- The pages Overview, Tasks, Workers, Files and Compare Runs. Where the core time went stands beside the drawing of what every core did, and the list of runs has a small picture of each run. A window of time and a filter hold for all of them, and the address of a page has everything that was chosen.
- Manager Time shows from the log `performance`, when it lies beside the debug log, which part of each moment the manager chose workers, sent, received, answered, polled or left to the application, and how many tasks it can keep running. The parts are shares of the real time, and what no counter has is shown as not recorded.
- Every task, attempt, worker, connection, library, file and transfer stands in a table on the page of its subject, which can be searched and sorted.
- Small logs are read ahead by several processes when the server starts, so the list of runs has its pictures soon.
- All charts of a page stand below each other, and the menu beside them leads to each. Every task, attempt, worker and file can be seen in its order or over time, besides the sums and the spreads.
- An axis at the top of the pages shows for the whole run what the cores did, how many tasks waited, when attempts failed, and when workers were lost. The window is chosen in it with the mouse, a finger, the keys, or by typing its start and its end, and all time marks can show the clock time.
- `vine_report --export` draws figures for papers as PDF, SVG or PNG, and writes their numbers and whole lists as csv files. The name of a file says which part of the run it is about.
- A log is read when it is opened for the first time, and the result is kept in `.vine-report` beside `vine-logs`. Cut and damaged logs, logs with several managers, and logs that a running manager still writes can be read.
- A scanner in C reads the log, and one in Python does the same where there is no compiler.
- Nothing is loaded from the internet, and the server can only be reached from its own machine unless `--host` says something else.

### Gone

- The commands `vine_parse` and `vine_export`. `vine_report` is the only command. It parses a log when that is needed, `--parse` only parses, and `--export` writes figures.
- The options `--templates`, `--logs-dir` and all that chose how much data is left out. The command takes its logs behind `--debug-logs` now, and an old option says what to do instead.
- The folders `csv-files`, `pkl-files` and `svg-files`. Old ones are not read and not deleted. `vine_report --export --csv` and `--tables` write csv files when you want them.
- `/api/v1` and the old addresses of the pages.
- The HTML file and the long picture of the old `vine_export`.
- The logs `transactions` and `taskgraph` are not read any more.

### Changed

- Python 3.10 to 3.14 on Linux and macOS, with Flask, Waitress, Polars, NumPy and Matplotlib as the only packages that are needed. Polars has to be 1.42 or newer.
- The package says GPL version 2 everywhere, as `COPYING` always did. It has only the parts of D3 that the pages use, without the palettes of ColorBrewer, whose license does not go with that.
- The conda package belongs to one system and one version of Python, since it has the scanner in C.

## 2026.8.2 - 2026-08-22

### Added

- Plot-wide line inspection that reports every visible series at the cursor's
  x coordinate, with active-first ordering and explicit active/total counts.
- Click-to-pin and keyboard-accessible line cursors; `Escape` releases a pinned
  cursor.
- Shared temporal policies for state and bucket series, plus scale regression
  coverage for 120 series with 240,000 source points.

### Changed

- All time-linked line metrics use the manager runtime as their canonical
  domain. Debug-origin data is aligned once at the service boundary.
- State series explicitly cover both runtime boundaries, while rate and count
  series materialize empty buckets as zero.
- Step paths use SVG clipping so viewport boundaries preserve step geometry.
- Generic scatter metrics can enter and leave Display CDF mode using the same
  shared cursor interaction.

### Compatibility

- Sparse artifacts from older parser versions are normalized by the API.
- Reparse with 2026.8.2 writes dense bucket facts and explicit lifecycle
  boundaries where those are part of the artifact contract.

## 2026.8.1 - 2026-08-20

### Added

- Source-backed task throughput, latency, failure, worker capacity, worker
  churn, and transfer throughput metrics.
- Per-metric semantic versions, coverage, source lineage, exclusions, units,
  and fail-closed quality contracts.
- Cross-source conservation checks between transaction transfers, performance
  byte counters, and worker connection totals.

### Changed

- Application summaries now exclude library and recovery work when validated
  metric facts are available.
- Incomplete new-format runs hide untrusted application KPIs and chart points
  instead of falling back to misleading legacy attempt counts.
- Transaction resource-attempt numbers are no longer treated as execution try
  identifiers; execution tries follow ordered READY events.
- The ambiguous legacy task-concurrency view is hidden pending a versioned
  lifecycle contract.
- The frontend verifies backend capabilities before loading charts and shows a
  single restart instruction when a live server is older than its JS bundle.

### Compatibility

- Older parsed runs remain readable but show source-backed metrics as
  unavailable until reparsed.
- TaskVine core remains unchanged.

## 2026.8.0 - 2026-08-20

### Added

- Content-addressed immutable report revisions and request-local run identity.
- Versioned `/api/v1` summary, task, chart, export, comparison, health, and
  diagnostics endpoints.
- Fail-closed parser diagnostics and committed output manifests.
- Bounded request and compute thread budgets for shared HPC login nodes.
- Safe dry-run-first snapshot garbage collection with cross-process server
  leases.
- Playwright acceptance coverage for independent pages, stale requests,
  reload state, chart geometry, orange hover, and vertical resizing.
- Python 3.10-3.13, distribution, dependency-audit, and browser CI gates.

### Changed

- The browser now pins every read to `run_id + revision` and aborts obsolete
  requests before rendering.
- Mutable SVG caches are stored outside immutable snapshot directories.
- Supported Python versions now accurately begin at Python 3.10.

### Removed

- Process-wide current-run switching, browser locking endpoints, and the
  frontend `LogManager` singleton.

### Compatibility

- Existing parsed CSV directories remain readable. Runs created by older
  parsers surface `UNKNOWN` data quality until reparsed with diagnostics and a
  parse manifest.
- TaskVine core is unchanged.
