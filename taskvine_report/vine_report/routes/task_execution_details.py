"""Task Execution Timeline: one bar per task phase, one row per worker core.

The timeline is loaded once per immutable run revision (vectorized with polars)
and served two ways:

* JSON (``charts/task-execution-details``): legend, axes and workers. Legacy
  clients also get the task lists; with ``bars=binary`` they are omitted.
* Binary (``charts/task-execution-details/bars``): every bar, in draw order,
  as packed little-endian columns. Nothing is downsampled. Built once per
  revision and cached on disk and in memory.

Per-task tooltip details come from ``charts/task-execution-details/tasks/<ref>``.
"""

import gzip
import json
import math
import os
import shutil
import threading
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl
from flask import current_app

from taskvine_report.vine_report.chart_errors import ChartBuildError
from taskvine_report.vine_report.request_context import get_run_snapshot
from taskvine_report.utils import *


TASK_STATUS_TO_CHECKBOX_NAME = {
    1: 'unsuccessful-input-missing',
    2: 'unsuccessful-output-missing',
    4: 'unsuccessful-stdout-missing',
    1 << 3: 'unsuccessful-signal',
    2 << 3: 'unsuccessful-resource-exhaustion',
    3 << 3: 'unsuccessful-max-end-time',
    4 << 3: 'unsuccessful-unknown',
    5 << 3: 'unsuccessful-forsaken',
    6 << 3: 'unsuccessful-max-retries',
    7 << 3: 'unsuccessful-max-wall-time',
    8 << 3: 'unsuccessful-monitor-error',
    9 << 3: 'unsuccessful-output-transfer-error',
    10 << 3: 'unsuccessful-location-missing',
    11 << 3: 'unsuccessful-cancelled',
    12 << 3: 'unsuccessful-library-exit',
    13 << 3: 'unsuccessful-sandbox-exhaustion',
    14 << 3: 'unsuccessful-missing-library',
    15 << 3: 'unsuccessful-worker-disconnected',
    # Tasks never dispatched or dispatch failed (no worker_entry/core_id, filtered from chart)
    42 << 3: 'unsuccessful-undispatched',
    43 << 3: 'unsuccessful-failed-to-dispatch',
}

LEGEND_SCHEMA = {
    'workers': ('Worker sessions', 'Connected', '#d5dade'),

    'successful-committing-to-worker': ('Successful attempts', 'Committing', '#9cc3dd'),
    'successful-executing-on-worker':  ('Successful attempts', 'Executing', '#2f6f9f'),
    'successful-retrieving-to-manager': ('Successful attempts', 'Retrieving', '#2a9d9d'),

    'recovery-successful': ('Recovery attempts', 'Successful', '#8a5cc2'),
    'recovery-unsuccessful': ('Recovery attempts', 'Unsuccessful', '#c9a3e6'),

    'unsuccessful-input-missing': ('Unsuccessful attempts', 'Input missing', '#f2a65a'),
    'unsuccessful-output-missing': ('Unsuccessful attempts', 'Output missing', '#e8833a'),
    'unsuccessful-stdout-missing': ('Unsuccessful attempts', 'Stdout missing', '#d0692a'),
    'unsuccessful-signal': ('Unsuccessful attempts', 'Signal', '#a83232'),
    'unsuccessful-resource-exhaustion': ('Unsuccessful attempts', 'Resource exhaustion', '#7f1d1d'),
    'unsuccessful-max-end-time': ('Unsuccessful attempts', 'Max end time', '#b45309'),
    'unsuccessful-unknown': ('Unsuccessful attempts', 'Unknown', '#6b7280'),
    'unsuccessful-forsaken': ('Unsuccessful attempts', 'Forsaken', '#b5657f'),
    'unsuccessful-max-retries': ('Unsuccessful attempts', 'Max retries', '#92400e'),
    'unsuccessful-max-wall-time': ('Unsuccessful attempts', 'Max wall time', '#c2410c'),
    'unsuccessful-monitor-error': ('Unsuccessful attempts', 'Monitor error', '#dc2626'),
    'unsuccessful-output-transfer-error': ('Unsuccessful attempts', 'Output transfer error', '#ef7b6b'),
    'unsuccessful-location-missing': ('Unsuccessful attempts', 'Location missing', '#f59e0b'),
    'unsuccessful-cancelled': ('Unsuccessful attempts', 'Cancelled', '#9ca3af'),
    'unsuccessful-library-exit': ('Unsuccessful attempts', 'Library exit', '#be185d'),
    'unsuccessful-sandbox-exhaustion': ('Unsuccessful attempts', 'Sandbox exhaustion', '#9f1239'),
    'unsuccessful-missing-library': ('Unsuccessful attempts', 'Missing library', '#db2777'),
    'unsuccessful-worker-disconnected': ('Unsuccessful attempts', 'Worker disconnected', '#9a7b3c'),
    # Tasks without worker (never dispatched or dispatch failed)
    'unsuccessful-undispatched': ('Unsuccessful attempts', 'Undispatched', '#eab308'),
    'unsuccessful-failed-to-dispatch': ('Unsuccessful attempts', 'Failed to dispatch', '#ca8a04'),
}

