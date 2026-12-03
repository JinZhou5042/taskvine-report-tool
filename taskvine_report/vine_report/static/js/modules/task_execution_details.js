import { BaseModule } from './base.js';
import { getTaskInnerHTML, getWorkerInnerHTML } from './utils.js';
import { durationAxisSpec } from './time_format.js';
import { hasPinnedTooltip, pinTooltip } from './tooltip_pin.js';
import { KIND_WORKER, NO_TYPE, barRect, buildHitIndex, decodeBars, drawBars, hitTest, payloadHitIndex, visibleTypes } from './timeline_bars.js';

/* Up to this many bars stay individual, keyboard-focusable SVG marks. Above it
   only the visible viewport is painted onto a canvas at screen resolution, so
   cost tracks screen pixels and zoom stays sharp at any level. */
export const SVG_MARK_LIMIT = 4000;
const EXPORT_MAX_SIDE = 16384;
const EXPORT_MAX_AREA = 48e6;

export class TaskExecutionDetailsModule extends BaseModule {
    constructor(id, title, api_url) {
        super(id, title, api_url);

        this.setBottomScaleType('linear');
        this.setLeftScaleType('band');
        this.xUnit = 'seconds';
        this.setAxisTitles({ x: 'Runtime', y: 'Worker (one row per core)' });
        this._bars = null;
        this._barsKey = null;
        this._raster = null;
        this._details = new Map();
        this._tooltipBar = -1;
    }

    transformFetchedData(data) {
        if (!data || data.error || !Array.isArray(data.x_domain)) return data;
        const axis = durationAxisSpec(data.x_domain, 7);
        this.setAxisTitles({ x: 'Runtime', y: data.packed ? 'Worker row (reused after disconnect)' : 'Worker (one row per core)' });
        return { ...data, x_tick_values: axis.tickValues, x_tick_formatter: axis.formatterExpression };
    }

    _apiBase() {
        return `/api/v1/runs/${encodeURIComponent(this._folder)}/revisions/${encodeURIComponent(this._revision)}/charts/${encodeURIComponent(this.id)}`;
    }

    /** Fetch the JSON (legend, axes, workers) and the binary bars in parallel. */
    async fetchData(extraParams = {}) {
        const key = `${this._folder}\u0000${this._revision}`;
        let barsPromise = null;
        if (this._folder && this._revision && this._barsKey !== key) {
            this._barsAbort?.abort();
            const controller = new AbortController();
            this._barsAbort = controller;
            barsPromise = fetch(`${this._apiBase()}/bars`, { signal: controller.signal }).then(async response => {
                if (!response.ok) throw new Error(`timeline bars: HTTP ${response.status}`);
                return decodeBars(await response.arrayBuffer());
            });
            barsPromise.catch(() => {});
        }
        const ready = await super.fetchData({ ...extraParams, bars: 'binary' });
        if (!ready) return false;
        if (barsPromise) {
            const bars = await barsPromise;
            if (key !== `${this._folder}\u0000${this._revision}`) return false;
            this._bars = bars;
            this._barsKey = key;
            this._hitIndex = payloadHitIndex(bars) ?? buildHitIndex(bars);
            this._details = new Map();
        }
        return true;
    }

    _getLegendColor(taskType) {
        return this.legendMap?.[taskType]?.color;
    }

    legendOnToggle(id, visible) {
        this.checkboxStates[id] = visible;
        this.releasePinnedTooltip();
        if (this._raster?.highlight) {
            this._raster.highlight.style('display', 'none');
            this._raster.hovered = -1;
        }
        this._renderBars();
    }

    initLegend() {
        if (!this.legendContainer) return;

        this.checkboxStates = {};
        const groups = this.data['legend'].filter(group => group.total > 0 || group.items.some(item => item.count > 0)).map(group => ({
            groupLabel: `${group.group} (${group.total})`,
            showGroupLabel: true,
            items: group.items.map(item => ({
                id: item.id,
                label: group.group === 'Successful attempts' ? item.label : `${item.label} (${item.count})`,
                color: item.color,
                checked: true,
                showLabel: true
            }))
        }));

        this.createLegendGroup(groups, {
            checkboxName: 'task-details',
            onToggle: this.legendOnToggle.bind(this)
        });

        this.legendMap = {};
        groups.forEach(group => {
            group.items.forEach(item => {
                this.legendMap[item.id] = { color: item.color, label: item.label };
                this.checkboxStates[item.id] = item.checked;
            });
        });
    }

