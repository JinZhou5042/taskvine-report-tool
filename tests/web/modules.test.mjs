import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createRequire} from "node:module";
import test from "node:test";

const web = "../../taskvine_report/web/";
globalThis.d3 = createRequire(import.meta.url)(`${web}vendor/d3.min.js`);
globalThis.fetch = async url => ({json: async () => JSON.parse(readFileSync(new URL(`../../taskvine_report/${String(url).split("/").at(-1)}`, import.meta.url)))});
const {clock, clockMark, duration, mark, moment, level} = await import(`${web}core/format.js`);
const {change, fromSearch, toSearch} = await import(`${web}core/state.js`);
const {readTime} = await import(`${web}core/readtime.js`);
const {arrange, hit, NOTHING, order, paint, shownAs, STATES} = await import(`${web}marks/timeline.js`);
const {timeScale, timeTicks, valueScale, margins} = await import(`${web}core/scales.js`);
const {opened} = await import(`${web}core/open.js`);
const {filtered} = await import(`${web}core/api.js`);
const {apart, columnsOf} = await import(`${web}marks/graph.js`);
const {bucketAt, cutSigns, draw, farAbove, isShort, pile, reach, read} = await import(`${web}marks/timeplot.js`);

test("the address holds the whole state", () => {
  const state = {run: "分析-1f&2", page: "tasks", from: 0, to: 12.5, lanes: [3.25, 40], where: {category: ["a=b&c", null]}, hide: ["load.running.a", "x.y.z"], rows: "machine", open: "moment-12.5", around: 60, find: {list: "transfers", pick: {error: [null, "x&y"]}, search: "a b", sort: "-bytes"}, other: "ö-2", pick: {"map.order": "lost", machine: "a:b&c"}, card: "times", clock: true};
  assert.deepEqual(fromSearch(toSearch(state)), state);
  assert.equal(toSearch(fromSearch("")), "");
  assert.deepEqual([fromSearch("?rows=toString").rows, fromSearch("?attempt=7").open], ["compact", "attempt-7"]);
  assert.deepEqual([fromSearch("?from=5").from, fromSearch("?to=5").from, fromSearch("?to=5").to], [5, 0, 5]);
  assert.ok(fromSearch("?from=5").to > 1e9);                      // as far as the run goes
  for (const bad of ["?from=9&to=3", "?from=a&to=b", "?where=[", "?where=3", "?where={\"a\":1}", "?from=&to="]) {
    const {from, to, where} = fromSearch(bad);
    assert.deepEqual([from, to, where], [null, null, {}], bad);
  }
});

test("what is open beside the page", () => {
  assert.deepEqual([opened("task-12"), opened("moment-0.25"), opened("moment-1e-3"), opened("attempt-0")], [{kind: "task", number: 12}, {kind: "moment", number: 0.25}, {kind: "moment", number: 0.001}, {kind: "attempt", number: 0}]);
  for (const bad of [null, "", "task", "task-", "task-x", "nothing-3", "toString-1"]) assert.equal(opened(bad), null, bad);
  for (const bad of ["?find=3", "?find={}", "?find={\"list\":\"tasks\",\"pick\":{\"a\":1}}", "?find=["]) assert.equal(fromSearch(bad).find, null, bad);
});

test("a length takes the larger unit only when it reaches it", () => {
  assert.deepEqual([3573, 3599.6, 3600, 59.97, 86399, 86300, 5400].map(duration), ["59 min 33 s", "1 h", "1 h", "1 min", "1 d", "23 h 58 min", "1 h 30 min"]);
});

test("moments that differ look different", () => {
  assert.equal(moment(0), "0 s");
  assert.equal(moment(3600), "1 h");
  assert.equal(moment(3725), "1 h 2 min 5 s");
  assert.equal(moment(90061), "1 d 1 h 1 min 1 s");
  assert.equal(moment(72.25, 0.01), "1 min 12.25 s");
  assert.equal(moment(72.2, 0.01), "1 min 12.2 s");
  assert.equal(moment(59.9999, 0.1), "1 min");
  for (const step of [0.001, 0.02, 0.5, 1, 30, 300]) {
    const all = Array.from({length: 200}, (_, n) => moment(7000 + n * step, step));
    assert.equal(new Set(all).size, all.length, step);
  }
  assert.equal(level(17.04), "17");
});