SUCCESS_PHASES = (
    ('successful-committing-to-worker', 'when_running', 'time_worker_start'),
    ('successful-executing-on-worker', 'time_worker_start', 'time_worker_end'),
    ('successful-retrieving-to-manager', 'time_worker_end', 'when_waiting_retrieval'),
)
SUCCESS_FLOATS = ('when_ready', 'when_running', 'time_worker_start', 'time_worker_end',
                  'execution_time', 'when_waiting_retrieval', 'when_retrieved', 'when_done')
FAILURE_FLOATS = ('when_ready', 'when_running', 'when_failure_happens', 'execution_time', 'when_done')

BARS_FORMAT = 'taskvine-timeline-bars/3'
BARS_MAGIC = b'TVB1'
KIND_WORKER, KIND_TASK = 0, 1
NO_TYPE = 255


def calculate_legend(successful_count_actual, workers):
    # Metadata belongs to the request-pinned immutable snapshot.
    metadata = get_run_snapshot().metadata
    del workers

    counts = defaultdict(int)

    # Successful task phases: use max(metadata, actual) so legend shows when we have
    # either metadata count or actual bars; ensures checkboxes exist for plotting
    successful_count = max(metadata.get('successful_tasks', 0), successful_count_actual)
    counts['successful-committing-to-worker'] = successful_count
    counts['successful-executing-on-worker'] = successful_count
    counts['successful-retrieving-to-manager'] = successful_count

    counts['recovery-successful'] = metadata.get('recovery_successful', 0)
    counts['recovery-unsuccessful'] = metadata.get('recovery_unsuccessful', 0)

    # Note: metadata keys may be strings after JSON load, convert to int for lookup
    task_status_counts = metadata.get('task_status_counts', {})
    unknown_count = 0
    for status, count in task_status_counts.items():
        status_int = int(status) if isinstance(status, str) else status
        if status_int != 0:
            key = TASK_STATUS_TO_CHECKBOX_NAME.get(status_int)
            if key:
                counts[key] = count
            else:
                unknown_count += count
    if unknown_count > 0:
        counts['unsuccessful-unknown'] = counts.get('unsuccessful-unknown', 0) + unknown_count

    counts['workers'] = metadata.get('total_workers', 0)

    group_map = defaultdict(lambda: {'total': 0, 'items': []})
    for key, (group, label, color) in LEGEND_SCHEMA.items():
        count = counts.get(key, 0)
        if count == 0:
            continue
        group_map[group]['items'].append({'id': key, 'label': label, 'count': count, 'color': color})

    group_map['Successful attempts']['total'] = metadata.get('successful_tasks', 0)
    group_map['Unsuccessful attempts']['total'] = metadata.get('unsuccessful_tasks', 0)
    group_map['Recovery attempts']['total'] = metadata.get('recovery_tasks', 0)
    group_map['Worker sessions']['total'] = metadata.get('total_workers', 0)

    return [
        {'group': group, 'total': group_map[group]['total'], 'items': group_map[group]['items']}
        for group in ['Successful attempts', 'Unsuccessful attempts', 'Recovery attempts', 'Worker sessions']
    ]


def downsample_tasks(tasks, key="execution_time", max_tasks=None):
    """Legacy JSON only: keep the longest tasks. The binary bars are never downsampled."""
    if not max_tasks:
        max_tasks = current_app.config["DOWNSAMPLE_TASK_BARS"]
    if len(tasks) <= max_tasks:
        return tasks
    return sorted(tasks, key=lambda x: x[key] if x[key] is not None else -math.inf, reverse=True)[:max_tasks]


