import { BaseModule } from './base.js';
import { getTaskInnerHTML, getWorkerInnerHTML } from './utils.js';
import { durationAxisSpec } from './time_format.js';
import { hasPinnedTooltip, pinTooltip } from './tooltip_pin.js';

/* Up to this many bars stay individual SVG marks; above it the bars are rasterized
   onto one canvas image and hover is resolved by lookup, because hundreds of
   thousands of DOM nodes make layout, painting, zooming and export crawl. */
export const SVG_MARK_LIMIT = 4000;
/* Raster size caps (device pixels) so deep zoom cannot allocate a huge canvas. */
const MAX_CANVAS_SIDE = 16384;
const MAX_CANVAS_AREA = 48e6;

export class TaskExecutionDetailsModule extends BaseModule {
    constructor(id, title, api_url) {
        super(id, title, api_url);

        this.setBottomScaleType('linear');
        this.setLeftScaleType('band');
        this.xUnit = 'seconds';
        this.setAxisTitles({ x: 'Runtime', y: 'Worker (one row per core)' });
        this._segments = null;
        this._raster = null;
    }

    transformFetchedData(data) {
        if (!data || data.error || !Array.isArray(data.x_domain)) return data;
        const axis = durationAxisSpec(data.x_domain, 7);
        this.setAxisTitles({ x: 'Runtime', y: data.packed ? 'Worker row (reused after disconnect)' : 'Worker (one row per core)' });
        this._segments = null;
        return { ...data, x_tick_values: axis.tickValues, x_tick_formatter: axis.formatterExpression };
    }

    _getLegendColor(taskType) {
        return this.legendMap?.[taskType]?.color;
    }