test("the marks of the time axis are round, have room, and stay inside", () => {
  for (const width of [340, 700, 1366, 1900]) for (const [a, b] of [[0, 0.004], [0, 0.9], [12.3, 14], [0, 40], [3590, 3700], [0, 2041], [4000, 9000], [0, 32138], [0, 5e5], [3e6, 3.2e6], [0, 3e7]]) {
    const x = timeScale([a, b], width), {ticks, text, step} = timeTicks(x), {left, right} = margins(width);
    assert.deepEqual(x.range(), [left, width - right]);
    assert.ok(ticks.length >= 1 && ticks.length <= width / 50, `${width} ${a} ${b} ${ticks.length}`);
    assert.ok(ticks.every(t => t >= a - 1e-9 && t <= b * (1 + 1e-9)));
    for (let n = 1; n < ticks.length; n++) assert.ok(x(ticks[n]) - x(ticks[n - 1]) >= 6.5 * Math.max(text(ticks[n]).length, text(ticks[n - 1]).length), `${width} ${a} ${b} ${step}`);
    assert.equal(new Set(ticks.map(text)).size, ticks.length);
  }
});

// A run that begins in the evening, 2.5 hours before midnight on its clock
const evening = {start_epoch: Date.UTC(2026, 1, 24, 2, 30, 0, 250) / 1000, utc_offset_s: -18000, duration_s: 200000.4};

test("the marks of the time axis are round on the clock too", () => {
  globalThis.location = {pathname: "/"};
  globalThis.history = {replaceState() {}};
  change({clock: true}, "replace");
  try {
    for (const width of [340, 1366]) for (const [a, b] of [[0, 0.004], [12.3, 14], [0, 40], [4000, 9000], [0, 32138], [0, 2e5], [0, 3e7]]) {
      const x = timeScale([a, b], width), {ticks, text, step} = timeTicks(x, evening);
      assert.ok(ticks.length >= 1 && ticks.length <= width / 50, `${width} ${a} ${b} ${ticks.length}`);
      assert.ok(ticks.every(t => t >= a - 1e-6 && t <= b + 1e-6));
      for (let n = 1; n < ticks.length; n++) assert.ok(x(ticks[n]) - x(ticks[n - 1]) >= 6.5 * Math.max(text(ticks[n]).length, text(ticks[n - 1]).length), `${width} ${a} ${b} ${step}`);
      if (step >= 1 && step <= 86400) for (const t of ticks) { const local = evening.start_epoch + evening.utc_offset_s + t; assert.ok(Math.abs(local / step - Math.round(local / step)) * step < 1e-5); }
    }
    const {ticks, text} = timeTicks(timeScale([0, 21600], 700), evening);
    assert.deepEqual(ticks.map(text), ["22:00", "23:00", "Feb 24", "01:00", "02:00", "03:00"]);
  } finally {
    change({clock: false}, "replace");
  }
  assert.deepEqual([clockMark(evening, 9.75, 1), clockMark(evening, 0.1, 0.05), clockMark(evening, 8999.75, 1800)], ["21:30:10", "21:30:00.35", "Feb 24"]);
});

test("an end of the clock before the start is refused, and not taken as the next day", () => {
  const start = readTime("21:40", {run: evening, clock: true}).time;
  assert.match(readTime("21:35", {run: {...evening, duration_s: 7200}, clock: true, from: start, last: true}).wrong, /^The end has to be later than the start\./);
  assert.ok(readTime("21:45", {run: {...evening, duration_s: 7200}, clock: true, from: start, last: true}).time > start);
  // On the second day of a longer run a time after its end is its end
  const long = {...evening, duration_s: 30 * 3600}, later = 27.5 * 3600;
  assert.equal(readTime(clock(long, 31 * 3600).slice(11, 16), {run: long, clock: true, from: later, last: true}).time, long.duration_s);
});

