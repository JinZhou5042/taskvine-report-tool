import { BaseModule } from './base.js';
import { durationAxisSpec } from './time_format.js';
import { metricContractDetails, metricContractError } from './metric_contract.js';
import {
    PALETTE, seriesColor, humanLabel, bytesAxisSpec, formatBytes, formatCount, formatDurationShort,
    niceDomain, logDurationAxisSpec, compactDuration,
} from './chart_kit.js';

const RATE_UNITS = new Set(['attempts_per_second', 'events_per_second', 'bytes_per_second']);

function finiteExtent(values) {
    const finite = values.map(Number).filter(Number.isFinite);
    if (!finite.length) return [0, 1];
    const lo = Math.min(...finite);
    const hi = Math.max(...finite);
    if (lo === hi) return [Math.min(0, lo), hi === 0 ? 1 : hi * 1.05];
    return [Math.min(0, lo), hi];
}

/** Robust peak: one isolated burst (e.g. every worker released at the end)
 *  must not flatten the rest; such bars are clipped and labelled instead. */
function robustPeak(values) {
    const sorted = values.filter(v => v > 0).sort((a, b) => a - b);
    if (sorted.length < 8) return sorted.at(-1) || 0;
    const p98 = sorted[Math.floor(sorted.length * 0.98)];
    return sorted.at(-1) > p98 * 4 ? p98 * 1.6 : sorted.at(-1);
}

/** Largest value of a step series inside [w0, w1], including the value carried into w0. */
function stepExtentIn(points, w0, w1) {
    let lo = Infinity;
    let hi = -Infinity;
    let carried = null;
    for (const point of points) {
        const x = Number(point[0]);
        const y = Number(point[1]);
        if (!Number.isFinite(y)) continue;
        if (x <= w0) { carried = y; continue; }
        if (x > w1) break;
        lo = Math.min(lo, y);
        hi = Math.max(hi, y);
    }
    if (carried != null) { lo = Math.min(lo, carried); hi = Math.max(hi, carried); }
    return hi === -Infinity ? null : [lo, hi];
}


/* Shared rule: a step series with more than one change per 3 px is drawn as a
   time-weighted mean per 8 px bucket. */
const PIXELS_PER_BUCKET = 8;
const DENSE_PIXELS_PER_CHANGE = 3;

/**
 * Bucket a step series over [w0, w1]: returns [{x0, x1, mean, min, max}].
 * Each point holds its value until the next point (step-after).
 */
function stepEnvelope(points, w0, w1, buckets) {
    const width = (w1 - w0) / buckets;
    const out = Array.from({ length: buckets }, (_v, i) => ({
        x0: w0 + i * width, x1: w0 + (i + 1) * width, area: 0, covered: 0, min: Infinity, max: -Infinity,
    }));
    for (let i = 0; i < points.length; i += 1) {
        const v = Number(points[i][1]);
        const s0 = Math.max(Number(points[i][0]), w0);
        const s1 = Math.min(i + 1 < points.length ? Number(points[i + 1][0]) : w1, w1);
        if (!Number.isFinite(v) || !(s1 > s0)) {
            if (Number.isFinite(v) && s0 >= w0 && s0 <= w1) {
                const b = out[Math.min(buckets - 1, Math.floor((s0 - w0) / width))];
                b.min = Math.min(b.min, v); b.max = Math.max(b.max, v);
            }
            continue;
        }
        let first = Math.floor((s0 - w0) / width);
        const last = Math.min(buckets - 1, Math.floor((s1 - w0) / width - 1e-9));
        for (let k = Math.max(0, first); k <= last; k += 1) {
            const b = out[k];
            const overlap = Math.min(s1, b.x1) - Math.max(s0, b.x0);
            if (overlap <= 0) continue;
            b.area += v * overlap; b.covered += overlap;
            b.min = Math.min(b.min, v); b.max = Math.max(b.max, v);
        }
    }
    return out.filter(b => b.covered > 0).map(b => ({
        x0: b.x0, x1: b.x1, mean: b.area / b.covered, min: b.min, max: b.max,
    }));
}

