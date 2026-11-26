import { test } from 'node:test';
import assert from 'node:assert/strict';
import './d3_global.mjs';

const kit = await import('../../taskvine_report/vine_report/static/js/modules/chart_kit.js');
const evaluate = expression => (0, eval)(expression);

test('bytesAxisSpec ticks in one binary unit and labels zero as "0"', () => {
    const spec = kit.bytesAxisSpec([0, 500 * 2 ** 30]);
    assert.equal(spec.unit, 'GiB');
    assert.equal(spec.factor, 2 ** 30);
    assert.equal(spec.tickValues[0], 0);
    assert.ok(spec.tickValues.every(v => (v / 2 ** 30) % 100 === 0));
    const format = evaluate(spec.formatterExpression);
    assert.equal(format(0), '0');
    assert.equal(format(200 * 2 ** 30), '200 GiB');
    assert.equal(evaluate(kit.bytesAxisSpec([0, 4096], 5, '/s').formatterExpression)(2048), '2 KiB/s');
    assert.equal(kit.bytesAxisSpec([0, 0]).unit, 'B');
});

test('BYTES_TICK_EXPRESSION is self-contained and maps zero to "0"', () => {
    const tick = evaluate(kit.BYTES_TICK_EXPRESSION);
    assert.equal(tick(0), '0');
    assert.equal(tick(1536), '1.5 KiB');
    assert.equal(tick(2 ** 40), '1 TiB');
});

test('logDurationAxisSpec never emits a 0 tick and stays inside the domain', () => {
    for (const hi of [0, 0.5, 30, 4000, 1e6]) {
        const spec = kit.logDurationAxisSpec([0, hi]);
        assert.ok(!spec.tickValues.includes(0), `0 tick for hi=${hi}`);
        assert.ok(spec.tickValues.length >= 2, `too few ticks for hi=${hi}`);
        assert.ok(spec.tickValues.every(v => v > 0 && v <= Math.max(hi, 0.001) * 1.0001));
    }
    const spec = kit.logDurationAxisSpec([0, 4000]);
    assert.equal(spec.formatter(60), '1 min');
    assert.equal(evaluate(spec.formatterExpression)(3600), '1 h');
    assert.equal(spec.formatter(0.01), '10 ms');
});

test('humanLabel turns enums into readable labels and leaves other text alone', () => {
    assert.equal(kit.humanLabel('WORKER_DISCONNECTED'), 'Worker disconnected');
    assert.equal(kit.humanLabel('XFER_ERRORS'), 'Transfer errors');
    assert.equal(kit.humanLabel('SOME_NEW_REASON'), 'Some new reason');
    assert.equal(kit.humanLabel('already readable'), 'already readable');
    assert.equal(kit.humanLabel(null), '');
    assert.equal(kit.humanLabel(42), '42');
});

test('seriesColor keeps one color per meaning and falls back to categorical', () => {
    const { PALETTE, CATEGORICAL } = kit;
    assert.equal(kit.seriesColor('successful'), PALETTE.success);
    assert.equal(kit.seriesColor('Failed'), PALETTE.failure);
    assert.equal(kit.seriesColor('FAILURE'), PALETTE.failure);
    assert.equal(kit.seriesColor('Recovery'), CATEGORICAL[0]);
    assert.equal(kit.seriesColor('retrieving'), PALETTE.transfer);
    assert.equal(kit.seriesColor('queued'), PALETTE.warning);
    assert.equal(kit.seriesColor('worker-17', 3), CATEGORICAL[3]);
    assert.equal(kit.seriesColor('worker-17', CATEGORICAL.length + 1), CATEGORICAL[1]);
});

test('number, percent, and byte formatters handle missing values', () => {
    assert.equal(kit.formatNumber(1234567), '1,234,567');
    assert.equal(kit.formatNumber(null), '—');
    assert.equal(kit.formatPercent(0.1234), '12.3%');
    assert.equal(kit.formatPercent(undefined), '—');
    assert.equal(kit.formatBytes(0), '0 B');
    assert.equal(kit.formatBytes(1536), '1.5 KiB');
    assert.equal(kit.formatBytes('x'), '—');
    assert.equal(kit.formatBytesFromMB(1024), '1 GiB');
    assert.equal(kit.formatBytesFromMB(null), '—');
});
