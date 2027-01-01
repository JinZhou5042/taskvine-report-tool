// The timeline of all attempts, which is the main chart.  Narrow rows on top of it say how the cores were used, when
// attempts failed, and when workers came and left, as soon as somebody switches them on.  The rows of the workers are painted by marks/timeline_worker.js beside the page.

import {rowsOf} from "../core/api.js";
import {busy, whileLoading} from "../core/card.js";
import {choice} from "../core/choice.js";
import {h, put, s} from "../core/dom.js";
import {brief, count, duration, id, level, percent, some, stamp} from "../core/format.js";
import {opened, show} from "../core/open.js";
import {point, pointAgain, pointsAt} from "../core/pointer.js";
import {change, listen, pick as choose, picked as chosenOf, ROWS, state} from "../core/state.js";
import {buttons} from "../core/more.js";
import {called} from "../core/names.js";
import {isHidden, legend} from "../core/legend.js";
import {named, onTheme, paint as colourOf} from "../core/style.js";
import {AXIS, nowLine} from "../core/timecard.js";
import * as tooltip from "../core/tooltip.js";
import {fail} from "../core/trouble.js";
import {follow, here, keyed, openMoment, shown} from "../core/window.js";
import {atOnePlace} from "./attempt.js";
import {groupOf, REASONS} from "../marks/timeline.js";
import {againFailed, bothKinds, FAILED, IN_USE, leavesOf, total, lowHigh} from "./parts.js";

const STATES = ["success", "recovery", "failed", "cancelled", "unfinished", "waiting", "other", "idle"];
const share = name => ({states}) => { const {data} = states.tables.time, n = data.state.indexOf(name); return percent(n < 0 ? 0 : data.share[n]); };

const COLOURS = {state: "By result", reason: "By reason"}, SMALL = {off: "off", on: "on"};
const byReason = () => chosenOf("timeline.colours", COLOURS) === "reason", withSmall = () => chosenOf("timeline.small", SMALL) === "on";

// How many attempts there are for each reason with a colour, those of recovery tasks apart
const SEEN = 12;                // pixels, the least size of the frame around the open attempt, which can be much smaller itself
export function reasonsOf({reasons, reasons_again: again}) {
  const many = result => { const out = {}; for (const {series, count: n} of rowsOf(result.tables.totals)) if (!["success", "recovery"].includes(series)) out[groupOf(series)] = (out[groupOf(series)] ?? 0) + n; return out; };
  const [all, more] = [many(reasons), many(again)];
  return REASONS.filter(name => all[name] || more[name]).map(name => ({series: name, ...named("core_states", name), mark: "stack", text: `${count(all[name] ?? 0)}${more[name] ? ` and ${count(more[name])} of recovery` : ""}`}));
}

const small = [
    {id: "cores", label: "Cores", height: 56, nothing: "no worker was connected", lines: [
      ...STATES.map(series => ({ask: "states", series, mark: "stack", optional: ["recovery", "cancelled", "unfinished", "other"].includes(series), number: share(series)})),
      lowHigh("states", "in use", IN_USE),
      {ask: "states", series: "connected", mark: "line", dash: true, number: ({states: {tables: {whole: {data}}}}) => `mean ${level(data.mean[data.series.indexOf("connected")])}`},
    ]},
    {id: "failed", label: "Attempts without success", perBucket: true, height: 40, nothing: "no attempt ended without success", lines: [
      {ask: "ended", series: "failed", mark: "bars", side: -1, number: total("ended", "failed")}, againFailed]},
    {id: "workers", label: "Workers", perBucket: true, height: 56, nothing: "no worker connected or left", lines: ({leaves}) => [
      {ask: "leaves", series: "joined", mark: "bars", number: total("leaves", "joined")},
      ...leavesOf(leaves),
    ]},
];

