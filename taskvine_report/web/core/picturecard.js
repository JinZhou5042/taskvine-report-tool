// A card with one picture over time whose height means something else than a number, such as machines below each other or a
// time on its own scale.  It has the axis, the pointer, the keys and the window of all other plots.
//
//   ask, again, tell, table    as in core/datacard.js
//   label      the heading of the picture, and above(results) gives what stands beside it
//   height     (results, width) => pixels
//   paint      (results, {x, height, run}) => {nodes, left, hit, step}
//                nodes  the picture, left the texts in the margin, step the distance of the rows for the keys
//                hit    (time, x, y) => null or {tip, box, open}, where tip goes to the tooltip, box is [x, y, width, height] and a click calls open
//   below      (run) => {node, stop}, drawn once below the picture
//   nothing    the sentence when paint gives null, because there is nothing to draw in this window, or a function of the results

import {asking} from "./asking.js";
import {card, notesOf} from "./card.js";
import {h, put, s} from "./dom.js";
import {onPointer, point, pointAgain, pointsAt} from "./pointer.js";
import {printing} from "./print.js";
import {timeScale, timeTexts, timeTicks} from "./scales.js";
import {listen} from "./state.js";
import {AXIS} from "./timecard.js";
import * as tooltip from "./tooltip.js";
import {follow, isWhole, keyed, openMoment, shown} from "./window.js";
import {grid} from "../marks/table.js";

let clips = 0;

export function pictureCard(spec, run) {
  const frame = card({...spec, run, metrics: Object.values(spec.ask).map(a => a.metric), onTable: spec.table ? () => fill() : null, onAgain: () => asked.load()});
  const clip = `picture-${++clips}`, room = s("rect", {y: 0}), axes = s("g", {}), picture = s("g", {"clip-path": `url(#${clip})`}), left = s("g", {class: "values"}), times = s("g", {}), layer = s("g", {}), cursor = s("line", {class: "cursor", y1: 0, visibility: "hidden"});
  const marked = s("rect", {class: "marked", visibility: "hidden"});
  const svg = s("svg", {class: "time", tabindex: 0, role: "img", "aria-roledescription": "chart, arrow keys move the pointer, enter opens what is there"}, s("clipPath", {id: clip}, room), axes, picture, s("g", {"clip-path": `url(#${clip})`}, layer), left, times, marked, cursor);
  const caption = h("figcaption", {}), figure = h("figure", {}, caption, svg), below = spec.below?.(run);
  put(frame.plot, figure, below?.node);
  let results = null, loaded = null, x = null, height = 0, wide = 0, drawn = null, at = null;
  const fill = () => { if (results) put(frame.table, spec.table(results).map(grid)); };

  function paint() {
    const width = frame.node.firstElementChild.clientWidth;
    if (!results || width < 50) return;
    const window = shown();
    x = timeScale(window, width);
    height = spec.height(results, width);
    const axis = timeTicks(x, run.run), [x0, x1] = x.range();
    drawn = spec.paint(results, {x, height, run, width});
    frame.note(notesOf(results));
    frame.node.classList.toggle("old", loaded !== String(isWhole() ? null : window));
    figure.hidden = !drawn;
    if (!frame.table.hidden) fill();
    if (!drawn) {
      // Nothing of the last window stays behind, also not where nobody sees it
      for (const node of [caption, axes, picture, left, times]) node.replaceChildren();
      for (const [node, names] of [[svg, ["width", "height", "aria-label"]], [room, ["x", "width", "height"]]]) for (const name of names) node.removeAttribute(name);
      frame.tell(typeof spec.nothing === "function" ? spec.nothing(results) : spec.nothing);
      return;
    }
    const put_ = (node, values) => { for (const [k, v] of Object.entries(values)) node.setAttribute(k, v); };
    put_(svg, {width, height: height + AXIS, "aria-label": `${spec.label}, ${spec.tell?.(results) ?? ""}`});
    put_(room, {x: x0, width: x1 - x0, height});
    put(axes, s("g", {class: "grid"}, axis.ticks.map(t => s("line", {x1: x(t), x2: x(t), y1: 0, y2: height}))));
    put(picture, drawn.nodes);
    put(left, drawn.left);
    put(times, timeTexts(axis, x, height + 16));
    put(caption, h("h3", {}, spec.label), spec.above?.(results));
    marked.setAttribute("visibility", "hidden");
    frame.tell(spec.tell?.(results));
    if (pointsAt(svg)) pointAgain(svg, x);
  }

  function pointed(where) {
    const mine = where?.source === svg;
    if (!mine) svg.classList.remove("opens");
    if (!x || !drawn) return;
    const [a, b] = x.domain(), inside = where && where.time >= a && where.time <= b;
    cursor.setAttribute("visibility", inside ? "visible" : "hidden");
    if (inside) { const place = Math.round(x(where.time)) + 0.5; cursor.setAttribute("x1", place); cursor.setAttribute("x2", place); cursor.setAttribute("y2", height); }
    if (!mine && at) { at = null; marked.setAttribute("visibility", "hidden"); }
    if (!mine) return;                      // the card with the pointer has the tooltip
    at = where;
    const found = hit(where);
    marked.setAttribute("visibility", found?.box ? "visible" : "hidden");
    if (found?.box) ["x", "y", "width", "height"].forEach((k, n) => marked.setAttribute(k, found.box[n]));
    if (!where.keys) svg.classList.toggle("opens", Boolean(found?.open));              // the form of the pointer, which the keys do not have
    if (found) tooltip.show({...found.tip, x: where.x, y: where.y}); else tooltip.hide();
  }
  const hit = where => { const box = svg.getBoundingClientRect(), py = where.y - box.top; return py < 0 || py >= height ? null : drawn.hit(where.time, where.x - box.left, py); };

  // A click opens what is there, and the moment where nothing can be opened
  follow(svg, layer, () => x, () => height, where => drawn && (hit(where)?.open ?? (() => openMoment(where.time))));
  svg.addEventListener("keydown", event => {
    if (!drawn) return;
    const [a, b] = shown(), box = svg.getBoundingClientRect(), [x0, x1] = x.range(), now = at || {x: box.left + (x0 + x1) / 2, y: box.top + 1, time: (a + b) / 2};
    if (keyed(event, now.time)) return;
    if (event.key === "Enter") { event.preventDefault(); if (at) hit(now)?.open?.(); return; }
    const [dx, dy] = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key] || [];
    if (dx === undefined) return;
    event.preventDefault();
    const px = Math.max(x0, Math.min(x1 - 1, now.x - box.left + dx * 8)), py = Math.max(1, Math.min(height - 1, now.y - box.top + dy * (drawn.step || 8)));
    point({time: x.invert(px), x: box.left + px, y: box.top + py, source: svg, keys: true});
  });

  const asked = asking({ask: spec.ask, again: spec.again, run, frame}, (found, window) => { results = found; loaded = window; paint(); });
  const leave = printing(paint), size = new ResizeObserver(() => { const now = frame.node.clientWidth; if (now && now !== wide) { wide = now; paint(); } });
  size.observe(frame.node);
  const stops = [() => below?.stop(), onPointer(pointed), () => size.disconnect(), leave, asked.stop, listen((_, changed) => { if (changed.has("clock") || asked.near() && (changed.has("from") || changed.has("to") || changed.has("hide"))) paint(); })];
  return {node: frame.node, stop: () => stops.forEach(stop => stop())};
}