    _isTaskTypeChecked(taskType) {
        if (this.checkboxStates && taskType in this.checkboxStates) {
            return this.checkboxStates[taskType];
        }
        const checkbox = document.getElementById(`${this.id}-${taskType}`);
        if (checkbox) return checkbox.checked;
        return true;
    }

    _colorOf(type) {
        return this._getLegendColor(type) || '#999';
    }

    /* Plot-coordinate view of the current scales, shared by draw and hit-test. */
    _buildView() {
        const [d0, d1] = this.bottomScale.domain();
        const [r0, r1] = this.bottomScale.range();
        const xa = (r1 - r0) / ((d1 - d0) || 1);
        const [xmin, xmax] = this.bottomDomain ?? [d0, d1];
        const domain = this.data.y_domain || [];
        const bandY = new Float64Array(this._bars.bands).fill(NaN);
        domain.forEach((name, b) => {
            const y = this.leftScale(name);
            if (y !== undefined) bandY[b] = y;
        });
        const bandOrder = Int32Array.from(domain.keys()).filter(b => !Number.isNaN(bandY[b]));
        bandOrder.sort((p, q) => bandY[p] - bandY[q]);
        return {
            xa, xb: r0 - xa * d0, xmin, xmax, bandY, bandOrder,
            bandwidth: this.getScaleBandWidth(this.leftScale), step: this.leftScale.step(),
        };
    }

    /* Device pixels per plot unit right now (CSS zoom and devicePixelRatio). */
    _deviceScale() {
        const ctm = this.svg?.node()?.getScreenCTM();
        return Math.max(1e-6, (ctm ? Math.hypot(ctm.a, ctm.b) : 1) * (window.devicePixelRatio || 1));
    }

    plot() {
        if (!this.data || !this._bars) return;
        this._raster = null;
        this._view = this._buildView();
        const plotWidth = this.bottomScale.range()[1] - this.bottomScale.range()[0];
        const plotHeight = Math.abs(this.leftScale.range()[0] - this.leftScale.range()[1]);
        const group = this.svg.append('g')
            .attr('class', 'task-execution-bars')
            .attr('clip-path', this._plotClipId ? `url(#${this._plotClipId})` : null);
        this._raster = { group, plotWidth, plotHeight, svgMode: this._bars.count <= SVG_MARK_LIMIT };
        if (!this._raster.svgMode) this._initCanvasLayer();
        this._renderBars();
    }

    _renderBars() {
        if (!this._raster || !this._bars) return;
        this._types = visibleTypes(this._bars, type => this._isTaskTypeChecked(type));
        this._typesVersion = (this._typesVersion || 0) + 1;
        if (this._raster.svgMode) this._renderSvgMarks();
        else this._paintViewport();
    }

    /* ---------- small runs: SVG marks ---------- */

    _renderSvgMarks() {
        const { group } = this._raster;
        group.selectAll('rect.task-bar').remove();
        const bars = this._bars;
        const k = this._deviceScale();
        this._raster.k = k;
        for (let i = 0; i < bars.count; i++) {
            const t = this._types[i];
            if (t === NO_TYPE) continue;
            const r = barRect(bars, i, this._view, k);
            if (!r) continue;
            const type = bars.types[t];
            const fill = this._colorOf(type);
            const opacity = bars.kind[i] === KIND_WORKER ? 0.3 : 1;
            const rect = group.append('rect')
                .attr('class', `task-bar task-type-${type}`)
                .attr('x', r.x0).attr('y', r.y)
                .attr('width', r.x1 - r.x0).attr('height', r.height)
                .attr('fill', fill).attr('opacity', opacity);
            this._bindPinnableMark(rect, {
                tooltipHTML: () => this._barHTML(i),
                highlight: node => d3.select(node).attr('fill', this.highlightColor),
                restore: node => d3.select(node).attr('fill', fill).attr('opacity', opacity),
                label: 'Task bar; click to pin details',
            });
        }
    }

    /* ---------- large runs: viewport canvas ---------- */

    _initCanvasLayer() {
        const raster = this._raster;
        const { group, plotWidth, plotHeight } = raster;
        raster.k = this._deviceScale();
        raster.foreign = group.append('foreignObject').attr('pointer-events', 'none');
        this._replaceCanvas(this._painter() ? 'bitmaprenderer' : '2d');
        raster.highlight = group.append('rect')
            .attr('class', 'task-execution-highlight')
            .attr('fill', 'none').attr('stroke', this.highlightColor).attr('stroke-width', 1.5)
            .attr('pointer-events', 'none').style('display', 'none');
        /* data-vine-mark keeps the shared outside-click handler from releasing a pin
           made here; the base delegation ignores it because it has no registered mark */
        raster.overlay = group.append('rect')
            .attr('class', 'task-execution-hitbox')
            .attr('data-vine-mark', '')
            .attr('width', plotWidth).attr('height', plotHeight)
            .attr('fill', 'transparent');
        this._bindCanvasEvents(raster);
        this._bindViewportScroll();
    }

