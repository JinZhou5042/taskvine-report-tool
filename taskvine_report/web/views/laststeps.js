// What the length of the run was made of, which is one chain of steps from the start to the end, on the time axis of the page.

import {rowsOf} from "../core/api.js";
import {asking} from "../core/asking.js";
import {card, notesOf} from "../core/card.js";
import {h, put, s} from "../core/dom.js";
import {inLog} from "../core/evidence.js";
import {brief, count, duration, id, list, percent, some, stamp, upper} from "../core/format.js";
import {domain} from "../core/names.js";
import {link, show} from "../core/open.js";
import {onPointer, pointAgain, pointsAt} from "../core/pointer.js";
import {printing} from "../core/print.js";
import {timeScale, timeTexts, timeTicks} from "../core/scales.js";
import {listen} from "../core/state.js";
import {ink, named} from "../core/style.js";
import {AXIS, markNow, nowLine} from "../core/timecard.js";
import * as tooltip from "../core/tooltip.js";
import {follow, isWhole, keyed, openMoment, shown} from "../core/window.js";
import {names} from "../marks/small.js";
import {grid} from "../marks/table.js";
import {LOG, machine, words} from "./words.js";

const HEIGHT = 44, LONG = 0.05, MOST = 12;              // a long step takes this part of the run, as in the terminal
const step = r => named("last_steps", r.what), during = r => r.state === null ? "" : `, ${named("wait_states", r.state).label}`;
const says = r => `${step(r).label}${during(r)}`;

// Steps that are narrower than a pixel would mix their colours.  Then each bar of some pixels is divided among the kinds of steps by the
// time that they have in it, and the result is [{left, wide, top, high, kind}] with parts of the height
const BAR = 6;
export const tooNarrow = (steps, pixels) => steps.length > pixels / 3;
export function divided(steps, [a, b], [x0, x1], kindOf) {
  const n = Math.max(1, Math.round((x1 - x0) / BAR)), each = (b - a) / n, bars = Array.from({length: n}, () => new Map());
  for (const r of steps) for (let k = Math.max(0, Math.floor((r.start - a) / each)); k < n && a + k * each < r.end; k++) {
    const inside = Math.min(r.end, a + (k + 1) * each) - Math.max(r.start, a + k * each);
    if (inside > 0) bars[k].set(kindOf(r), (bars[k].get(kindOf(r)) ?? 0) + inside / each);
  }
  const wide = (x1 - x0) / n, order = [...new Set(steps.map(kindOf))];
  return bars.flatMap((bar, k) => { let top = 0; return order.filter(kind => bar.has(kind)).map(kind => { const high = bar.get(kind); top += high; return {left: x0 + k * wide, wide, top: top - high, high, kind}; }); });
}

// What the time of each kind of step passed with, for the sentence of the card
const SPENT = {lost: "in attempts without success", cancelled: "in attempts with no result taken", running: "while a task was running", waiting: "while a task waited in the queue", sent: "before a task that was sent began",
  retrieving: "while a finished task waited for the manager", "not submitted yet": "before the next task was submitted", "after the last task": "after the last end of a task that had been sent", "no task ended": "without the end of a task"};

