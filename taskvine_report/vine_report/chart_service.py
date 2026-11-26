"""Generic, revision-safe query service for standard report charts."""

from __future__ import annotations

import copy
import csv
import json
import math
import threading
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import numpy as np
import polars as pl

from .metric_registry import MetricSpec, metric_spec
from .temporal_series import normalize_temporal_points, time_context
from taskvine_report.vine_parse import csv_contract as C


class ChartQueryError(ValueError):
    pass


ALLOWED_QUERY_FIELDS = {"start", "end", "series", "max_points", "view", "evidence", "accumulated"}


def _finite(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def normalize_query(args, default_max_points=1000) -> dict:
    unknown = sorted(set(args.keys()) - ALLOWED_QUERY_FIELDS)
    if unknown:
        raise ChartQueryError(f"unsupported query parameter(s): {', '.join(unknown)}")
    start, end = _finite(args.get("start")), _finite(args.get("end"))
    if start is not None and start < 0:
        raise ChartQueryError("start must be non-negative")
    if start is not None and end is not None and end <= start:
        raise ChartQueryError("end must be greater than start")
    supplied = args.get("max_points")
    try:
        maximum = int(supplied if supplied is not None else default_max_points)
    except (TypeError, ValueError) as error:
        raise ChartQueryError("max_points must be an integer") from error
    if supplied is None:
        maximum = min(5000, max(10, maximum))
    elif not 10 <= maximum <= 5000:
        raise ChartQueryError("max_points must be between 10 and 5000")
    selected = args.getlist("series") if hasattr(args, "getlist") else args.get("series", [])
    if isinstance(selected, str):
        selected = [selected]
    evidence = args.get("evidence", "all")
    if evidence not in {"all", "observed"}:
        raise ChartQueryError("evidence must be 'all' or 'observed'")
    view = args.get("view")
    accumulated = str(args.get("accumulated", "")).lower()
    if view is None and accumulated in {"true", "false"}:
        view = "total" if accumulated == "true" else "by-worker"
    return {
        "start": start, "end": end, "series": tuple(sorted(set(selected))),
        "max_points": maximum, "view": view, "evidence": evidence,
    }


def _contract(csv_dir: Path, spec: MetricSpec) -> dict:
    path = csv_dir / C.METRIC_CONTRACTS
    accepted = {spec.id}
    if spec.id == "worker-storage-consumption":
        accepted.add("worker-cache-occupancy")
    if path.is_file():
        with path.open(newline="", encoding="utf-8", errors="replace") as handle:
            for row in csv.DictReader(handle):
                if row.get("metric_id") in accepted:
                    return {
                        **row,
                        "semantics_version": int(row.get("semantics_version") or spec.semantic_version),
                        "coverage": _finite(row.get("coverage")),
                    }
    diagnostics = {}
    path = csv_dir.parent / "vine-logs" / "parse-diagnostics.json"
    if path.is_file():
        try:
            diagnostics = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "metric_id": spec.id, "semantics_version": spec.semantic_version,
        "status": diagnostics.get("status") or "UNKNOWN", "source": spec.source,
        "coverage": None, "unit": spec.y_unit, "inclusion": spec.inclusion,
        "exclusions": spec.exclusions,
        "caveat": "Legacy projection has no metric-specific coverage evidence.",
    }


def _extent(series, index):
    values = [
        float(point[index]) for item in series for point in item.get("points", [])
        if len(point) > index and _finite(point[index]) is not None
    ]
    if not values:
        return [0.0, 1.0]
    low, high = min(values), max(values)
    if low == high:
        return [min(0.0, low), high + max(abs(high) * 0.05, 1.0)]
    return [min(0.0, low), high]


def _evenly_add(target, candidates, slots):
    if slots <= 0 or not candidates:
        return
    stride = len(candidates) / slots
    target.update(candidates[min(int(index * stride), len(candidates) - 1)] for index in range(slots))