    /* Visible part of the plot in plot units, or null when off screen. */
    _visiblePlotRect() {
        const { plotWidth, plotHeight } = this._raster;
        const ctm = this.svg.node().getScreenCTM();
        if (!ctm) return null;
        const inverse = ctm.inverse();
        const box = this.svgContainer.getBoundingClientRect();
        const clip = {
            left: Math.max(box.left, 0), top: Math.max(box.top, 0),
            right: Math.min(box.right, window.innerWidth), bottom: Math.min(box.bottom, window.innerHeight),
        };
        if (clip.right <= clip.left || clip.bottom <= clip.top) return null;
        const point = (x, y) => new DOMPoint(x, y).matrixTransform(inverse);
        const a = point(clip.left, clip.top);
        const b = point(clip.right, clip.bottom);
        const x0 = Math.max(0, Math.min(a.x, b.x));
        const y0 = Math.max(0, Math.min(a.y, b.y));
        const x1 = Math.min(plotWidth, Math.max(a.x, b.x));
        const y1 = Math.min(plotHeight, Math.max(a.y, b.y));
        if (x1 <= x0 || y1 <= y0) return null;
        return { x: x0, y: y0, width: x1 - x0, height: y1 - y0 };
    }

    /* Off-main-thread painter, or null where module workers/OffscreenCanvas are missing. */
    _painter() {
        if (this._paintWorker !== undefined) return this._paintWorker;
        this._paintWorker = null;
        if (typeof Worker !== 'function' || typeof OffscreenCanvas !== 'function') return null;
        try {
            const worker = new Worker(new URL('./timeline_paint_worker.js', import.meta.url), { type: 'module' });
            worker.onmessage = ({ data }) => this._onPainted(data);
            worker.onerror = () => {
                /* fall back to painting on the main thread */
                worker.terminate();
                this._paintWorker = null;
                this._paintInFlight = null;
                if (this._raster && !this._raster.svgMode) this._replaceCanvas('2d');
                this._scheduleViewportPaint();
            };
            this._paintWorker = { worker, barsKey: null, typesVersion: -1 };
        } catch (error) {
            this._paintWorker = null;
        }
        return this._paintWorker;
    }

    _replaceCanvas(contextType) {
        const raster = this._raster;
        const canvas = document.createElementNS('http://www.w3.org/1999/xhtml', 'canvas');
        canvas.style.cssText = 'display:block;width:100%;height:100%';
        raster.canvas?.remove();
        raster.foreign.node().appendChild(canvas);
        raster.canvas = canvas;
        raster.contextType = contextType;
        raster.context = canvas.getContext(contextType);
    }

    /* Paint the visible part of the plot at screen resolution. */
    _paintViewport() {
        const raster = this._raster;
        if (!raster?.canvas) return;
        const viewport = this._visiblePlotRect();
        if (!viewport) return;
        const k = this._deviceScale();
        const request = {
            raster,
            viewport,
            width: Math.max(1, Math.round(viewport.width * k)),
            height: Math.max(1, Math.round(viewport.height * k)),
        };
        const painter = raster.contextType === 'bitmaprenderer' ? this._painter() : null;
        if (!painter) {
            const ctx = raster.context;
            const canvas = raster.canvas;
            canvas.width = request.width;
            canvas.height = request.height;
            const kx = request.width / viewport.width;
            ctx.setTransform(kx, 0, 0, request.height / viewport.height, -viewport.x * kx, -viewport.y * (request.height / viewport.height));
            drawBars(ctx, this._bars, this._types, this._view, viewport, kx, type => this._colorOf(type));
            this._applyPaint(request);
            return;
        }
        /* one paint in flight; only the newest waiting request is kept */
        if (this._paintInFlight) {
            this._paintPending = request;
            return;
        }
        this._sendPaint(painter, request);
    }

