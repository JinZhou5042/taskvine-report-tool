/**
 * Shared chart vocabulary: semantic colors, human labels, and axis specs.
 *
 * Every chart draws its colors, names, and tick labels from here so that one
 * concept (a failure, a retry, a byte count) looks the same in every figure.
 */
import { durationAxisSpec } from './time_format.js';

export const PALETTE = {
    primary: '#2f6f9f',
    secondary: '#7a8a99',
    muted: '#b7c0c8',
    success: '#2f8f5b',
    failure: '#c8453b',
    warning: '#d98b1f',
    recovery: '#8a5cc2',
    transfer: '#2a9d9d',
    ink: '#30353a',
};

/* Categorical colors for unordered groups (failure reasons, workers). */
export const CATEGORICAL = [
    '#2f6f9f', '#d98b1f', '#2f8f5b', '#c8453b', '#8a5cc2',
    '#2a9d9d', '#b5657f', '#7a8a99', '#9a7b3c', '#4c5fa8',
];

/* One meaning per color across every chart: green success, red failure,
   orange waiting, blue executing, teal transfer/retrieval, rose abandoned
   attempts and retries, purple recovery, brown lost workers. */
const SEMANTIC_COLORS = {
    successful: PALETTE.success,
    success: PALETTE.success,
    'ran to completion': PALETTE.success,
    dispatched: PALETTE.primary,
    failed: PALETTE.failure,
    failure: PALETTE.failure,
    undispatched: PALETTE.warning,
    'first attempts': PALETTE.primary,
    queued: PALETTE.warning,
    executing: PALETTE.primary,
    retrieving: PALETTE.transfer,
    queue: PALETTE.warning,
    execution: PALETTE.primary,
    retrieval: PALETTE.transfer,
    'total cores': PALETTE.ink,
    'committed cores': PALETTE.primary,
    'running tasks': '#7a8f2e',
    'scheduler occupancy': PALETTE.primary,
    input: PALETTE.primary,
    output: PALETTE.transfer,
    connected: PALETTE.success,
    'explicit disconnect': PALETTE.secondary,
    'worker failure': PALETTE.failure,
    'transfer errors': '#9a7b3c',
    'idle timeout': PALETTE.muted,
    'fast abort': '#9a7b3c',
    'worker disconnected': '#9a7b3c',
    forsaken: '#b5657f',
    total: PALETTE.primary,
    'data transferred': PALETTE.transfer,
    'data created': PALETTE.success,
    replicated: PALETTE.transfer,
    distinct: PALETTE.success,
    'retries started': '#b5657f',
    'retries': '#b5657f',
};

const LABELS = {
    FORSAKEN: 'Forsaken',
    WORKER_DISCONNECTED: 'Worker disconnected',
    CONNECTED: 'Connected',
    EXPLICIT: 'Explicit disconnect',
    FAILURE: 'Worker failure',
    XFER_ERRORS: 'Transfer errors',
    IDLE_OUT: 'Idle timeout',
    FAST_ABORT: 'Fast abort',
    STATUS_FAILURE: 'Status failure',
    UNKNOWN: 'Unknown',
    MAX_RETRIES: 'Max retries',
    RESOURCE_EXHAUSTION: 'Resource exhaustion',
    MAX_WALL_TIME: 'Max wall time',
    MAX_END_TIME: 'Max end time',
    INPUT_MISSING: 'Input missing',
    OUTPUT_MISSING: 'Output missing',
    STDOUT_MISSING: 'Stdout missing',
    SIGNAL: 'Signal',
    CANCELLED: 'Cancelled',
    LIBRARY_EXIT: 'Library exit',
    SANDBOX_EXHAUSTION: 'Sandbox exhaustion',
    MISSING_LIBRARY: 'Missing library',
    OUTPUT_TRANSFER_ERROR: 'Output transfer error',
};

