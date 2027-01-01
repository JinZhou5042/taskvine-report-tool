// How numbers are written.  This says the same as words.py and summary.py, so a page and the terminal show the same text.
// A test compares the two.  Change both together.

// Python rounds a number that stands exactly in the middle to the even side, and a browser rounds it up.
export function even(x) {
  const down = Math.floor(x), rest = x - down;
  return rest === 0.5 ? down + (down % 2 ? 1 : 0) : Math.round(x);
}

function fixed(x, digits) {
  if (!digits) return String(even(x));
  const quarter = x * 4;                        // with one digit only x.25 and x.75 stand exactly in the middle
  return Number.isInteger(quarter) && quarter % 2 ? (even(x * 10) / 10).toFixed(1) : x.toFixed(digits);
}

export const count = n => n == null ? "unknown" : String(even(n)).replace(/\B(?=(\d{3})+$)/g, ",");

// A mark of an axis has little room, so millions are short
export const mark = v => Math.abs(v) >= 1e6 ? `${Number((v / 1e6).toPrecision(4))}M` : Number.isInteger(v) ? count(v) : String(Number(v.toPrecision(3)));

// The number of a task, a worker or a file is a name, so it is written as in the log and in the terminal
export const id = n => n == null ? "unknown" : String(n);

export function percent(part, whole = 1) {
  const value = whole ? 100 * part / whole : 0;
  const rest = Math.min(value, 100 - value);
  // Two digits of what is there or missing, so that 1 in 64,000 and 1 in 2,400 differ
  if (rest < 1e-9) return value < 50 ? "0%" : "100%";                            // what is left of adding up fractions
  if (rest < 0.0001) return value < 50 ? "less than 0.0001%" : "more than 99.9999%";
  if (rest > 0 && rest < 0.1) return `${value.toFixed(Math.min(12, 1 - Math.floor(Math.log10(rest)))).replace(/\.?0+$/, "")}%`;
  return value < 10 || value > 99 ? `${fixed(value, 1)}%`.replace(".0%", "%") : `${fixed(value, 0)}%`;
}

const UNITS = [["d", 86400], ["h", 3600], ["min", 60], ["s", 1]];

// How many of something in each second, with two digits when it is less than 10
export const perSecond = n => `${n >= 10 ? count(n) : n >= 1e-4 || !n ? Number(n.toPrecision(2)) : "less than 0.0001"} per second`;

export function duration(seconds) {
  if (seconds == null) return "unknown";
  if (seconds < 0.01) return seconds > 0 ? "less than 10 ms" : "0 s";
  if (seconds * 1000 < 999.5) return `${fixed(seconds * 1000, 0)} ms`;       // what is written as 1000 ms is a second, and the same for the longer units
  if (Number(fixed(seconds, 1)) < 60) return `${fixed(seconds, 1)} s`.replace(".0 s", " s");
  seconds = even(seconds);
  const n = UNITS.findIndex(([, size]) => seconds >= size), [name, size] = UNITS[n], [small, part] = UNITS[n + 1];
  const total = even(seconds / part) * part, [larger, limit] = UNITS[n - 1] ?? [];
  if (total === limit) return `1 ${larger}`;                                  // 23 h 59 min 40 s is a day and not 24 h
  const whole = Math.floor(total / size), rest = total % size;
  return `${count(whole)} ${name}` + (rest ? ` ${rest / part} ${small}` : "");
}

export function size(n) {
  if (n == null) return "unknown";
  for (const unit of ["B", "KiB", "MiB", "GiB", "TiB"]) {
    if (n < 1023.5 || unit === "TiB") return `${fixed(n, unit === "B" || n >= 99.95 ? 0 : 1)} ${unit}`;     // what is written as 1024 is 1 of the next unit
    n /= 1024;
  }
}

// Core seconds in a unit that people know
export const coreTime = seconds => seconds == null ? "unknown" : seconds < 3599.5 ? `${level(seconds)} core s` : `${level(seconds / 3600)} core h`;

// A long name of the log, for a place with little room.  It is cut in the middle, since many names differ only at their end.  The whole name
// stands in the title of the element, see cutName in names.js
export const brief = (name, most = 28) => name == null ? "unknown" : name.length > most ? `${name.slice(0, most - 1 - behind(most))}…${name.slice(-behind(most))}` : name;
const behind = most => Math.max(1, Math.floor(most / 3));

export const times = ratio => `${fixed(ratio, 1)}×`;

