// A picture of rows and buckets.  The input is plain data and a size, and nothing here knows the server or the page.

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

// The number of the first cell of every row, and the number of all cells at the end
export function starts(row, rows) {
  const out = new Int32Array(rows + 1).fill(row.length);
  for (let n = row.length - 1; n >= 0; n--) out[row[n]] = n;
  for (let r = rows - 1; r >= 0; r--) out[r] = Math.min(out[r], out[r + 1]);
  return out;
}
