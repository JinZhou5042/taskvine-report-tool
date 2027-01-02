// Boxes from left to right with bands between them, for what feeds what.

import {h, s} from "../core/dom.js";
import {ink} from "../core/style.js";

const WIDEST = 172, HIGH = 71, LEAST = 54, LANE = 14, TEXT = 15;

// The column of each node, which is the longest way that leads to it.  A way back in a circle does not count.
export function columnsOf(nodes, edges) {
  const from = new Map(nodes.map(n => [n.id, []])), column = new Map(), open = new Set();
  for (const e of edges) if (e.source !== e.target) from.get(e.target)?.push(e.source);
  const find = id => {
    if (column.has(id)) return column.get(id);
    if (open.has(id)) return -1;
    open.add(id);
    const at = Math.max(-1, ...from.get(id).map(find)) + 1;
    open.delete(id);
    column.set(id, at);
    return at;
  };
  nodes.forEach(n => find(n.id));
  return column;
}

// Moves the places down until none is nearer to the one above than it may be
export function apart(places, least) {
  const order = places.map((_, n) => n).sort((p, q) => places[p] - places[q]), out = [...places];
  order.forEach((n, k) => { if (k) out[n] = Math.max(out[n], out[order[k - 1]] + least); });
  return out;
}

//   small  the least width of a box, which gets narrower when the columns have no room, and space is the room below a box
//   nodes  [{id, title, lines, bad, open}], where open is what a click does       edges  [{source, target, value, text, title}]
export function graph({nodes, edges, width, label, small = WIDEST, space: SPACE = 22}) {
  const column = columnsOf(nodes, edges), count = Math.max(...column.values()) + 1, others = edges.filter(e => e.source !== e.target);
  const WIDE = Math.min(WIDEST, Math.max(small, Math.floor((width - 2 - (count - 1) * LEAST) / count)));
  const full = Math.max(width, count * WIDE + (count - 1) * LEAST), gap = count > 1 ? Math.min(260, (full - 2 - count * WIDE) / (count - 1)) : 0, left = c => c * (WIDE + gap) + 1;
  // A band that goes past a column gets a lane of its own there, so it is never hidden behind a box
  const columns = Array.from({length: count}, (_, c) => [...nodes.filter(n => column.get(n.id) === c).map(node => ({node, high: HIGH})),
    ...others.filter(edge => column.get(edge.source) < c && column.get(edge.target) > c).map(edge => ({edge, high: LANE}))]);
  const heights = columns.map(list => list.reduce((sum, i) => sum + i.high + SPACE, -SPACE)), height = Math.max(...heights) + TEXT + 6;
  const box = new Map(), lane = new Map();
  columns.forEach((list, c) => {
    let y = TEXT + (height - TEXT - 4 - heights[c]) / 2;
    for (const {node, edge, high} of list) {
      if (node) box.set(node.id, y); else lane.set(edge, [...(lane.get(edge) || []), [c, y + high / 2]]);
      y += high + SPACE;
    }
  });
  // Bands that leave or reach one box stand below each other there, in the order of where they go
  const next = (e, side) => side === "source" ? lane.get(e)?.[0][1] ?? box.get(e.target) + HIGH / 2 : lane.get(e)?.at(-1)[1] ?? box.get(e.source) + HIGH / 2;
  const port = (e, side) => { const mine = others.filter(o => o[side] === e[side]).sort((p, q) => next(p, side) - next(q, side)); return box.get(e[side]) + HIGH * (mine.indexOf(e) + 1) / (mine.length + 1); };
  const strongest = Math.max(...edges.map(e => e.value), 1), texts = new Map();
  const bands = others.map(e => {
    const stops = [[left(column.get(e.source)) + WIDE, port(e, "source")], ...(lane.get(e) || []).flatMap(([c, y]) => [[left(c), y], [left(c) + WIDE, y]]), [left(column.get(e.target)), port(e, "target")]];
    let path = `M${stops[0]}`;
    for (let n = 1; n < stops.length; n++) {
      const [[a, b], [c, d]] = [stops[n - 1], stops[n]], bend = b === d ? 0 : Math.max(30, Math.abs(c - a) / 2);
      path += `C${a + bend},${b} ${c - bend},${d} ${c},${d}`;
    }
    const key = column.get(e.source);
    texts.set(key, [...(texts.get(key) || []), {text: e.text, x: (stops[0][0] + stops[1][0]) / 2, y: (stops[0][1] + stops[1][1]) / 2 - 7}]);
    return s("path", {class: "band-of", d: path, "stroke-width": 1.5 + 8 * Math.sqrt(e.value / strongest)}, s("title", {}, e.title));
  });
  const svg = s("svg", {width: full, height, class: "still", role: "img", "aria-label": label}, bands,
    nodes.map(n => s("g", {class: n.open ? "opens" : null, ...(n.open ? {onclick: n.open} : {}), transform: `translate(${left(column.get(n.id))},${box.get(n.id)})`}, s("title", {}, n.id), s("rect", {class: n.bad ? "box-failed" : "box", width: WIDE, height: HIGH, rx: 4}),
      s("text", {class: "name-of", x: 12, y: 18}, n.title), n.lines.map((text, k) => s("text", {x: 12, y: 33 + 15 * k}, text)))),
    [...texts.values()].map(list => { const y = apart(list.map(t => t.y), TEXT); return list.map((t, n) => s("text", {class: "over", x: t.x, y: y[n], "text-anchor": "middle"}, t.text)); }));
  return h("div", {class: "scroll whole", tabindex: 0, role: "region", "aria-label": label}, svg);
}