test("a typed moment is understood, or the answer says what does not fit", () => {
  const since = text => readTime(text, {run: evening, clock: false}), by = (text, from = 0) => readTime(text, {run: evening, clock: true, from}), close = (found, t) => assert.ok(Math.abs(found.time - t) < 1e-3, `${JSON.stringify(found)} ${t}`);
  for (const [text, t] of [["1 h 20 min", 4800], ["1h20min", 4800], ["1 h 20", 4800], ["2m5", 125], [" 1 H 20 Min ", 4800], ["1:20:00", 4800], ["4800", 4800], ["4800.5", 4800.5], ["2 d 3 h", 183600], ["90 min", 5400], ["250 ms", 0.25], ["1 min 12.25 s", 72.25], ["0", 0], ["30:00:00", 108000], ["2 days", 172800]]) close(since(text), t);
  close(since("200001"), 200000.4);                               // within the last second
  for (const text of ["", "soon", "20 min 1 h", "1 h 1 h", "-5", "1:99:00", "1:20:00:00", "3 weeks", "13:05:61", "1e3", "toString"]) assert.match(since(text).wrong, /^Write a time such as/, text);
  assert.match(since("1:20").wrong, /hours or minutes/);
  assert.equal(since("3 d").wrong, "The run ended after 2 d 7 h 33 min 20 s.");
  close(by("21:31"), 59.75);
  close(by("21:31:05"), 64.75);
  close(by("21:31:05.5"), 65.25);
  close(by("21:30"), 0);                                          // the minute in which the run began
  close(by("21:30:00"), 0);
  close(by("1:00"), 12599.75);                                    // on the next day
  close(by("21:31", 1000), 86459.75);
  close(by("2026-02-25 21:31"), 172859.75);
  close(by("1 h 20 min"), 4800);
  for (const text of ["24:00", "2026-02-31 10:00", "2026-13-01 10:00", "10:5"]) assert.match(by(text).wrong, /^Write a time of the clock/, text);
  for (const [text, t] of [["22", 1799.75], ["10 pm", 1799.75], ["10:30 PM", 3599.75], ["12:10 am", 9599.75], ["1 a.m.", 12599.75], ["end", evening.duration_s], ["start", 0]]) close(by(text), t);
  for (const text of ["25", "13 pm", "4800", "11.5"]) assert.match(by(text).wrong, /^Write a time of the clock/, text);
  assert.match(by("4800").wrong, /Since the start takes a time such as 1 h 20 min\.$/);
  assert.match(by("11h").wrong, /^Clock time takes a time of the day\./);
  const long = {...evening, duration_s: 55 * 3600}, later = readTime("30h", {run: long, clock: true}).wrong.match(/(\S+ \S+) for 30 h/)[1];
  assert.ok(Math.abs(readTime(later, {run: long, clock: true}).time - 30 * 3600) < 60);           // with its day, since the first time of this name is another one
  for (const text of ["11 am", "12:10 pm", "1:20"]) assert.match(since(text).wrong, /Clock time takes a time of the day\.$/, text);
  close(readTime("7 d", {run: evening, clock: false, last: true}), evening.duration_s);
  close(readTime("2026-03-01 00:00", {run: evening, clock: true, last: true}), evening.duration_s);
  assert.equal(by("2026-02-23 20:00").wrong, "The run began at 2026-02-23 21:30:00.");
  assert.equal(by("2026-02-27 20:00").wrong, `The run ended at ${clock(evening, evening.duration_s)}.`);
});

test("the marks of the values", () => {
  for (const [up, down, height] of [[0, 0, 100], [1, 0, 96], [9, 17, 112], [1200, 0, 168], [0.3, 0, 100], [11, 99, 112], [0, 5, 100], [3e12, 0, 240]]) {
    const {scale, ticks} = valueScale(up, down, height);
    assert.ok(!(up || down) || ticks.length > 1, "a mark beside the 0");
    assert.ok(ticks.includes(0) || ticks.some(t => Object.is(t, -0)), `${up} ${down}`);
    assert.ok(ticks.length >= 2 && ticks.length <= height / 18, `${up} ${down} ${ticks}`);
    assert.ok(ticks.every(t => t <= Math.max(up, up + down ? 0 : 1) && -t <= down + 1e-9));
    assert.ok(scale(up) >= 0 && scale(-down) <= height);
  }
});

const answer = {tables: {main: {data: {start: [0, 10, 0, 10], end: [10, 15, 10, 15], series: ["a", "a", "b", "b"], count: [1, 2, 3, 0]}}}};

test("a table by its lines, piled on both sides of 0", () => {
  const lines = read(answer);
  assert.deepEqual(lines.get("a"), {edges: [0, 10, 15], value: [1, 2], low: undefined, high: undefined});
  const piled = pile([{...lines.get("a"), mark: "bars"}, {...lines.get("b"), mark: "bars"}, {...lines.get("b"), mark: "bars", side: -1}]);
  assert.deepEqual(piled.map(l => [l.base, l.top]), [[[0, 0], [1, 2]], [[1, 2], [4, 2]], [[0, 0], [3, 0]]]);
  assert.deepEqual(reach(piled, [0, 15]), {up: 4, down: 3, cuts: []});
  assert.deepEqual(reach(piled, [10, 15]), {up: 2, down: 0, cuts: []});       // only the buckets of the window count
});

