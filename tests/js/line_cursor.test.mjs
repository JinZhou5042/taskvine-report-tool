import { test } from 'node:test';
import assert from 'node:assert/strict';
import './d3_global.mjs';

const { normalizeLinePoints, sampleLineAtX, sortCursorValues, formatCursorValue } =
    await import('../../taskvine_report/vine_report/static/js/modules/line_cursor.js');

test('normalizeLinePoints drops non-finite points and sorts by x', () => {
    assert.deepEqual(
        normalizeLinePoints([[3, 1], ['2', '4'], ['x', 1], [1], [NaN, 2], [1, 0]]),
        [[1, 0], [2, 4], [3, 1]],
    );
    assert.deepEqual(normalizeLinePoints(null), []);
});

test('sampleLineAtX interpolates linearly and by step', () => {
    const points = [[10, 100], [0, 0]];
    assert.deepEqual(sampleLineAtX(points, 5), [5, 50]);
    assert.deepEqual(sampleLineAtX(points, 5, 'step'), [5, 0]);
    assert.deepEqual(sampleLineAtX(points, 10), [10, 100]);
    assert.equal(sampleLineAtX(points, -1), null);
    assert.equal(sampleLineAtX(points, 11), null);
    assert.equal(sampleLineAtX([], 0), null);
});

test('sortCursorValues puts active values first, then larger magnitude, then index', () => {
    const sorted = sortCursorValues([
        { index: 0, y: 0 },
        { index: 1, y: 2 },
        { index: 2, y: -5 },
        { index: 3, y: 2 },
        { index: 4, y: 1e-13 },
    ]);
    assert.deepEqual(sorted.map(v => v.index), [2, 1, 3, 4, 0]);
});

test('sortCursorValues does not mutate its input', () => {
    const input = [{ index: 0, y: 0 }, { index: 1, y: 1 }];
    sortCursorValues(input);
    assert.deepEqual(input.map(v => v.index), [0, 1]);
});

test('formatCursorValue uses durations for seconds and survives throwing formatters', () => {
    assert.equal(formatCursorValue(1.5, 'seconds'), '1.5 s');
    assert.equal(formatCursorValue(7, 'count', v => `${v} tasks`), '7 tasks');
    assert.equal(formatCursorValue(7, 'count', () => { throw new Error('x'); }), '7');
});

test('sampleSortedLineAtX samples pre-sorted points without normalizing', async () => {
    const { sampleSortedLineAtX } = await import('../../taskvine_report/vine_report/static/js/modules/line_cursor.js');
    const points = [[0, 0], [4, 8]];
    assert.deepEqual(sampleSortedLineAtX(points, 1), [1, 2]);
    assert.deepEqual(sampleSortedLineAtX(points, 1, 'step'), [1, 0]);
    assert.equal(sampleSortedLineAtX(points, 5), null);
});
