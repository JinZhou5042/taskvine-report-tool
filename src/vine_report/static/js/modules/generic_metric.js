import { BaseModule } from './base.js';
import { durationAxisSpec } from './time_format.js';
import { metricContractDetails, metricContractError } from './metric_contract.js';
import {
    PALETTE, CATEGORICAL, seriesColor, humanLabel, bytesAxisSpec, formatBytes, formatCount,
    formatDurationShort, compactDuration, niceDomain,
} from './chart_kit.js';

const VIEW_LABELS = {
    distribution: 'Distribution',
    items: 'Per item',
    heatmap: 'Heatmap',
    lines: 'Lines (top 24)',
    total: 'All workers',
    'by-worker': 'Per worker (top 24)',
};

function finiteDomain(domain) {
    if (!Array.isArray(domain) || domain.length !== 2) return [0, 1];
    const values = domain.map(Number);
    if (!values.every(Number.isFinite)) return [0, 1];
    if (values[0] === values[1]) values[1] = values[0] + 1;
    return values;
}

/** Axis description for one unit: ticks, tick formatter, and value formatter. */
function axisFor(unit, domain, tickCount = 6) {
    if (unit === 'seconds') {
        const spec = durationAxisSpec(domain, tickCount);
        return { ticks: spec.tickValues, tickExpr: spec.formatterExpression, value: formatDurationShort };
    }
    if (unit === 'bytes') {
        const spec = bytesAxisSpec(domain, tickCount - 1);
        return { ticks: spec.tickValues, tickExpr: spec.formatterExpression, value: v => formatBytes(v) };
    }
    if (unit === 'percent') {
        return { ticks: d3.ticks(domain[0], domain[1], tickCount), tickExpr: '(d) => d3.format(".0f")(d) + "%"', value: v => `${d3.format('.1f')(v)}%` };
    }
    if (unit === 'ratio') {
        return { ticks: d3.ticks(domain[0], domain[1], tickCount), tickExpr: '(d) => d3.format(".0%")(d)', value: v => d3.format('.1%')(v) };
    }
    const integerTicks = domain[1] - domain[0] <= tickCount
        ? d3.range(Math.ceil(domain[0]), Math.floor(domain[1]) + 1)
        : d3.ticks(domain[0], domain[1], tickCount).filter(t => Number.isInteger(t) || domain[1] - domain[0] < 10);
    return { ticks: integerTicks, tickExpr: '(d) => (Math.abs(d) >= 10000 ? d3.format(".3~s")(d) : d3.format(",~g")(d))', value: formatCount };
}

function logBinTicks(edges, unit) {
    const lo = edges.find(edge => edge > 0) || 1;
    const hi = edges.at(-1);
    const ticks = [];
    if (edges[0] === 0) ticks.push(0);
    for (let exp = Math.floor(Math.log10(lo)); exp <= Math.ceil(Math.log10(hi)); exp += 1) {
        const value = 10 ** exp;
        if (value >= lo * 0.999 && value <= hi * 1.001) ticks.push(value);
    }
    if (unit === 'bytes') {
        const binary = [];
        if (edges[0] === 0) binary.push(0);
        for (let power = 0; power <= 60; power += 10) {
            [1, 32].forEach(multiple => {
                const value = multiple * 2 ** power;
                if (value >= lo * 0.999 && value <= hi * 1.001) binary.push(value);
            });
        }
        return binary.length >= 3 ? binary : ticks;
    }
    if (unit === 'seconds') {
        const marks = [60, 600, 3600, 36000, 86400].filter(v => v >= lo && v <= hi);
        return [...new Set([...ticks.filter(v => v < 60 || v === 0), ...marks])].sort((a, b) => a - b);
    }
    return ticks;
}

function unitFormatter(unit) {
    if (unit === 'seconds') return compactDuration;
    if (unit === 'bytes') return v => (Number(v) === 0 ? '0' : formatBytes(v));
    return v => formatCount(v);
}

export class GenericMetricModule extends BaseModule {
    constructor(id, title, api_url, config = {}) {
        super(id, title, api_url);
        this.endpointKind = 'metrics';
        this.config = config;
        this.options = config.options || {};
        this._hasScatterPlot = false;
        this.setBottomScaleType('linear');
        this.setLeftScaleType('linear');
        const defaultView = this.options.default_view;
        if (defaultView) this.defineFetchDataParams({ view: defaultView });
        this.seriesVisibility = new Map();
    }

