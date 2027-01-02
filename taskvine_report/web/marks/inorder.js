// One dot for each value in the order in which they came, on a scale of equal ratios with its own line for 0.
/* global d3 */

import {nearest, dots} from "./dots.js";
import {s} from "../core/dom.js";
import {count} from "../core/format.js";
import {margins} from "../core/scales.js";
import {ink} from "../core/style.js";
import * as tooltip from "../core/tooltip.js";

const ZERO = 14, LEAST = 18, NEAR = 14;          // pixels of the line for 0, between two marks of the axis, and from the pointer to a dot

//   rows    [{series, place, count, low, p50, high}], where a row of several neighbours has a line from the smallest to the largest of them
//   colours {series: colour}, and a later one is drawn on top of the others
//   size    how many values there are, and text writes one
//   places  good values for the axis, the best ones first
//   tip     (row) => what the tooltip says, and open(row) is for a click
export function inOrder({rows, colours, size, width, height = 150, text, places, label, tip, open}) {
  const {left, right} = margins(width), positive = rows.flatMap(r => [r.low, r.high]).filter(v => v > 0), none = rows.some(r => !(r.low > 0)), [low, high] = positive.length ? positive.reduce(([a, b], v) => [Math.min(a, v), Math.max(b, v)], [Infinity, 0]) : [1, 10];
  const base = height - (none ? ZERO : 0), log = d3.scaleLog([low, Math.max(high, low * 1.5)], [base - 6, 8]), y = v => v > 0 ? log(v) : height - 5, x = d3.scaleLinear([0, Math.max(size - 1, 1)], [left + 4, width - right - 4]);
  const marks = [];
  for (const v of places.flat()) if (v >= low && v <= high && marks.every(m => Math.abs(log(m) - log(v)) >= LEAST)) marks.push(v);
  const at = r => [x(r.place + (r.count - 1) / 2), y(r.p50)], points = rows.map(at), names = Object.keys(colours);
  const line = (v, to) => s("line", {x1: left, x2: width - right, y1: to, y2: to, class: v === 0 ? "zero" : null}), words = (v, to) => s("text", {x: left - 8, y: to, dy: "0.32em"}, v === 0 ? "0" : text(v));
  const svg = s("svg", {width, height: height + 24, class: "still", role: "img", "aria-label": label},
    s("g", {class: "grid"}, marks.map(v => line(v, log(v))), none ? line(0, height - 5) : null),
    s("g", {class: "values"}, marks.map(v => words(v, log(v))), none ? words(0, height - 5) : null),
    names.map(name => s("path", {d: rows.filter(r => r.series === name && r.high > r.low).map(r => `M${at(r)[0].toFixed(1)},${y(r.low).toFixed(1)}V${y(r.high).toFixed(1)}`).join(""), stroke: ink(colours[name]), "stroke-width": 1, "stroke-opacity": 0.45, fill: "none"})),
    dots(names.map(name => ({colour: colours[name], places: points.filter((_, n) => rows[n].series === name)})), rows.length > 1000 ? 3 : 5),
    s("g", {class: "times"}, x.ticks(Math.max(2, Math.min(8, width / 90))).filter(t => Number.isInteger(t) && t < size).map(t => s("text", {x: x(t), y: height + 16, "text-anchor": "middle"}, count(t + 1)))));
  const under = event => { const box = svg.getBoundingClientRect(), n = nearest(points, event.clientX - box.left, event.clientY - box.top, NEAR); return n < 0 ? null : rows[n]; };
  svg.addEventListener("pointermove", event => { const row = under(event); svg.classList.toggle("opens", Boolean(row)); if (row) tooltip.show({...tip(row), x: event.clientX, y: event.clientY}); else tooltip.hide(); });
  svg.addEventListener("pointerleave", tooltip.hide);
  svg.addEventListener("click", event => { const row = under(event); if (row) { tooltip.hide(); open(row); } });
  return svg;
}