PACK_MIN_WORKERS = 300
PACK_MAX_RATIO = 0.6


def _lane_map(workers, task_worker_ids):
    """Map worker ids to reusable row lanes when that saves most rows, else None.

    Each worker occupies a lane from its first connect to its last disconnect;
    a lane is reused by the next worker that connects after it frees up.
    Workers and task-only worker ids without a span get fresh lanes after
    the packed ones, in order of appearance.
    """
    spans = []
    for worker in workers:
        starts = [t for t in worker['time_connected'] if t is not None]
        ends = [t for t in worker['time_disconnected'] if t is not None]
        if not starts:
            continue
        spans.append((min(starts), max(ends) if ends else float('inf'), worker))
    if len(spans) < PACK_MIN_WORKERS:
        return None
    spans.sort(key=lambda item: item[0])
    lane_free_at = []
    lane_of = {}
    for start, end, worker in spans:
        lane = next((i for i, free in enumerate(lane_free_at) if free <= start), None)
        if lane is None:
            lane = len(lane_free_at)
            lane_free_at.append(end)
        else:
            lane_free_at[lane] = end
        lane_of[worker['id']] = lane + 1
    if len(lane_free_at) > PACK_MAX_RATIO * len(spans):
        return None
    next_lane = len(lane_free_at) + 1
    for worker_id in [w['id'] for w in workers] + list(task_worker_ids):
        if worker_id not in lane_of:
            lane_of[worker_id] = next_lane
            next_lane += 1
    return lane_of


def _str_or_empty(value):
    return '' if is_missing_value(value) else str(value)


def _bool_expr(column):
    return pl.col(column).cast(pl.String).str.to_lowercase().is_in(['true', '1', '1.0']).fill_null(False)


@dataclass
class Timeline:
    tasks: pl.DataFrame          # successful + unsuccessful rows in CSV order; `ref` = row position
    workers: list
    y_domain: list
    y_tick_values: list
    packed: bool
    successful_count: int


def _y_ticks(y_domain):
    """Label round worker numbers (1, 200, 400, ...) at their first core band."""
    first_band = {}
    for band in y_domain:
        first_band.setdefault(int(band.split('-')[0]), band)
    worker_ids = sorted(first_band)
    if len(worker_ids) <= 6:
        return [first_band[w] for w in worker_ids]
    span = worker_ids[-1] - worker_ids[0]
    raw = span / 5
    magnitude = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    wanted = [worker_ids[0]] + [int(v) for v in range(int(math.ceil(worker_ids[0] / step) * step), worker_ids[-1] + 1, max(1, int(step)))]
    ticks = []
    for target in wanted:
        nearest = min(worker_ids, key=lambda w: abs(w - target))
        if first_band[nearest] not in ticks:
            ticks.append(first_band[nearest])
    return ticks


def load_timeline(csv_path) -> Timeline:
    df = read_csv_frame(csv_path)
    floats = sorted(set(SUCCESS_FLOATS) | set(FAILURE_FLOATS))
    for column in floats + ['worker_id', 'core_id', 'task_id', 'task_try_id']:
        if column not in df.columns:
            df = df.with_columns(pl.lit(None).alias(column))

    tasks = (
        df.filter(pl.col('record_type').is_in(['successful_tasks', 'unsuccessful_tasks'])
                  & pl.col('task_id').is_not_null())
        .with_columns(
            [pl.col(c).cast(pl.Float64, strict=False) for c in floats]
            + [pl.col(c).cast(pl.Float64, strict=False).cast(pl.Int64, strict=False)
               for c in ('task_id', 'task_try_id', 'worker_id', 'core_id')]
            + [_bool_expr('is_recovery_task').alias('is_recovery_task')]
        )
        .filter(pl.col('worker_id').is_not_null() & pl.col('core_id').is_not_null())
        .with_row_index('ref')
    )

    workers = []
    for row in df.filter(pl.col('record_type') == 'worker').iter_rows(named=True):
        if is_missing_value(row.get('worker_id')):
            continue
        workers.append({
            'hash': _str_or_empty(row.get('hash')),
            'id': int(row['worker_id']),
            'worker_entry': str(row['worker_entry']),
            'time_connected': parse_worker_time_list(row.get('time_connected')),
            'time_disconnected': parse_worker_time_list(row.get('time_disconnected')),
            'cores': task_execution_safe_int(row, 'cores') or 0,
            'memory_mb': task_execution_safe_int(row, 'memory_mb') or 0,
            'disk_mb': task_execution_safe_int(row, 'disk_mb') or 0,
            'gpus': task_execution_safe_int(row, 'gpus') or 0,
        })

    # Many short-lived workers turn the chart into an empty diagonal: reuse
    # rows (lanes) once a worker has disconnected.
    task_worker_ids = tasks.get_column('worker_id').unique(maintain_order=True).to_list()
    lane_of = _lane_map(workers, task_worker_ids)
    packed = lane_of is not None
    if packed:
        for worker in workers:
            worker['worker_number'] = worker['id']
            worker['id'] = lane_of[worker['id']]
        tasks = tasks.with_columns(
            pl.col('worker_id').alias('worker_number'),
            pl.col('worker_id').replace_strict(lane_of, return_dtype=pl.Int64).alias('worker_id'),
        )

    # Bands from workers AND tasks (tasks may reference workers not in the list, e.g. no hash)
    band_set = set()
    for w in workers:
        for i in range(1, max(1, w['cores']) + 1):
            band_set.add((w['id'], i))
    band_set.update(tasks.select('worker_id', 'core_id').unique().iter_rows())
    y_domain = [f"{w}-{c}" for w, c in sorted(band_set)]

    return Timeline(
        tasks=tasks, workers=workers, y_domain=y_domain, y_tick_values=_y_ticks(y_domain), packed=packed,
        successful_count=tasks.filter(pl.col('record_type') == 'successful_tasks').height,
    )