/** Number of value changes of a series inside [w0, w1]. */
function changesIn(points, w0, w1) {
    let n = 0;
    for (const point of points) {
        const x = Number(point[0]);
        if (x >= w0 && x <= w1) n += 1;
    }
    return n;
}

/** Choose the period that keeps rate labels readable (no "800m" per second). */
function chooseRatePeriod(peakPerSecond, unit) {
    if (unit === 'bytes_per_second') return { seconds: 1, label: 's' };
    if (peakPerSecond >= 10) return { seconds: 1, label: 's' };
    if (peakPerSecond * 60 >= 1) return { seconds: 60, label: 'min' };
    return { seconds: 3600, label: 'h' };
}

export class SourceMetricModule extends BaseModule {
    constructor(id, title, api_url, config = {}) {
        super(id, title, api_url);
        this.endpointKind = 'metrics';
        this.config = config;
        this.options = config.options || {};
        this.setBottomScaleType('linear');
        this.setLeftScaleType('linear');
        this.seriesVisibility = new Map();
    }

    async fetchData(extraParams = {}) {
        this._companions = await this._loadCompanions(this.options.companions);
        return super.fetchData(extraParams);
    }

    _plotPixelWidth() {
        return this.plotWidth || Math.max(200, (this.svgContainer?.clientWidth || 900) - 90);
    }

    _bucketCount() {
        return Math.max(20, Math.floor(this._plotPixelWidth() / PIXELS_PER_BUCKET));
    }

    _isDense(points, w0, w1) {
        return changesIn(points, w0, w1) > this._plotPixelWidth() / DENSE_PIXELS_PER_CHANGE;
    }

    _isVisible(index) {
        return this.seriesVisibility.get(index) !== false;
    }

    /** Shared rule hook: y extent of the visible data inside the x window. */
    yExtent(window, data = this.data) {
        if (!data || data.kind === 'cdf' || data._yFixed) return null;
        const [w0, w1] = (window || data.x_domain).map(Number);
        if (data.bars) {
            const sums = new Map();
            let any = false;
            data.layers.forEach((layer, index) => {
                if (!this._isVisible(index)) return;
                any = true;
                layer.values.forEach(([x0, x1, v]) => {
                    if (x1 <= w0 || x0 >= w1) return;
                    const entry = sums.get(x0) || { up: 0, down: 0 };
                    if (layer.sign > 0) entry.up += v; else entry.down += v;
                    sums.set(x0, entry);
                });
            });
            if (!any) return null;
            const entries = [...sums.values()];
            const up = robustPeak(entries.map(entry => entry.up));
            const down = robustPeak(entries.map(entry => entry.down));
            if (!data.diverging) return [0, up || 1];
            /* a side with nothing visible collapses to zero */
            return [-down, up || (down ? 0 : 1)];
        }
        const extents = new Map();
        data.series.forEach((item, index) => {
            if (!this._isVisible(index)) return;
            /* dense series are drawn as bucket means, so fit to what is drawn */
            const extent = data.kind !== 'cdf' && this._isDense(item.points, w0, w1)
                ? d3.extent(stepEnvelope(item.points, w0, w1, this._bucketCount()), b => b.mean)
                : stepExtentIn(item.points, w0, w1);
            if (extent && extent[0] === undefined) return;
            if (extent) extents.set(index, extent);
        });
        if (!extents.size) return null;
        let lo = 0;
        let hi = 0;
        extents.forEach(extent => { lo = Math.min(lo, extent[0]); hi = Math.max(hi, extent[1]); });
        return [lo, hi || 1];
    }

    _isBars(payload) {
        if (this.options.lines) return false;
        const unit = payload.axes?.y?.unit || this.config.y_unit;
        return payload.kind === 'grouped' || RATE_UNITS.has(unit) || this.options.stacked;
    }