// How often, and a part of things that may be none or all of them, as a sentence begins with it
export const often = n => n === 1 ? "once" : n === 2 ? "twice" : `${count(n)} times`;
export const partOf = (n, all, one, many = `${one}s`) => n < all ? `${n ? count(n) : "None"} of ${some(all, one, many)}` : all === 1 ? `The only ${one}` : `All ${some(all, one, many)}`;
// A limit as text.  Within less than 10 ms reads badly
export const within = text => `within ${text.replace("less than ", "")}`;
export const lessThan = text => `less than ${text.replace("less than ", "")}`;
// A time that was measured is never nothing, only shorter than one step of the clock of the log
export const took = seconds => seconds === 0 ? "less than 10 ms" : duration(seconds);
export const list = parts => parts.length < 2 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
export const upper = text => text[0].toUpperCase() + text.slice(1);

export const some = (n, one, many = `${one}s`) => `${count(n)} ${n === 1 ? one : many}`;

// A mean of things that are whole, for example 3.3 workers
export function level(n) {
  if (n == null) return "unknown";
  if (n > 0 && n < 0.05) return "less than 0.1";
  return n >= 100 || Number.isInteger(n) ? count(n) : fixed(n, 1).replace(/\.0$/, "");
}

// A moment of the run, exact enough for steps of the given length.  Two moments that differ never look the same.
export function moment(t, step = 1) {
  if (t == null) return "unknown";
  const digits = step >= 1 ? 0 : Math.min(6, Math.ceil(-Math.log10(step) - 1e-9));
  let rest = Number(t.toFixed(digits));
  const out = [];
  for (const [name, size] of UNITS) {
    if (name === "s") {
      const text = rest.toFixed(digits);
      if (Number(text) || !out.length) out.push(`${digits ? text.replace(/\.?0+$/, "") : text} s`);
    } else if (rest >= size) {
      out.push(`${count(Math.floor(rest / size))} ${name}`);
      rest -= Math.floor(rest / size) * size;
    }
  }
  return out.join(" ");
}

// The clock of the machine that wrote the log
export function clock(run, t, digits = 0) {
  const at = new Date(Math.floor((run.start_epoch + t + (run.utc_offset_s || 0)) * 1000 + 1e-3)).toISOString();
  return `${at.slice(0, 10)} ${at.slice(11, digits ? 20 + digits : 19)}`;
}

// How the pages say a moment, which is since the start or by the clock, as it was chosen beside the axis.  main.js calls timesBy for each
// run and after each choice, so no view has to know which one it is.  A length of time is never written by the clock
let told = null, byClock = false;
export function timesBy(run, clock) { told = run; byClock = clock; }

// The clock has its day only in a run that goes over midnight
function timeOfDay(t, step) {
  const digits = step >= 1 ? 0 : Math.min(3, Math.ceil(-Math.log10(step) - 1e-9)), [day, time] = clock(told, t, digits).split(" ");
  return clock(told, 0).slice(0, 10) === clock(told, told.duration_s).slice(0, 10) ? time : `${new Date(`${day}T00:00:00Z`).toLocaleString("en-US", {month: "short", day: "numeric", timeZone: "UTC"})} ${time}`;
}
export const stamp = (t, step = 1) => t == null ? "unknown" : byClock ? timeOfDay(t, step) : moment(t, step);
// The other one of the two, for the line below
export const otherStamp = (t, step = 1) => byClock ? `${moment(t, step)} after the start` : `${clock(told, t, step >= 1 ? 0 : 3)} ${zone(told)}`;
// A sentence of the server, which has its moments as the time since the start.  moments are {text: seconds}
export const stamped = (text, moments) => byClock ? Object.entries(moments).reduce((all, [words, t]) => all.replaceAll(`at ${words}`, `at ${stamp(t)}`), text) : text;

// The same clock beside an axis whose marks have the given distance.  Midnight is written as its day
export function clockMark(run, t, step) {
  const digits = step >= 1 ? 0 : Math.min(6, Math.ceil(-Math.log10(step) - 1e-9)), local = Number((run.start_epoch + (run.utc_offset_s || 0) + t).toFixed(digits));
  const at = new Date(Math.floor(local) * 1000);
  if (local % 86400 === 0) return `${at.toLocaleString("en-US", {month: "short", timeZone: "UTC"})} ${at.getUTCDate()}`;
  return at.toISOString().slice(11, step < 60 ? 19 : 16) + (digits ? (local % 1).toFixed(digits).slice(1) : "");
}

export function zone(run) {
  if (run.utc_offset_s == null) return "time zone not known";
  const minutes = even(run.utc_offset_s / 60), two = n => String(n).padStart(2, "0");
  return `UTC${minutes < 0 ? "-" : "+"}${two(Math.floor(Math.abs(minutes) / 60))}:${two(Math.abs(minutes) % 60)}`;
}