    async fetchData(extraParams = {}) {
        this._companions = await this._loadCompanions(this.options.companions);
        return super.fetchData(extraParams);
    }

    get view() {
        return this._fetchDataParams.view || this.options.default_view || null;
    }

    transformFetchedData(payload) {
        const contract = payload?.contract || {};
        const title = document.querySelector(`#${this.id}-header .section-title`);
        if (title) {
            const coverage = Number(contract.coverage);
            const coverageText = Number.isFinite(coverage) ? `; coverage ${(coverage * 100).toFixed(1)}%` : '';
            const omitted = Number(payload?.metadata?.omitted_series || 0);
            const selectionText = omitted
                ? ` Showing ${payload.metadata.selected_series} of ${payload.metadata.available_series} series by ${payload.metadata.series_selection}.`
                : '';
            title.title = `Source: ${contract.source || this.config.source || 'unknown'}${coverageText}. ${metricContractDetails(contract)}${selectionText}`.trim();
        }
        const renderer = payload?.renderer || this.config.renderer;
        if (renderer === 'heatmap') return this._transformHeatmap(payload, contract);
        if (renderer === 'histogram') return this._transformHistogram(payload, contract);
        if (!payload?.available || !Array.isArray(payload.series) || !payload.series.some(item => item.points?.length)) {
            return { error: metricContractError(contract, 'No observations are available for this metric.') };
        }
        if (this._companions?.length && renderer === 'line') {
            const own = payload.series.map(item => (payload.series.length === 1 && this.options.series_name
                ? { ...item, name: this.options.series_name } : item));
            payload = { ...payload, series: [...own, ...this._companions] };
        }
        this.setBottomScaleType('linear');
        this.setLeftScaleType('linear');
        this._hasScatterPlot = ['scatter', 'line_points'].includes(renderer);
        const xUnit = payload.axes?.x?.unit;
        const yUnit = payload.axes?.y?.unit;
        const xDomain = finiteDomain(payload.axes?.x?.domain);
        let yDomain = finiteDomain(payload.axes?.y?.domain);
        yDomain = [Math.min(0, yDomain[0]), yDomain[1]];
        if (yUnit === 'percent') yDomain = [0, 100];
        else if (yUnit !== 'seconds' && yUnit !== 'bytes') yDomain = niceDomain(yDomain, 5);
        else yDomain[1] *= 1.06;
        const xAxis = xUnit === 'count' ? axisFor('count', xDomain, 7) : axisFor(xUnit, xDomain, 7);
        if (xUnit === 'count') xAxis.tickExpr = '(d) => d3.format(",.0f")(d)';
        /* formatter and byte unit come from all data and stay fixed (shared rule) */
        const yAxis = axisFor(yUnit, yDomain, 5);
        this.setAxisTitles({ x: this.options.x_label || null, y: this.options.y_label || null });
        const data = {
            ...payload,
            x_domain: xDomain,
            y_domain: yDomain,
            x_tick_values: xAxis.ticks,
            y_tick_values: yAxis.ticks,
            x_tick_formatter: xAxis.tickExpr,
            y_tick_formatter: yAxis.tickExpr,
            _xValue: xAxis.value,
            _yValue: yAxis.value,
            _yFixed: yUnit === 'percent' || yUnit === 'ratio',
            _yKind: yUnit === 'bytes' ? 'bytes' : yUnit === 'seconds' ? 'seconds' : 'count',
            _yFactor: yUnit === 'bytes' ? bytesAxisSpec(yDomain, 4).factor : 1,
            _yHeadroom: yUnit === 'bytes' || yUnit === 'seconds' ? 1.06 : 1.04,
            _step: renderer !== 'scatter' && renderer !== 'line_points',
        };
        const extent = this.yExtent(xDomain, data);
        if (extent) {
            const axis = this.yAxisFromExtent(extent, data);
            data.y_domain = axis.domain;
            data.y_tick_values = axis.ticks;
        }
        return data;
    }

