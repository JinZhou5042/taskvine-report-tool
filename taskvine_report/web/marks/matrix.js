// A square of cells from names to names.

import {h, s} from "../core/dom.js";
import {families, shorten, shortNames, tail} from "../core/names.js";
import * as tooltip from "../core/tooltip.js";

const LEFT = 114, TOP = 20;

const plain = kind => kind.replace(/-$/, "") || kind;

//   names   the rows and the columns, in order
//   cells   [{row, column, fill}], and fills the colours in the order in which they are drawn
//   tip     cell => what the tooltip shows, and pick is called with the cell of a click
export function matrix({names, end, cells, fills, width, label, tip, pick, rows, columns}) {
  const n = names.length, most = Math.min(width - LEFT - 12, 860), high = Math.max(2, Math.min(28, Math.floor(most / n))), side = n * high, gap = high >= 6 ? 1 : 0;
  const by = new Map(cells.map(c => [c.row * n + c.column, c])), short = names.map(name => shorten(name, end)), groups = families(short);
  const path = fill => cells.filter(c => c.fill === fill).map(c => `M${c.column * high},${c.row * high}h${high - gap}v${high - gap}h${gap - high}Z`).join("");
  const mark = s("rect", {class: "marked", width: high, height: high, visibility: "hidden"}), cross = s("path", {class: "cross", visibility: "hidden"});
  // Every machine has its name where there is room, else every kind of machine
  const each = high >= 13, wide = each ? 0 : 7;
  const labels = shortNames(short, 11, tail), list = each ? short.map((name, k) => ({name: labels.get(name), from: k, to: k + 1})) : groups;
  let free = -Infinity;
  const down = list.filter(g => { const y = (g.from + g.to) / 2 * high; if (y - free < 14) return false; free = y; return true; });
  free = -Infinity;
  const over = list.filter(g => { const x = g.from * high; if (each || x < free) return false; free = x + g.name.length * wide + 10; return true; });
  const inner = s("g", {transform: `translate(${LEFT},${TOP})`}, s("rect", {class: "ground-of", width: side, height: side}),
    s("path", {class: "lines-of", d: each ? "" : groups.slice(1).map(g => `M0,${g.from * high}H${side}M${g.from * high},0V${side}`).join("")}),
    fills.map(fill => { const d = path(fill); return d ? s("path", {d, fill, "shape-rendering": "crispEdges"}) : null; }), cross, mark,
    s("g", {class: "values"}, down.map(g => s("text", {x: -8, y: (g.from + g.to) / 2 * high, dy: "0.32em"}, each ? g.name : tail(plain(g.name), 11)))),
    s("g", {}, over.map(g => s("text", {x: g.from * high + 1, y: -6}, plain(g.name)))));
  const svg = s("svg", {width: LEFT + side + 12, height: TOP + side + 24, class: "still matrix", role: "img", tabindex: 0, "aria-label": label, "aria-roledescription": "chart, arrow keys move from cell to cell, enter opens it"}, inner,
    s("text", {x: LEFT, y: TOP + side + 16}, columns), s("text", {class: "turned", transform: `translate(13,${TOP + side / 2}) rotate(-90)`, "text-anchor": "middle"}, rows));
  let now = null;
  function show(row, column, x, y) {
    now = row >= 0 && row < n && column >= 0 && column < n ? [row, column] : null;
    const cell = now && by.get(row * n + column);
    for (const node of [mark, cross]) node.setAttribute("visibility", now ? "visible" : "hidden");
    svg.classList.toggle("opens", Boolean(cell));
    if (!now) { tooltip.hide(); return; }
    mark.setAttribute("x", column * high - 0.5);
    mark.setAttribute("y", row * high - 0.5);
    cross.setAttribute("d", `M0,${(row + 0.5) * high}H${side}M${(column + 0.5) * high},0V${side}`);
    tooltip.show({...tip(cell, names[row], names[column]), x, y});
  }
  const place = event => { const box = svg.getBoundingClientRect(); return [Math.floor((event.clientY - box.top - TOP) / high), Math.floor((event.clientX - box.left - LEFT) / high)]; };
  const open = () => { const cell = now && by.get(now[0] * n + now[1]); if (cell) pick(cell); };
  svg.addEventListener("pointermove", event => show(...place(event), event.clientX, event.clientY));
  svg.addEventListener("pointerleave", () => show(-1, -1));
  svg.addEventListener("click", event => { show(...place(event), event.clientX, event.clientY); open(); });
  svg.addEventListener("keydown", event => {
    if (event.key === "Enter") { open(); return; }
    if (event.key === "Escape") { show(-1, -1); return; }
    const [dy, dx] = {ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1]}[event.key] || [];
    if (dy === undefined) return;
    event.preventDefault();
    const row = Math.max(0, Math.min(n - 1, (now?.[0] ?? -1) + (now ? dy : 1))), column = Math.max(0, Math.min(n - 1, (now?.[1] ?? -1) + (now ? dx : 1))), box = svg.getBoundingClientRect();
    show(row, column, box.left + LEFT + column * high, box.top + TOP + row * high);
  });
  return h("div", {class: "scroll whole", role: "region", "aria-label": label}, svg);
}