test("a bar can always be seen, and stays inside", () => {
  globalThis.document = {createElementNS: (_, name) => ({name, setAttribute(k, v) { this[k] = v; }, append() {}})};
  const x = d3.scaleLinear([0, 1000], [60, 400]), y = d3.scaleLinear([-10, 1200], [100, 6]);
  // The last bucket is a tenth of a pixel, and one event is much less than a pixel high
  const [long, short] = draw(pile([{mark: "bars", side: -1, colour: "failed", edges: [0, 500, 999.7, 1000], value: [1, 0, 120]}]), x, y);
  assert.deepEqual([long.class, short.class], ["bars", "bars short"]);          // a step that is shorter than the others is paler
  const found = [...(long.d + short.d).matchAll(/M([\d.]+),([\d.]+)H([\d.]+)V([\d.]+)/g)].map(m => m.slice(1).map(Number));
  assert.equal(found.length, 2);                                  // no bar for nothing
  assert.ok(found.every(([x0, top, x1, bottom]) => x1 - x0 >= 2.99 && x0 >= 60 && x1 <= 400 && bottom - top >= 1.49));
  assert.deepEqual([found[1][0], found[1][2]], [397, 400]);
  assert.deepEqual([found[0][0], found[0][2]], [132.5, 156.5]);    // a wide bucket has a bar of 24 pixels in its middle
});

test("one bar that is far higher than all others is cut, and says its number", () => {
  const bars = (value, side = -1) => pile([{mark: "bars", side, colour: "failed", edges: value.map((_, n) => n * 10).concat(value.length * 10), value}]);
  const whole = [0, 100], cut = bars([20, 10, 30, 0, 5, 120]);
  assert.deepEqual(farAbove(cut, whole, -1), {side: -1, n: 5, value: 120, limit: 37.5});
  assert.equal(reach(cut, whole).down, 37.5);
  assert.equal(reach(cut, [0, 50]).down, 30);                                                       // it is not in this window
  for (const value of [[20, 10, 30, 110, 5, 120], [20, 30, 70], [0, 0, 0, 120], [5, 5, 5, 12]]) assert.deepEqual(reach(bars(value), whole), {up: 0, down: Math.max(...value), cuts: []}, String(value));
  // The sign has room beside a line that goes up much higher
  const line = {mark: "line", edges: cut[0].edges, value: [1000, 1000, 1000, 1000, 1000, 1000]};
  assert.deepEqual([reach([...cut, line], whole).up, reach([...cut, line], whole).down], [1000, 120]);
  const made = [];
  globalThis.document = {createElementNS: (_, name) => ({name, setAttribute(k, v) { this[k] = v; }, append(...inside) { made.push(...inside); }})};
  cutSigns(reach(cut, whole).cuts, cut[0], d3.scaleLinear([0, 60], [60, 400]), 100, String);
  assert.ok(made.includes("120, cut here"));
});

test("the lowest and the highest value of each step are drawn, and the axis reaches them", () => {
  globalThis.document = {createElementNS: (_, name) => ({name, setAttribute(k, v) { this[k] = v; }, append() {}})};
  const edges = [0, 10, 20, 25], stack = {mark: "stack", colour: "success", edges, value: [180, 190, 50]}, range = {mark: "range", colour: "success", edges, value: [180, 190, 50], low: [0, 190, 50], high: [512, 190, 50]};
  const piled = pile([stack, range]);
  assert.equal(reach(piled, [0, 25]).up, 512);
  assert.equal(reach(piled, [10, 25]).up, 190);
  const [above] = draw(piled, d3.scaleLinear([0, 25], [0, 250]), d3.scaleLinear([0, 512], [100, 0])).slice(-1);
  const corners = d => [...d.matchAll(/V([\d.]+)/g)].map(m => Math.round(m[1]));
  assert.equal(above.class, "veil");
  assert.deepEqual(corners(above.d), [0, 63, 90, 90, 63, 65]);               // along the highest values and back along the means
  const gap = {mark: "line", band: true, colour: "neutral", edges, value: [5, null, 7], low: [1, null, 6], high: [9, null, 8]};
  assert.equal(draw([gap], d3.scaleLinear([0, 25], [0, 250]), d3.scaleLinear([0, 10], [100, 0]))[0].d.match(/Z/g).length, 2);  // a hole stays a hole
  assert.deepEqual([0, 1, 2].map(n => isShort(edges, n)), [false, false, true]);
});