    /** Shared rule hook: y extent of the visible series inside the x window. */
    yExtent(window, data = this.data) {
        if (!data || data._yFixed || data.renderer === 'heatmap' || this._cdfMode) return null;
        const [w0, w1] = (window || data.x_domain).map(Number);
        const visible = index => this.seriesVisibility.get(index) !== false;
        if (data.renderer === 'histogram') {
            const shown = data.series.filter((_item, index) => visible(index));
            if (!shown.length) return null;
            let hi = 0;
            data.series[0].bins.forEach(([x0, x1], i) => {
                if (x1 <= w0 || x0 >= w1) return;
                hi = Math.max(hi, d3.sum(shown, item => Number(item.bins[i]?.[2]) || 0));
            });
            return [0, hi || 1];
        }
        let lo = 0;
        let hi = -Infinity;
        data.series.forEach((item, index) => {
            if (!visible(index)) return;
            let carried = null;
            (item.points || []).forEach(point => {
                const x = Number(point[0]);
                const y = Number(point[1]);
                if (!Number.isFinite(y)) return;
                if (x < w0) { if (data._step) carried = y; return; }
                if (x > w1) return;
                lo = Math.min(lo, y);
                hi = Math.max(hi, y);
            });
            if (carried != null) { lo = Math.min(lo, carried); hi = Math.max(hi, carried); }
        });
        return hi === -Infinity ? null : [lo, hi || 1];
    }

    _transformHistogram(payload, contract) {
        const series = (payload.series || []).filter(item => item.bins?.length);
        if (!payload.available || !series.length) {
            return { error: metricContractError(contract, 'No observations are available for this metric.') };
        }
        const unit = payload.axes?.x?.unit;
        const binning = payload.axes?.x?.scale;
        const edges = [series[0].bins[0][0], ...series[0].bins.map(bin => bin[1])];
        const xDomain = [edges[0], edges.at(-1)];
        if (binning === 'discrete' && xDomain[1] - xDomain[0] < 5) {
            /* keep a lone value from stretching into one page-wide bar */
            const pad = (5 - (xDomain[1] - xDomain[0])) / 2;
            xDomain[0] -= pad;
            xDomain[1] += pad;
        }
        let xTicks;
        let xExpr;
        if (binning === 'log') {
            this.symlogConstant = edges.find(edge => edge > 0) || 1;
            this.setBottomScaleType('symlog');
            xTicks = logBinTicks(edges, unit);
            xExpr = unit === 'seconds' ? `(${compactDuration.toString()})`
                : unit === 'bytes' ? '(d) => { if (Number(d) === 0) return "0"; const u=[[1125899906842624,"PiB"],[1099511627776,"TiB"],[1073741824,"GiB"],[1048576,"MiB"],[1024,"KiB"],[1,"B"]].find(x => Math.abs(d) >= x[0]) || [1,"B"]; return d3.format("~g")(d/u[0]) + " " + u[1]; }'
                    : '(d) => d3.format("~s")(d)';
        } else {
            this.setBottomScaleType('linear');
            if (binning === 'discrete') {
                const lo = Math.max(0, Math.ceil(edges[0]));
                const hi = Math.floor(edges.at(-1));
                const step = Math.max(1, Math.ceil((hi - lo + 1) / 12));
                xTicks = d3.range(lo, hi + 1, step);
                xExpr = '(d) => d3.format(",d")(d)';
            } else {
                const axis = axisFor(unit, xDomain, 7);
                xTicks = axis.ticks;
                xExpr = axis.tickExpr;
            }
        }
        this.setLeftScaleType('linear');
        const yDomain = niceDomain([0, Math.max(1, Number(payload.axes?.y?.domain?.[1]) || 1)], 5);
        const yAxis = axisFor('count', yDomain, 5);
        const distribution = this.options.distribution || {};
        this.setAxisTitles({
            x: binning === 'log' ? `${distribution.value_label || 'Value'} (log scale)` : (distribution.value_label || 'Value'),
            y: payload.axes?.y?.label || 'Count',
        });
        return {
            ...payload,
            series,
            x_domain: xDomain,
            y_domain: yDomain,
            x_tick_values: xTicks,
            y_tick_values: yAxis.ticks,
            x_tick_formatter: xExpr,
            y_tick_formatter: yAxis.tickExpr,
            _xValue: unitFormatter(unit),
        };
    }

