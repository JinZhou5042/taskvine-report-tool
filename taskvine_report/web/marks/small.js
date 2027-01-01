// A small plot over time that has its own axis, for one worker, one file, or one of two runs.

import {h, s} from "../core/dom.js";
import {level, mark, stamp, otherStamp} from "../core/format.js";
import {timeScale, timeTexts, timeTicks, wholeScale} from "../core/scales.js";
import {ink} from "../core/style.js";
import * as tooltip from "../core/tooltip.js";
import {bucketAt, draw, pile, reach} from "./timeplot.js";

//   lines    as in timeplot.js, each with a label
//   window   the first and the last second, and clicked is called with the second of a click
export function small({run, lines, window, width, height = 96, label, clicked}) {
  const x = timeScale(window, width), axis = timeTicks(x, run), [x0, x1] = x.range(), piled = pile(lines), {up} = reach(piled, window), {scale: y, ticks: whole} = wholeScale(up, 0, height);
  const cursor = s("line", {class: "cursor", y1: 0, y2: height, visibility: "hidden"}), edges = lines[0]?.edges || [];
  const svg = s("svg", {width, height: height + 24, class: clicked ? "time" : "still", role: "img", "aria-label": label},
    s("g", {class: "grid"}, whole.map(v => s("line", {x1: x0, x2: x1, y1: y(v), y2: y(v), class: v === 0 ? "zero" : null})), axis.ticks.map(t => s("line", {x1: x(t), x2: x(t), y1: 0, y2: height}))),
    s("g", {class: "values"}, whole.map(v => s("text", {x: x0 - 8, y: y(v), dy: "0.32em"}, mark(v)))), draw(piled, x, y),
    timeTexts(axis, x, height + 16), cursor);
  const time = event => Math.max(window[0], Math.min(window[1], x.invert(event.clientX - svg.getBoundingClientRect().left)));
  svg.addEventListener("pointermove", event => {
    const t = time(event), n = bucketAt(edges, t), place = Math.round(x(t)) + 0.5;
    for (const [k, v] of Object.entries({x1: place, x2: place, visibility: "visible"})) cursor.setAttribute(k, v);
    if (n < 0) { tooltip.hide(); return; }
    const exact = Math.min(1, (edges[n + 1] - edges[n]) / 5);
    tooltip.show({x: event.clientX, y: event.clientY, title: `${stamp(edges[n], exact)} to ${stamp(edges[n + 1], exact)}`, lines: [otherStamp(edges[n])],
      groups: [{rows: lines.map(line => ({label: line.label, colour: line.colour, mark: line.dash ? "dash" : line.mark, text: level(line.value[n]), off: !line.value[n]}))}]});
  });
  svg.addEventListener("pointerleave", () => { cursor.setAttribute("visibility", "hidden"); tooltip.hide(); });
  if (clicked) svg.addEventListener("click", event => clicked(time(event)));
  return svg;
}

// Names of lines with their colours, for a plot whose lines cannot be switched off
export const names = lines => h("ul", {class: "legend still"}, lines.map(line => h("li", {}, h("i", {class: `swatch ${line.dash ? "dash" : line.hatched ? "hatched" : line.mark || ""}`, style: {"--ink": ink(line.colour)}}), h("span", {}, line.label, line.text ? [" ", h("b", {}, line.text)] : null))));
