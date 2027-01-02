// Says what the pages write.  The Python tests use it to compare the pages with the terminal.
//
//   node numbers.mjs asks       the metrics that each chart asks for
//   node numbers.mjs cards      the title, the question and the choices of each chart, and the ids of its rows when they are always the same
//   node numbers.mjs texts      the texts of each chart, made from {chart: {name: answer}} on the standard input
//   node numbers.mjs timeline   how many pixels each state has in the picture of {file, windows: [{from, to, rows, width, height, where}]}, and which attempts it finds
//   node numbers.mjs words      the results of format.js for [[function, argument, ...], ...] on the standard input

import {readFileSync} from "node:fs";
import {createRequire} from "node:module";

const web = "../../taskvine_report/web/";
globalThis.d3 = createRequire(import.meta.url)(`${web}vendor/d3.min.js`);
// As much of a document as the charts without a time axis need, to read what they write
class Node {
  constructor(name) { this.name = name; this.children = []; this.style = {setProperty() {}}; this.classes = []; this.classList = {add() {}, toggle() {}, contains: name => this.classes.includes(name)}; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(name, value) { if (name === "class") this.classes = value.split(" "); }
  querySelectorAll() { return []; }
  addEventListener() {}
  all(name) { return this.children.flatMap(c => c instanceof Node ? [...(c.name === name ? [c] : []), ...c.all(name)] : []); }
  get text() { return this.children.map(c => c instanceof Node ? c.text : String(c)).join(""); }
}
// A chart that asks for one more row counts its work at the root of the page
globalThis.document = {documentElement: {dataset: {}}, createElement: name => new Node(name), createElementNS: (_, name) => new Node(name)};
const format = await import(`${web}core/format.js`);
globalThis.fetch = async url => ({json: async () => JSON.parse(readFileSync(new URL(`../../taskvine_report/${String(url).split("/").at(-1)}`, import.meta.url)))});
const {load: loadStyle, named} = await import(`${web}core/style.js`);
await loadStyle("");
// Which main.js does for the pages
Object.assign((await import(`${web}core/open.js`)).lists, (await import(`${web}views/explorer.js`)).LISTS);
const {checks, conclusions, mainNumbers, managerTime, picture} = await import(`${web}views/overview.js`), {spec: steps} = await import(`${web}views/laststeps.js`);
const {load, ended, progress, ...others} = await import(`${web}views/tasks.js`);
const {timeline} = await import(`${web}views/timeline.js`);
const {axis} = await import(`${web}core/strip.js`);
const marks = await import(`${web}marks/timeline.js`);
const charts = [picture, managerTime, load, ended, timeline, progress], text = told => told == null ? null : typeof told === "string" ? told : told.flat(9).map(part => part.text ?? String(part)).join(""), tables = [...Object.values(others).filter(c => c.draw), mainNumbers, steps, conclusions, checks];
// The pages about workers and data
const {workers: _w, columnsOf: _c, ...ofWorkers} = await import(`${web}views/workers.js`), {data: _d, ...ofData} = await import(`${web}views/data.js`);
for (const chart of [...Object.values(ofWorkers), ...Object.values(ofData)]) if (chart?.rows) charts.push(chart); else if (chart?.draw || chart?.paint) tables.push(chart);
const input = () => JSON.parse(readFileSync(0, "utf8"));

const what = {
  cards: () => Object.fromEntries([...charts, ...tables].map(({id, title, question, each, choices = each ? {[`${id}.what`]: each} : {}, ask}) => [id, {title, question, metrics: [...new Set(Object.values(ask).map(a => a.metric))], choices: Object.fromEntries(Object.entries(choices).map(([name, titles]) => [name, typeof titles === "function" ? titles() : titles]))}])),
  asks: () => Object.fromEntries([...charts, ...tables, axis].map(c => [c.id, Object.fromEntries(Object.entries(c.ask).map(([name, a]) => [name, {...a, params: typeof a.params === "function" ? a.params() : a.params, where: typeof a.where === "function" ? a.where() : a.where}]))])),
  timeline: () => {
    const {file, windows} = input(), {buffer, byteOffset, length} = readFileSync(file), data = marks.decode(buffer.slice(byteOffset, byteOffset + length));
    return windows.map(({from, to, rows: how, width, height, where, look = 0}) => {
      const window = [from / data.tick, to / data.tick], keep = marks.chosen(data, where), states = marks.shownAs(data, keep.attempts);
      const rows = marks.arrange(data, marks.order(data, how), window, keep.sessions, height), picture = marks.paint(data, rows, window, width, 1, states);
      const pixels = Object.fromEntries(marks.STATES.map(name => [name, 0]));
      for (const p of picture.pixels) if (p < marks.STATES.length) pixels[marks.STATES[p]]++;
      const found = Array.from({length: look}, (_, n) => {
        const x = Math.floor(width * ((n * 0.618) % 1)), y = Math.floor(picture.height * ((n * 0.414) % 1)), hit = marks.hit(data, rows, picture, window, states, x, y, 0);
        return {state: hit?.state == null ? null : marks.STATES[hit.state] ?? null, time: hit ? hit.time * data.tick : null, attempt: hit?.attempt == null ? null : marks.describe(data, hit.attempt), at: marks.STATES[hit?.at] ?? null, sessions: hit?.sessions.length, busy: hit?.busy};
      });
      return {level: rows.level, each: rows.each, rows: rows.rows, height: picture.height, heights: Array.from(rows.tops).slice(1).map((t, r) => t - rows.tops[r]), pixels, found};
    });
  },
  words: () => input().map(([name, ...values]) => format[name](...values)),
  texts: () => {
    const all = input();
    return Object.fromEntries([...charts, ...tables].filter(chart => all[chart.id]).map(chart => {
      const results = all[chart.id];
      if (chart === steps) return [chart.id, {tell: chart.tell(results), parts: chart.parts(results).map(p => [p.label, p.text]), long: chart.long(results).map(r => r.task)}];
      if (chart.paint) {
        const node = new Node("plot");
        node.append(...[chart.above(results)].flat(9).filter(Boolean));
        return [chart.id, {tell: text(chart.tell(results)), text: node.text}];
      }
      if (chart.draw) {
        const node = new Node("plot"), run = {id: "run", version: "1", checks: [], run: {start_epoch: 0, utc_offset_s: 0, duration_s: 1e9}};
        node.append(...[chart.draw(results, {run, width: 1300})].flat(9).filter(Boolean));
        return [chart.id, {tell: text(chart.tell?.(results)), text: node.text, rows: node.all("tr").map(row => row.children.filter(cell => !cell.classList.contains("bar-of")).map(cell => cell.text))}];
      }
      const rows = (chart.numbers ?? (typeof chart.rows === "function" ? chart.rows(results) : chart.rows)).map(row => ({...row, lines: (typeof row.lines === "function" ? row.lines(results) : row.lines)
        .filter(line => chart.ask[line.ask].lines?.(results[line.ask]).has(line.series) ?? results[line.ask].tables.main.data.series.includes(line.series)).map(line => ({...named(chart.ask[line.ask].metric, line.word ?? line.series, line.fallback), ...line}))}));
      return [chart.id, {tell: text(chart.tell?.(results)), rows: Object.fromEntries(rows.map(row => [row.id, row.lines.map(line => [line.label, line.number?.(results) ?? null])])),
        looks: rows.map(row => [row.id, row.label, row.nothing, !!row.perBucket, row.lines.map(({label, colour, hatched, mark, side = 1, dash = false, band = false, optional = false}) => [label, colour, hatched, mark, side, dash, band, optional])])}];
    }));
  },
};
process.stdout.write(JSON.stringify(what[process.argv[2]]()));