    _transformHeatmap(payload, contract) {
        const heatmap = payload.heatmap;
        if (!payload.available || !heatmap?.rows?.length) {
            return { error: metricContractError(contract, 'No observations are available for this metric.') };
        }
        const xDomain = finiteDomain(payload.axes?.x?.domain);
        const xAxis = durationAxisSpec(xDomain, 7);
        this.setBottomScaleType('linear');
        this.setLeftScaleType('linear');
        const rows = heatmap.rows.length;
        const yTicks = rows <= 8
            ? d3.range(0, rows)
            : [0, ...d3.ticks(0, rows, 6).filter(t => t > 1 && t <= rows).map(t => t - 1)];
        this.setAxisTitles({
            x: this.options.x_label || 'Runtime',
            y: payload.heatmap?.packed
                ? `${this.options.row_label || 'Worker'} rows (reused after disconnect)`
                : `${this.options.row_label || 'Worker'}s (by first activity)`,
        });
        return {
            ...payload,
            x_domain: xDomain,
            y_domain: [rows, 0],
            x_tick_values: xAxis.tickValues,
            y_tick_values: yTicks.map(t => t + 0.5),
            x_tick_formatter: xAxis.formatterExpression,
            y_tick_formatter: '(d) => d3.format(",d")(Math.floor(d) + 1)',
        };
    }

    _addCustomToolboxItems() {
        const views = this.options.views || [];
        if (views.length < 2) return;
        const choices = views.map(view => ({ value: view, label: VIEW_LABELS[view] || view }));
        const current = this.view || views[0];
        this.addToolboxSelectorItem(this.toolbox.createSelectorItem(
            `${this.id}-view`, 'Display', choices,
            (_id, value) => {
                this.updateFetchDataParam('view', value);
                this.seriesVisibility.clear();
                this.fetchDataAndPlot();
            },
        ));
        setTimeout(() => {
            const selector = document.getElementById(`selector-${this.id}-view`);
            if (selector) selector.value = current;
        }, 0);
    }

    _seriesElementId(index) {
        return `${this.id}-series-${index}`;
    }

    _seriesName(series) {
        if (this.data?.renderer === 'line' && this.data.series?.length === 1 && this.options.series_name) {
            return this.options.series_name;
        }
        return humanLabel(series.name);
    }

    _color(series, index) {
        const many = (this.data?.series?.length || 0) > 6;
        if (many) return CATEGORICAL[index % CATEGORICAL.length];
        if (this.data?.series?.length === 1 && this.options.series_name) return seriesColor(this.options.series_name, index);
        if (this.data?.series?.length === 1) return PALETTE.primary;
        return seriesColor(series.name, index);
    }

    initLegend() {
        if (this.data?.renderer === 'heatmap') {
            this._heatmapLegend();
            return;
        }
        if (!this.data?.series || this.data.series.length <= 1) {
            this.legendContainer?.html('');
            if (this.data?.renderer === 'histogram') this._statsLegend();
            return;
        }
        const items = this.data.series.map((series, index) => ({
            id: this._seriesElementId(index),
            label: this.data.renderer === 'histogram'
                ? `${this._seriesName(series)} (${formatCount(series.stats?.count || 0)})`
                : this._seriesName(series),
            color: this._color(series, index),
        }));
        this.createLegendRow(items, {
            checkboxName: `${this.id}-series`,
            onToggle: (id, visible) => {
                const index = Number(id.split('-').pop());
                this.seriesVisibility.set(index, visible);
                this.redrawFitted();
                if (this.data.renderer === 'histogram') this._statsLegend(true);
            },
        });
        if (this.data.renderer === 'histogram') this._statsLegend(true);
    }

    /** Stats of what is visible: one series -> its own stats; otherwise the whole set. */
    _visibleStats() {
        const series = this.data?.series || [];
        const shown = series.filter((_item, index) => this.seriesVisibility.get(index) !== false);
        if (shown.length === 1 && series.length > 1 && shown[0].stats?.count) return shown[0].stats;
        if (!shown.length) return null;
        return this.data?.metadata?.stats;
    }

    _statsLegend(append = false) {
        this.legendContainer?.select('.stat-strip').remove();
        const stats = this._visibleStats();
        if (!stats?.count || !this.legendContainer) return;
        const format = unitFormatter(this.data.axes?.x?.unit);
        const fmt = this.data.axes?.x?.unit === 'seconds' ? formatDurationShort : format;
        if (!append) this.legendContainer.html('');
        const row = this.legendContainer.append('div').attr('class', 'stat-strip');
        [['n', formatCount(stats.count)], ['median', fmt(stats.p50)], ['p90', fmt(stats.p90)],
            ['p99', fmt(stats.p99)], ['max', fmt(stats.max)]].forEach(([label, value]) => {
            const item = row.append('span').attr('class', 'stat-item');
            item.append('span').attr('class', 'stat-label').text(label);
            item.append('strong').text(value);
        });
    }

