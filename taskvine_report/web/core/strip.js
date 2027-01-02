// The axis at the top of a page.  It has Task Execution Details of the whole run in small, the chosen part as a frame through it, and above it the
// chosen part in words with the buttons and the filter.  On the page with the large picture it is only a low track.  It stays in sight and has the same left and right edge as all charts over time.

import {asking} from "./asking.js";
import {choice} from "./choice.js";
import {h, put, s} from "./dom.js";
import {filter} from "./filter.js";
import {clock, count, duration, level, moment, percent, some, zone, stamp, otherStamp, list} from "./format.js";
import {grips} from "./grips.js";
import {onPointer} from "./pointer.js";
import {timeScale, timeTexts, timeTicks} from "./scales.js";
import {change, listen, state} from "./state.js";
import {endsOf, named, onTheme, paint as colourOf} from "./style.js";
import {markNow, nowLine} from "./timecard.js";
import * as tooltip from "./tooltip.js";
import {typed} from "./typed.js";
import {whenBack} from "./trouble.js";
import {further, isWhole, length, shown, whole, zoom} from "./window.js";
import {engineOf} from "../marks/engine.js";
import {bucketAt, read} from "../marks/timeplot.js";

const TICK = 4, TEXT = 14, HIGH = 56, LOW = 14, FINEST = 0.001;          // pixels of the time marks below, and of the small picture and the track, and the shortest window in seconds
const STATES = ["success", "recovery", "failed", "cancelled", "unfinished", "waiting", "other", "idle"];

// The attempts are those of the workflow, as in the charts, unless the filter names a kind
export const axis = {
  id: "axis",
  ask: {
    use: {metric: "core_use", whole: true, what: "Cores in use"},
    ended: {metric: "attempts_ended", params: {by: "result"}, where: () => state().where.kind ? {} : {kind: ["workflow"]}, whole: true, what: "Attempts without success"},
    leaves: {metric: "joins_leaves", whole: true, what: "Unplanned ends of connections"},
  },
};