export const timeline = {
  id: "timeline",
  title: "Task Execution Details",
  choices: {rows: ROWS, "timeline.colours": COLOURS, "timeline.small": SMALL},
  question: "What did every core do at each moment, and which attempts ended without success?",
  ask: {states: {metric: "core_states"}, ...bothKinds("result"), leaves: {metric: "joins_leaves", what: "The numbers of workers"},
    reasons: {metric: "attempts_ended", params: {by: "reason"}, where: {kind: ["workflow"]}}, reasons_again: {metric: "attempts_ended", params: {by: "reason"}, where: {kind: ["recovery"]}}},
  about: ["A row is as high as its cores, and these are sorted by what they do.  An empty place is no worker.  In the compact order the next worker takes the place of one that left.  With fewer workers, such as one machine in the filter, every core has a row."],
  leads: [["attempts", FAILED, "attempts without success", true]],
  small, redraw: "pick",
  rows: () => withSmall() ? small : [],
  part: attempts,
};

// ------------------------------------------------------------------------------------------- the worker with the data

let engine = null;              // stays when the page changes, so the bytes are asked for once for each run

function engineOf(run) {
  const address = `/api/v2/runs/${run.id}/timeline?v=${run.version}`;
  if (engine?.address === address) return engine;
  engine?.drop();
  const worker = new Worker(new URL("../marks/timeline_worker.js", import.meta.url), {type: "module"}), waiting = new Map();
  let last = 0;
  const ask = (op, message = {}) => new Promise((resolve, reject) => { waiting.set(++last, {resolve, reject}); worker.postMessage({id: last, op, ...message}); });
  worker.onmessage = ({data: {id, value, error}}) => {
    const {resolve, reject} = waiting.get(id);
    waiting.delete(id);
    if (error) reject(Object.assign(new Error(error.message), error)); else resolve(value);
  };
  worker.onerror = event => { for (const {reject} of waiting.values()) reject(new Error(event.message || "The timeline cannot be painted in this browser")); waiting.clear(); };
  // A question that is still open has to end too, else the page would wait for it forever
  const drop = () => { worker.terminate(); for (const {reject} of waiting.values()) reject(new Error("Another run was opened")); waiting.clear(); };
  engine = {address, worker, ask, drop};
  ask("open", {address}).catch(() => { if (engine?.address === address) engine = null; });              // the first picture says what is wrong
  return engine;
}

// ------------------------------------------------------------------------------------------------------- the picture

