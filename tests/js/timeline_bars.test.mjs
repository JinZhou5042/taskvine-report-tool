import { test } from 'node:test';
import assert from 'node:assert/strict';

const tb = await import('../../taskvine_report/vine_report/static/js/modules/timeline_bars.js');

/* Deterministic PRNG so failures reproduce. */
function rng(seed) {
    let s = seed >>> 0;
    return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 2 ** 32);
}

/* Encode columns the way the server does (header + 8-byte aligned columns). */
function encode(columns, types, bands) {
    const spec = [['start', '<f8', Float64Array], ['end', '<f8', Float64Array], ['band', '<i4', Int32Array],
        ['ref', '<i4', Int32Array], ['span', '<u2', Uint16Array], ['task', '<u4', Uint32Array],
        ['try', '<u4', Uint32Array], ['type', 'u1', Uint8Array], ['rtype', 'u1', Uint8Array], ['kind', 'u1', Uint8Array]];
    const count = columns.start.length;
    let offset = 0;
    const layout = spec.map(([name, dtype, Type]) => {
        const entry = { name, dtype, offset };
        offset += Math.ceil(count * Type.BYTES_PER_ELEMENT / 8) * 8;
        return entry;
    });
    const meta = new TextEncoder().encode(JSON.stringify({ format: 'taskvine-timeline-bars/2', count, types, columns: layout, bands }));
    const header = Math.ceil((8 + meta.length) / 8) * 8;
    const buffer = new ArrayBuffer(header + offset);
    const bytes = new Uint8Array(buffer);
    bytes.set([84, 86, 66, 49]);
    new DataView(buffer).setUint32(4, meta.length, true);
    bytes.set(meta, 8);
    spec.forEach(([name, , Type], c) => new Type(buffer, header + layout[c].offset, count).set(columns[name]));
    return buffer;
}

const TYPES = ['workers', 'a', 'b', 'c', 'recovery'];

function randomRun(seed, { tasks = 400, bands = 12, workers = 3 } = {}) {
    const r = rng(seed);
    const cols = { start: [], end: [], band: [], ref: [], span: [], task: [], try: [], type: [], rtype: [], kind: [] };
    const push = (start, end, band, span, kind, type, rtype, ref) => {
        cols.start.push(start); cols.end.push(end); cols.band.push(band); cols.span.push(span);
        cols.kind.push(kind); cols.type.push(type); cols.rtype.push(rtype); cols.ref.push(ref);
        cols.task.push(ref + 1); cols.try.push(1);
    };
    for (let w = 0; w < workers; w++) push(r() * 10, 50 + r() * 50, (w + 1) * 4 - 1, 4, 0, 0, 255, w);
    for (let i = 0; i < tasks; i++) {
        const start = r() * 100;
        /* mix of long, short and sub-pixel bars, with overlaps */
        const length = r() < 0.3 ? r() * 0.01 : r() * 8;
        push(start, start + length, Math.floor(r() * bands), 1, 1, 1 + Math.floor(r() * 3), r() < 0.1 ? 4 : 255, i);
    }
    return tb.decodeBars(encode(cols, TYPES, bands));
}

function makeView(bands, { width = 400, bandwidth = 9, step = 10 } = {}) {
    const bandY = new Float64Array(bands);
    /* reversed like the chart: band 0 at the bottom */
    for (let b = 0; b < bands; b++) bandY[b] = (bands - 1 - b) * step;
    const bandOrder = Int32Array.from({ length: bands }, (_, b) => b).sort((p, q) => bandY[p] - bandY[q]);
    return { xa: width / 100, xb: 0, xmin: 0, xmax: 100, bandY, bandOrder, bandwidth, step };
}

/* Reference answer: the last visible bar (paint order) whose drawn rect holds the point. */
function topmostByScan(bars, types, view, k, px, py) {
    let best = -1;
    let bestTask = -1;
    for (let i = 0; i < bars.count; i++) {
        if (types[i] === tb.NO_TYPE) continue;
        const r = tb.barRect(bars, i, view, k);
        if (r && px >= r.x0 && px < r.x1 && py >= r.y && py < r.y + r.height) {
            best = i;
            if (bars.kind[i] !== tb.KIND_WORKER) bestTask = i;
        }
    }
    return bestTask >= 0 ? bestTask : best;
}

test('decodeBars reads every column back exactly', () => {
    const bars = randomRun(1, { tasks: 37 });
    assert.equal(bars.count, 40);
    assert.deepEqual(bars.types, TYPES);
    assert.ok(bars.start instanceof Float64Array && bars.task instanceof Uint32Array);
    assert.equal(bars.task[3], 1);
    assert.throws(() => tb.decodeBars(new ArrayBuffer(16)), /bad magic/);
});