    transformFetchedData(payload) {
        const contract = payload?.contract || {};
        const title = document.querySelector(`#${this.id}-header .section-title`);
        if (title) {
            const coverage = Number(contract.coverage);
            const coverageText = Number.isFinite(coverage) ? `; coverage ${(coverage * 100).toFixed(1)}%` : '';
            title.title = contract.source
                ? `Source: ${contract.source}${coverageText}. ${metricContractDetails(contract)}`.trim()
                : '';
        }
        if (!payload?.available) {
            const status = contract.status || 'UNAVAILABLE';
            const reason = metricContractError(contract);
            return { error: `${status}: ${reason}` };
        }
        this._rawPayload = payload;
        const ratio = (payload.axes?.y?.unit || this.config.y_unit) === 'ratio';
        const series = (payload.series || [])
            .map(item => {
                if (!ratio || !Array.isArray(item.points)) return item;
                /* occupancy is undefined before the first core exists: start at the first sample */
                const first = item.points.findIndex(point => Number(point[1]) > 0);
                return first > 0 ? { ...item, points: item.points.slice(first) } : item;
            })
            .filter(item => Array.isArray(item.points) && item.points.length)
            .map((item, index) => ({ ...item, label: humanLabel(item.name), color: seriesColor(item.name, index) }));
        (this._companions || []).forEach((companion, offset) => {
            if (series.some(item => item.name === companion.name)) return;
            series.push({
                ...companion,
                color: companion.dashed ? PALETTE.ink : seriesColor(companion.name, series.length + offset),
            });
        });
        series.forEach(item => { item.dashed = item.dashed || item.name === 'Total cores'; });
        const allPoints = series.flatMap(item => item.points);
        if (!allPoints.length) return { error: 'No validated observations are available for this metric.' };
        if (payload.kind === 'cdf') return this._transformCdf(payload, series);

        const yUnit = payload.axes?.y?.unit || this.config.y_unit;
        const xDomain = finiteExtent(payload.axes?.x?.domain || allPoints.map(point => point[0]));
        const xAxis = durationAxisSpec(xDomain, 7);
        this.setBottomScaleType('linear');
        this.setLeftScaleType('linear');
        const base = {
            ...payload,
            series,
            x_domain: xDomain,
            x_tick_values: xAxis.tickValues,
            x_tick_formatter: xAxis.formatterExpression,
            _xValue: formatDurationShort,
        };
        if (this._isBars(payload)) return this._transformBars(base, series, yUnit);

        this.setAxisTitles({ x: 'Runtime', y: this.options.y_label || null });
        if (yUnit === 'ratio') {
            return {
                ...base,
                _yFixed: true,
                y_domain: [0, 1],
                y_tick_values: [0, 0.25, 0.5, 0.75, 1],
                y_tick_formatter: '(d) => d3.format(".0%")(d)',
                _yValue: v => d3.format('.1%')(v),
            };
        }
        if (RATE_UNITS.has(yUnit)) return this._transformRateLines(base, series, yUnit);
        const data = {
            ...base,
            _yKind: 'count',
            _yHeadroom: 1.04,
            y_tick_formatter: '(d) => (Math.abs(d) >= 10000 ? d3.format(".3~s")(d) : d3.format(",~g")(d))',
            _yValue: formatCount,
        };
        const axis = this.yAxisFromExtent(this.yExtent(xDomain, data) || [0, 1], data);
        return { ...data, y_domain: axis.domain, y_tick_values: axis.ticks };
    }

