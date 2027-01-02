// The axis at the top of a page.  It has the whole run in lanes, with the states of the cores, the tasks that waited and what went wrong, the chosen part as a frame through them, and above it the chosen part
// in words with the buttons and the filter.  It stays in sight and has the same left and right edge as all charts over time.

import {asking} from "./asking.js";
import {choice} from "./choice.js";
import {h, put, s} from "./dom.js";
import {filter} from "./filter.js";
import {clock, count, duration, level, moment, percent, some, zone, stamp, otherStamp, list} from "./format.js";
import {grips} from "./grips.js";
import {onPointer} from "./pointer.js";
import {timeScale, timeTexts, timeTicks} from "./scales.js";
import {change, listen, state} from "./state.js";
import {endsOf, named} from "./style.js";
import {markNow, nowLine} from "./timecard.js";
import * as tooltip from "./tooltip.js";
import {typed} from "./typed.js";
import {whenBack} from "./trouble.js";
import {further, isWhole, length, shown, whole, zoom} from "./window.js";
import {grounds, HEIGHT, lane, LANES, words as sentence} from "../marks/lanes.js";
import {bucketAt, read} from "../marks/timeplot.js";

const TICK = 4, TEXT = 14, NARROW = 680, FINEST = 0.001;          // pixels of the time marks below the lanes, the width of a narrow page, and the shortest window in seconds

// The attempts are those of the workflow, as in the charts, unless the filter names a kind
export const axis = {
  id: "axis",
  ask: {
    states: {metric: "core_states", whole: true, what: "Cores"},
    load: {metric: "load", whole: true, what: "Queued tasks"},
    ended: {metric: "attempts_ended", params: {by: "result"}, where: () => state().where.kind ? {} : {kind: ["workflow"]}, whole: true, what: "Failed attempts"},
    leaves: {metric: "joins_leaves", whole: true, what: "Disconnects"},
  },
};

export function strip(run) {
  const row = controls(run), lanes = plot(run), node = h("div", {class: "strip"}, row.node, lanes.node);
  let stopWaiting = null;            // the cards have a button for it, and here it is asked again without one
  const frame = {node: lanes.node, loading: on => lanes.node.classList.toggle("loading", on), fail: error => { stopWaiting?.(); stopWaiting = error?.status === 0 ? whenBack(() => asked.load()) : null; if (error) lanes.fail(error.message); }};
  const asked = asking({ask: axis.ask, run, frame, early: true}, found => lanes.fill(found));
  return {node, stop: () => { stopWaiting?.(); asked.stop(); row.stop(); lanes.stop(); }};
}

// ---------------------------------------------------------------------------------------------- the words and the buttons

// The two ends of the window as texts
function ends(run, [a, b]) {
  const exact = Math.min(1, (b - a) / 1000), digits = exact < 1 ? Math.min(3, Math.ceil(-Math.log10(exact))) : 0;
  if (!state().clock) return [a ? moment(a, exact) : "0", moment(b, exact)];
  const [start, end] = [clock(run, a, digits), clock(run, b, digits)];
  return [start, end.slice(0, 10) === start.slice(0, 10) ? end.slice(11) : end];
}

const BURST = 1000;              // ms

