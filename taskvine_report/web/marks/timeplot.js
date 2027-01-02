// Draws lines, areas and bars over time.  The input is plain data and a size, the output is an SVG group, and nothing here
// knows about the server, the state, or the pointer.
//
//   lines   [{key, colour, mark, side, dash, band, edges, value, low, high}], where value has one number for each bucket
//             mark "stack"   filled steps on top of each other
//             mark "line"    one step line, with band also a veil from low to high in each step
//             mark "range"   only this veil.  It lies over the areas whose sum it is about, since the edge of these is the mean
//             mark "bars"    counts, on top of each other.  A step that is shorter than the others is paler
//             mark "words"   nothing, its numbers stand in the legend and the tooltip
//             side -1        grows down from the line at 0
//             hatched        bars with stripes, for a second kind that has the same colour
//             edged          a paler step of a colour, with a line around it in the full colour

import {s} from "../core/dom.js";
import {ink} from "../core/style.js";

// The table main of a metric by its lines, {series: {edges, value, low, high}}
export function read(result) {
  const {data} = result.tables.main, out = new Map();
  const value = data.mean || data.count;
  data.series.forEach((name, n) => {
    let line = out.get(name);
    if (!line) out.set(name, line = {edges: [data.start[n]], value: [], low: data.low && [], high: data.high && []});
    line.edges.push(data.end[n]);
    line.value.push(value[n]);
    if (data.low) { line.low.push(data.low[n]); line.high.push(data.high[n]); }
  });
  return out;
}

// The bucket that holds a time, or -1
export function bucketAt(edges, t) {
  if (!edges.length || t < edges[0] || t > edges[edges.length - 1]) return -1;
  let low = 0, high = edges.length - 1;
  while (high - low > 1) {
    const mid = (low + high) >> 1;
    if (edges[mid] <= t) low = mid; else high = mid;
  }
  return low;
}

const stands = ({mark}) => mark === "stack" || mark === "bars";

// Each filled line gets the line it stands on
export function pile(lines) {
  const sums = {1: null, "-1": null};
  return lines.map(line => {
    if (!stands(line)) return line;
    const side = line.side || 1, base = sums[side] || line.value.map(() => 0), top = line.value.map((v, n) => base[n] + v);
    sums[side] = top;
    return {...line, base, top};
  });
}

// A step is far higher than all others from this many times the second highest on, and then the axis ends a little above the second.
// With only a few other steps there is nothing to see beside it.  The sign needs some room also when the other side is much higher
const FAR = 2.5, ABOVE = 1.25, OTHERS = 3, ROOM = 0.15;

// The one step of the bars on a side that is far higher than all others, as {side, n, value, limit}, or null
export function farAbove(piled, [a, b], side) {
  const bars = piled.findLast(line => line.mark === "bars" && (line.side || 1) === side);
  if (!bars) return null;
  const inside = bars.top.map((value, n) => ({value, n})).filter(({value, n}) => value > 0 && bars.edges[n + 1] > a && bars.edges[n] < b).sort((p, q) => q.value - p.value);
  const [first, second] = inside;
  return inside.length > OTHERS && first.value >= FAR * second.value ? {side, n: first.n, value: first.value, limit: ABOVE * second.value} : null;
}

// How far the lines go up and down inside a window, and the steps that are cut there
export function reach(piled, window) {
  const [a, b] = window, most = {1: 0, "-1": 0}, cuts = [1, -1].map(side => farAbove(piled, window, side)).filter(Boolean);
  for (const line of piled) {
    const side = line.side || 1, values = stands(line) ? line.top : line.band || line.mark === "range" ? line.high : line.value;
    const limit = line.mark === "bars" && cuts.find(cut => cut.side === side)?.limit || Infinity;
    for (let n = 0; n < values.length; n++) if (line.edges[n + 1] > a && line.edges[n] < b) most[side] = Math.max(most[side], Math.min(values[n], limit));
  }
  for (const {side, value} of cuts) most[side] = Math.min(value, Math.max(most[side], ROOM * most[-side]));
  return {up: most[1], down: most[-1], cuts};
}

const at = v => Math.round(v * 100) / 100;

// The outline of steps, there along one side and back along the other
function steps(edges, values, x, y, back) {
  let out = `M${at(x(edges[0]))},${at(y(values[0]))}`;
  values.forEach((v, n) => { out += `V${at(y(v))}H${at(x(edges[n + 1]))}`; });
  if (!back) return out;
  for (let n = back.length - 1; n >= 0; n--) out += `V${at(y(back[n]))}H${at(x(edges[n]))}`;
  return `${out}Z`;
}