    /** Rates drawn as step lines; the period (/s, /min, /h) is chosen once from all data. */
    _transformRateLines(base, series, yUnit) {
        const peak = robustPeak(series.flatMap(item => item.points.map(point => Number(point[1]) || 0)));
        const period = chooseRatePeriod(peak, yUnit);
        const scaled = series.map(item => ({
            ...item,
            points: item.points.map(([x, v]) => [x, (Number(v) || 0) * period.seconds]),
        }));
        const isBytes = yUnit === 'bytes_per_second';
        const data = { ...base, series: scaled, period, _yHeadroom: 1.04 };
        if (isBytes) {
            const spec = bytesAxisSpec([0, peak || 1], 4, '/s');
            Object.assign(data, {
                _yKind: 'bytes', _yFactor: spec.factor, y_tick_formatter: spec.formatterExpression,
                _yValue: v => formatBytes(v, '/s'),
            });
        } else {
            Object.assign(data, {
                _yKind: 'count',
                y_tick_formatter: '(d) => (Math.abs(d) >= 10000 ? d3.format(".3~s")(d) : d3.format(",~g")(d))',
                _yValue: v => `${formatCount(v)} / ${period.label}`,
            });
        }
        this.setAxisTitles({ x: 'Runtime', y: `${this.options.y_label || 'Value'}${isBytes ? '' : ` / ${period.label}`}` });
        const axis = this.yAxisFromExtent(this.yExtent(base.x_domain, data) || [0, 1], data);
        return { ...data, y_domain: axis.domain, y_tick_values: axis.ticks };
    }

    _transformBars(base, series, yUnit) {
        const isRate = RATE_UNITS.has(yUnit);
        const diverging = this.options.diverging;
        this.allowDuplicateTickLabels = Boolean(diverging);
        const upNames = new Set(diverging?.up || []);
        const layers = series.map(item => {
            const values = [];
            const points = item.points;
            for (let i = 0; i < points.length - 1; i += 1) {
                const x0 = Number(points[i][0]);
                const x1 = Number(points[i + 1][0]);
                if (!(x1 > x0)) continue;
                const raw = Number(points[i][1]) || 0;
                const perSecond = isRate ? raw : raw / (x1 - x0);
                values.push([x0, x1, perSecond]);
            }
            return {
                ...item,
                values,
                sign: diverging ? (upNames.has(item.name) ? 1 : -1) : 1,
            };
        });
        if (base.kind === 'grouped') {
            layers.forEach((layer, index) => {
                series[index].total = Math.round(layer.values.reduce((sum, [x0, x1, v]) => sum + v * (x1 - x0), 0));
            });
        }
        /* units are chosen once from all data (rule: units never jump on toggle) */
        const sums = new Map();
        layers.forEach(layer => layer.values.forEach(([x0, , v]) => {
            const entry = sums.get(x0) || { up: 0, down: 0 };
            if (layer.sign > 0) entry.up += v; else entry.down += v;
            sums.set(x0, entry);
        }));
        const entries = [...sums.values()];
        const peak = Math.max(robustPeak(entries.map(e => e.up)), robustPeak(entries.map(e => e.down)));
        const period = chooseRatePeriod(peak, yUnit);
        layers.forEach(layer => {
            layer.values = layer.values.map(([x0, x1, v]) => [x0, x1, v * period.seconds]);
        });
        const data = { ...base, layers, period, bars: true, diverging: Boolean(diverging), _yHeadroom: 1 };
        if (yUnit === 'bytes_per_second') {
            const spec = bytesAxisSpec([0, peak * period.seconds || 1], 4, '/s');
            Object.assign(data, {
                _yKind: 'bytes',
                _yFactor: spec.factor,
                _yHeadroom: 1.05,
                y_tick_formatter: spec.formatterExpression,
                _yValue: v => formatBytes(v, '/s'),
            });
        } else {
            Object.assign(data, {
                _yKind: 'count',
                y_tick_formatter: '(d) => { const a = Math.abs(d); return a >= 10000 ? d3.format(".3~s")(a) : d3.format(",~g")(a); }',
                _yValue: formatCount,
            });
        }
        const unitText = yUnit === 'bytes_per_second' ? '' : ` / ${period.label}`;
        const yTitle = diverging
            ? `${this.options.y_label || 'Events'}${unitText} (joins ↑ · leaves ↓)`
            : `${this.options.y_label || 'Value'}${unitText}`;
        this.setAxisTitles({ x: 'Runtime', y: yTitle });
        const axis = this.yAxisFromExtent(this.yExtent(base.x_domain, data) || [0, 1], data);
        return { ...data, y_domain: axis.domain, y_tick_values: axis.ticks };
    }