function controls(about) {
  const {run} = about;
  const words = h("button", {type: "button", class: "window", onclick: () => { words.hidden = true; fields.open(); }});
  const fields = typed(run, back => { words.hidden = false; if (back) words.focus(); });
  const marks = choice("Time marks", {start: "Since the start", clock: "Clock time"}, () => state().clock ? "clock" : "start", name => change({clock: name === "clock"}, "replace"));
  // Several clicks right after each other are one step for the button Back
  let last = -Infinity;
  const how = () => { const before = last; last = performance.now(); return last - before < BURST ? "replace" : "push"; };
  const closer = () => { const [a, b] = shown(); zoom(0.5, (a + b) / 2, how()); };
  const button = (text, title, onclick) => h("button", {type: "button", title, "aria-label": title, onclick}, text);
  const out = button("−", "Zoom out", () => { const [a, b] = shown(); further((a + b) / 2, how()); }), into = button("+", "Zoom in", closer), all = h("button", {type: "button", onclick: () => whole()}, "Whole run");
  const chosen = filter(about);
  const node = h("div", {class: "strip-text"}, words, fields.node, h("div", {class: "zooms"}, marks.node, out, into, all), chosen.node);

  function say() {
    const [a, b] = shown(), [start, end] = ends(run, [a, b]), every = isWhole(), {clock: byClock, lanes} = state(), day = `${clock(run, a)} to ${clock(run, b)}, ${zone(run)}`;
    words.replaceChildren(h("b", {}, every ? `Whole run, ${duration(b)}${lanes ? ", some of the rows" : ""}` : `${start} to ${end}`),
      h("span", {class: "quiet"}, !every ? `${duration(b - a)} of ${duration(length())}${byClock ? `, ${zone(run)}` : ""}` : byClock ? `${start} to ${end}, ${zone(run)}` : ""));
    words.title = `${day}.  Click to type a start and an end`;
    out.disabled = all.disabled = every && !lanes;
    into.disabled = b - a <= FINEST;
    fields.close();
    marks.show();
  }
  say();
  const stop = listen((_, changed) => { if (["from", "to", "clock", "lanes"].some(name => changed.has(name))) say(); });
  return {node, stop: () => { stop(); chosen.stop(); }};
}

// ----------------------------------------------------------------------------------------------------------- the lanes

// What the lanes and the tooltip show, as lines of timeplot.js.  What the run does not have is missing
const STATES = ["success", "recovery", "failed", "cancelled", "unfinished", "waiting", "other", "idle"], QUEUES = ["queued tasks", "queued recovery"];
function linesOf({states, load, ended, leaves}) {
  const cores = read(states), waits = read(load), ends = unplannedOf(read(leaves)), failed = read(ended).get("failed");
  const some = (metric, names, lines) => names.filter(name => lines.get(name)?.high.some(v => v)).map(name => ({...lines.get(name), ...named(metric, name), mark: "stack"}));
  const events = line => line ? [{...line, mark: "bars", colour: "failed"}] : [];
  return {cores: some("core_states", STATES, cores), queue: some("load", QUEUES, waits), failed: events(failed), ends: events(ends), connected: cores.get("connected"), used: cores.get("in use"), ways: ends?.ways ?? [], everyEnd: leaves.left.length > 0};
}

// All ways in which a connection ended that were not planned, as one line with the line of each group of style.json
const WAYS = [["lost", "lost"], ["closed", "closed by the manager"], ["stopped", "ended by the worker"], ["unknown", "reason not known"]];
const together = lines => lines.length ? {...lines[0], value: lines[0].value.map((_, n) => lines.reduce((sum, line) => sum + line.value[n], 0))} : undefined;
function unplannedOf(lines) {
  const ways = WAYS.map(([group, label]) => ({label, line: together(endsOf(group).map(name => lines.get(name)).filter(Boolean))})).filter(way => way.line);
  return ways.length ? {...together(ways.map(way => way.line)), ways} : undefined;
}