    legendOnToggle(id, visible) {
        this.checkboxStates[id] = visible;
        if (this._raster) {
            this.releasePinnedTooltip();
            this._drawRaster();
            return;
        }
        /* use selector to hide/show elements instead of replotting */
        this.svg.selectAll(`.task-type-${id}`).style('display', visible ? null : 'none');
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

    /**
     * Flatten workers and task phases into draw-ordered segments once per fetch:
     * {kind, type, recoveryType, start, end, band, item}. Visibility and pixel
     * geometry are resolved at draw time so legend toggles do not rebuild this.
     */
    _buildSegments() {
        const segments = [];
        const add = (kind, item, type, recoveryType, start, end, band) => {
            if (start == null || end == null) return;
            start = +start;
            end = +end;
            if (Number.isNaN(start) || Number.isNaN(end) || end <= start) return;
            segments.push({ kind, item, type, recoveryType, start, end, band });
        };
        for (const worker of this.data.workers || []) {
            for (let i = 0; i < worker.time_connected.length; i++) {
                add('worker', worker, 'workers', null, worker.time_connected[i], worker.time_disconnected[i], `${worker.id}-${worker.cores}`);
            }
        }
        for (const task of this.data.unsuccessful_tasks || []) {
            const recovery = task.is_recovery_task ? 'recovery-unsuccessful' : null;
            add('task', task, task.unsuccessful_checkbox_name, recovery, task.when_running, task.when_failure_happens, `${task.worker_id}-${task.core_id}`);
        }
        for (const task of this.data.successful_tasks || []) {
            const recovery = task.is_recovery_task ? 'recovery-successful' : null;
            const band = `${task.worker_id}-${task.core_id}`;
            add('task', task, 'successful-committing-to-worker', recovery, task.when_running, task.time_worker_start, band);
            add('task', task, 'successful-executing-on-worker', recovery, task.time_worker_start, task.time_worker_end, band);
            add('task', task, 'successful-retrieving-to-manager', recovery, task.time_worker_end, task.when_waiting_retrieval, band);
        }
        return segments;
    }

    /* Legend type a segment is drawn as right now, or null when hidden. */
    _visibleType(segment) {
        if (segment.recoveryType && this._isTaskTypeChecked(segment.recoveryType)) return segment.recoveryType;
        return this._isTaskTypeChecked(segment.type) ? segment.type : null;
    }

    _tooltipFor(segment) {
        return segment.kind === 'worker' ? getWorkerInnerHTML(segment.item) : getTaskInnerHTML(segment.item);
    }

    /* Pixel geometry in plot coordinates, clipped to the x domain; null if off-chart. */
    _geometry(segment) {
        const [xmin, xmax] = this.bottomDomain ?? [null, null];
        if (xmin === null || xmax === null) return null;
        const start = Math.max(segment.start, xmin);
        const end = Math.min(segment.end, xmax);
        if (end <= start) return null;
        const y = this.leftScale(segment.band);
        if (y === undefined || Number.isNaN(y)) return null;
        const bandwidth = this.getScaleBandWidth(this.leftScale);
        let height = bandwidth;
        if (segment.kind === 'worker') {
            const cores = segment.item.cores;
            height = Math.max(0, bandwidth * cores + (this.leftScale.step() - bandwidth) * (cores - 1));
        }
        const x0 = this.bottomScale(start);
        return { x: x0, y, width: this.bottomScale(end) - x0, height };
    }

    plot() {
        if (!this.data) return;
        this._raster = null;
        if (!this._segments) this._segments = this._buildSegments();

        if (this._segments.length > SVG_MARK_LIMIT) {
            this._plotRaster();
            return;
        }
        for (const segment of this._segments) {
            const type = this._visibleType(segment);
            if (!type) continue;
            const isWorker = segment.kind === 'worker';
            this.plotHorizontalRect(
                segment.start, segment.end - segment.start, segment.band,
                isWorker ? this._geometry(segment)?.height ?? 0 : this.getScaleBandWidth(this.leftScale),
                this._getLegendColor(type) || '#999', isWorker ? 0.3 : 1,
                () => this._tooltipFor(segment), `task-type-${type}`);
        }
    }

    /* ---------- raster mode for large runs ---------- */

    _plotRaster() {
        const plotWidth = this.bottomScale.range()[1] - this.bottomScale.range()[0];
        const plotHeight = Math.abs(this.leftScale.range()[0] - this.leftScale.range()[1]);
        const group = this.svg.append('g')
            .attr('class', 'task-execution-raster')
            .attr('clip-path', this._plotClipId ? `url(#${this._plotClipId})` : null);
        const image = group.append('image')
            .attr('x', 0).attr('y', 0)
            .attr('width', plotWidth).attr('height', plotHeight)
            .attr('preserveAspectRatio', 'none')
            .attr('pointer-events', 'none');
        const highlight = group.append('rect')
            .attr('class', 'task-execution-highlight')
            .attr('fill', 'none').attr('stroke', this.highlightColor).attr('stroke-width', 1.5)
            .attr('pointer-events', 'none').style('display', 'none');
        /* data-vine-mark keeps the shared outside-click handler from releasing a pin
           made here; the base delegation ignores it because it has no registered mark */
        const overlay = group.append('rect')
            .attr('class', 'task-execution-hitbox')
            .attr('data-vine-mark', '')
            .attr('width', plotWidth).attr('height', plotHeight)
            .attr('fill', 'transparent');

        this._raster = { image, highlight, overlay, plotWidth, plotHeight, hovered: null, index: null };
        this._drawRaster();
        this._bindRasterEvents();
    }

    /* Device pixels per plot unit: follows CSS zoom and devicePixelRatio, capped. */
    _rasterResolution() {
        const { plotWidth, plotHeight } = this._raster;
        const zoom = this.originalWidth && this.currentWidth ? this.currentWidth / this.originalWidth : 1;
        let res = Math.max(1, zoom) * (window.devicePixelRatio || 1);
        res = Math.min(res, MAX_CANVAS_SIDE / Math.max(1, plotWidth), MAX_CANVAS_SIDE / Math.max(1, plotHeight));
        res = Math.min(res, Math.sqrt(MAX_CANVAS_AREA / Math.max(1, plotWidth * plotHeight)));
        return Math.max(0.25, res);
    }

    /**
     * Rasterize visible segments and rebuild the hover index. Segments narrower
     * than a device pixel are widened to one pixel and consecutive ones that land
     * on the same pixel column of a row are drawn once, so cost tracks screen
     * pixels rather than task count.
     */
    _drawRaster() {
        const raster = this._raster;
        if (!raster) return;
        const res = this._rasterResolution();
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round(raster.plotWidth * res));
        canvas.height = Math.max(1, Math.round(raster.plotHeight * res));
        const ctx = canvas.getContext('2d');
        ctx.scale(canvas.width / raster.plotWidth, canvas.height / raster.plotHeight);
        const minWidth = 1 / res;

        const taskRows = new Map();
        const workers = [];
        let lastColor = null;
        let lastAlpha = null;
        const lastPixel = new Map();
        for (const segment of this._segments) {
            const type = this._visibleType(segment);
            if (!type) continue;
            const geom = this._geometry(segment);
            if (!geom || geom.height <= 0) continue;
            const isWorker = segment.kind === 'worker';
            const entry = { segment, type, ...geom };
            if (isWorker) {
                workers.push(entry);
            } else {
                let row = taskRows.get(geom.y);
                if (!row) taskRows.set(geom.y, row = []);
                row.push(entry);
            }

            const width = Math.max(geom.width, minWidth);
            const color = this._getLegendColor(type) || '#999';
            if (!isWorker && geom.width < minWidth) {
                const key = `${geom.y}|${color}`;
                const column = Math.floor(geom.x * res);
                if (lastPixel.get(key) === column) continue;
                lastPixel.set(key, column);
            }
            const alpha = isWorker ? 0.3 : 1;
            if (color !== lastColor) { ctx.fillStyle = color; lastColor = color; }
            if (alpha !== lastAlpha) { ctx.globalAlpha = alpha; lastAlpha = alpha; }
            ctx.fillRect(geom.x, geom.y, width, geom.height);
        }

        /* hover index: rows sorted by y, entries in each row sorted by x */
        const bandwidth = this.getScaleBandWidth(this.leftScale);
        const rows = [...taskRows.entries()]
            .map(([y, entries]) => ({ y, entries: entries.sort((a, b) => a.x - b.x) }))
            .sort((a, b) => a.y - b.y);
        for (const row of rows) {
            /* running max of right edges lets the search stop early on overlaps */
            let reach = -Infinity;
            row.reach = row.entries.map(e => (reach = Math.max(reach, e.x + Math.max(e.width, minWidth))));
        }
        raster.index = { rows, workers, bandwidth, minWidth };
        raster.image.attr('href', canvas.toDataURL('image/png'));
        raster.highlight.style('display', 'none');
        raster.hovered = null;
    }