    _heatmapLegend() {
        if (!this.legendContainer) return;
        this.legendContainer.html('');
        const heatmap = this.data.heatmap;
        const row = this.legendContainer.append('div').attr('class', 'heatmap-legend');
        row.append('span').attr('class', 'stat-label').text(this.options.value_label || 'value');
        const scale = row.append('span').attr('class', 'heatmap-scale');
        scale.append('span').text('0');
        scale.append('span').attr('class', 'heatmap-gradient');
        const colorMax = heatmap.color_max ?? heatmap.max;
        scale.append('span').text(colorMax < heatmap.max ? `${formatCount(colorMax)}+` : formatCount(heatmap.max));
    }

    _tooltip(point, series) {
        const xValue = this.data._xValue || (v => v);
        const yValue = this.data._yValue || (v => v);
        const fields = this.data.point_fields || [];
        const lookup = this.data.metadata?.lookup || {};
        const rows = [
            `<strong>${this._seriesName(series)}</strong>`,
            `${this.options.x_label || fields[0] || 'X'}: ${xValue(point[0])}`,
            `${this.options.y_label || fields[1] || 'Value'}: ${yValue(point[1])}`,
        ];
        if (lookup[String(point[0])] != null) rows.splice(1, 0, `Entity: ${lookup[String(point[0])]}`);
        fields.slice(2).forEach((field, index) => rows.push(`${field}: ${point[index + 2]}`));
        return rows.join('<br>');
    }

    plot() {
        const renderer = this.data?.renderer || this.config.renderer;
        if (renderer === 'heatmap') return this._plotHeatmap();
        if (renderer === 'histogram') return this._plotHistogram();
        if (!this.data?.series) return;
        const cursorSeries = [];
        const many = this.data.series.length > 6;
        this.data.series.forEach((series, index) => {
            const id = this._seriesElementId(index);
            const color = this._color(series, index);
            if (renderer === 'scatter') {
                this.plotPoints(series.points, {
                    color,
                    radius: 1.8,
                    className: `${id}-point`,
                    tooltipFormatter: point => this._tooltip(point, series),
                });
            } else {
                if (this.data.series.length === 1 && this.data.curve === 'step' && !many) {
                    this._plotArea(series.points, color);
                }
                this.plotPath(series.points, {
                    id,
                    className: `${this.id}-metric-line`,
                    stroke: color,
                    strokeWidth: many ? 1.3 : 2,
                    curveType: this.data.curve === 'step' ? d3.curveStepAfter : d3.curveLinear,
                    disableHover: true,
                });
                cursorSeries.push({ id, name: this._seriesName(series), color, points: series.points });
                if (renderer === 'line_points' && series.points.length <= 120) {
                    this.plotPoints(series.points, {
                        radius: 2.2,
                        color,
                        className: `${id}-point`,
                        tooltipFormatter: point => this._tooltip(point, series),
                    });
                }
                if (this.options.end_label) this._endLabel(series.points, color);
            }
            if (this.seriesVisibility.get(index) === false) {
                this.svg.select(`#${id}`).style('display', 'none');
                this.svg.selectAll(`.${id}-point`).style('display', 'none');
            }
        });
        if (renderer !== 'scatter' && cursorSeries.length) {
            this.installLineCursor(cursorSeries, {
                interpolation: this.data.curve === 'step' ? 'step' : 'linear',
                xFormatter: this.data._xValue || eval(this.data.x_tick_formatter),
                yFormatter: this.data._yValue || eval(this.data.y_tick_formatter),
                xLabel: this.options.x_label || this.data.point_fields?.[0] || 'X',
                xUnit: this.data.axes?.x?.unit,
                isVisible: (_series, index) => this.seriesVisibility.get(index) !== false,
            });
        }
    }

    _plotArea(points, color) {
        const area = d3.area()
            .x(d => this.bottomScale(d[0]))
            .y0(this.leftScale(Math.max(0, this.leftDomain[0])))
            .y1(d => this.leftScale(d[1]))
            .defined(d => d && Number.isFinite(Number(d[0])) && Number.isFinite(Number(d[1])))
            .curve(d3.curveStepAfter);
        this.svg.append('path')
            .datum(points)
            .attr('class', 'series-area')
            .attr('d', area)
            .attr('fill', color)
            .attr('opacity', 0.1)
            .attr('clip-path', this._plotClipId ? `url(#${this._plotClipId})` : null);
    }