def task_detail(row) -> dict:
    """Tooltip payload for one task row (same fields the legacy JSON carried)."""
    data = {
        'task_id': row['task_id'],
        'try_id': row['task_try_id'],
        'worker_entry': str(row['worker_entry']),
        'worker_id': row['worker_id'],
        'core_id': row['core_id'],
        'cores_requested': task_execution_safe_int(row, 'cores_requested'),
        'is_recovery_task': bool(row['is_recovery_task']),
        'input_files': _str_or_empty(row.get('input_files')),
        'output_files': _str_or_empty(row.get('output_files')),
        'num_input_files': task_execution_safe_int(row, 'num_input_files') or 0,
        'num_output_files': task_execution_safe_int(row, 'num_output_files') or 0,
        'task_status': task_execution_safe_int(row, 'task_status'),
        'category': _str_or_empty(row.get('category')),
    }
    if 'worker_number' in row:
        data['worker_number'] = row['worker_number']
    if row['record_type'] == 'successful_tasks':
        data.update({key: task_execution_safe_float(row, key) for key in SUCCESS_FLOATS})
    else:
        data.update({key: task_execution_safe_float(row, key) for key in FAILURE_FLOATS})
        name = row.get('unsuccessful_checkbox_name')
        data['unsuccessful_checkbox_name'] = 'unknown' if is_missing_value(name) else str(name)
    return data


# ---------- binary bars ----------