    /* Topmost visible segment under plot point (px, py), or null. */
    _hitTest(px, py) {
        const index = this._raster?.index;
        if (!index) return null;
        const slack = index.minWidth;
        const { rows } = index;
        let lo = 0;
        let hi = rows.length - 1;
        while (lo <= hi) {
            const mid = (lo + hi) >> 1;
            const row = rows[mid];
            if (py < row.y) hi = mid - 1;
            else if (py > row.y + index.bandwidth) lo = mid + 1;
            else {
                const { entries, reach } = row;
                let l = 0;
                let h = entries.length - 1;
                let last = -1;
                while (l <= h) {
                    const m = (l + h) >> 1;
                    if (entries[m].x <= px + slack) { last = m; l = m + 1; } else h = m - 1;
                }
                for (let i = last; i >= 0 && reach[i] >= px - slack; i--) {
                    const e = entries[i];
                    if (px <= e.x + Math.max(e.width, index.minWidth) + slack) return e;
                }
                break;
            }
        }
        for (let i = index.workers.length - 1; i >= 0; i--) {
            const e = index.workers[i];
            if (px >= e.x && px <= e.x + e.width && py >= e.y && py <= e.y + e.height) return e;
        }
        return null;
    }

    _showHighlight(entry) {
        const { highlight } = this._raster;
        highlight.style('display', null)
            .attr('x', entry.x).attr('y', entry.y)
            .attr('width', Math.max(entry.width, 2)).attr('height', Math.max(entry.height, 2));
    }

    _bindRasterEvents() {
        const raster = this._raster;
        const node = raster.overlay.node();
        const hide = () => {
            raster.highlight.style('display', 'none');
            raster.hovered = null;
            const tooltip = document.getElementById('vine-tooltip');
            if (tooltip) tooltip.style.visibility = 'hidden';
        };
        const entryAt = event => {
            const [px, py] = d3.pointer(event, node);
            return this._hitTest(px, py);
        };
        let frame = 0;
        let lastEvent = null;
        node.addEventListener('pointermove', event => {
            lastEvent = event;
            if (frame) return;
            frame = requestAnimationFrame(() => {
                frame = 0;
                if (this._raster !== raster || hasPinnedTooltip()) return;
                const entry = entryAt(lastEvent);
                if (!entry) { if (raster.hovered) hide(); return; }
                if (entry !== raster.hovered) {
                    raster.hovered = entry;
                    this._showHighlight(entry);
                    this._showMarkTooltip(lastEvent, this._tooltipFor(entry.segment));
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
            const entry = entryAt(event);
            const pinned = this._pinnedMark;
            this.releasePinnedTooltip();
            if (!entry || pinned?.entry === entry) return;
            pinTooltip(this);
            this._showHighlight(entry);
            this._pinnedMark = { node: raster.highlight.node(), entry, restore: hide };
            this._showMarkTooltip(event, this._tooltipFor(entry.segment), true);
        });
    }

    /* Re-rasterize after zoom so bars stay sharp; debounced while wheeling. */
    _applyZoom(factor, anchor = null) {
        super._applyZoom(factor, anchor);
        this._scheduleRasterRedraw();
    }

    _resetZoom() {
        super._resetZoom();
        this._scheduleRasterRedraw();
    }

    _scheduleRasterRedraw() {
        if (!this._raster) return;
        clearTimeout(this._rasterRedrawTimer);
        this._rasterRedrawTimer = setTimeout(() => {
            if (!this._raster) return;
            this.releasePinnedTooltip();
            this._drawRaster();
        }, 150);
    }

    clearSVG() {
        this._raster = null;
        clearTimeout(this._rasterRedrawTimer);
        super.clearSVG();
    }
}