    _transformCdf(payload, series) {
        const values = series.flatMap(item => item.points.map(point => Number(point[0])));
        const positive = values.filter(v => v > 0).sort((a, b) => a - b);
        const hi = Math.max(...values, 0.001);
        this.symlogConstant = positive.length ? Math.max(positive[Math.floor(positive.length * 0.01)], 1e-3) : 1;
        this.setBottomScaleType('symlog');
        this.setLeftScaleType('linear');
        const axis = logDurationAxisSpec([0, hi]);
        this.setAxisTitles({
            x: this.options.x_label || 'Duration (log scale)',
            y: this.options.y_label || 'Share of attempts',
        });
        return {
            ...payload,
            series,
            _yFixed: true,
            x_domain: [0, hi],
            y_domain: [0, 1],
            x_tick_values: axis.tickValues,
            x_tick_formatter: axis.formatterExpression,
            y_tick_values: [0, 0.25, 0.5, 0.75, 1],
            y_tick_formatter: '(d) => d3.format(".0%")(d)',
            _xValue: formatDurationShort,
            _yValue: v => d3.format('.1%')(v),
        };
    }

    initLegend() {
        if (!this.data?.series) return;
        if (this.data.series.length <= 1 && !this.data.bars) {
            this.legendContainer?.html('');
            return;
        }
        const items = this.data.series.map((series, index) => ({
            id: `${this.id}-series-${index}`,
            label: this.data.kind === 'grouped' && Number.isFinite(series.total)
                ? `${series.label} (${formatCount(series.total)})` : series.label,
            color: series.color,
        }));
        this.createLegendRow(items, {
            checkboxName: `${this.id}-series`,
            onToggle: (id, visible) => {
                const index = Number(id.split('-').pop());
                this.seriesVisibility.set(index, visible);
                this.redrawFitted();
            },
        });
    }

    plot() {
        if (!this.data?.series) return;
        if (this.data.bars) return this._plotBars();
        const cursorSeries = [];
        const single = this.data.series.length === 1 && this.data.kind !== 'cdf';
        /* dashed reference lines (Total cores) draw last so they stay on top */
        const order = this.data.series.map((series, index) => ({ series, index }))
            .sort((a, b) => Number(a.series.dashed) - Number(b.series.dashed));
        const [w0, w1] = (this.bottomDomain || this.data.x_domain).map(Number);
        const buckets = this._bucketCount();
        order.forEach(({ series, index }) => {
            if (!this._isVisible(index)) return;
            const id = `${this.id}-series-${index}`;
            const dense = this.data.kind !== 'cdf' && this._isDense(series.points, w0, w1);
            if (dense) {
                const envelope = stepEnvelope(series.points, w0, w1, buckets);
                const meanPoints = envelope.map(b => [b.x0, b.mean]);
                if (envelope.length) meanPoints.push([envelope.at(-1).x1, envelope.at(-1).mean]);
                this.plotPath(meanPoints, {
                    id,
                    className: `${this.id}-metric-line`,
                    stroke: series.color,
                    strokeWidth: series.dashed ? 1.6 : 1.8,
                    curveType: d3.curveStepAfter,
                    disableHover: true,
                });
                if (series.dashed) this.svg.select(`#${id}`).attr('stroke-dasharray', '6 4');
                cursorSeries.push({
                    id, name: `${series.label} (avg)`, color: series.color, points: meanPoints, interpolation: 'step',
                });
                return;
            }
            if (single) this._plotArea(series.points, series.color);
            this.plotPath(series.points, {
                id,
                className: `${this.id}-metric-line`,
                stroke: series.color,
                strokeWidth: series.dashed ? 1.6 : 2,
                curveType: d3.curveStepAfter,
                disableHover: true,
            });
            if (series.dashed) this.svg.select(`#${id}`).attr('stroke-dasharray', '6 4');
            cursorSeries.push({ id, name: series.label, color: series.color, points: series.points });
        });
        if (this.data.kind === 'cdf') this._cdfGuides();
        this.installLineCursor(cursorSeries, {
            interpolation: 'step',
            xFormatter: this.data._xValue || eval(this.data.x_tick_formatter),
            yFormatter: this.data._yValue || eval(this.data.y_tick_formatter),
            xLabel: this.data.kind === 'cdf' ? 'Duration' : 'Runtime',
            xUnit: 'seconds',
        });
    }