/** Turn an internal enum such as WORKER_DISCONNECTED into "Worker disconnected". */
export function humanLabel(name) {
    const text = String(name ?? '');
    if (LABELS[text]) return LABELS[text];
    if (/^[A-Z][A-Z0-9_]+$/.test(text)) {
        const words = text.toLowerCase().split('_').filter(Boolean);
        return words.length ? words[0][0].toUpperCase() + words[0].slice(1) + (words.length > 1 ? ' ' + words.slice(1).join(' ') : '') : text;
    }
    return text;
}

/** Color for a named series; falls back to a stable categorical color. */
export function seriesColor(name, index = 0) {
    const key = humanLabel(name).toLowerCase();
    return SEMANTIC_COLORS[key] || CATEGORICAL[index % CATEGORICAL.length];
}

const SI = d3.format('.3~s');

/** Compact count: 1,234 -> 1.23k; never prints milli units for counts. */
export function formatCount(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) return '—';
    const absolute = Math.abs(number);
    if (absolute >= 10000) return SI(number).replace('G', 'B');
    if (absolute >= 100 || Number.isInteger(number)) return d3.format(',.0f')(number);
    if (absolute >= 1) return d3.format('.3~g')(number);
    return d3.format('.2~g')(number);
}

const BYTE_UNITS = [
    { factor: 2 ** 50, label: 'PiB' },
    { factor: 2 ** 40, label: 'TiB' },
    { factor: 2 ** 30, label: 'GiB' },
    { factor: 2 ** 20, label: 'MiB' },
    { factor: 2 ** 10, label: 'KiB' },
    { factor: 1, label: 'B' },
];

function byteUnit(magnitude) {
    return BYTE_UNITS.find(unit => magnitude >= unit.factor) || BYTE_UNITS.at(-1);
}

/** Format bytes with three significant digits in binary units. */
export function formatBytes(value, suffix = '') {
    if (value == null) return '—';
    const number = Number(value);
    if (!Number.isFinite(number)) return '—';
    if (number === 0) return `0 B${suffix}`;
    const unit = byteUnit(Math.abs(number));
    return `${d3.format('.3~g')(number / unit.factor)} ${unit.label}${suffix}`;
}

/** Self-contained tick label for mixed-unit byte axes (log bins); serializable. */
function bytesTick(d) {
    if (Number(d) === 0) return '0';
    const units = [[2 ** 50, 'PiB'], [2 ** 40, 'TiB'], [2 ** 30, 'GiB'], [2 ** 20, 'MiB'], [2 ** 10, 'KiB'], [1, 'B']];
    const [factor, label] = units.find(([f]) => Math.abs(d) >= f) || [1, 'B'];
    return `${d3.format('~g')(d / factor)} ${label}`;
}
export const BYTES_TICK_EXPRESSION = `(${bytesTick.toString()})`;

/** Byte count given in MiB (parser outputs sizes in MB = MiB). */
export function formatBytesFromMB(mb) {
    if (mb == null || !Number.isFinite(Number(mb))) return '—';
    return formatBytes(Number(mb) * 2 ** 20);
}

/** Plain number with thousands separators. */
export function formatNumber(value, digits = 0) {
    if (value == null || !Number.isFinite(Number(value))) return '—';
    return new Intl.NumberFormat('en-US', { maximumFractionDigits: digits }).format(Number(value));
}

/** Fraction 0..1 as a percentage. */
export function formatPercent(value, digits = 1) {
    if (value == null || !Number.isFinite(Number(value))) return '—';
    return `${(Number(value) * 100).toFixed(digits)}%`;
}

/**
 * Byte axis whose ticks are round numbers in a single binary unit
 * (0, 200, 400 GiB) instead of decimal ticks printed in binary units.
 */
export function bytesAxisSpec(domain, tickCount = 5, suffix = '') {
    const [lo, hi] = domain.map(Number);
    const unit = byteUnit(Math.max(Math.abs(lo), Math.abs(hi), 1));
    const ticks = d3.ticks(lo / unit.factor, hi / unit.factor, tickCount).map(value => value * unit.factor);
    const expression = `(d) => (Number(d) === 0 ? "0" : d3.format("~g")(Number(d) / ${unit.factor}) + " ${unit.label}${suffix}")`;
    return { tickValues: ticks, formatterExpression: expression, unit: `${unit.label}${suffix}`, factor: unit.factor };
}