def _sample_points(points: list[list], maximum: int, state: bool = False) -> list[list]:
    if len(points) <= maximum:
        return points
    finite = [index for index, point in enumerate(points) if len(point) > 1 and _finite(point[1]) is not None]
    mandatory = {0, len(points) - 1}
    if finite:
        mandatory.add(min(finite, key=lambda i: float(points[i][1])))
        mandatory.add(max(finite, key=lambda i: float(points[i][1])))
    selected = set(mandatory)
    if state:
        buckets = max(1, maximum // 4)
        width = len(points) / buckets
        for bucket in range(buckets):
            left = int(bucket * width)
            right = min(len(points), max(left + 1, int((bucket + 1) * width)))
            indices = list(range(left, right))
            selected.update((left, right - 1))
            selected.add(min(indices, key=lambda i: float(points[i][1])))
            selected.add(max(indices, key=lambda i: float(points[i][1])))
    else:
        _evenly_add(selected, [i for i in range(1, len(points) - 1) if i not in selected], maximum - len(selected))
    if len(selected) > maximum:
        retained = set(mandatory)
        _evenly_add(retained, [i for i in sorted(selected) if i not in mandatory], maximum - len(retained))
        selected = retained
    return [points[index] for index in sorted(selected)]


def _window(points, start, end, state=False):
    if start is None and end is None:
        return points
    result, baseline = [], None
    for point in points:
        x = _finite(point[0])
        if x is None:
            continue
        if start is not None and x < start:
            baseline = point
            continue
        if end is not None and x > end:
            break
        result.append(point)
    if state and baseline is not None and start is not None:
        result.insert(0, [start, baseline[1], *baseline[2:]])
    if state and end is not None and result and result[-1][0] < end:
        result.append([end, result[-1][1], *result[-1][2:]])
    return result


def _temporal_points(points, csv_dir: Path, spec: MetricSpec):
    return normalize_temporal_points(
        points,
        time_context(str(csv_dir)),
        origin=spec.time_origin,
        policy=spec.temporal_policy,
    )


def _read(path: Path) -> pl.DataFrame:
    if not path.is_file():
        raise ChartQueryError(f"metric artifact is missing: {path.name}")
    return pl.read_csv(path, infer_schema_length=None, ignore_errors=False)


def _rank_wide_series(frame, columns, limit):
    if not limit or len(columns) <= limit:
        return columns, {}
    peaks = frame.select([
        pl.col(column).abs().max().fill_null(0).alias(column)
        for column in columns
    ]).row(0, named=True)
    chosen = sorted(columns, key=lambda name: (-float(peaks[name]), name))[:limit]
    return chosen, {
        "available_series": len(columns), "selected_series": len(chosen),
        "omitted_series": len(columns) - len(chosen),
        "series_selection": "highest observed absolute value",
    }


DISTRIBUTION_BINS = 40
LOG_BINS_PER_DECADE = 5
HEATMAP_COLUMNS = 240


def _distribution_edges(values: list[float]) -> tuple[list[float], str]:
    """Shared bin edges for every group of one distribution chart.

    Small integer domains get one bar per value; heavy-tailed positive data
    gets log-spaced bins (5 per decade, with a leading [0, first edge) bin
    for zeros); everything else gets nice linear bins.
    """
    if not values:
        return [0.0, 1.0], "linear"
    low, high = min(values), max(values)
    distinct = sorted(set(values))
    if all(float(v).is_integer() for v in distinct) and high - low <= 60:
        return [v - 0.5 for v in range(int(low), int(high) + 1)] + [high + 0.5], "discrete"
    positive = [v for v in values if v > 0]
    if low >= 0 and positive and max(positive) / min(positive) >= 100:
        start = math.floor(math.log10(min(positive)) * LOG_BINS_PER_DECADE) / LOG_BINS_PER_DECADE
        stop = math.ceil(math.log10(max(positive)) * LOG_BINS_PER_DECADE) / LOG_BINS_PER_DECADE
        steps = max(1, int(round((stop - start) * LOG_BINS_PER_DECADE)))
        edges = [10 ** (start + index / LOG_BINS_PER_DECADE) for index in range(steps + 1)]
        edges[-1] = max(edges[-1], high)
        if low <= 0 < edges[0]:
            edges.insert(0, 0.0)
        return edges, "log"
    if high == low:
        return [low - 0.5, high + 0.5], "linear"
    ticks = np.linspace(low, high, DISTRIBUTION_BINS + 1)
    return [float(edge) for edge in ticks], "linear"


def _histogram(values: list[float], edges: list[float]) -> list[int]:
    counts, _ = np.histogram(np.asarray(values, dtype=float), bins=np.asarray(edges, dtype=float))
    return [int(count) for count in counts]


def _summary_stats(values: list[float]) -> dict:
    if not values:
        return {"count": 0}
    array = np.asarray(values, dtype=float)
    return {
        "count": int(array.size),
        "min": float(array.min()),
        "p50": float(np.percentile(array, 50)),
        "p90": float(np.percentile(array, 90)),
        "p99": float(np.percentile(array, 99)),
        "max": float(array.max()),
        "mean": float(array.mean()),
        "sum": float(array.sum()),
    }


def _build_distribution(csv_dir: Path, spec: MetricSpec, query: dict):
    """Distribution of a per-entity value over all rows (no sampling)."""
    frame = _read(csv_dir / spec.artifact)
    y_field, scale = spec.y_field, spec.value_scale
    if y_field is None:
        for candidate, candidate_scale in spec.options.get("value_fields", {}).items():
            if candidate in frame.columns:
                y_field, scale = candidate, float(candidate_scale)
                break
    if y_field is None or y_field not in frame.columns:
        raise ChartQueryError("metric artifact has no supported value column")
    groups: dict[str, list[float]] = defaultdict(list)
    names = spec.options.get("groups", {})
    group_column = None
    if spec.mode == "grouped_points":
        group_column = spec.extra_fields[int(spec.options.get("group_index", 4)) - 2]
    columns = [y_field] + ([group_column] if group_column else [])
    for row in frame.select(columns).drop_nulls([y_field]).iter_rows():
        value = _finite(row[0])
        if value is None:
            continue
        key = ("1" if bool(row[1]) else "0") if group_column else "all"
        groups[key].append(value * scale)
    everything = [value for values in groups.values() for value in values]
    edges, binning = _distribution_edges(everything)
    order = sorted(groups, key=lambda key: (key != "1", key))
    series = []
    for key in order:
        values = groups[key]
        series.append({
            "id": key,
            "name": names.get(key, key) if group_column else spec.options.get("distribution", {}).get("entity_plural", spec.title).capitalize(),
            "bins": [[edges[i], edges[i + 1], count] for i, count in enumerate(_histogram(values, edges))],
            "stats": _summary_stats(values),
            "points": [],
        })
    metadata = {"input_points": len(everything), "binning": binning, "stats": _summary_stats(everything)}
    return series, metadata, edges


PACK_MIN_ROWS = 100
PACK_MAX_RATIO = 0.6


def _pack_rows(cells, ranking):
    """Greedy lanes: a row joins the first lane whose last active column ends
    before the row's first active column. Returns lanes (lists of row indices)
    when that saves enough rows, else None."""
    if len(ranking) < PACK_MIN_ROWS:
        return None
    lanes, lane_end = [], []
    for i in ranking:
        active = np.flatnonzero(cells[i] > 0)
        start, end = int(active[0]), int(active[-1])
        lane = next((k for k, last in enumerate(lane_end) if last < start), None)
        if lane is None:
            lanes.append([i])
            lane_end.append(end)
        else:
            lanes[lane].append(i)
            lane_end[lane] = end
    return lanes if len(lanes) <= PACK_MAX_RATIO * len(ranking) else None


def _lane_name(names):
    return names[0] if len(names) == 1 else f"{names[0]} +{len(names) - 1} later"


def _build_heatmap(csv_dir: Path, spec: MetricSpec, query: dict):
    """Worker x time matrix: the peak state of every worker in each time bin."""
    frame = _read(csv_dir / spec.artifact)
    columns = [name for name in frame.columns if name not in {spec.x_field, *spec.excluded_columns}]
    if not columns or frame.height == 0:
        return {"rows": [], "columns": [], "values": [], "max": 0}, {"input_points": 0}
    context = time_context(str(csv_dir))
    times = frame[spec.x_field].cast(pl.Float64).to_numpy() + context.offset_for(spec.time_origin)
    matrix = frame.select(columns).fill_null(strategy="forward").fill_null(0).to_numpy().astype(float)
    order = np.argsort(times, kind="stable")
    times, matrix = times[order], matrix[order]
    if context.domain is not None:
        start, end = context.domain
    else:
        start, end = float(times.min()), float(times.max())
    if query.get("start") is not None:
        start = query["start"]
    if query.get("end") is not None:
        end = query["end"]
    if end <= start:
        end = start + 1.0
    edges = np.linspace(start, end, HEATMAP_COLUMNS + 1)
    first = np.searchsorted(times, edges[:-1], side="right")
    last = np.searchsorted(times, edges[1:], side="right")
    cells = np.zeros((len(columns), HEATMAP_COLUMNS))
    for index in range(HEATMAP_COLUMNS):
        carry = matrix[first[index] - 1] if first[index] > 0 else np.zeros(len(columns))
        inside = matrix[first[index]:last[index]]
        cells[:, index] = np.maximum(carry, inside.max(axis=0)) if inside.size else carry
    active = cells.max(axis=1) > 0
    onset = np.where(cells > 0, np.arange(HEATMAP_COLUMNS), HEATMAP_COLUMNS).min(axis=1)
    ranking = sorted((i for i in range(len(columns)) if active[i]), key=lambda i: (onset[i], columns[i]))
    row_names = [columns[i] for i in ranking]
    packed = False
    lanes = _pack_rows(cells, ranking)
    if lanes is not None:
        packed = True
        cells = np.stack([cells[members].max(axis=0) for members in lanes]) if lanes else cells[:0]
        row_names = [_lane_name([columns[i] for i in members]) for members in lanes]
        ranking = list(range(len(lanes)))
    peak = float(cells.max()) if cells.size else 0.0
    nonzero = cells[cells > 0]
    # Color saturates at a robust peak so one burst does not wash out the rest.
    color_max = float(np.percentile(nonzero, 95)) if nonzero.size else peak
    color_max = max(1.0, min(peak, math.ceil(color_max)))
    integral = bool(np.all(np.equal(np.mod(cells, 1), 0)))
    values = [
        [int(v) if integral else round(float(v), 3) for v in cells[i]] for i in ranking
    ]
    total = cells.sum(axis=0)
    return {
        "rows": row_names,
        "packed": packed,
        "columns": [[float(edges[i]), float(edges[i + 1])] for i in range(HEATMAP_COLUMNS)],
        "values": values,
        "max": peak,
        "color_max": color_max,
        "total": [round(float(v), 3) for v in total],
    }, {"input_points": int(frame.height * len(columns)), "available_series": len(columns),
        "active_series": len(ranking)}


def _build_standard(csv_dir: Path, spec: MetricSpec, query: dict):
    frame = _read(csv_dir / spec.artifact)
    selected = set(query["series"])
    series, lookup, input_points, metadata = [], {}, 0, {}
    state = spec.curve == "step"

    if spec.mode == "wide":
        columns = [name for name in frame.columns if name not in {spec.x_field, *spec.excluded_columns}]
        if selected:
            unknown = selected - set(columns)
            if unknown:
                raise ChartQueryError(f"unknown series: {', '.join(sorted(unknown))}")
            columns = [name for name in columns if name in selected]
        else:
            columns, metadata = _rank_wide_series(
                frame, columns, int(spec.options.get("default_series_limit", 0)),
            )
        for column in columns:
            points = [[float(x), float(y)] for x, y in frame.select([spec.x_field, column]).drop_nulls().iter_rows()]
            points = _temporal_points(points, csv_dir, spec)
            points = _window(points, query["start"], query["end"], state)
            input_points += len(points)
            points = _sample_points(points, query["max_points"], state)
            if points:
                series.append({"id": column, "name": column, "points": points})
    elif spec.mode == "columns":
        available = {column for _, column in spec.series_columns}
        unknown = selected - available
        if unknown:
            raise ChartQueryError(f"unknown series: {', '.join(sorted(unknown))}")
        for label, column in spec.series_columns:
            if column not in frame.columns or (selected and column not in selected):
                continue
            points = [[float(x), float(y)] for x, y in frame.select([spec.x_field, column]).drop_nulls().iter_rows()]
            points = _temporal_points(points, csv_dir, spec)
            points = _window(points, query["start"], query["end"], state)
            input_points += len(points)
            points = _sample_points(points, query["max_points"], state)
            if points:
                series.append({"id": column, "name": label, "points": points})
    else:
        y_field, scale = spec.y_field, spec.value_scale
        if y_field is None:
            for candidate, candidate_scale in spec.options.get("value_fields", {}).items():
                if candidate in frame.columns:
                    y_field, scale = candidate, float(candidate_scale)
                    break
        if y_field is None:
            raise ChartQueryError("metric artifact has no supported value column")
        required = [spec.x_field, y_field, *spec.extra_fields]
        if spec.lookup_field:
            required.append(spec.lookup_field)
        missing = [column for column in required if column not in frame.columns]
        if missing:
            raise ChartQueryError(f"metric artifact is missing columns: {', '.join(missing)}")
        points = []
        for row in frame.select(required).drop_nulls([spec.x_field, y_field]).iter_rows(named=True):
            x, y = _finite(row[spec.x_field]), _finite(row[y_field])
            if x is None or y is None:
                continue
            point = [x, y * scale, *(row[field] for field in spec.extra_fields)]
            points.append(point)
            if spec.lookup_field:
                lookup[str(x)] = str(row[spec.lookup_field])
        points.sort(key=lambda point: point[0])
        if spec.time_linked:
            points = _temporal_points(points, csv_dir, spec)
            points = _window(points, query["start"], query["end"], state)
        if spec.mode == "grouped_points":
            grouped = defaultdict(list)
            group_index = int(spec.options.get("group_index", 2))
            for point in points:
                grouped["1" if bool(point[group_index]) else "0"].append(point)
            names = spec.options.get("groups", {})
            for key, values in grouped.items():
                input_points += len(values)
                series.append({"id": key, "name": names.get(key, key),
                               "points": _sample_points(values, query["max_points"])})
        else:
            input_points += len(points)
            points = _sample_points(points, query["max_points"], state)
            if points:
                series.append({"id": spec.id, "name": spec.title, "points": points})
    metadata["input_points"] = input_points
    if lookup:
        metadata["lookup"] = lookup
    return series, metadata


def _legacy_cache_series(csv_dir: Path, query: dict):
    frame = _read(csv_dir / C.WORKER_STORAGE_CONSUMPTION)
    columns = [name for name in frame.columns if name not in {"time", "workflow_completion_percentage"}]
    selected = set(query["series"])
    if selected:
        unknown = selected - set(columns)
        if unknown:
            raise ChartQueryError(f"unknown series: {', '.join(sorted(unknown))}")
        columns = [name for name in columns if name in selected]
    frame = frame.select(["time", *columns])
    if query["view"] == "total":
        totals = frame.select(columns).fill_null(strategy="forward").fill_null(0).select(
            pl.sum_horizontal(pl.all()).alias("total")
        )["total"].to_list()
        points = [[float(time), float(total) * 2**20] for time, total in zip(frame["time"], totals)]
        points = _window(points, query["start"], query["end"], True)
        count = len(points)
        return [{"id": "total", "name": "Total", "points": _sample_points(points, query["max_points"], True)}], {
            "legacy": True, "input_points": count,
        }
    series, count = [], 0
    for column in columns:
        points = [[float(x), float(y) * 2**20] for x, y in frame.select(["time", column]).drop_nulls().iter_rows()]
        points = _window(points, query["start"], query["end"], True)
        count += len(points)
        points = _sample_points(points, query["max_points"], True)
        if points:
            series.append({"id": column, "name": column, "points": points})
    return series, {"legacy": True, "input_points": count}


def _build_cache_occupancy(csv_dir: Path, query: dict):
    path = csv_dir / C.METRIC_WORKER_CACHE_OCCUPANCY
    if not path.is_file():
        return _legacy_cache_series(csv_dir, query)
    frame = _read(path)
    if frame.height == 0:
        return [], {"input_points": 0}
    if query["evidence"] == "observed":
        frame = frame.filter(pl.col("evidence") == "observed")
    workers = sorted(str(value) for value in frame["worker_id"].unique().drop_nulls())
    selected = set(query["series"])
    if selected:
        unknown = selected - set(workers)
        if unknown:
            raise ChartQueryError(f"unknown series: {', '.join(sorted(unknown))}")
        workers = [worker for worker in workers if worker in selected]
        frame = frame.filter(pl.col("worker_id").is_in(workers))
    cache_spec = metric_spec("worker-storage-consumption")
    view = query["view"] or cache_spec.options.get("default_view", "total")
    if view not in {"by-worker", "total"}:
        raise ChartQueryError("view must be 'by-worker' or 'total'")
    metadata = {}
    if view == "by-worker" and not selected:
        limit = int(cache_spec.options.get("default_series_limit", 0))
        if limit and len(workers) > limit:
            ranking = (
                frame.filter(pl.col("delta_bytes") > 0)
                .group_by("worker_id").agg(pl.col("delta_bytes").sum().alias("cached_bytes"))
                .sort(["cached_bytes", "worker_id"], descending=[True, False])
            )
            available = len(workers)
            workers = [str(value) for value in ranking["worker_id"].head(limit)]
            frame = frame.filter(pl.col("worker_id").is_in(workers))
            metadata = {
                "available_series": available, "selected_series": len(workers),
                "omitted_series": available - len(workers),
                "series_selection": "highest cumulative cached bytes",
            }
    groups = [("total", "Total", frame)] if view == "total" else [
        (worker, worker, frame.filter(pl.col("worker_id") == worker)) for worker in workers
    ]
    series, input_points = [], 0
    for series_id, name, group in groups:
        states = (
            group.group_by("time").agg(pl.col("delta_bytes").sum()).sort("time")
            .with_columns(pl.col("delta_bytes").cum_sum().clip(0).alias("value"))
        )
        points = [[float(x), float(y)] for x, y in states.select(["time", "value"]).iter_rows()]
        points = _temporal_points(points, csv_dir, cache_spec)
        points = _window(points, query["start"], query["end"], True)
        input_points += len(points)
        points = _sample_points(points, query["max_points"], True)
        if points:
            series.append({"id": series_id, "name": name, "points": points})
    return series, {
        "input_event_rows": frame.height, "input_state_points": input_points,
        "input_points": input_points, **metadata,
    }


@lru_cache(maxsize=256)
def _cached_payload(run_id: str, revision: str, csv_dir_string: str, metric_id: str, query_items: tuple) -> dict:
    # run_id and revision are part of the cache key so a refreshed run (new
    # revision) never reuses a payload built from an earlier revision, even
    # when the snapshot reuses the same CSV directory.
    csv_dir = Path(csv_dir_string)
    spec = metric_spec(metric_id)
    if spec is None or spec.mode == "source":
        raise ChartQueryError(f"unknown standard metric: {metric_id}")
    query = dict(query_items)
    query["series"] = tuple(query.get("series", ()))
    views = spec.options.get("views", [])
    view = query.get("view") or spec.options.get("default_view")
    if not query.get("view") and query.get("series") and view in {"heatmap", "distribution"}:
        view = None  # an explicit series selection asks for the per-series view
    if view and views and view not in views:
        raise ChartQueryError(f"view must be one of: {', '.join(views)}")
    if view == "distribution":
        return _distribution_payload(csv_dir, spec, query)
    if view == "heatmap":
        return _heatmap_payload(csv_dir, spec, query)
    if spec.mode == "cache_occupancy":
        series, metadata = _build_cache_occupancy(csv_dir, query)
    elif spec.mode == "custom":
        raise ChartQueryError(f"metric requires a custom endpoint: {metric_id}")
    else:
        series, metadata = _build_standard(csv_dir, spec, query)
    output_points = sum(len(item["points"]) for item in series)
    input_points = int(metadata.get("input_points", output_points))
    contract = _contract(csv_dir, spec)
    if metadata.get("legacy"):
        contract = {
            **contract, "status": "PARTIAL",
            "caveat": "Legacy cache projection; re-run vine_parse for residency evidence and reconciliation.",
        }
    context = time_context(str(csv_dir))
    x_domain = _extent(series, 0)
    if spec.time_linked and context.domain is not None:
        x_domain = [
            query.get("start") if query.get("start") is not None else context.domain[0],
            query.get("end") if query.get("end") is not None else context.domain[1],
        ]
    return {
        "metric_id": metric_id, "available": bool(series), "contract": contract,
        "renderer": spec.renderer, "curve": spec.curve,
        "axes": {
            "x": {"unit": spec.x_unit, "domain": x_domain},
            "y": {"unit": spec.y_unit, "domain": _extent(series, 1)},
        },
        "series": series, "query": query,
        "sampling": {
            "method": "state-first-min-max-last" if spec.curve == "step" else "endpoint-extrema-stride",
            "max_points_per_series": query["max_points"], "input_points": input_points,
            "output_points": output_points, "lossy": output_points < input_points,
        },
        "metadata": metadata,
        "point_fields": [spec.x_field, spec.y_field or "value", *spec.extra_fields],
    }


def _distribution_payload(csv_dir: Path, spec: MetricSpec, query: dict) -> dict:
    series, metadata, edges = _build_distribution(csv_dir, spec, query)
    peak = max((bin_[2] for item in series for bin_ in item["bins"]), default=0)
    stacked = [0.0] * (len(edges) - 1)
    for item in series:
        for index, bin_ in enumerate(item["bins"]):
            stacked[index] += bin_[2]
    distribution = spec.options.get("distribution", {})
    return {
        "metric_id": spec.id, "available": bool(metadata["input_points"]), "contract": _contract(csv_dir, spec),
        "renderer": "histogram", "curve": "linear", "view": "distribution",
        "axes": {
            "x": {"unit": spec.y_unit, "domain": [edges[0], edges[-1]], "scale": metadata["binning"],
                  "label": distribution.get("value_label", spec.title)},
            "y": {"unit": "count", "domain": [0, max(stacked, default=peak) or 1],
                  "label": f"Number of {distribution.get('entity_plural', 'items')}"},
        },
        "series": series, "query": query, "metadata": metadata,
        "sampling": {"method": "exact-histogram", "input_points": metadata["input_points"],
                     "output_points": len(edges) - 1, "lossy": False},
        "point_fields": [spec.x_field, spec.y_field or "value", *spec.extra_fields],
    }


def _heatmap_payload(csv_dir: Path, spec: MetricSpec, query: dict) -> dict:
    heatmap, metadata = _build_heatmap(csv_dir, spec, query)
    domain = [heatmap["columns"][0][0], heatmap["columns"][-1][1]] if heatmap["columns"] else [0, 1]
    return {
        "metric_id": spec.id, "available": bool(heatmap["rows"]), "contract": _contract(csv_dir, spec),
        "renderer": "heatmap", "curve": spec.curve, "view": "heatmap",
        "axes": {"x": {"unit": "seconds", "domain": domain, "label": "Runtime"},
                 "y": {"unit": "category", "label": spec.options.get("row_label", "Worker")}},
        "heatmap": heatmap, "series": [], "query": query, "metadata": metadata,
        "sampling": {"method": "per-bin-peak", "input_points": metadata["input_points"],
                     "output_points": len(heatmap["rows"]) * len(heatmap["columns"]), "lossy": True},
        "point_fields": [],
    }


_FLIGHT_LOCKS = tuple(threading.Lock() for _ in range(32))


def chart_payload(snapshot, metric_id: str, query: dict) -> dict:
    immutable_query = tuple(sorted(query.items()))
    key = (
        str(snapshot.run_id), str(snapshot.revision),
        str(snapshot.csv_files_dir), metric_id, immutable_query,
    )
    with _FLIGHT_LOCKS[hash(key) % len(_FLIGHT_LOCKS)]:
        payload = _cached_payload(*key)
    return copy.deepcopy(payload)


def cache_occupancy_peak_bytes(csv_dir: Path | str) -> float | None:
    """Return the exact aggregate peak shared by graph and summary consumers."""
    query = {
        "start": None, "end": None, "series": (), "max_points": 5000,
        "view": "total", "evidence": "all",
    }
    series, _ = _build_cache_occupancy(Path(csv_dir), query)
    values = [point[1] for item in series for point in item.get("points", [])]
    return max(values) if values else None