    _sendPaint(painter, request) {
        if (painter.barsKey !== this._barsKey) {
            painter.worker.postMessage({ op: 'bars', bars: this._bars });
            painter.barsKey = this._barsKey;
            painter.typesVersion = -1;
        }
        if (painter.typesVersion !== this._typesVersion) {
            painter.worker.postMessage({ op: 'types', types: this._types });
            painter.typesVersion = this._typesVersion;
        }
        const colors = {};
        this._bars.types.forEach(type => { colors[type] = this._colorOf(type); });
        request.id = (this._paintId = (this._paintId || 0) + 1);
        this._paintInFlight = request;
        painter.worker.postMessage({
            op: 'paint', id: request.id, width: request.width, height: request.height,
            viewport: request.viewport, view: this._view, colors,
        });
    }

    _onPainted({ id, bitmap }) {
        const request = this._paintInFlight;
        this._paintInFlight = null;
        if (request && request.id === id && request.raster === this._raster && this._raster?.contextType === 'bitmaprenderer') {
            this._raster.canvas.width = request.width;
            this._raster.canvas.height = request.height;
            this._raster.context.transferFromImageBitmap(bitmap);
            this._applyPaint(request);
        } else {
            bitmap.close?.();
        }
        const pending = this._paintPending;
        this._paintPending = null;
        if (pending && pending.raster === this._raster && this._paintWorker) this._sendPaint(this._paintWorker, pending);
    }

    /* Show a finished paint: place it, and make hit-testing use its scale. */
    _applyPaint(request) {
        const raster = request.raster;
        const { viewport } = request;
        raster.foreign.attr('x', viewport.x).attr('y', viewport.y)
            .attr('width', viewport.width).attr('height', viewport.height);
        raster.k = request.width / viewport.width;
        raster.painted = viewport;
        raster.paintCount = (raster.paintCount || 0) + 1;
        raster.canvas.dataset.paintCount = String(raster.paintCount);
        if (this._pinnedMark?.bar >= 0) this._showHighlight(this._pinnedMark.bar);
        else if (raster.hovered >= 0) this._showHighlight(raster.hovered);
    }

    _scheduleViewportPaint() {
        if (!this._raster || this._raster.svgMode || this._paintFrame) return;
        this._paintFrame = requestAnimationFrame(() => {
            this._paintFrame = 0;
            this._paintViewport();
        });
    }

    _bindViewportScroll() {
        if (this._viewportScrollBound) return;
        this._viewportScrollBound = true;
        const repaint = () => this._scheduleViewportPaint();
        this.svgContainer.addEventListener('scroll', repaint, { passive: true });
        window.addEventListener('scroll', repaint, { passive: true });
    }

    _barAt(event) {
        const raster = this._raster;
        const [px, py] = d3.pointer(event, raster.group.node());
        return hitTest(this._bars, this._types, this._hitIndex, this._view, raster.k, px, py);
    }

    _showHighlight(i) {
        const r = barRect(this._bars, i, this._view, this._raster.k);
        if (!r) return;
        this._raster.highlight.style('display', null)
            .attr('x', r.x0).attr('y', r.y)
            .attr('width', Math.max(r.x1 - r.x0, 2)).attr('height', Math.max(r.height, 2));
    }

    _bindCanvasEvents(raster) {
        const node = raster.overlay.node();
        raster.hovered = -1;
        const hide = () => {
            if (this._raster !== raster) return;
            raster.highlight.style('display', 'none');
            raster.hovered = -1;
            this._tooltipBar = -1;
            const tooltip = document.getElementById('vine-tooltip');
            if (tooltip) tooltip.style.visibility = 'hidden';
        };
        let frame = 0;
        let lastEvent = null;
        node.addEventListener('pointermove', event => {
            lastEvent = event;
            if (frame) return;
            frame = requestAnimationFrame(() => {
                frame = 0;
                if (this._raster !== raster || hasPinnedTooltip()) return;
                const i = this._barAt(lastEvent);
                if (i < 0) { if (raster.hovered >= 0) hide(); return; }
                if (i !== raster.hovered) {
                    raster.hovered = i;
                    this._showHighlight(i);
                    this._showMarkTooltip(lastEvent, this._barHTML(i));
                } else {
                    this._positionMarkTooltip(lastEvent);
                }
            });
        });
        node.addEventListener('pointerleave', () => {
            if (!hasPinnedTooltip()) hide();
        });
        node.addEventListener('click', event => {
            event.stopPropagation();
            /* pin what is highlighted: click coordinates are whole pixels while
               pointermove ones are fractional, so re-testing can miss a 1px bar */
            const i = raster.hovered >= 0 ? raster.hovered : this._barAt(event);
            const previous = this._pinnedMark?.bar;
            this.releasePinnedTooltip();
            if (i < 0 || previous === i) return;
            pinTooltip(this);
            raster.hovered = i;
            this._showHighlight(i);
            this._pinnedMark = { node: raster.highlight.node(), bar: i, restore: hide };
            this._showMarkTooltip(event, this._barHTML(i), true);
        });
    }

