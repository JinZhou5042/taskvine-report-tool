// Bars over a range of values, on a scale of equal steps or of equal ratios.
/* global d3 */

import {s} from "../core/dom.js";
import {margins, valueScale} from "../core/scales.js";
import {count, mark} from "../core/format.js";
import {ink} from "../core/style.js";
import * as tooltip from "../core/tooltip.js";

const MOST = 60;                // pixels, the largest width of a bar
function across(a, b) {
  const space = b - a, width = Math.min(MOST, Math.max(1, space - (space > 3 ? 1 : 0)));
  return {x: a + (space > 3 ? (space - width) / 2 : 0), width};
}

// Good values for the axis, the best ones first.  The others are written where there is still room
export const SECONDS = [[0.01, 0.1, 1, 10, 60, 600, 3600, 36000, 86400, 864000, 8640000], [0.02, 0.05, 0.2, 0.5, 2, 5, 30, 120, 300, 1800, 7200, 18000, 172800, 432000], [0.03, 0.3, 3, 4, 6, 7, 8, 20, 40, 180, 1200, 10800]];

// Values that all lie in one bar are a sentence and no picture
export const same = bars => bars.filter(b => b.count).length === 1;
// n of them, of which all holds the smallest and the largest one.  Without the smallest one, which a value of 0 hides, only the largest is said
export function one(n, text, {min, max}) {
  const [from, to] = [text(min), text(max)];
  return n === 1 ? `The only value is ${to}.` : from === to ? `All ${count(n)} values are ${to}.` : min > 0 ? `All ${count(n)} values are between ${from} and ${to}.` : `All ${count(n)} values are at most ${to}.`;
}

//   bars    [{low, high, count}], in order
//   marks   [{value, text}], lines at some values
//   text    writes a value, and unit is what is counted
//   onpick  opens what a bar stands for, and hint says so at the pointer
//   places  good values for the axis when they are no seconds, the best ones first
export function histogram({bars, marks = [], width, height = 150, log = false, text, unit, colour = "success", label, title, onpick, hint, places: good = SECONDS}) {
  const {left, right} = margins(width), x1 = width - right, first = bars[0].low, last = bars.at(-1).high;
  const x = (log ? d3.scaleLog : d3.scaleLinear)([first, last], [left, x1]), {scale: y, ticks: all} = valueScale(Math.max(...bars.map(b => b.count)), 0, height), ticks = all.filter(Number.isInteger);
  const places = log ? good.flat().filter(t => t >= first && t <= last) : d3.ticks(first, last, Math.min(10, width / 60)).filter(t => Number.isInteger(t) && t > first && t < last);
  // Texts that would touch each other are left out
  const texts = [], used = [];
  for (const t of places) {
    const long = text(t).length * 3.5, half = long + (log ? 12 : 4), at = Math.min(x(t), width - long);           // the last one stays in the picture
    if (used.every(([a, b]) => at + half <= a || at - half >= b)) { texts.push([at, text(t)]); used.push([at - half, at + half]); }
  }
  let level = -1, before = -Infinity;
  const lines = marks.filter(m => m.value >= first && m.value <= last).map(m => {
    const at = Math.round(x(m.value)) + 0.5, long = m.text.length * 6.6 + 10, over = at + long > x1;
    level = (over ? at - long : at) < before ? level + 1 : 0;
    before = Math.max(before, over ? at : at + long);
    return {at, over, level, text: m.text};
  }), above = lines.length ? 15 * (Math.max(...lines.map(l => l.level)) + 1) : 0;                 // the texts stand above the bars
  const svg = s("svg", {width, height: above + height + 24, class: "still", role: "img", "aria-label": label},
    s("g", {transform: `translate(0,${above})`},
    s("g", {class: "grid"}, ticks.map(v => s("line", {x1: left, x2: x1, y1: y(v), y2: y(v), class: v === 0 ? "zero" : null}))),
    s("g", {class: "values"}, ticks.map(v => s("text", {x: left - 8, y: y(v), dy: "0.32em"}, mark(v)))),
    bars.map(b => b.count ? s("rect", {...across(x(b.low), x(b.high)), y: Math.min(y(b.count), y(0) - 1.5), height: Math.max(1.5, y(0) - y(b.count)), fill: ink(colour)}) : null),
    s("g", {class: "times"}, texts.map(([at, words]) => s("text", {x: at, y: height + 16, "text-anchor": "middle"}, words))),
    lines.map(({at, level}) => s("g", {class: "mark"}, s("line", {x1: at, x2: at, y1: 15 * level - above + 2, y2: height})))),
    lines.map(({at, over, level, text}) => s("text", {class: "over", x: at + (over ? -5 : 5), y: 11 + 15 * level, "text-anchor": over ? "end" : "start"}, text)));
  const under = event => { const at = x.invert(event.clientX - svg.getBoundingClientRect().left); return bars.find(b => at >= b.low && at < b.high); };
  svg.addEventListener("pointermove", event => {
    const found = under(event);
    svg.classList.toggle("opens", !!onpick && !!found?.count);
    if (found) tooltip.show({title: title(found), lines: onpick && found.count ? [hint] : [], groups: [{rows: [{label: unit, colour, text: count(found.count)}]}], x: event.clientX, y: event.clientY}); else tooltip.hide();
  });
  svg.addEventListener("pointerleave", tooltip.hide);
  if (onpick) svg.addEventListener("click", event => { const found = under(event); if (found?.count) { tooltip.hide(); onpick(found); } });
  return svg;
}