const RATE_PERIODS = [
    { seconds: 1, label: 's' },
    { seconds: 60, label: 'min' },
    { seconds: 3600, label: 'h' },
];

/**
 * Pick the period that keeps a per-second rate readable: a peak of 0.02/s is
 * shown as 1.2/min rather than "20m" (milli) per second.
 */
export function ratePeriod(peakPerSecond) {
    const peak = Math.abs(Number(peakPerSecond) || 0);
    if (peak === 0) return RATE_PERIODS[1];
    return RATE_PERIODS.find(period => peak * period.seconds >= 1) || RATE_PERIODS.at(-1);
}

/** Linear ticks that always include a labelled top edge (nice domain). */
export function niceDomain(domain, tickCount = 5) {
    const scale = d3.scaleLinear().domain(domain).nice(tickCount);
    return scale.domain();
}

/** Time axis (seconds) with h/min/s ticks; reuses the shared duration spec. */
export function timeAxisSpec(domain, tickCount = 6) {
    return durationAxisSpec(domain, tickCount);
}

const LOG_DURATION_TICKS = [
    0.001, 0.01, 0.1, 1, 10, 60, 600, 3600, 36000, 86400, 864000,
];

function compactDuration(seconds) {
    const value = Number(seconds);
    if (value === 0) return '0';
    if (value < 1) return `${d3.format('~g')(value * 1000)} ms`;
    if (value < 60) return `${d3.format('~g')(value)} s`;
    if (value < 3600) return `${d3.format('~g')(value / 60)} min`;
    if (value < 86400) return `${d3.format('~g')(value / 3600)} h`;
    return `${d3.format('~g')(value / 86400)} d`;
}

/** Readable duration with at most two units and three significant digits. */
export function formatDurationShort(seconds) {
    const value = Number(seconds);
    if (!Number.isFinite(value)) return '—';
    const absolute = Math.abs(value);
    const sign = value < 0 ? '-' : '';
    if (absolute < 1) return `${sign}${d3.format('.3~g')(absolute * 1000)} ms`;
    if (absolute < 60) return `${sign}${d3.format('.3~g')(absolute)} s`;
    if (absolute < 3600) {
        const total = Math.round(absolute);
        const minutes = Math.floor(total / 60);
        const rest = total - minutes * 60;
        return minutes >= 60 ? `${sign}1 h` : `${sign}${minutes} min${rest ? ` ${rest} s` : ''}`;
    }
    if (absolute < 86400) {
        const total = Math.round(absolute / 60);
        const hours = Math.floor(total / 60);
        const minutes = total - hours * 60;
        return hours >= 24 ? `${sign}1 d` : `${sign}${hours} h${minutes ? ` ${minutes} min` : ''}`;
    }
    return `${sign}${d3.format('.3~g')(absolute / 86400)} d`;
}

/** Ticks for a symlog duration axis: decades of ms/s/min/h within the domain. */
export function logDurationAxisSpec(domain) {
    const hi = Math.max(Number(domain[1]) || 0, 0.001);
    const ticks = LOG_DURATION_TICKS.filter(value => value <= hi * 1.0001);
    if (ticks.length < 3) ticks.push(hi);
    return {
        tickValues: ticks,
        formatter: compactDuration,
        formatterExpression: `(${compactDuration.toString()})`,
    };
}

export { compactDuration };

/** Very compact duration for large KPI numbers: 8.9 h, 42 min, 13 s. */
export function formatDurationKPI(seconds) {
    const value = Number(seconds);
    if (!Number.isFinite(value)) return '—';
    if (value >= 86400) return `${d3.format('.2~f')(value / 86400)} d`;
    if (value >= 3600) return `${d3.format('.2~f')(value / 3600)} h`;
    if (value >= 60) return `${d3.format('.3~g')(value / 60)} min`;
    return `${d3.format('.3~g')(value)} s`;
}