export const spec = {
  id: "last-steps", title: "What the length of the run was made of", question: "Which step came before which one, from the last end of a task back to the start of the run?", whole: "Whole run, with the time range in the picture", ask: {steps: {metric: "last_steps"}},
  about: ["The steps are one chain from the start to the end of the run.  It goes back from the last end of a task that had been sent.  Tasks that ended in the queue are not in it.  Before an attempt stands the attempt of the same task before it.  Before a first attempt stands the attempt that made the input whose copy came last, and without such an input the task that ended last before this one was submitted.", "The order is that of the lines in the log.  No line names the chain, and it does not say that a step had to wait for the one before it."],
  tell: ({steps}) => {
    const [first] = rowsOf(steps.tables.tasks), [{unfinished, length}] = rowsOf(steps.tables.whole);
    if (!first) return "No task ended in this log.";
    const made = rowsOf(steps.tables.parts).filter(p => p.share >= 0.01).slice(0, 3).map((p, n) => `${percent(p.share)} ${n ? "" : `of ${isWhole() ? "the run" : "this time range"} passed `}${SPENT[p.what]}`);
    const longest = first.seconds < LONG * length ? null : `The steps of task ${id(first.task)} are ${duration(first.seconds)} of it${first.failed ? `, with ${some(first.failed, "attempt")} without success` : ""}.`;
    return [made.length ? `${upper(list(made))}.` : null, longest, unfinished ? `The log has no end of ${some(unfinished, "task")}.` : null].filter(Boolean).join("  ");
  },
  parts: ({steps}) => rowsOf(steps.tables.parts).map(p => ({...step(p), mark: "bars", text: `${duration(p.seconds)}, ${percent(p.share, 1)}`})),
  long: ({steps}) => { const [{length}] = rowsOf(steps.tables.whole), all = rowsOf(steps.tables.main).filter(r => r.seconds >= LONG * length); return all.length <= MOST ? all : []; },
};