function plot({run}) {
  const svg = s("svg", {height: HEIGHT + TICK + TEXT, role: "group"}), picture = s("g", {}), times = s("g", {}), cursor = s("line", {class: "cursor", y1: 0, y2: HEIGHT, visibility: "hidden"}), now = nowLine(HEIGHT);
  const place = h("div", {}, svg), node = h("div", {class: "strip-plot"}, place);
  let x = null, width = 0, lines = null, wrong = null;
  const part = grips(svg, () => x, HEIGHT, run);
  put(svg, times, picture, part.nodes, now, cursor, part.handles);

  function paint() {
    width = place.clientWidth;
    if (width < 50 || !length()) return;
    svg.setAttribute("width", width);
    x = timeScale([0, length()], width);
    const axis = timeTicks(x, run);
    put(times, s("g", {class: "ticks"}, axis.ticks.map(t => s("line", {x1: x(t), x2: x(t), y1: HEIGHT, y2: HEIGHT + TICK}))), timeTexts(axis, x, HEIGHT + TICK + TEXT - 3));
    put(picture, grounds(x, width < NARROW), wrong ? sentence(wrong, "cores", x) : lines ? drawn() : null);
    svg.setAttribute("aria-label", `The whole run, with the time range that all charts show${lines ? `.  ${said()}` : ""}`);
    part.place();
    markNow([{now}], x);
  }

  const drawn = () => [LANES.map(({id}) => lane(id, lines[id], x)), lines.connected?.high.some(v => v) ? null : sentence("no worker was connected", "cores", x)];
  const sum = ([line]) => line ? line.value.reduce((p, q) => p + q, 0) : 0;
  const said = () => { const ways = lines.ways.filter(way => sum([way.line])); return `${some(sum(lines.failed), "failed attempt")} and ${some(sum(lines.ends), "disconnect")}${ways.length ? `, ${list(ways.map(way => `${count(sum([way.line]))} ${way.label}`))}` : ""}`; };

  function pointed(at) {
    cursor.setAttribute("visibility", at && x ? "visible" : "hidden");
    if (!at || !x) return;
    for (const end of ["x1", "x2"]) cursor.setAttribute(end, Math.round(x(at.time)) + 0.5);
    if (at.source !== svg) return;
    const told = lines && !wrong ? numbersAt(run, lines, at.time) : null;
    if (told) tooltip.show({...told, x: at.x, y: at.y, under: svg.getBoundingClientRect().bottom + 6}); else tooltip.hide();
  }

  const size = new ResizeObserver(() => { if (place.clientWidth !== width) paint(); });
  size.observe(place);
  const stops = [part.stop, () => size.disconnect(), onPointer(at => { if (!at) tooltip.hide(); pointed(at); }), listen((_, changed) => {
    if (changed.has("clock")) paint(); else if (changed.has("from") || changed.has("to")) part.place();
    if (changed.has("open") && x) markNow([{now}], x);
  })];
  return {
    node,
    fill(results) { lines = linesOf(results); wrong = null; paint(); },
    fail(message) { wrong = message; paint(); },
    stop: () => stops.forEach(stop => stop())};
}

// The numbers of the bucket at a time, for the tooltip.  The mean alone hides cores that come and go within the bucket
function numbersAt(run, {cores, queue, failed, ways, connected, used, everyEnd}, time) {
  const edges = connected?.edges ?? [], n = bucketAt(edges, time);
  if (n < 0) return null;
  const from = edges[n], to = edges[n + 1], exact = Math.min(1, (to - from) / 5), there = connected.high[n] > 0;
  const amount = line => ({label: line.label, colour: line.colour, mark: line.mark === "dash" ? "dash" : undefined, text: level(line.value[n]), more: line.low[n] === line.high[n] ? "" : `${level(line.low[n])} to ${level(line.high[n])}`, off: !line.high[n]});
  const number = (label, line) => ({label, colour: "failed", text: count(line?.value[n] ?? 0), off: !line?.value[n]});
  const left = ways.filter(way => way.line.value[n]);
  return {
    title: `${stamp(from, exact)} to ${stamp(to, exact)}`, lines: [otherStamp(from)],
    groups: [
      {label: there ? `Cores, ${percent(used.value[n], connected.value[n])} in use` : "No worker was connected", rows: !there ? [] : [...cores.map(amount), amount({...connected, label: "connected", colour: "limit", mark: "dash"})]},
      {label: "Waiting in the queue", rows: queue.map(amount)},
      {label: everyEnd ? "Events, connections are not filtered" : "Events", rows: [number("failed attempts", failed[0]), ...left.map(way => number(`connections ${way.label}`, way.line)), ...(left.length ? [] : [number("disconnects")])]}].filter(group => group.rows.length || !there && group.label.startsWith("No worker"))};
}