    /* ---------- tooltips ---------- */

    _barHTML(i) {
        const bars = this._bars;
        this._tooltipBar = i;
        const ref = bars.ref[i];
        if (bars.kind[i] === KIND_WORKER) return getWorkerInnerHTML(this.data.workers[ref]);
        const detail = this._details.get(ref);
        if (detail && !(detail instanceof Promise)) return getTaskInnerHTML(detail);
        if (!detail) this._loadDetail(ref);
        return `Task ID: ${bars.task[i]}<br>Try ID: ${bars.try[i]}<br>Loading details…<br>`;
    }

    _loadDetail(ref) {
        const key = this._barsKey;
        const promise = fetch(`${this._apiBase()}/tasks/${ref}`)
            .then(response => response.json())
            .then(payload => {
                const data = payload?.schema_version === 'report-api/v1' ? payload.data : payload;
                if (this._barsKey !== key) return;
                if (!data || payload?.error) { this._details.delete(ref); return; }
                this._details.set(ref, data);
                const i = this._tooltipBar;
                if (i >= 0 && this._bars.ref[i] === ref && this._bars.kind[i] !== KIND_WORKER) {
                    const tooltip = document.getElementById('vine-tooltip');
                    if (tooltip && tooltip.style.visibility === 'visible') {
                        const status = tooltip.querySelector('.mark-tooltip-status');
                        tooltip.innerHTML = getTaskInnerHTML(data) + (status ? status.outerHTML : '');
                    }
                }
            })
            .catch(() => { if (this._barsKey === key) this._details.delete(ref); });
        this._details.set(ref, promise);
    }

    /* ---------- zoom, export, teardown ---------- */

    _applyZoom(factor, anchor = null) {
        super._applyZoom(factor, anchor);
        this._scheduleViewportPaint();
    }

    _resetZoom() {
        super._resetZoom();
        this._scheduleViewportPaint();
    }

    /* Exports serialize the SVG, which cannot carry a live canvas: swap in a
       full-plot image for the duration of the export. */
    _swapInExportImage() {
        const raster = this._raster;
        if (!raster || raster.svgMode) return () => {};
        const { plotWidth, plotHeight } = raster;
        let k = Math.max(2, raster.k || 1);
        k = Math.min(k, EXPORT_MAX_SIDE / plotWidth, EXPORT_MAX_SIDE / plotHeight, Math.sqrt(EXPORT_MAX_AREA / (plotWidth * plotHeight)));
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round(plotWidth * k));
        canvas.height = Math.max(1, Math.round(plotHeight * k));
        const kx = canvas.width / plotWidth;
        const ctx = canvas.getContext('2d');
        ctx.setTransform(kx, 0, 0, canvas.height / plotHeight, 0, 0);
        drawBars(ctx, this._bars, this._types, this._view, { x: 0, y: 0, width: plotWidth, height: plotHeight }, kx, type => this._colorOf(type));
        const image = raster.group.insert('image', 'foreignObject')
            .attr('x', 0).attr('y', 0).attr('width', plotWidth).attr('height', plotHeight)
            .attr('preserveAspectRatio', 'none')
            .attr('href', canvas.toDataURL('image/png'));
        const foreign = raster.foreign.node();
        const parent = foreign.parentNode;
        const next = foreign.nextSibling;
        foreign.remove();
        return () => {
            image.remove();
            parent.insertBefore(foreign, next);
        };
    }

    _rasterizeAndDownload(...args) {
        const restore = this._swapInExportImage();
        try { return super._rasterizeAndDownload(...args); } finally { restore(); }
    }

    downloadSVG(...args) {
        const restore = this._swapInExportImage();
        try { return super.downloadSVG(...args); } finally { restore(); }
    }

    async downloadPDF(...args) {
        const restore = this._swapInExportImage();
        try { return await super.downloadPDF(...args); } finally { restore(); }
    }

    releasePinnedTooltip() {
        super.releasePinnedTooltip();
        this._tooltipBar = -1;
    }

    clearSVG() {
        this._raster = null;
        this._paintPending = null;
        if (this._paintFrame) cancelAnimationFrame(this._paintFrame);
        this._paintFrame = 0;
        super.clearSVG();
    }
}