    _plotArea(points, color) {
        const area = d3.area()
            .x(d => this.bottomScale(d[0]))
            .y0(this.leftScale(0))
            .y1(d => this.leftScale(d[1]))
            .curve(d3.curveStepAfter);
        this.svg.append('path')
            .datum(points)
            .attr('d', area)
            .attr('fill', color)
            .attr('opacity', 0.1)
            .attr('clip-path', this._plotClipId ? `url(#${this._plotClipId})` : null);
    }

    _cdfGuides() {
        [0.5, 0.9, 0.99].forEach(level => {
            const y = this.leftScale(level);
            this.svg.append('line')
                .attr('x1', 0).attr('x2', this.plotWidth).attr('y1', y).attr('y2', y)
                .attr('stroke', PALETTE.ink).attr('stroke-dasharray', '3 4').attr('opacity', 0.35);
            this.svg.append('text')
                .attr('x', this.plotWidth - 4).attr('y', y - 4).attr('text-anchor', 'end')
                .attr('fill', PALETTE.ink).attr('opacity', 0.7).style('font-size', '11.5px')
                .text(`p${Math.round(level * 100)}`);
        });
    }

    _plotBars() {
        const period = this.data.period;
        const layers = this.data.layers
            .map((layer, index) => ({ ...layer, id: `${this.id}-series-${index}`, index }))
            .filter(layer => this.seriesVisibility.get(layer.index) !== false)
            .map(layer => ({ ...layer, name: layer.label }));
        const valueFormat = this.data._yValue || formatCount;
        const unit = this.data.axes?.y?.unit || this.config.y_unit;
        const per = unit === 'bytes_per_second' ? '' : ` / ${period.label}`;
        this.plotStackedBars(layers, {
            gap: 0.06,
            tooltip: (layer, x0, x1, value) => {
                const total = unit === 'bytes_per_second'
                    ? formatBytes(value * (x1 - x0))
                    : formatCount(Math.round(value / period.seconds * (x1 - x0)));
                return `<strong>${layer.name}</strong><br>${formatDurationShort(x0)} – ${formatDurationShort(x1)}`
                    + `<br>${valueFormat(value)}${per}<br>${total} in this interval`;
            },
        });
        this._labelClippedBars(layers);
    }

    _labelClippedBars(layers) {
        const [lo, hi] = this.leftDomain;
        const totals = new Map();
        layers.forEach(layer => layer.values.forEach(([x0, x1, v]) => {
            const entry = totals.get(x0) || { x1, up: 0, down: 0 };
            if ((layer.sign || 1) > 0) entry.up += v; else entry.down += v;
            totals.set(x0, entry);
        }));
        totals.forEach(({ x1, up, down }, x0) => {
            const x = (this.bottomScale(x0) + this.bottomScale(x1)) / 2;
            if (!(x >= 0 && x <= this.plotWidth)) return;
            [[up, hi, 1], [down, -lo, -1]].forEach(([value, limit, sign]) => {
                if (!(value > limit * 1.001)) return;
                const y = sign > 0 ? 0 : this.plotHeight;
                this.svg.append('text')
                    .attr('x', x).attr('y', sign > 0 ? y + 12 : y - 5)
                    .attr('text-anchor', 'end')
                    .attr('fill', PALETTE.ink).style('font-size', '11.5px')
                    .style('paint-order', 'stroke').attr('stroke', '#fff').attr('stroke-width', 3)
                    .text(`${sign > 0 ? '↑' : '↓'} ${formatCount(value)}`);
            });
        });
    }
}

export { compactDuration };
export { robustPeak, stepExtentIn, stepEnvelope, changesIn };