// low is true beside the large picture
export function strip(run, low) {
  const row = controls(run), lanes = plot(run, low), node = h("div", {class: "strip"}, row.node, lanes.node);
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

function controls(about) {
  const {run} = about;
  const words = h("button", {type: "button", class: "window", onclick: () => { words.hidden = true; fields.open(); }});
  const fields = typed(run, back => { words.hidden = false; if (back) words.focus(); });
  const marks = choice("Time marks", {start: "Since the start", clock: "Clock time"}, () => state().clock ? "clock" : "start", name => change({clock: name === "clock"}, "replace"));
  const closer = () => { const [a, b] = shown(); zoom(0.5, (a + b) / 2); };
  const button = (text, title, onclick) => h("button", {type: "button", title, "aria-label": title, onclick}, text);
  const out = button("−", "Zoom out", () => { const [a, b] = shown(); further((a + b) / 2); }), into = button("+", "Zoom in", closer), all = h("button", {type: "button", onclick: whole}, "Whole run");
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

// ----------------------------------------------------------------------------------------------------------- the picture

// What the tooltip says, as lines of timeplot.js.  A kind of event that the run does not have is missing
function linesOf({use, ended, leaves}) {
  const cores = read(use);
  return {used: cores.get("in use"), connected: cores.get("connected"), others: cores.get("other"), failed: read(ended).get("failed"), ends: unplannedOf(read(leaves)), everyEnd: leaves.left.length > 0};
}

// All ways in which a connection ended that were not planned, as one line with the line of each group of style.json
const WAYS = [["lost", "lost"], ["closed", "closed by the manager"], ["stopped", "ended by the worker"], ["unknown", "reason not known"]];
const together = lines => lines.length ? {...lines[0], value: lines[0].value.map((_, n) => lines.reduce((sum, line) => sum + line.value[n], 0))} : undefined;
function unplannedOf(lines) {
  const ways = WAYS.map(([group, label]) => ({label, line: together(endsOf(group).map(name => lines.get(name)).filter(Boolean))})).filter(way => way.line);
  return ways.length ? {...together(ways.map(way => way.line)), ways} : undefined;
}

let kept = null;              // the last small picture, which the next page shows at once

function plot(about, low) {
  const {run} = about, HEIGHT = low ? LOW : HIGH, canvas = h("canvas", {"aria-hidden": "true"});
  const svg = s("svg", {height: HEIGHT + TICK + TEXT, role: "group"}), ground = s("rect", {class: "ground", height: HEIGHT}), nobody = s("text", {class: "nothing over", y: HEIGHT / 2, dy: "0.33em"}), times = s("g", {}), cursor = s("line", {class: "cursor", y1: 0, y2: HEIGHT, visibility: "hidden"}), now = nowLine(HEIGHT);
  const place = h("div", {}, low ? null : canvas, svg), node = h("div", {class: low ? "strip-plot low" : "strip-plot"}, place);
  let x = null, width = 0, lines = null, wrong = null, ended = false, asking = null;
  const part = grips(svg, () => x, HEIGHT, run);
  put(svg, times, ground, nobody, part.nodes, now, cursor, part.handles);

  function paint() {
    width = place.clientWidth;
    if (width < 50 || !length()) return;
    svg.setAttribute("width", width);
    x = timeScale([0, length()], width);
    const axis = timeTicks(x, run);
    put(times, s("g", {class: "ticks"}, axis.ticks.map(t => s("line", {x1: x(t), x2: x(t), y1: HEIGHT, y2: HEIGHT + TICK}))), timeTexts(axis, x, HEIGHT + TICK + TEXT - 3));
    const [x0, x1] = x.range();
    for (const [k, v] of Object.entries({x: x0, width: x1 - x0})) ground.setAttribute(k, v);
    nobody.setAttribute("x", (x0 + x1) / 2);
    nobody.textContent = wrong ?? (lines && !lines.connected?.high.some(v => v) ? "no worker was connected" : "");
    if (!low) sketch();
    svg.setAttribute("aria-label", `The whole run, with the time range that all charts show${lines ? `.  ${said()}` : ""}`);
    part.place();
    markNow([{now}], x);
  }

  // The picture comes from the worker that paints the large one.  The last one stays until the new one is there
  async function sketch() {
    const [x0, x1] = x.range(), ratio = devicePixelRatio, ask = {where: state().where, width: Math.round((x1 - x0) * ratio), ratio, height: HEIGHT};
    const colours = Object.fromEntries(STATES.map(name => [name, colourOf(named("core_states", name).colour)])), key = JSON.stringify([about.id, about.version, ask, colours]);
    Object.assign(canvas.style, {left: `${x0}px`, width: `${x1 - x0}px`, height: `${HEIGHT}px`});
    const show = () => {
      [canvas.width, canvas.height] = [ask.width, Math.round(HEIGHT * ratio)];
      if (kept.bitmap) canvas.getContext("2d").drawImage(kept.bitmap, 0, 0, canvas.width, canvas.height);
      ground.classList.toggle("drawn", !!kept.bitmap);
    };
    if (kept?.key === key) { asking = null; show(); return; }
    if (!lines || asking === key) return;                // the numbers of the page come first
    asking = key;
    const found = await engineOf(about).ask("sketch", {...ask, colours}).catch(() => null);          // without a picture there is still the axis
    if (ended || asking !== key) { found?.bitmap?.close(); return; }
    asking = null;
    kept?.bitmap?.close();
    kept = found && {key, bitmap: found.bitmap};
    // The next drawing asks again after an error
    if (!kept) { canvas.width = 0; ground.classList.remove("drawn"); return; }
    show();
  }
  const sum = line => line ? line.value.reduce((p, q) => p + q, 0) : 0;
  const said = () => `${some(sum(lines.failed), "attempt")} without success and ${some(sum(lines.ends), "connection")} that ended unplanned${lines.ends ? `, ${list(lines.ends.ways.filter(way => sum(way.line)).map(way => `${count(sum(way.line))} ${way.label}`))}` : ""}`;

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
  const stops = [part.stop, onTheme(() => { if (!low && x) sketch(); }), () => size.disconnect(), onPointer(at => { if (!at) tooltip.hide(); pointed(at); }), listen((_, changed) => {
    if (changed.has("clock") || changed.has("where")) paint(); else if (changed.has("from") || changed.has("to")) part.place();
    if (changed.has("open") && x) markNow([{now}], x);
  })];
  return {
    node,
    fill(results) { lines = linesOf(results); wrong = null; paint(); },
    fail(message) { wrong = message; paint(); },
    stop: () => { ended = true; stops.forEach(stop => stop()); }};
}

// The numbers of the bucket at a time, for the tooltip.  The mean alone hides cores that come and go within the bucket
function numbersAt(run, {used, connected, others, failed, ends, everyEnd}, time) {
  const edges = connected?.edges ?? [], n = bucketAt(edges, time);
  if (n < 0) return null;
  const from = edges[n], to = edges[n + 1], exact = Math.min(1, (to - from) / 5), there = connected.high[n] > 0;
  const cores = (label, line, colour) => ({label, colour, text: level(line.value[n]), more: line.low[n] === line.high[n] ? "" : `${level(line.low[n])} to ${level(line.high[n])}`, off: !line.high[n]});
  const number = (label, line) => ({label, colour: "failed", text: count(line?.value[n] ?? 0), off: !line?.value[n]});
  return {
    title: `${stamp(from, exact)} to ${stamp(to, exact)}`, lines: [otherStamp(from)],
    groups: [
      {label: there ? `Cores, ${percent(used.value[n], connected.value[n])} in use` : "No worker was connected", rows: !there ? [] : [cores("in use", used, named("core_use", "in use").colour), ...(others ? [cores("other attempts", others, "other")] : []), {...cores("connected", connected, "limit"), mark: "dash"}]},
      {label: everyEnd ? "Events, connections are not filtered" : "Events", rows: [number("attempts without success", failed), ...(ends?.ways.filter(way => way.line.value[n]) ?? []).map(way => number(`connections ${way.label}`, way.line)), ...(ends?.value[n] ? [] : [number("unplanned ends of connections", ends)])]}]};
}
