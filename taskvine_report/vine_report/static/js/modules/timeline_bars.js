/**
 * Columnar timeline bars: decode the binary payload, draw a viewport onto a
 * canvas, and find the bar under a point. Drawing and hit-testing share one
 * geometry rule so the tooltip always describes the bar whose colour you see.
 *
 * Geometry rule (plot coordinates, k = device pixels per plot unit):
 *   x0 = xa * max(start, xmin) + xb,  x1 = xa * min(end, xmax) + xb
 *   a bar narrower than one device pixel is widened to exactly one pixel
 *   (so every bar is visible); y and height come from its band.
 * Paint order is payload order; the topmost bar at a point is the visible
 * bar with the largest index that contains it.
 */

export const BARS_MAGIC = 'TVB1';
export const KIND_WORKER = 0;
export const NO_TYPE = 255;

const ARRAYS = { '<f8': Float64Array, '<i4': Int32Array, '<u4': Uint32Array, '<u2': Uint16Array, 'u1': Uint8Array };

export function decodeBars(buffer) {
    const bytes = new Uint8Array(buffer);
    const magic = String.fromCharCode(...bytes.subarray(0, 4));
    if (magic !== BARS_MAGIC) throw new Error('timeline bars: bad magic');
    const metaLength = new DataView(buffer).getUint32(4, true);
    const meta = JSON.parse(new TextDecoder().decode(bytes.subarray(8, 8 + metaLength)));
    const base = Math.ceil((8 + metaLength) / 8) * 8;
    const bars = { count: meta.count, types: meta.types, bands: meta.bands };
    for (const column of meta.columns) {
        const Type = ARRAYS[column.dtype];
        if (!Type) throw new Error(`timeline bars: unknown dtype ${column.dtype}`);
        bars[column.name] = new Type(buffer, base + column.offset, column.length ?? meta.count);
    }
    return bars;
}

/** Per-bar legend type index currently drawn, or NO_TYPE when hidden. */
export function visibleTypes(bars, isChecked) {
    const checked = bars.types.map(name => isChecked(name));
    const out = new Uint8Array(bars.count);
    for (let i = 0; i < bars.count; i++) {
        const r = bars.rtype[i];
        if (r !== NO_TYPE && checked[r]) out[i] = r;
        else out[i] = checked[bars.type[i]] ? bars.type[i] : NO_TYPE;
    }
    return out;
}

/**
 * Plot geometry shared by drawing and hit-testing.
 * view: {xa, xb, xmin, xmax, bandY: Float64Array, bandOrder: Int32Array (bands by y), bandwidth, step}
 */
export function barRect(bars, i, view, k) {
    const start = Math.max(bars.start[i], view.xmin);
    const end = Math.min(bars.end[i], view.xmax);
    if (!(end > start)) return null;
    const y = view.bandY[bars.band[i]];
    if (Number.isNaN(y)) return null;
    let x0 = view.xa * start + view.xb;
    let x1 = view.xa * end + view.xb;
    const px = 1 / k;
    if (x1 - x0 < px) {
        x0 = Math.floor(x0 * k) / k;
        x1 = x0 + px;
    }
    const span = bars.span[i];
    const height = span > 1 ? view.bandwidth * span + (view.step - view.bandwidth) * (span - 1) : view.bandwidth;
    return { x0, x1, y, height };
}

/**
 * Paint bars intersecting viewport {x, y, width, height} (plot units) onto ctx,
 * already transformed so plot units map to device pixels by k.
 */
export function drawBars(ctx, bars, types, view, viewport, k, colorOf) {
    /* Same arithmetic as barRect, inlined so painting allocates nothing per bar. */
    const colors = bars.types.map(name => colorOf(name));
    const { start, end, band, span, kind } = bars;
    const { xa, xb, xmin, xmax, bandY, bandwidth, step } = view;
    const px = 1 / k;
    const gap = step - bandwidth;
    const vx0 = viewport.x;
    const vy0 = viewport.y;
    const vx1 = viewport.x + viewport.width;
    const vy1 = viewport.y + viewport.height;
    let currentType = -1;
    let currentAlpha = -1;
    let drawn = 0;
    for (let i = 0; i < bars.count; i++) {
        const t = types[i];
        if (t === NO_TYPE) continue;
        const s = start[i] > xmin ? start[i] : xmin;
        const e = end[i] < xmax ? end[i] : xmax;
        if (!(e > s)) continue;
        const y = bandY[band[i]];
        if (!(y <= vy1)) continue;              /* also rejects NaN */
        const n = span[i];
        const height = n > 1 ? bandwidth * n + gap * (n - 1) : bandwidth;
        if (y + height < vy0) continue;
        let x0 = xa * s + xb;
        let x1 = xa * e + xb;
        if (x1 - x0 < px) {
            x0 = Math.floor(x0 * k) / k;
            x1 = x0 + px;
        }
        if (x1 < vx0 || x0 > vx1) continue;
        const alpha = kind[i] === KIND_WORKER ? 0.3 : 1;
        if (t !== currentType) { ctx.fillStyle = colors[t]; currentType = t; }
        if (alpha !== currentAlpha) { ctx.globalAlpha = alpha; currentAlpha = alpha; }
        ctx.fillRect(x0, y, x1 - x0, height);
        drawn++;
    }
    ctx.globalAlpha = 1;
    return drawn;
}

/**
 * Same output as drawBars (same bars, same order), but only considers bars in
 * bands crossing the viewport and in its time range, found through the hit
 * index. Candidates are sorted back into paint order before drawing. Cost
 * tracks what is visible when zoomed in; a full view falls back to drawBars.
 */