    _endLabel(points, color) {
        const last = [...points].reverse().find(p => p && Number.isFinite(Number(p[1])));
        if (!last) return;
        const format = this.data._yValue || (v => v);
        const x = Math.min(this.bottomScale(last[0]), this.plotWidth);
        const y = this.leftScale(last[1]);
        this.svg.append('circle').attr('cx', x).attr('cy', y).attr('r', 3.5).attr('fill', color);
        this.svg.append('text')
            .attr('class', 'end-label')
            .attr('x', x - 8)
            .attr('y', y + 20)
            .style('paint-order', 'stroke').attr('stroke', '#fff').attr('stroke-width', 3)
            .attr('text-anchor', 'end')
            .attr('fill', color)
            .style('font-size', '13px')
            .style('font-weight', 600)
            .text(format(last[1]));
    }

    _plotHistogram() {
        const xValue = this.data._xValue || (v => v);
        const fmtRange = this.data.axes?.x?.scale === 'discrete'
            ? (x0, x1) => formatCount((x0 + x1) / 2)
            : (x0, x1) => `${xValue(x0)} – ${xValue(x1)}`;
        const entity = this.options.distribution?.entity_plural || 'items';
        const layers = this.data.series
            .map((series, index) => ({ series, index }))
            .filter(({ index }) => this.seriesVisibility.get(index) !== false)
            .map(({ series, index }) => ({
                id: this._seriesElementId(index),
                name: this._seriesName(series),
                color: this.data.series.length === 1 ? PALETTE.primary : this._color(series, index),
                values: series.bins,
                total: series.stats?.count || 0,
            }));
        this.plotStackedBars(layers, {
            gap: this.data.axes?.x?.scale === 'discrete' ? 0.3 : 0.08,
            tooltip: (layer, x0, x1, value) => {
                const share = layer.total ? ` (${d3.format('.1%')(value / layer.total)})` : '';
                return `<strong>${layer.name}</strong><br>${fmtRange(x0, x1)}<br>${formatCount(value)} ${entity}${share}`;
            },
        });
        this._percentileMarkers(xValue);
    }

    _percentileMarkers(xValue) {
        const stats = this._visibleStats();
        if (!stats?.count || this.data.axes?.x?.scale === 'discrete') return;
        const fmt = this.data.axes?.x?.unit === 'seconds' ? formatDurationShort : xValue;
        const marks = [['median', stats.p50], ['p99', stats.p99]]
            .map(([label, value]) => ({ label, value, x: this.bottomScale(value) }))
            .filter(mark => Number.isFinite(mark.x));
        marks.forEach(mark => {
            this.svg.append('line')
                .attr('x1', mark.x).attr('x2', mark.x).attr('y1', 0).attr('y2', this.plotHeight)
                .attr('stroke', PALETTE.ink).attr('stroke-dasharray', '4 3').attr('stroke-width', 1)
                .attr('opacity', 0.65);
        });
        /* each label sits next to its own line; a close pair is stacked */
        marks.forEach((mark, i) => {
            const flip = mark.x > this.plotWidth * 0.72;
            const stacked = i > 0 && Math.abs(mark.x - marks[i - 1].x) < 150;
            this.svg.append('text')
                .attr('x', flip ? mark.x - 5 : mark.x + 5).attr('y', stacked ? 28 : 13)
                .attr('text-anchor', flip ? 'end' : 'start')
                .attr('fill', PALETTE.ink).style('font-size', '12px')
                .style('paint-order', 'stroke').attr('stroke', '#fff').attr('stroke-width', 3)
                .text(`${mark.label} ${fmt(mark.value)}`);
        });
    }

    _plotHeatmap() {
        const heatmap = this.data.heatmap;
        const label = this.options.value_label || 'value';
        this.plotHeatmap(heatmap, {
            color: d3.interpolateBlues,
            rowLabel: (row, index) => `<strong>${row}</strong> (row ${index + 1})`,
            columnLabel: column => `${formatDurationShort(column[0])} – ${formatDurationShort(column[1])}`,
            valueLabel: value => `Peak ${formatCount(value)} ${label}`,
        });
    }
}