def build_bars(timeline: Timeline) -> bytes:
    """Every drawable bar in draw order: worker sessions, then failed attempts,
    then each successful attempt's three phases back to back. A bar is drawable
    when both ends are finite, end > start, and its row exists."""
    band_index = {band: i for i, band in enumerate(timeline.y_domain)}
    types = []
    type_index = {}

    def tid(name):
        if name not in type_index:
            type_index[name] = len(types)
            types.append(name)
        return type_index[name]

    tid('workers')
    columns = {k: [] for k in ('start', 'end', 'band', 'span', 'ref', 'task', 'try', 'type', 'rtype', 'kind')}

    def extend(start, end, band, span, ref, type_, rtype, kind, task=0, try_=0):
        start = np.asarray(start, dtype=np.float64)
        end = np.asarray(end, dtype=np.float64)
        band = np.asarray(band, dtype=np.int64)
        keep = np.isfinite(start) & np.isfinite(end) & (end > start) & (band >= 0)
        n = int(keep.sum())
        for key, value in (('start', start), ('end', end), ('band', band), ('span', span),
                           ('ref', ref), ('task', task), ('try', try_), ('type', type_), ('rtype', rtype)):
            value = np.broadcast_to(np.asarray(value), keep.shape)
            columns[key].append(value[keep])
        columns['kind'].append(np.full(n, kind))

    # worker sessions: the bar spans all of the worker's core rows, anchored at its top core
    w_start, w_end, w_band, w_span, w_ref = [], [], [], [], []
    for i, worker in enumerate(timeline.workers):
        band = band_index.get(f"{worker['id']}-{worker['cores']}", -1)
        for start, end in zip(worker['time_connected'], worker['time_disconnected']):
            w_start.append(np.nan if start is None else float(start))
            w_end.append(np.nan if end is None else float(end))
            w_band.append(band)
            w_span.append(max(1, worker['cores']))
            w_ref.append(i)
    if w_start:
        extend(w_start, w_end, w_band, np.array(w_span), np.array(w_ref), 0, NO_TYPE, KIND_WORKER)

    tasks = timeline.tasks
    bands = pl.DataFrame({
        'worker_id': [int(b.split('-')[0]) for b in timeline.y_domain],
        'core_id': [int(b.split('-')[1]) for b in timeline.y_domain],
        'band': list(range(len(timeline.y_domain))),
    }, schema={'worker_id': pl.Int64, 'core_id': pl.Int64, 'band': pl.Int64})
    tasks = tasks.join(bands, on=['worker_id', 'core_id'], how='left', maintain_order='left')

    def f64(frame, column):
        return frame.get_column(column).cast(pl.Float64).fill_null(np.nan).to_numpy()

    def ids(frame, column):
        return frame.get_column(column).fill_null(0).clip(0, 2**32 - 1).to_numpy()

    failed = tasks.filter(pl.col('record_type') == 'unsuccessful_tasks')
    if failed.height:
        names = failed.get_column('unsuccessful_checkbox_name').cast(pl.String).fill_null('unknown').to_list()
        recovery = failed.get_column('is_recovery_task').to_numpy()
        extend(f64(failed, 'when_running'), f64(failed, 'when_failure_happens'),
               failed.get_column('band').fill_null(-1).to_numpy(), 1,
               failed.get_column('ref').to_numpy(),
               np.array([tid(n) for n in names]),
               np.where(recovery, tid('recovery-unsuccessful'), NO_TYPE), KIND_TASK,
               ids(failed, 'task_id'), ids(failed, 'task_try_id'))

    done = tasks.filter(pl.col('record_type') == 'successful_tasks')
    if done.height:
        recovery = done.get_column('is_recovery_task').to_numpy()
        rtype = np.where(recovery, tid('recovery-successful'), NO_TYPE)
        band = done.get_column('band').fill_null(-1).to_numpy()
        ref = done.get_column('ref').to_numpy()
        # interleave phases per task: shape (tasks, 3) flattened row-major
        starts = np.stack([f64(done, a) for _, a, _ in SUCCESS_PHASES], axis=1).ravel()
        ends = np.stack([f64(done, b) for _, _, b in SUCCESS_PHASES], axis=1).ravel()
        phase_types = np.tile([tid(name) for name, _, _ in SUCCESS_PHASES], done.height)
        extend(starts, ends, np.repeat(band, 3), 1, np.repeat(ref, 3), phase_types, np.repeat(rtype, 3), KIND_TASK,
               np.repeat(ids(done, 'task_id'), 3), np.repeat(ids(done, 'task_try_id'), 3))

    dtypes = (('start', '<f8'), ('end', '<f8'), ('band', '<i4'), ('ref', '<i4'),
              ('span', '<u2'), ('task', '<u4'), ('try', '<u4'), ('type', 'u1'), ('rtype', 'u1'), ('kind', 'u1'))
    arrays = []
    for name, dtype in dtypes:
        parts = columns[name]
        arrays.append((name, dtype, np.concatenate(parts).astype(dtype) if parts else np.zeros(0, dtype)))
    count = len(arrays[0][2])
    if len(types) > NO_TYPE:
        raise ChartBuildError('too many bar types for the binary timeline')
    arrays += hit_index(dict((name, array) for name, _, array in arrays), len(timeline.y_domain))

    layout = []
    offset = 0
    for name, dtype, array in arrays:
        layout.append({'name': name, 'dtype': dtype, 'offset': offset, 'length': len(array)})
        offset += (array.nbytes + 7) // 8 * 8
    meta = json.dumps({'format': BARS_FORMAT, 'count': count, 'types': types, 'columns': layout,
                       'bands': len(timeline.y_domain)}).encode()
    header_len = (8 + len(meta) + 7) // 8 * 8
    out = bytearray(header_len + offset)
    out[0:4] = BARS_MAGIC
    out[4:8] = len(meta).to_bytes(4, 'little')
    out[8:8 + len(meta)] = meta
    for (name, dtype, array), col in zip(arrays, layout):
        start = header_len + col['offset']
        out[start:start + array.nbytes] = array.tobytes()
    return bytes(out)


