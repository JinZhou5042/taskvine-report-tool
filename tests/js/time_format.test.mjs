import { test } from 'node:test';
import assert from 'node:assert/strict';
import './d3_global.mjs';

const { durationAxisSpec, formatDuration } =
    await import('../../taskvine_report/vine_report/static/js/modules/time_format.js');

test('formatDuration picks ms, s, and compound units', () => {
    assert.equal(formatDuration(0.25), '250 ms');
    assert.equal(formatDuration(0), '0 ms');
    assert.equal(formatDuration(12.5), '12.5 s');
    assert.equal(formatDuration(-2), '-2 s');
    assert.equal(formatDuration(3725), '1h 2m 5s');
    assert.equal(formatDuration(90000), '1d 1h 0m');
    assert.equal(formatDuration(null), '—');
    assert.equal(formatDuration('nope'), '—');
});

test('durationAxisSpec chooses a unit from the domain span', () => {
    assert.equal(durationAxisSpec([0, 0.5]).label, 'ms');
    assert.equal(durationAxisSpec([0, 60]).label, 's');
    assert.equal(durationAxisSpec([0, 3600]).label, 'min');
    assert.equal(durationAxisSpec([0, 86400]).label, 'h');
    assert.equal(durationAxisSpec([0, 1e6]).label, 'd');
    assert.equal(durationAxisSpec('bad').label, 's');
});

test('durationAxisSpec ticks stay in seconds and format in the chosen unit', () => {
    const spec = durationAxisSpec([0, 600]);
    assert.equal(spec.label, 'min');
    assert.ok(spec.tickValues.length > 1);
    assert.equal(spec.tickValues[0], 0);
    assert.ok(spec.tickValues.every(v => v >= 0 && v <= 600));
    assert.equal(spec.formatter(120), '2 min');
    assert.match(spec.formatterExpression, /min/);
    assert.deepEqual(durationAxisSpec([5, 5]).tickValues, [5]);
});