// The parts of a line where its value is known
function known(edges, values) {
  const out = [];
  values.forEach((v, n) => {
    if (v === null) return;
    if (!n || values[n - 1] === null) out.push([[edges[n]], []]);
    out.at(-1)[0].push(edges[n + 1]);
    out.at(-1)[1].push(v);
  });
  return out;
}

function filled(kind, d, {colour, hatched, edged}) {
  if (edged) return [s("path", {class: `${kind} edged`, d, fill: ink(colour), style: {stroke: ink(colour.split("-")[0])}})];
  if (!hatched) return [s("path", {class: kind, d, fill: ink(colour)})];
  const id = `hatch-${++hatches}`;
  return [s("pattern", {id, width: 4, height: 4, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)"}, s("rect", {width: 1.6, height: 4, fill: ink(colour)})), s("path", {class: `${kind} hatched`, d, fill: `url(#${id})`, style: {stroke: ink(colour)}})];
}

const LEAST = 3, MOST = 24;     // pixels, the smallest and the largest width of a bar
let hatches = 0;

// Where a bar begins and how wide it is.  A short step, mostly the last one, still gets a bar that can be seen.  At the right end it
// grows to the left
function barAt(edges, n, x) {
  const x1 = x(edges[n + 1]), space = x1 - x(edges[n]), width = Math.min(MOST, Math.max(LEAST, space - (space >= LEAST + 1 ? 1 : 0)));
  return [Math.min(x(edges[n]) + Math.max(0, (space - 1 - width) / 2), Math.max(x.range()[1], x1) - width), width];
}

// The step at a time is shorter than the others
export const isShort = (edges, n) => edges[n + 1] - edges[n] < 0.99 * Math.max(...edges.slice(1).map((t, k) => t - edges[k]));

// The sign on a bar that goes on beyond the plot, a gap across it and words with its number beside it
export function cutSigns(cuts, {edges} = {}, x, height, write) {
  return cuts.map(({side, n, value}) => {
    const [x0, width] = barAt(edges, n, x), [low, high] = x.range(), left = x0 > (low + high) / 2, y = side > 0 ? 9 : height - 9;
    return s("g", {class: "cut"}, s("path", {d: `M${at(x0 - 3)},${y + 3}L${at(x0 + width + 3)},${y - 3}`}), s("text", {class: "over", x: at(left ? x0 - 7 : x0 + width + 7), y, dy: "0.32em", "text-anchor": left ? "end" : "start"}, `${write(value)}, cut here`));
  });
}

// The lowest to the highest value of each step as one shape over the whole time.  Above the mean it is a veil in the colour, and below the
// mean only beside a line, since the parts of a stack keep their colours
function ranges({edges, value, low, high, colour, mark}, x, y) {
  const between = (top, bottom) => known(edges, value).map(([e, v]) => { const from = edges.indexOf(e[0]), part = values => values.slice(from, from + v.length); return steps(e, part(top), x, y, part(bottom)); }).join("");
  return [s("path", {class: "veil", d: between(high, mark === "range" ? value : low), fill: ink(colour)})];
}

export function draw(piled, x, y) {
  const out = [];
  for (const line of piled) {
    const {edges, value, mark, colour} = line, sign = line.side || 1;
    if (!value.length || mark === "words") continue;
    if (mark === "line") {
      if (line.band) out.push(...ranges(line, x, y));
      out.push(s("path", {class: line.dash ? "line dash" : "line", d: known(edges, value).map(([e, v]) => steps(e, v, x, y)).join(""), stroke: ink(colour)}));
    } else if (mark === "range") {
      out.push(...ranges(line, x, y));
    } else if (mark === "stack") {
      if (value.some(v => v > 0)) out.push(...filled("stack", steps(edges, line.top.map(v => v * sign), x, y, line.base.map(v => v * sign)), line));
    } else {
      const d = {"bars": "", "bars short": ""};
      value.forEach((v, n) => {
        if (!v) return;
        const [x0, width] = barAt(edges, n, x);
        // One event has to be seen also when the axis goes up to thousands
        const from = y(line.base[n] * sign), size = Math.max(1.5, Math.abs(y(line.top[n] * sign) - from));
        const top = sign > 0 ? from - size : from;
        d[isShort(edges, n) ? "bars short" : "bars"] += `M${at(x0)},${at(top)}H${at(x0 + width)}V${at(top + size)}H${at(x0)}Z`;
      });
      for (const [kind, path] of Object.entries(d)) if (path) out.push(...filled(kind, path, line));
    }
  }
  return out;
}