def hit_index(cols, bands):
    """Hover lookup tables, precomputed so the browser does no sorting.

    hit_order:   task bar indices grouped by band, each group sorted by (start, index)
    hit_offsets: group b is hit_order[hit_offsets[b]:hit_offsets[b + 1]]
    hit_reach:   running max of end within each group (lets a backward scan stop)
    hit_workers: worker bar indices in paint order
    """
    kind = cols['kind']
    tasks = np.nonzero(kind != KIND_WORKER)[0]
    band = cols['band'][tasks]
    start = cols['start'][tasks]
    order = tasks[np.lexsort((tasks, start, band))]
    counts = np.bincount(cols['band'][order], minlength=bands) if len(order) else np.zeros(bands, dtype=np.int64)
    offsets = np.zeros(bands + 1, dtype=np.int64)
    np.cumsum(counts, out=offsets[1:])
    ends = cols['end'][order]
    reach = np.empty_like(ends)
    for b in np.nonzero(counts)[0]:
        lo, hi = offsets[b], offsets[b + 1]
        np.maximum.accumulate(ends[lo:hi], out=reach[lo:hi])
    workers = np.nonzero(kind == KIND_WORKER)[0]
    return [
        ('hit_order', '<i4', order.astype('<i4')),
        ('hit_offsets', '<i4', offsets.astype('<i4')),
        ('hit_reach', '<f8', reach.astype('<f8')),
        ('hit_workers', '<i4', workers.astype('<i4')),
    ]


# ---------- per-revision cache ----------

_CACHE_LOCK = threading.Lock()
_CACHE = OrderedDict()   # (csv path, mtime_ns, size) -> {'timeline', 'bars', 'bars_gz'}
_CACHE_SIZE = 6


def _cache_key(csv_path):
    stat = os.stat(csv_path)
    return (os.path.abspath(csv_path), stat.st_mtime_ns, stat.st_size)


_LOAD_LOCKS = {}          # key -> Lock, so concurrent first requests share one load
TIMELINE_CACHE_VERSION = 'timeline-v2'


def _timeline_cache_path(snapshot, key):
    cache_dir = _disk_cache_dir(snapshot)
    return cache_dir / f"{TIMELINE_CACHE_VERSION}-{key[1]}-{key[2]}" if cache_dir else None


def _read_cached_timeline(path):
    try:
        meta = json.loads((path / 'meta.json').read_text(encoding='utf-8'))
        tasks = pl.read_ipc(path / 'tasks.arrow')
        return Timeline(tasks=tasks, **meta)
    except Exception:  # an unreadable cache only costs a rebuild from the CSV
        return None


def _write_cached_timeline(path, timeline):
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}-{threading.get_ident()}")
    try:
        tmp.mkdir()   # no parents: a pruned revision's cache must stay gone
        timeline.tasks.write_ipc(tmp / 'tasks.arrow', compression='uncompressed')
        (tmp / 'meta.json').write_text(json.dumps({
            'workers': timeline.workers, 'y_domain': timeline.y_domain,
            'y_tick_values': timeline.y_tick_values, 'packed': timeline.packed,
            'successful_count': timeline.successful_count,
        }), encoding='utf-8')
        os.replace(tmp, path)
    except OSError:
        pass
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)


def _entry(snapshot):
    """The revision's parsed timeline: memory, else the on-disk Arrow copy, else the CSV."""
    csv_path = snapshot.csv_file_task_execution_details
    key = _cache_key(csv_path)
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry is not None:
            _CACHE.move_to_end(key)
            return entry
        load_lock = _LOAD_LOCKS.setdefault(key, threading.Lock())
    with load_lock:
        with _CACHE_LOCK:
            entry = _CACHE.get(key)
        if entry is None:
            path = _timeline_cache_path(snapshot, key)
            timeline = _read_cached_timeline(path) if path and path.is_dir() else None
            if timeline is None:
                timeline = load_timeline(csv_path)
                if path:
                    _write_cached_timeline(path, timeline)
            entry = {'timeline': timeline, 'lock': threading.Lock()}
            with _CACHE_LOCK:
                _CACHE[key] = entry
                while len(_CACHE) > _CACHE_SIZE:
                    _CACHE.popitem(last=False)
    with _CACHE_LOCK:
        _LOAD_LOCKS.pop(key, None)
    return entry