export function attempts(run, chart) {
  const canvas = h("canvas", {}), layer = s("g", {}), axes = s("g", {}), side = s("text", {"text-anchor": "middle"}), chosen = s("rect", {class: "chosen", visibility: "hidden"}), marked = s("rect", {class: "marked", visibility: "hidden"}), cursor = s("line", {class: "cursor", y1: 0, visibility: "hidden"}), now = nowLine(0);
  const svg = s("svg", {class: "time", tabindex: 0, "data-key": "plot timeline", role: "img", "aria-roledescription": "chart, arrow keys move the pointer, enter opens an attempt"}, axes, side, chosen, marked, now, layer, cursor);
  const says = h("p", {class: "quiet"}), wrong = h("div", {class: "wrong", hidden: true});
  const order = choice("Rows by", ROWS, () => state().rows, name => change({rows: name}, "replace"));
  const colours = h("span", {}), more = h("button", {type: "button", onclick: () => choose("timeline.small", withSmall() ? null : "on")}, "Small charts"), names = h("div", {});
  const layers = h("div", {class: "layers"}, canvas, svg), node = h("figure", {class: "timeline"}, h("figcaption", {}, order.node, colours, more), says, names, wrong, layers);
  let x = null, axis = null, height = 0, rows = null, drawn = null, flying = false, again = false, asking = false, at = null, ended = false, byWorker = false;

  // As high as the screen below the axis at the top allows
  const tall = () => Math.max(300, Math.round(innerHeight - layers.getBoundingClientRect().top - scrollY - AXIS - 40));

  // The picture that is there, moved to the window that is chosen now, until the right one comes
  function stretch() {
    const [x0, x1] = x.range(), wide = x1 - x0, ratio = devicePixelRatio;
    const size = [Math.round(wide * ratio), Math.round(height * ratio)];
    if (canvas.width !== size[0] || canvas.height !== size[1]) { [canvas.width, canvas.height] = size; }
    Object.assign(canvas.style, {left: `${x0}px`, width: `${wide}px`, height: `${height}px`});
    const context = canvas.getContext("2d");
    context.clearRect(0, 0, ...size);
    if (!drawn) return;
    const l = (x(drawn.window[0]) - x0) * ratio, r = (x(drawn.window[1]) - x0) * ratio;
    context.imageSmoothingEnabled = false;
    if (Math.abs(l) < 0.01 && Math.abs(r - size[0]) < 0.01 && drawn.bitmap.width === size[0]) context.drawImage(drawn.bitmap, 0, 0);
    else context.drawImage(drawn.bitmap, l, 0, r - l, size[1]);
  }

  function frame() {
    const [x0, x1] = x.range(), width = x1 + 16, places = [];
    svg.setAttribute("width", width);
    svg.setAttribute("height", height + AXIS);
    for (const line of [cursor, now]) line.setAttribute("y2", height);
    if (rows?.rows) {
      const {tops, starts, cores} = rows, room = x0 > 50;
      byWorker = false;
      // The numbers of the workers when each of them has room, else how many cores there are
      if (starts.length && starts.every(([row, n, worker]) => worker !== null && tops[row + n] - tops[row] >= 14)) { byWorker = true; starts.forEach(([row, n, worker]) => { places.push([tops[row], (tops[row] + tops[row + n]) / 2, room ? `worker ${worker}` : id(worker)]); }); }
      else for (const n of d3.ticks(0, cores, Math.max(2, height / 70))) if (n && Number.isInteger(n)) places.push([null, Math.min(height * n / cores, height - 4), count(n)]);      // the lowest one stays above the times
    }
    axes.replaceChildren(
      s("g", {class: "grid"}, s("line", {class: "zero", x1: x0, x2: x1, y1: height, y2: height}), places.flatMap(([top]) => top ? [s("line", {x1: x0 - 6, x2: x1, y1: top - 0.5, y2: top - 0.5})] : [])),
      s("g", {class: "values"}, places.map(([, y, text]) => s("text", {x: x0 - 8, y, dy: "0.32em"}, text))),
      s("g", {class: "times"}, axis.ticks.map(t => s("text", {x: x(t), y: height + 16, "text-anchor": x(t) - x0 < 20 ? "start" : x1 - x(t) < 30 ? "end" : "middle"}, axis.text(t)))));
    layers.hidden = !!rows && !rows.rows;               // a sentence is enough, without axes
    order.show();
    put(colours, buttons("Colour", "timeline.colours", COLOURS));
    more.setAttribute("aria-pressed", String(withSmall()));
  }

  // The names of the colours with their numbers.  With the small charts on, the first of them has the states
  function key(results) {
    const reasons = byReason(), of = results.states.tables.time.data.state;
    const states = STATES.filter(name => !(reasons && name === "failed") && of.includes(name) && (!["recovery", "cancelled", "unfinished", "other"].includes(name) || share(name)(results) !== "0%")).map(name => ({series: name, ...named("core_states", name), mark: "stack", text: share(name)(results)}));
    const lines = [...(reasons ? reasonsOf(results) : []), ...(withSmall() ? [] : states)].map(line => ({...line, off: isHidden(`${chart}.cores.${line.series}`)}));
    put(names, lines.length ? legend(lines, `${chart}.cores`) : null);
  }

  // What a row is now
  function say() {
    const {level: kind, each, rows: n} = rows, what = kind === "core" ? "a core" : each > 1 ? `${count(each)} ${kind}s` : `a ${kind}`;
    says.hidden = n > 0;
    says.textContent = !n ? `No worker was connected ${here()}.` : `One row is ${what}, ${some(n, "row")}.${byWorker ? "" : "  The numbers count cores."}`;
    // What the numbers on the left and the rows are, along the axis.  The names of workers need no words
    side.textContent = byWorker || !n || height < 60 ? "" : height < 200 ? "Cores" : kind === "core" ? "Cores, one in each row" : `Cores, each row is ${what}`;
    side.setAttribute("transform", `translate(11,${height / 2}) rotate(-90)`);
    svg.setAttribute("aria-label", `${says.textContent}  The numbers stand in the table and in the names above`);
  }

  async function request() {
    if (!x || ended) return;                    // the first drawing asks
    if (flying) { again = true; return; }
    flying = true;
    busy(1);
    const loaded = whileLoading(() => node.classList.add("waiting"), () => { says.hidden = false; says.textContent = "Loading the attempts"; });
    try {
      do {
        again = false;
        const window = shown(), [x0, x1] = x.range(), hidden = name => isHidden(`${chart}.cores.${name}`);
        const reasons = byReason(), look = (name, word = name) => [name, hidden(word) ? name === "idle" ? null : colourOf("other") : colourOf(named("core_states", word).colour)];
        const inks = {...Object.fromEntries([...STATES, ...REASONS].map(name => look(name, reasons && name === "failed" ? "worker lost" : name))), border: colourOf("limit")};
        const found = await engineOf(run).ask("paint", {window, rows: state().rows, where: state().where, width: Math.round((x1 - x0) * devicePixelRatio), ratio: devicePixelRatio, height: tall(), colours: inks, reasons});
        if (ended) return;
        if (again) continue;
        rows = found.rows;
        height = rows.rows ? rows.tops.at(-1) : 96;
        drawn?.bitmap.close();
        drawn = found.bitmap && {bitmap: found.bitmap, window};
        fail(wrong, null);
        frame();
        stretch();
        say();
        mark();
        if (pointsAt(svg)) pointAgain(svg, x);
      } while (again);
    } catch (error) {
      if (ended) return;
      if (error.code === "changed") dispatchEvent(new CustomEvent("changed"));
      else { says.hidden = true; fail(wrong, error, request); }
    } finally {
      loaded();
      node.classList.remove("waiting");
      flying = false;
      busy(-1);
    }
  }

  const conceal = rect => { rect.setAttribute("visibility", "hidden"); for (const k of ["x", "y", "width", "height"]) rect.removeAttribute(k); };

  // A line around an attempt, which has at least the size least
  function outline(rect, found, row, least = 3) {
    const [x0, x1] = x.range(), l = Math.max(x0, x(found.sent)), r = Math.min(x1, x(found.ended));
    if (row < 0 || r < x0 || l > x1) { conceal(rect); return; }
    const top = rows.tops[row], high = rows.tops[row + 1] - top, width = Math.max(least, r - l), height = Math.max(least === 3 ? 0 : least, high);
    for (const [k, v] of Object.entries({x: (width > r - l && least > 3 ? (l + r - width) / 2 : l) - 1, y: top + (high - height) / 2 - 1, width: width + 2, height: height + 2, visibility: "visible"})) rect.setAttribute(k, v);
  }

  // The line around the attempt that is open beside the page
  async function mark() {
    const now = () => { const one = opened(); return one?.kind === "attempt" ? one.number : null; }, n = now();
    const found = n === null ? null : await engineOf(run).ask("attempt", {attempt: n}).catch(() => null);
    if (n !== now() || ended) return;
    if (found && rows) outline(chosen, found, found.row, SEEN); else conceal(chosen);
  }

  // ---------------------------------------------------------------------------------------------------- pointing

  const look = place => {
    const box = svg.getBoundingClientRect(), [x0] = x.range();
    return engineOf(run).ask("hit", {x: (place.x - box.left - x0) * devicePixelRatio, y: (place.y - box.top) * devicePixelRatio, near: 6 * devicePixelRatio});
  };

  async function pointed(where) {
    at = where;
    if (!at) { marked.setAttribute("visibility", "hidden"); return; }
    if (asking || !drawn) return;
    let found;
    asking = true;
    try {
      let asked;
      do { asked = at; found = await look(asked); } while (at && at !== asked);
    } catch { return; /* the picture says what is wrong */ } finally { asking = false; }
    if (!at || ended) return;
    if (!found) { tooltip.hide(); marked.setAttribute("visibility", "hidden"); return; }
    tooltip.show({...told(found), x: at.x, y: at.y});
    if (found.attempt) outline(marked, found.attempt, found.row); else marked.setAttribute("visibility", "hidden");
  }

  function told({attempt: a, at: now, time, others: near, more, busy: used, cores, workers, worker, host}) {
    const exact = (shown()[1] - shown()[0]) / 2000, place = workers ? [{label: "Machine", text: host}, {label: "Worker", text: workers > 1 ? `${some(workers, "worker")} in this row` : id(worker)}] : [];
    const load = cores ? [{label: "Busy here", text: `${level(used)} of ${some(cores, "core")}`}] : [];
    if (!a) return {title: cores ? "Idle" : "No worker", colour: cores ? "idle" : null, lines: [`at ${stamp(time, exact)}`], groups: [{rows: [...(workers > 1 ? place.slice(1) : place), ...load]}]};
    const long = a.end - a.sent, title = {
      success: `Succeeded, ran ${duration(a.stopped - a.began)}`, recovery: `Recovery that succeeded, ran ${duration(a.stopped - a.began)}`,
      failed: `${a.kind === "recovery" ? "Recovery, " : ""}${a.result === "cancelled" ? "No result taken" : "Without success"} after ${duration(long)}${a.reason ? `, ${called("reason", a.reason)}` : ""}`, unfinished: `Had no end after ${duration(long)}`}[a.state];
    const part = now !== "waiting" ? null : time >= a.finished ? `finished, waited ${duration(a.end - a.finished)} for the manager` : `sent, began after ${duration(a.began - a.sent)}`;
    return {title, colour: named("core_states", now === "other" ? "other" : a.state === "failed" && byReason() ? groupOf(a.reason) : a.state).colour, lines: part ? [part] : [], groups: [{rows: [
      {label: "Task", text: `${id(a.task)}, attempt ${count(a.try)} of ${count(a.tries)}`}, {label: "Category", text: brief(a.category, 34)}, {label: "Machine", text: a.host}, {label: "Worker", text: id(a.worker)},
      {label: "Sent", text: `at ${stamp(a.sent, exact)}`}, ...(more ? [...load, {label: "Also here", text: some(more, "other attempt")}] : [])]}]};
  }

  // A click on an attempt opens it, and a click on an empty place opens the moment
  function pick(place) {
    if (!drawn) return null;
    const there = look(place).catch(() => null);
    return async () => {
      const found = await there;
      if (ended) return;
      if (!found?.attempt) { openMoment(place.time); return; }
      atOnePlace([found.attempt.attempt, ...found.others]);
      show("attempt", found.attempt.attempt);
    };
  }
  svg.addEventListener("keydown", event => {
    if (!x) return;
    const [a, b] = shown(), box = svg.getBoundingClientRect(), [x0, x1] = x.range(), now = at || {x: box.left + (x0 + x1) / 2, y: box.top + 1, time: (a + b) / 2};
    if (keyed(event, now.time)) return;
    if (event.key === "Enter") { event.preventDefault(); if (at) pick(now)?.(); return; }
    const [dx, dy] = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key] || [];
    if (dx === undefined) return;
    event.preventDefault();
    const px = Math.max(x0, Math.min(x1 - 1, now.x - box.left + dx * 8)), py = Math.max(1, Math.min(height - 1, now.y - box.top + dy * Math.max(3, height / (rows?.rows || 1))));
    point({time: x.invert(px), x: box.left + px, y: box.top + py, source: svg});
  });

  follow(svg, layer, () => x, () => height, pick);
  const stops = [onTheme(request), listen((_, changed) => {
    if (changed.has("open")) mark();
    if (changed.has("rows") || changed.has("where")) request();
  })];
  return {
    node, svg, cursor, now, pointed,
    paint(scale, ticks, results) {
      key(results);
      x = scale;
      axis = ticks;
      height ||= tall();
      frame();
      stretch();
      request();
    },
    stop() { ended = true; drawn?.bitmap.close(); drawn = null; stops.forEach(stop => stop()); }};
}
