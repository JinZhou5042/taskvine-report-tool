// A picture of rows and buckets.  The input is plain data and a size, and nothing here knows the server or the page.

import {s} from "../core/dom.js";

const at = v => Math.round(v * 100) / 100;

// The outlines of all cells of each step, Map(step -> path), where neighbours of one step in a row are drawn as one.
//   cells   {row, bucket}, two lists in the order of the rows and then of the buckets
//   step    n => the step of cell n, or null for no cell
//   edges   the places of the buckets, and high the height of a row with gap pixels free below it
export function outlines({row, bucket}, step, edges, high, gap = 0) {
  const out = new Map();
  let open = null;
  const close = () => {
    if (!open) return;
    const [r, from, to, value] = open, x0 = at(edges[from]), x1 = at(Math.max(edges[to + 1], edges[from] + 1));
    if (!out.has(value)) out.set(value, []);
    out.get(value).push(`M${x0},${at(r * high)}H${x1}v${at(high - gap)}H${x0}Z`);
    open = null;
  };
  for (let n = 0; n < row.length; n++) {
    const value = step(n);
    if (open && value === open[3] && row[n] === open[0] && bucket[n] === open[2] + 1) { open[2]++; continue; }
    close();
    if (value !== null) open = [row[n], bucket[n], bucket[n], value];
  }
  close();
  return new Map([...out].map(([value, parts]) => [value, parts.join("")]));
}

// The step of a part between 0 and 1, where 0 is nothing at all and the last step is all of it
export const stepOf = (part, steps) => part === null || part <= 0 ? 0 : part >= 0.995 ? steps : Math.min(steps - 1, 1 + Math.floor(part * (steps - 1)));

// The picture of rows and buckets, and what lies at a place of it.  times has the lists start and end of the buckets, x is the scale of the time,
// fill gives the colour of a step, and the cells are as in outlines
export function heatmap({cells, rows, times, x, height, step, fill}) {
  const high = height / Math.max(rows, 1), edges = times.start.map(x).concat(times.end.length ? x(times.end.at(-1)) : []), from = starts(cells.row, rows), [x0, x1] = x.range();
  return {
    high,
    nodes: [...outlines(cells, step, edges, high, high >= 8 ? 1 : 0)].sort(([p], [q]) => p - q).map(([n, d]) => s("path", {d, fill: fill(n), "shape-rendering": "crispEdges"})),
    // The row, the bucket, its cell or -1 where there is none, and its box
    at(time, y) {
      const row = Math.min(rows - 1, Math.floor(y / high)), bucket = times.start.findLastIndex(t => t <= time);
      if (row < 0 || bucket < 0) return null;
      let cell = -1;
      for (let c = from[row]; c < from[row + 1]; c++) if (cells.bucket[c] === bucket) { cell = c; break; }
      const left = Math.max(x0, edges[bucket]);
      return {row, bucket, cell, box: [left, row * high, Math.max(2, Math.min(edges[bucket + 1], x1) - left), high]};
    },
  };
}

// The number of the first cell of every row, and the number of all cells at the end
export function starts(row, rows) {
  const out = new Int32Array(rows + 1).fill(row.length);
  for (let n = row.length - 1; n >= 0; n--) out[row[n]] = n;
  for (let r = rows - 1; r >= 0; r--) out[r] = Math.min(out[r], out[r + 1]);
  return out;
}
