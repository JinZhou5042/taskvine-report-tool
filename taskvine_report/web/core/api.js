// All questions to the server.  The same question is asked once, also when two charts need the answer, and a question that
// nobody waits for any more is stopped.

const KEPT = 80;                // answers that stay in the memory of the page
const known = new Map();        // address -> {promise, controller, users, done}

export class Problem extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function ask(path, signal) {
  let answer;
  try {
    answer = await fetch(`/api/v2${path}`, {signal});
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Problem(0, "gone", "Is vine_report still running?");
  }
  const value = await answer.json().catch(() => null);
  if (!answer.ok || value === null) throw new Problem(answer.status, value?.error?.code || "http", value?.error?.message || `The server answered with ${answer.status}`);
  return answer.status === 202 ? {...value, waiting: true} : value;
}

// An answer that never changes.  The signal says that this caller no longer waits, and then it never gets the answer, also when it is
// there already.  Else the numbers of the last filter could come after the ones of the new filter.
export function get(path, signal) {
  if (signal?.aborted) return Promise.reject(new DOMException("no longer needed", "AbortError"));
  let entry = known.get(path);
  if (entry) {
    known.delete(path);
  } else {
    const controller = new AbortController();
    entry = {controller, users: 0, done: false, promise: ask(path, controller.signal)};
    entry.promise.then(() => { entry.done = true; }, () => { if (known.get(path) === entry) known.delete(path); });
  }
  known.set(path, entry);
  for (const [old, {done}] of known) {
    if (known.size <= KEPT) break;
    if (done) known.delete(old);
  }
  if (entry.done || !signal) {
    entry.users++;
    return signal ? entry.promise.then(value => { signal.throwIfAborted(); return value; }) : entry.promise;
  }
  entry.users++;
  return new Promise((resolve, reject) => {
    signal.addEventListener("abort", () => {
      reject(new DOMException("no longer needed", "AbortError"));
      if (!--entry.users && !entry.done) {
        if (known.get(path) === entry) known.delete(path);
        entry.controller.abort();
      }
    }, {once: true});
    entry.promise.then(resolve, reject);
  });
}

export const runs = () => ask("/runs");
// The same, and the server begins to read the small logs that it has not read yet
export const runsRead = () => ask("/runs?read=small");
export const about = () => get("/metrics");

// A run, as soon as its log is read.  waiting is called with the seconds and the bytes while the server is reading.
export async function open(id, waiting, signal) {
  for (let pause = 150; ; pause = Math.min(1000, pause * 1.5)) {
    const run = await ask(`/runs/${encodeURIComponent(id)}`, signal);
    if (!run.waiting) return run;
    waiting(run);
    await new Promise(done => setTimeout(done, pause));
    signal?.throwIfAborted();
  }
}

// The address of a metric.  Filters that this metric does not have are left out, and the card says so.
export function address(run, name, {window, params = {}, where = {}} = {}) {
  const q = new URLSearchParams({v: run.version});
  if (window) { q.set("from", window[0]); q.set("to", window[1]); }
  if (Object.keys(where).length) q.set("where", JSON.stringify(where));
  for (const [key, value] of Object.entries(params)) q.set(key, value);
  return `/runs/${run.id}/metrics/${name}?${q}`;
}

// The filter of a question, made of what the reader has chosen and of what the chart always asks for.  Names that the
// metric does not have come back as left, so that the chart can say it.
export function filtered(filters, chosen, own = {}) {
  const where = {...own}, left = [];
  for (const [name, values] of Object.entries(chosen)) {
    if (!filters.includes(name)) left.push(name);
    // Both have to hold.  A word that nothing has leaves nothing
    else if (own[name]) { const both = own[name].filter(v => values.includes(v)); where[name] = both.length ? both : [""]; }
    else where[name] = values;
  }
  return {where, left};
}

export const table = (run, name, query = {}, signal) => get(`/runs/${run.id}/tables/${name}?${new URLSearchParams({v: run.version, ...query})}`, signal);
// The rows of a table, which comes by column
export const rowsOf = ({data, rows}) => Array.from({length: rows}, (_, n) => Object.fromEntries(Object.entries(data).map(([name, values]) => [name, values[n]])));
export const insights = (run, signal) => get(`/runs/${run.id}/insights?v=${run.version}`, signal);
// The first and the last line of the log between two seconds, null when its clock leaps
export const linesBetween = (run, from, to, signal) => get(`/runs/${run.id}/lines_between?${new URLSearchParams({v: run.version, from, to})}`, signal);
export const lines = (run, first, last, signal) => get(`/runs/${run.id}/lines?${new URLSearchParams({v: run.version, first, last})}`, signal);