export function lastSteps(run) {
  const frame = card({...spec, metrics: ["last_steps"], onAgain: () => asked.load()});
  let results = null, end = null, width = 0, x = null, svg = null, cursor = null, now = null, tallest = 0;
  const columns = [{name: "Began", left: true, by: "start", cell: r => link("moment", r.start, stamp(r.start, run.run.duration_s < 100 ? 0.01 : 1))}, {name: "Took", by: "seconds", cell: r => duration(r.seconds)}, {name: "Step", left: true, by: "what", cell: r => [h("i", {class: `swatch ${step(r).hatched ? "hatched" : ""}`, style: {"--ink": ink(step(r).colour)}}), " ", says(r)]},
    {name: "Task", left: true, by: "task", cell: r => r.task === null ? "" : link("task", r.task)}, {name: "Attempt", by: "try", cell: r => r.try === null ? "" : count(r.try)}, {name: "Category", left: true, by: "category", cell: r => r.category === null ? "" : words(r.category, 16)}, {name: "Worker", left: true, by: "worker", cell: r => r.worker === null ? "" : [link("worker", r.worker), h("span", {class: "quiet"}, ", ", machine(r.host, 34, end))]},
    {name: LOG, left: true, cell: r => r.line === null ? "" : inLog(run, [{label: r.what === "lost" ? "end" : "sent", line: r.line}])}];

  // The legend keeps its height when a shorter time range has fewer entries, so that the cards below stay where they are
  const keepHeight = head => { tallest = Math.max(tallest, head.offsetHeight); head.style.minHeight = `${tallest}px`; };

  function paint() {
    const before = width;
    width = frame.node.firstElementChild.clientWidth;
    if (width !== before) tallest = 0;
    if (!results || width < 50) return;
    const all = rowsOf(results.steps.tables.main), window = shown(), longest = spec.long(results);
    x = timeScale(window, width);
    frame.tell(spec.tell(results));
    frame.note(notesOf(results), results);
    if (!rowsOf(results.steps.tables.tasks).length) { cursor = now = null; put(frame.plot); return; }
    const [x0, x1] = x.range(), axis = timeTicks(x, run.run), layer = s("g", {}), at = t => Math.max(x0, Math.min(x1, x(t)));
    cursor = s("line", {class: "cursor", y1: 0, y2: HEIGHT, visibility: "hidden"});
    now = nowLine(HEIGHT);
    const seen = all.filter(r => r.end > window[0] && r.start < window[1]), under = svg && pointsAt(svg);
    svg = s("svg", {width, height: HEIGHT + AXIS, class: "time", tabindex: 0, "data-key": "plot steps", role: "img", "aria-label": `The steps, ${spec.parts(results).map(p => `${p.label} ${p.text}`).join(", ")}`, "aria-roledescription": "chart, the table has the same steps"},
      s("pattern", {id: "steps-hatch", width: 5, height: 5, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)"}, s("rect", {width: 2, height: 5, class: "hatch"})),
      s("rect", {class: "ground", x: x0, width: x1 - x0, height: HEIGHT}),
      tooNarrow(seen, x1 - x0) ? divided(seen, window, [x0, x1], r => r.what).map(({left, wide, top, high, kind}) => { const {colour, hatched} = step({what: kind}); return [ink(colour), hatched && "url(#steps-hatch)"].filter(Boolean).map(fill => s("rect", {x: left, y: top * HEIGHT, width: wide - 1, height: high * HEIGHT, fill})); }) : seen.map(r => {
        const {colour, hatched} = step(r), l = at(r.start), wide = at(r.end) - l, text = r.task === null ? "" : `task ${id(r.task)}`;
        return s("g", {class: "step"}, s("rect", {x: l, y: 0, width: Math.max(1, wide - (wide > 4 ? 1 : 0)), height: HEIGHT, fill: ink(colour)}), hatched ? s("rect", {x: l, y: 0, width: Math.max(1, wide - 1), height: HEIGHT, fill: "url(#steps-hatch)"}) : null,
          wide > text.length * 7.5 + 14 && text ? s("text", {class: "on", style: {"--ink": ink(colour), "--on": ink(`on-${colour}`)}, x: l + wide / 2, y: HEIGHT / 2, dy: "0.32em", "text-anchor": "middle"}, text) : null);
      }), layer, now, cursor,
      timeTexts(axis, x, HEIGHT + 16));
    follow(svg, layer, () => x, () => HEIGHT, ({time}) => { const r = find(time); return r?.task != null ? () => show("task", r.task) : () => openMoment(time); });
    svg.addEventListener("keydown", event => keyed(event, (window[0] + window[1]) / 2));
    put(frame.plot, h("figure", {}, h("figcaption", {}, h("h3", {}, tooNarrow(seen, x1 - x0) ? "The steps, by their part of the time in each bar" : "The steps"), names(spec.parts(results))), svg),
      grid({title: `All ${some(all.length, "step")}${longest.length ? `, ${count(longest.length)} of them took at least ${percent(LONG)} of the run` : ""}`, sort: "steps.sort", first: "-seconds", rows: all, columns}));
    keepHeight(svg.previousElementSibling);
    markNow([{now}], x);
    if (under) pointAgain(svg, x);
  }

  const find = t => rowsOf(results.steps.tables.main).find(r => r.start <= t && r.end >= t && r.end > r.start);
  const asked = asking({ask: spec.ask, run, frame}, found => { results = found; end = domain(rowsOf(found.steps.tables.main).map(r => r.host).filter(Boolean)); paint(); });
  const size = new ResizeObserver(() => { const now = frame.node.firstElementChild.clientWidth; if (now && now !== width) paint(); });
  size.observe(frame.node);
  const stops = [asked.stop, () => size.disconnect(), listen((_, changed) => {
    if (changed.has("open") && now) markNow([{now}], x);
    if (changed.has("clock") || asked.near() && (changed.has("from") || changed.has("to"))) paint();
  }), onPointer(at => {
    if (!cursor) return;
    const [a, b] = x.domain(), inside = at && at.time >= a && at.time <= b, place = inside ? Math.round(x(at.time)) + 0.5 : 0;
    for (const [k, v] of Object.entries({x1: place, x2: place, visibility: inside ? "visible" : "hidden"})) cursor.setAttribute(k, v);
    if (at?.source !== svg) return;
    const r = find(at.time);
    if (!r) { tooltip.hide(); return; }
    tooltip.show({x: at.x, y: at.y, title: `${duration(r.seconds)} ${says(r)}`, colour: step(r).colour, lines: [`from ${stamp(r.start)} to ${stamp(r.end)}`], groups: r.task === null ? [] : [{rows: [
      {label: "Task", text: `${id(r.task)}${r.try === null ? "" : `, attempt ${count(r.try)}`}`}, ...(r.category ? [{label: "Category", text: brief(r.category, 34)}] : []), ...(r.host ? [{label: "Machine", text: r.host}] : [])]}]});
  })];
  stops.push(printing(paint));
  return {node: frame.node, stop: () => stops.forEach(stop => stop())};
}