test("the bucket under the pointer", () => {
  const edges = [0, 10, 20, 25];
  assert.deepEqual([-1, 0, 9.99, 10, 24, 25, 26].map(t => bucketAt(edges, t)), [-1, 0, 0, 1, 2, 2, -1]);
  assert.equal(bucketAt([], 3), -1);
});

test("a chart takes the filters that it has and names the others", () => {
  assert.deepEqual(filtered(["kind", "host"], {host: ["a"], category: ["b"]}), {where: {host: ["a"]}, left: ["category"]});
  assert.deepEqual(filtered(["kind"], {kind: ["workflow", "recovery"]}, {kind: ["workflow"]}), {where: {kind: ["workflow"]}, left: []});
  assert.deepEqual(filtered(["kind"], {kind: ["recovery"]}, {kind: ["workflow"]}).where, {kind: [""]});              // both have to hold, so nothing is left
});

test("what feeds what stands from left to right, also when it goes in a circle", () => {
  const nodes = ["a", "b", "c", "d"].map(id => ({id})), edge = (source, target) => ({source, target});
  assert.deepEqual([...columnsOf(nodes, [edge("a", "b"), edge("b", "c"), edge("a", "c"), edge("c", "c")])], [["a", 0], ["b", 1], ["c", 2], ["d", 0]]);
  const circle = columnsOf(nodes, [edge("a", "b"), edge("b", "a"), edge("b", "c")]);
  assert.equal(circle.size, 4);
  assert.ok([...circle.values()].every(c => c >= 0) && circle.get("c") > circle.get("b"));
  assert.deepEqual(apart([10, 12, 40, 11], 15), [10, 40, 55, 25]);
});

test("a rare state is spread over the timeline as it is in the log, and not where all rows round at once", () => {
  // 120 workers of 4 cores that send a task every 10 ticks, and each of them waits a moment
  const sessions = 120, each = 100, attempts = sessions * each, list = make => Float64Array.from({length: attempts}, (_, n) => make(n % each, Math.floor(n / each)));
  const zero = new Uint8Array(attempts), a = list(k => k * 10), d = list(k => k * 10 + 10), rows = 120;
  const data = {attempts, sessions, session: list((_, s) => s), a, b: a.map(t => t + 0.03), c: d, d, cores: zero.map(() => 4), kind: zero, result: zero, idle_session: [], idle_start: [], idle_end: [], idle_cores: [],
    session_start: new Float64Array(sessions), session_end: new Float64Array(sessions).fill(1000), session_worker: [...Array(sessions).keys()]};
  const about = {level: "worker", how: "join", each: 1, rows, row: Int32Array.from({length: rows}, (_, r) => r), tops: Float64Array.from({length: rows + 1}, (_, r) => 4 * r), weights: new Float64Array(rows).fill(4), inside: [...Array(sessions).keys()]};
  const {pixels, width, height} = paint(data, about, [0, 1000], 1000, 1, shownAs(data, null)), waiting = STATES.indexOf("waiting"), parts = [0, 0, 0, 0];
  pixels.forEach((state, n) => { if (state === waiting) parts[Math.floor((n % width) / 250)]++; });
  const right = 0.003 * width * height;
  assert.ok(Math.abs(parts.reduce((p, q) => p + q) - right) < 0.1 * right, `${parts} of ${right}`);
  assert.ok(parts.every(n => Math.abs(n - right / 4) < 0.25 * right / 4), `${parts} of ${right}`);
});