_PREWARMING = set()
_PREWARM_THREADS = set()


def wait_for_prewarm(timeout=30.0):
    """Block until background timeline builds finish (tests, shutdown)."""
    with _CACHE_LOCK:
        threads = list(_PREWARM_THREADS)
    for thread in threads:
        thread.join(timeout)


def prewarm(snapshot):
    """Load the timeline and build its bars in the background, once per revision."""
    try:
        key = _cache_key(snapshot.csv_file_task_execution_details)
    except OSError:
        return
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if (cached is not None and 'bars' in cached) or key in _PREWARMING:
            return
        _PREWARMING.add(key)

    def run():
        try:
            timeline_bars(snapshot)
        except Exception as error:  # a broken run reports its error on the real request
            snapshot.log_warning(f"timeline prewarm failed: {error}")
        finally:
            with _CACHE_LOCK:
                _PREWARMING.discard(key)
                _PREWARM_THREADS.discard(threading.current_thread())

    thread = threading.Thread(target=run, name='timeline-prewarm', daemon=True)
    with _CACHE_LOCK:
        _PREWARM_THREADS.add(thread)
    thread.start()


def _disk_cache_dir(snapshot):
    svg_dir = getattr(snapshot, 'svg_files_dir', None)
    if not svg_dir or not getattr(snapshot, 'revision', None):
        return None
    # cache/<revision>/ sits beside svg-files and is outside the immutable snapshot
    return Path(svg_dir).parent


def timeline_bars(snapshot):
    """(raw bytes, gzip bytes) for the snapshot's bars, built at most once per revision."""
    entry = _entry(snapshot)
    with entry['lock']:
        if 'bars' not in entry:
            cache_dir = _disk_cache_dir(snapshot)
            name = f"timeline-bars-v3-{_cache_key(snapshot.csv_file_task_execution_details)[1]}.bin.gz"
            path = cache_dir / name if cache_dir else None
            gz = None
            if path and path.is_file():
                try:
                    gz = path.read_bytes()
                    raw = gzip.decompress(gz)
                    if raw[:4] != BARS_MAGIC:
                        gz = None
                except (OSError, EOFError, gzip.BadGzipFile):
                    gz = None
            if gz is None:
                raw = build_bars(entry['timeline'])
                gz = gzip.compress(raw, compresslevel=1, mtime=0)
                if path:
                    try:
                        tmp = path.with_suffix(f'.tmp{os.getpid()}-{threading.get_ident()}')
                        tmp.write_bytes(gz)
                        os.replace(tmp, path)
                    except OSError:
                        pass
            entry['bars'], entry['bars_gz'] = raw, gz
        return entry['bars'], entry['bars_gz']


def timeline_task(snapshot, ref):
    tasks = _entry(snapshot)['timeline'].tasks
    if ref < 0 or ref >= tasks.height:
        return None
    return task_detail(tasks.row(ref, named=True))


@check_and_reload_data()
def get_task_execution_details(args):
    try:
        snapshot = get_run_snapshot()
        timeline = _entry(snapshot)['timeline']
        x_domain = get_current_time_domain()
        data = {
            'legend': calculate_legend(timeline.successful_count, timeline.workers),
            'workers': timeline.workers,
            'x_domain': x_domain,
            'x_tick_values': compute_linear_tick_values(x_domain),
            'x_tick_formatter': d3_time_formatter(),
            'y_domain': timeline.y_domain,
            'y_tick_values': timeline.y_tick_values,
            'y_tick_formatter': d3_worker_core_formatter(),
            'packed': timeline.packed,
        }
        if args.get('bars') == 'binary':
            data['bars'] = 'binary'
            return data

        successful_tasks, unsuccessful_tasks = [], []
        for row in timeline.tasks.iter_rows(named=True):
            target = successful_tasks if row['record_type'] == 'successful_tasks' else unsuccessful_tasks
            target.append(task_detail(row))
        data['successful_tasks'] = downsample_tasks(successful_tasks)
        data['unsuccessful_tasks'] = downsample_tasks(unsuccessful_tasks)
        return data

    except ChartBuildError:
        raise
    except Exception as e:
        get_run_snapshot().log_error(f"Error in get_task_execution_details: {e}")
        raise ChartBuildError(str(e)) from e