export function drawBarsIndexed(ctx, bars, types, view, viewport, k, colorOf, index) {
    const { bandY, bandOrder, bandwidth, xa, xb } = view;
    const coverage = viewport.width * viewport.height
        / Math.max(1e-9, Math.abs(xa * (view.xmax - view.xmin)) * (bandOrder.length * view.step));
    if (!index || coverage > 0.4) return drawBars(ctx, bars, types, view, viewport, k, colorOf);

    /* time window of the viewport, padded by one device pixel for widened bars */
    const slack = 1 / (k * Math.abs(xa));
    const ta = (viewport.x - xb) / xa;
    const tb = (viewport.x + viewport.width - xb) / xa;
    const tmin = Math.min(ta, tb) - slack;
    const tmax = Math.max(ta, tb) + slack;

    /* bands whose rows cross the viewport: bandOrder is sorted by y */
    let lo = 0;
    let hi = bandOrder.length;
    while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (bandY[bandOrder[mid]] + bandwidth < viewport.y) lo = mid + 1; else hi = mid;
    }
    const picked = [];
    for (let j = lo; j < bandOrder.length; j++) {
        const b = bandOrder[j];
        if (bandY[b] > viewport.y + viewport.height) break;
        const from = index.offsets[b];
        const to = index.offsets[b + 1];
        /* last bar starting before tmax, then walk back while reach covers tmin */
        let l = from;
        let h = to - 1;
        let last = from - 1;
        while (l <= h) {
            const mid = (l + h) >> 1;
            if (bars.start[index.order[mid]] <= tmax) { last = mid; l = mid + 1; } else h = mid - 1;
        }
        for (let q = last; q >= from && index.reach[q] >= tmin; q--) {
            if (bars.end[index.order[q]] >= tmin) picked.push(index.order[q]);
        }
    }
    for (let q = 0; q < index.workers.length; q++) picked.push(index.workers[q]);
    const order = Int32Array.from(picked).sort();
    const subset = { ...bars, count: order.length };
    /* view the chosen bars through drawBars by remapping columns lazily */
    const take = column => {
        const out = new column.constructor(order.length);
        for (let q = 0; q < order.length; q++) out[q] = column[order[q]];
        return out;
    };
    for (const name of ['start', 'end', 'band', 'span', 'kind']) subset[name] = take(bars[name]);
    return drawBars(ctx, subset, take(types), view, viewport, k, colorOf);
}

/**
 * Hit index: task bars bucketed by band and sorted by start, with a running
 * max of end per bucket so a backward scan can stop; worker bars kept apart
 * because they span several bands and always sit beneath tasks.
 */
export function buildHitIndex(bars) {
    const counts = new Int32Array(bars.bands + 1);
    const workers = [];
    for (let i = 0; i < bars.count; i++) {
        if (bars.kind[i] === KIND_WORKER) workers.push(i);
        else counts[bars.band[i] + 1]++;
    }
    for (let b = 0; b < bars.bands; b++) counts[b + 1] += counts[b];
    const order = new Int32Array(counts[bars.bands]);
    const fill = counts.slice(0, bars.bands);
    for (let i = 0; i < bars.count; i++) {
        if (bars.kind[i] !== KIND_WORKER) order[fill[bars.band[i]]++] = i;
    }
    const reach = new Float64Array(order.length);
    for (let b = 0; b < bars.bands; b++) {
        const from = counts[b];
        const to = counts[b + 1];
        const slice = order.subarray(from, to);
        slice.sort((p, q) => bars.start[p] - bars.start[q] || p - q);
        let max = -Infinity;
        for (let j = from; j < to; j++) {
            max = Math.max(max, bars.end[order[j]]);
            reach[j] = max;
        }
    }
    return { offsets: counts, order, reach, workers: Int32Array.from(workers) };
}

/** The server-built hit index carried in the payload, or null if absent. */
export function payloadHitIndex(bars) {
    if (!bars.hit_order) return null;
    return { offsets: bars.hit_offsets, order: bars.hit_order, reach: bars.hit_reach, workers: bars.hit_workers };
}

/** Topmost visible bar index at plot point (px, py), or -1. */
export function hitTest(bars, types, index, view, k, px, py) {
    const contains = i => {
        if (types[i] === NO_TYPE) return false;
        const r = barRect(bars, i, view, k);
        return r && px >= r.x0 && px < r.x1 && py >= r.y && py < r.y + r.height;
    };
    /* band rows are disjoint: binary search view.bandOrder (bands sorted by y) */
    let best = -1;
    let lo = 0;
    let hi = view.bandOrder.length - 1;
    let b = -1;
    while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        const y = view.bandY[view.bandOrder[mid]];
        if (py < y) hi = mid - 1;
        else if (py >= y + view.bandwidth) lo = mid + 1;
        else { b = view.bandOrder[mid]; break; }
    }
    if (b >= 0 && index.offsets[b] < index.offsets[b + 1]) {
        const from = index.offsets[b];
        const to = index.offsets[b + 1];
        /* a widened bar reaches at most one device pixel beyond its true extent */
        const t = (px - view.xb) / view.xa;
        const slack = 1 / (k * Math.abs(view.xa));
        let l = from;
        let h = to - 1;
        let last = from - 1;
        while (l <= h) {
            const mid = (l + h) >> 1;
            if (bars.start[index.order[mid]] <= t + slack) { last = mid; l = mid + 1; } else h = mid - 1;
        }
        for (let j = last; j >= from && index.reach[j] >= t - slack; j--) {
            const i = index.order[j];
            if (i > best && contains(i)) best = i;
        }
    }
    if (best >= 0) return best;
    for (let j = index.workers.length - 1; j >= 0; j--) {
        const i = index.workers[j];
        if (contains(i)) return i;
    }
    return -1;
}
