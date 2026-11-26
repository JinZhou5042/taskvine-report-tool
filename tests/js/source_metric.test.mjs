import { test } from 'node:test';
import assert from 'node:assert/strict';
import './d3_global.mjs';

const { robustPeak, stepExtentIn, stepEnvelope, changesIn } =
    await import('../../taskvine_report/vine_report/static/js/modules/source_metric.js');

test('robustPeak returns the max for small or even series', () => {
    assert.equal(robustPeak([]), 0);
    assert.equal(robustPeak([0, -1]), 0);
    assert.equal(robustPeak([1, 5, 3]), 5);
    const even = Array.from({ length: 50 }, (_v, i) => i + 1);
    assert.equal(robustPeak(even), 50);
});

test('robustPeak clips one isolated burst', () => {
    const values = [...Array(99).fill(10), 1000];
    assert.equal(robustPeak(values), 16);
});

test('stepExtentIn includes the value carried into the window', () => {
    const points = [[0, 5], [10, 2], [20, 8], [30, 1]];
    assert.deepEqual(stepExtentIn(points, 12, 25), [2, 8]);
    assert.deepEqual(stepExtentIn(points, 0, 5), [5, 5]);
    assert.deepEqual(stepExtentIn(points, 31, 40), [1, 1]);
    assert.equal(stepExtentIn([], 0, 1), null);
    assert.equal(stepExtentIn([[5, 1]], 0, 4), null);
    assert.deepEqual(stepExtentIn([[1, NaN], [2, 3]], 0, 4), [3, 3]);
});

test('stepEnvelope computes time-weighted means per bucket', () => {
    const points = [[0, 0], [5, 10], [10, 10]];
    const out = stepEnvelope(points, 0, 10, 2);
    assert.equal(out.length, 2);
    assert.deepEqual(out[0], { x0: 0, x1: 5, mean: 0, min: 0, max: 0 });
    assert.equal(out[1].mean, 10);

    const mixed = stepEnvelope([[0, 0], [2, 4]], 0, 4, 1);
    assert.equal(mixed.length, 1);
    assert.equal(mixed[0].mean, 2);
    assert.equal(mixed[0].min, 0);
    assert.equal(mixed[0].max, 4);
});

test('stepEnvelope drops buckets with no coverage', () => {
    const out = stepEnvelope([[6, 3]], 0, 10, 5);
    assert.deepEqual(out.map(b => b.x0), [6, 8]);
    assert.ok(out.every(b => b.mean === 3));
});

test('changesIn counts points inside the closed window', () => {
    const points = [[0, 1], [1, 2], [2, 3], [5, 0]];
    assert.equal(changesIn(points, 1, 2), 2);
    assert.equal(changesIn(points, 0, 10), 4);
    assert.equal(changesIn(points, 3, 4), 0);
});