test("an enlarged part of the timeline has each core and each moment at its place", () => {
  // 40 workers of 4 cores.  Each core runs attempts of 50 ticks one after the other, which succeed or fail in turn, and every third worker leaves at 500
  const sessions = 40, attempts = [];
  for (let s = 0; s < sessions; s++) for (let l = 0; l < 4; l++) for (let k = 0; k < (s % 3 ? 20 : 10); k++) attempts.push({s, l, a: k * 50, d: k * 50 + 50, bad: (s + l + k) % 2});
  const of = make => Float64Array.from(attempts, make), a = of(t => t.a), d = of(t => t.d), ones = of(() => 1), four = new Uint32Array(sessions).fill(4);
  const data = {attempts: attempts.length, sessions, session: of(t => t.s), a, b: a, c: d, d, cores: ones, kind: ones.map(() => 0), result: of(t => t.bad), idle_session: [], idle_start: [], idle_end: [], idle_cores: [],
    pieces: attempts.length, piece: Uint32Array.from(attempts, (_, n) => n), lane: of(t => t.l), part: ones, lanes: four, session_cores: four, session_host: new Uint32Array(sessions), words: {host: ["a"]},
    session_start: new Float64Array(sessions), session_end: Float64Array.from({length: sessions}, (_, s) => s % 3 ? 1000 : 500), session_worker: Uint32Array.from({length: sessions}, (_, s) => s)};
  const states = shownAs(data, null), ranks = order(data, "join"), names = [STATES.indexOf("success"), STATES.indexOf("failed")];
  for (const view of [[10, 50], [33.25, 46.5], [150, 160], [0, 160]]) for (const window of [[0, 1000], [600, 800]]) {
    const rows = arrange(data, ranks, window, null, 600, 1, view), {pixels, width} = paint(data, rows, window, 500, 1, states), scale = 600 / (view[1] - view[0]);
    assert.deepEqual([rows.level, rows.all], ["core", 160]);
    for (let core = Math.ceil(view[0]); core + 1 <= view[1]; core++) for (const t of [625, 675, 725, 775]) {
      const y = Math.floor((core + 0.4 - view[0]) * scale) + rows.skip, x = Math.floor((t - window[0]) / (window[1] - window[0]) * width), s = Math.floor(core / 4);
      assert.equal(pixels[y * width + x], s % 3 ? names[(s + core % 4 + Math.floor(t / 50)) % 2] : NOTHING, `core ${core} at ${t} in ${view}`);
      const found = hit(data, rows, {width, pixels}, window, states, x, y, 0);
      if (s % 3) assert.deepEqual([attempts[found.attempt].s, attempts[found.attempt].l], [s, core % 4]); else assert.equal(found.attempt, null);
    }
  }
  const whole = arrange(data, ranks, [600, 800], null, 600, 1);
  assert.deepEqual(whole.places.slice(0, 5).map(([at]) => at), [4, 5, 6, 7, 8]);           // the first worker is gone by then
});

test("a question that was called off never gets an answer", async () => {
  const {get} = await import(`${web}core/api.js`), before = globalThis.fetch;
  globalThis.fetch = async () => ({ok: true, status: 200, json: async () => ({value: 1})});
  try {
    const early = new AbortController(), late = new AbortController();
    early.abort();
    await assert.rejects(get("/new", early.signal), {name: "AbortError"});
    assert.deepEqual(await get("/kept"), {value: 1});
    await assert.rejects(get("/kept", early.signal), {name: "AbortError"});
    const asked = get("/kept", late.signal);                 // the answer is there, but the page has moved on
    late.abort();
    await assert.rejects(asked, {name: "AbortError"});
  } finally {
    globalThis.fetch = before;
  }
});

test("a mark of an axis has room beside a chart, also for millions", () => {
  assert.deepEqual([0, 5, 1500, 250000, 999999, 1e6, 1.5e6, 2e6, 12345678, 0.25].map(mark), ["0", "5", "1,500", "250,000", "999,999", "1M", "1.5M", "2M", "12.35M", "0.25"]);
  assert.ok([1e6, 2.5e6, 1.25e7, 4e8].every(v => mark(v).length <= 7));
});

test("a moment is written since the start or by the clock, and a sentence of the server too", async () => {
  const {stamp, otherStamp, stamped, timesBy} = await import(`${web}core/format.js`);
  const run = {start_epoch: 1771858141, utc_offset_s: -18000, duration_s: 3600};        // 2026-02-23 09:49:01
  timesBy(run, false);
  assert.equal(stamp(61), "1 min 1 s");
  assert.equal(otherStamp(61), "2026-02-23 09:50:02 UTC-05:00");
  assert.equal(stamped("This was at 1 min 1 s, and 3 came.", {"1 min 1 s": 61}), "This was at 1 min 1 s, and 3 came.");
  timesBy(run, true);
  assert.equal(stamp(61), "09:50:02");
  assert.equal(stamp(61.25, 0.01), "09:50:02.25");
  assert.equal(stamp(null), "unknown");
  assert.equal(otherStamp(61), "1 min 1 s after the start");
  assert.equal(stamped("This was at 1 min 1 s, and 3 came.", {"1 min 1 s": 61}), "This was at 09:50:02, and 3 came.");
  timesBy({...run, duration_s: 86400}, true);
  assert.equal(stamp(61), "Feb 23 09:50:02");
  assert.equal(stamp(86399), "Feb 24 09:49:00");
  timesBy(run, false);
});