test('hitTest returns the topmost painted bar at every probed point', () => {
    for (const seed of [2, 3, 4]) {
        const bars = randomRun(seed);
        const view = makeView(bars.bands);
        const index = tb.buildHitIndex(bars);
        for (const hidden of [[], ['b'], ['recovery'], ['workers', 'a']]) {
            const types = tb.visibleTypes(bars, name => !hidden.includes(name));
            for (const k of [0.5, 1, 2, 7.3]) {
                const r = rng(seed * 31 + k * 10);
                for (let n = 0; n < 1500; n++) {
                    const px = r() * 400;
                    const py = r() * bars.bands * 10;
                    const expected = topmostByScan(bars, types, view, k, px, py);
                    const actual = tb.hitTest(bars, types, index, view, k, px, py);
                    assert.equal(actual, expected, `seed=${seed} k=${k} hidden=${hidden} at (${px}, ${py})`);
                }
            }
        }
    }
});

test('drawBars paints every visible bar in the viewport, in order, at least one pixel wide', () => {
    const bars = randomRun(5);
    const view = makeView(bars.bands);
    const types = tb.visibleTypes(bars, name => name !== 'c');
    const k = 2;
    const viewport = { x: 50, y: 20, width: 200, height: 60 };
    const calls = [];
    const ctx = {
        set fillStyle(v) { this._fill = v; },
        get fillStyle() { return this._fill; },
        globalAlpha: 1,
        fillRect(x, y, w, h) { calls.push({ x, y, w, h, fill: this._fill, alpha: this.globalAlpha }); },
    };
    const colors = { workers: '#w', a: '#a', b: '#b', c: '#c', recovery: '#r' };
    const drawn = tb.drawBars(ctx, bars, types, view, viewport, k, name => colors[name]);

    const expected = [];
    for (let i = 0; i < bars.count; i++) {
        if (types[i] === tb.NO_TYPE) continue;
        const r = tb.barRect(bars, i, view, k);
        if (!r || r.x1 < viewport.x || r.x0 > viewport.x + viewport.width || r.y + r.height < viewport.y || r.y > viewport.y + viewport.height) continue;
        expected.push({ i, r });
    }
    assert.equal(drawn, expected.length);
    assert.equal(calls.length, expected.length);
    expected.forEach(({ i, r }, n) => {
        const call = calls[n];
        assert.equal(call.x, r.x0);
        assert.equal(call.w, r.x1 - r.x0);
        assert.ok(call.w >= 1 / k - 1e-12, 'bar narrower than a device pixel');
        assert.equal(call.fill, colors[TYPES[types[i]]]);
        assert.equal(call.alpha, bars.kind[i] === tb.KIND_WORKER ? 0.3 : 1);
    });
    assert.ok(!calls.some(c => c.fill === '#c'), 'hidden type was painted');
});

test('recovery type wins while checked and falls back to the primary type when hidden', () => {
    const bars = randomRun(6, { tasks: 200 });
    const all = tb.visibleTypes(bars, () => true);
    const noRecovery = tb.visibleTypes(bars, name => name !== 'recovery');
    for (let i = 0; i < bars.count; i++) {
        if (bars.rtype[i] !== tb.NO_TYPE) {
            assert.equal(all[i], bars.rtype[i]);
            assert.equal(noRecovery[i], bars.type[i]);
        } else {
            assert.equal(all[i], bars.type[i]);
        }
    }
});

test('drawBarsIndexed paints exactly what drawBars paints, in the same order', () => {
    const recorder = () => {
        const calls = [];
        return {
            calls,
            set fillStyle(v) { this._fill = v; },
            get fillStyle() { return this._fill; },
            set globalAlpha(v) { this._alpha = v; },
            get globalAlpha() { return this._alpha; },
            fillRect(x, y, w, h) { calls.push([x, y, w, h, this._fill, this._alpha]); },
        };
    };
    const colors = { workers: '#w', a: '#a', b: '#b', c: '#c', recovery: '#r' };
    for (const seed of [11, 12, 13]) {
        const bars = randomRun(seed, { tasks: 3000, bands: 40, workers: 10 });
        const view = makeView(bars.bands);
        const index = tb.buildHitIndex(bars);
        const r = rng(seed);
        for (const hidden of [[], ['a'], ['recovery']]) {
            const types = tb.visibleTypes(bars, name => !hidden.includes(name));
            for (let n = 0; n < 60; n++) {
                const width = 5 + r() * 120;
                const height = 5 + r() * 120;
                const viewport = { x: r() * (400 - width), y: r() * (400 - height), width, height };
                const k = [0.5, 1, 3, 25][n % 4];
                const full = recorder();
                const fast = recorder();
                tb.drawBars(full, bars, types, view, viewport, k, name => colors[name]);
                tb.drawBarsIndexed(fast, bars, types, view, viewport, k, name => colors[name], index);
                assert.deepEqual(fast.calls, full.calls, `seed=${seed} viewport=${JSON.stringify(viewport)} k=${k}`);
            }
        }
    }
});