test("groups of tasks by how often they were sent hold every task and every attempt", async () => {
  const {triesInGroups} = await import(`${web}views/tasks.js`);
  const few = [{attempts: 0, tasks: 2}, {attempts: 1, tasks: 5}, {attempts: 4, tasks: 1}];
  assert.deepEqual(triesInGroups(few).map(g => [g.from, g.to, g.tasks, g.attempts]), [[0, 0, 2, 0], [1, 1, 5, 5], [4, 4, 1, 4]]);
  const many = [{attempts: 1, tasks: 90}, {attempts: 2, tasks: 8}, {attempts: 11, tasks: 3}, {attempts: 400, tasks: 1}];
  assert.deepEqual(triesInGroups(many).map(g => [g.from, g.to, g.tasks, g.attempts]), [[1, 1, 90, 90], [2, 3, 8, 16], [11, 30, 3, 33], [301, 400, 1, 400]]);
});

test("a page says in one sentence what the run does not have", async () => {
  const {missing} = await import(`${web}views/page.js`), all = {tasks: 1, attempts: 1, workers: 1, transfers: 1, copies: 1}, title = (counts, needs) => missing({counts: {...all, ...counts}}, needs)?.[0] ?? null;
  assert.deepEqual([title({}), title({}, "files"), title({workers: 0}, "tasks"), title({tasks: 0, attempts: 0}, "tasks"), title({tasks: 0, attempts: 0}), title({transfers: 0, copies: 0}, "files"), title({transfers: 0}, "files")],
    [null, null, "No worker connected in this run", "No task was submitted in this run", null, "No file moved in this run", null]);
  assert.match(missing({counts: {...all, workers: 0}})[1], /^1 task was submitted/);
});

test("steps that are too narrow to be seen alone are divided by their time", async () => {
  const {divided, tooNarrow} = await import(`${web}views/laststeps.js`);
  const steps = Array.from({length: 1000}, (_, n) => ({start: n, end: n + 1, what: n % 4 ? "running" : "queue"})), bars = divided(steps, [0, 1000], [100, 700], r => r.what);
  assert.ok(tooNarrow(steps, 600) && !tooNarrow(steps.slice(0, 100), 600));
  const part = kind => bars.filter(b => b.kind === kind).reduce((sum, b) => sum + b.high * b.wide, 0) / 600;
  assert.ok(Math.abs(part("running") - 0.75) < 1e-9 && Math.abs(part("queue") - 0.25) < 1e-9);
  assert.equal(new Set(bars.map(b => b.left)).size, 100);
  for (const b of bars) assert.ok(b.top >= 0 && b.top + b.high <= 1 + 1e-9);
});

test("the card about the length of the run says in plain words what the time passed with", async () => {
  const {spec} = await import(`${web}views/laststeps.js`), table = (rows, names) => ({rows: rows.length, data: Object.fromEntries(names.map((name, n) => [name, rows.map(r => r[n])]))});
  const steps = (tasks, parts, unfinished = 0) => ({steps: {tables: {tasks: table(tasks, ["task", "seconds", "failed", "lost_s"]), whole: table([[unfinished, 100]], ["unfinished", "length"]), parts: table(parts, ["what", "share", "seconds"])}}});
  const many = spec.tell(steps([[7, 2, 0, 0], [8, 2, 0, 0]], [["running", 0.74, 74], ["sent", 0.21, 21], ["waiting", 0.033, 3], ["lost", 0.001, 0.1]]));
  assert.equal(many, "74% of the run passed while a task was running, 21% before a task that was sent began and 3.3% while a task waited in the queue.");
  const long = spec.tell(steps([[7, 60, 2, 30], [8, 2, 0, 0]], [["lost", 1, 100]], 3));
  assert.match(long, /^100% of the run passed in failed attempts\.  The steps of task 7 are 1 min of it, with 2 failed attempts\.  The log has no end of 3 tasks\.$/);
});
