// A card with one or more rows of plots over the same time.  A page describes it with plain values, docs/pages.md says how.

import {asking} from "./asking.js";
import {card, notesOf} from "./card.js";
import {h, put, s} from "./dom.js";
import {duration, level, mark, some, stamp, otherStamp} from "./format.js";
import {isHidden, legend} from "./legend.js";
import {opened} from "./open.js";
import {onPointer, point, pointAgain, pointsAt} from "./pointer.js";
import {printing} from "./print.js";
import {timeScale, timeTexts, timeTicks, wholeScale} from "./scales.js";
import {listen} from "./state.js";
import {named} from "./style.js";
import * as tooltip from "./tooltip.js";
import {follow, isWhole, keyed, openMoment, shown} from "./window.js";
import {bucketAt, cutSigns, draw, isShort, pile, reach, read} from "../marks/timeplot.js";

export const AXIS = 24;         // height of the times below the last row
let clips = 0;
const bucketOf = results => Object.values(results).find(r => r.bucket_s)?.bucket_s;
const isRange = ({mark}) => mark === "range" || mark === "words";
const between = ({low, high}, n, write) => `${write(low[n])} to ${write(high[n])}`;

// The line at the moment that is open beside the page, in every plot over time
export const nowLine = height => s("line", {class: "now-at", y1: 0, y2: height, visibility: "hidden"});
export function markNow(plots, x) {
  const at = opened(), [a, b] = x.domain(), there = at?.kind === "moment" && at.number >= a && at.number <= b, place = there ? Math.round(x(at.number)) + 0.5 : 0;
  for (const {now} of plots) if (now) for (const [k, v] of Object.entries({x1: place, x2: place, visibility: there ? "visible" : "hidden"})) now.setAttribute(k, v);
}

export function timeCard(spec, run, early = false) {
  const frame = card({...spec, run, metrics: Object.values(spec.ask).map(a => a.metric), onTable: () => fillTable(), onAgain: () => asked.load()});
  const charts = h("div", {}), part = spec.part?.(run, spec.id);         // a part draws by itself below the rows, on the same axis
  frame.plot.append(charts, ...(part ? [part.node] : []));
  let results = null, lines = new Map(), rows = [], loaded = null, width = 0, wide = 0, x = null, edges = [], mine = null;

  // ------------------------------------------------------------------------------------------------------- data

  const asked = asking({ask: spec.ask, run, frame, early}, (found, window) => {
    results = found;
    loaded = window;
    lines = new Map(Object.entries(spec.ask).map(([key, {lines}]) => [key, lines ? lines(found[key]) : found[key].tables.main.data.series ? read(found[key]) : null]));
    paint();
  });

  // The lines of a row with their data, their name and their number for the window
  function linesOf(row) {
    const listed = typeof row.lines === "function" ? row.lines(results) : row.lines;
    return listed.flatMap(line => {
      const data = lines.get(line.ask)?.get(line.series);
      if (!data || line.optional && !data.value.some(v => v)) return [];
      return [{...named(spec.ask[line.ask].metric, line.word ?? line.series, line.fallback), ...line, ...data, text: line.number?.(results) ?? null, off: isHidden(`${spec.id}.${row.id}.${line.word ?? line.series}`)}];
    });
  }

  // ---------------------------------------------------------------------------------------------------- drawing

  function paint() {
    width = frame.node.firstElementChild.clientWidth;           // the title is always there, also when the table hides the plots
    if (!results || width < 50) return;
    const window = shown();
    x = timeScale(window, width);
    const axis = timeTicks(x, run.run), [x0, x1] = x.range();
    const below = rows.find(r => pointsAt(r.svg))?.row.id;
    const listed = typeof spec.rows === "function" ? spec.rows(results) : spec.rows;
    const more = stretch(listed);
    const made = listed.map(({...row}) => { row.height = Math.round(row.height * more); const all = linesOf(row), visible = pile(all.filter(line => !line.off)), far = reach(visible, window); return {row, all, visible, ...far, off: !visible.length && all.length > 0, empty: !(all.length && !visible.length) && far.up + far.down === 0}; }), lowest = part ? -1 : made.findLastIndex(r => !r.empty);
    rows = made.map(({row, all, visible, up, down, cuts, off, empty}, n) => {
      const names = () => legend(all, `${spec.id}.${row.id}`), last = n === lowest;
      // A row without any value is a sentence.  Its names stay only when one of them is switched off, since they switch it on again
      if (empty) return {row, all, visible, svg: null, legend: all.some(line => line.off) ? names() : null, nothing: row.nothing || "nothing in this time range"};
      const {scale: y, ticks} = (row.unit?.scale ?? wholeScale)(up, down, row.height), clip = `clip-${++clips}`;
      const height = row.height + (last ? AXIS : 0), layer = s("g", {}), cursor = s("line", {class: "cursor", y1: 0, y2: row.height, visibility: "hidden"}), now = nowLine(row.height);
      const svg = s("svg", {width, height, class: "time", tabindex: 0, "data-key": `plot ${row.id}`, role: "img", "aria-label": `${row.label}, ${all.map(l => `${l.label} ${l.text || ""}`).join(", ")}`, "aria-roledescription": "chart, arrow keys read the values"},
        s("clipPath", {id: clip}, s("rect", {x: x0, y: 0, width: x1 - x0, height: row.height})),
        s("g", {class: "grid"}, ticks.map(v => s("line", {x1: x0, x2: x1, y1: y(v), y2: y(v), class: v === 0 ? "zero" : null}))),
        s("g", {class: "grid"}, axis.ticks.map(t => s("line", {x1: x(t), x2: x(t), y1: 0, y2: row.height}))),
        s("g", {class: "values"}, ticks.map(v => s("text", {x: x0 - 8, y: y(v), dy: "0.32em"}, row.unit ? row.unit.tick(Math.abs(v)) : mark(Math.abs(v))))),
        s("g", {"clip-path": `url(#${clip})`}, draw(visible, x, y), s("g", {}, layer)),
        cutSigns(cuts, visible[0], x, row.height, row.unit?.write ?? level),
        (row.marks?.(results) || []).filter(({time}) => time >= window[0] && time <= window[1]).map(({time, text}, n, marks) => {
          const place = Math.round(x(time)) + 0.5, left = place > (x0 + x1) / 2, close = marks.slice(0, n).filter(m => x(time) - x(m.time) < 42).length;     // words that would touch stand above each other
          return s("g", {class: "mark"}, s("line", {x1: place, x2: place, y1: 0, y2: row.height}), s("text", {class: "over", x: place + (left ? -5 : 5), y: row.height - 8 - 15 * close, "text-anchor": left ? "end" : "start"}, text));
        }),
        off ? s("text", {class: "nothing", x: (x0 + x1) / 2, y: row.height / 2}, "all lines are switched off") : null,            // it keeps its height, so nothing below it moves
        last ? timeTexts(axis, x, row.height + 16) : null,
        now, cursor);
      follow(svg, layer, () => x, () => row.height);
      svg.addEventListener("keydown", keys);
      return {row, svg, cursor, now, all, visible, legend: names()};
    });
    edges = rows.flatMap(r => r.all)[0]?.edges || [];
    const bucket = bucketOf(results);
    put(charts, rows.map(({row, svg, legend, nothing}) => h("figure", {}, h("figcaption", {}, h("h3", {}, row.label, row.perBucket && bucket ? ` in each ${duration(bucket)}` : ""), legend, nothing ? h("p", {class: "quiet nothing"}, nothing) : null), svg)));
    frame.node.classList.toggle("bare", !rows.length && !part);          // a sentence only, see .uneven in page.css
    part?.paint(x, axis, results);
    markNow([...rows, ...(part ? [part] : [])], x);
    if (below !== undefined) pointAgain(rows.find(r => r.row.id === below)?.svg, x);
    frame.node.classList.toggle("old", loaded !== String(isWhole() ? null : window));      // the numbers are still those of the last window
    frame.tell(spec.tell?.(results));
    frame.note(notesOf(results), results);
    if (!frame.table.hidden) fillTable();
  }

  // The rows are higher where the screen has room below them, as long as the card has the view alone
  function stretch(listed) {
    if (!listed.length || frame.node.closest(".fact") || document.documentElement.classList.contains("on-paper")) return 1;
    const top = frame.node.getBoundingClientRect().top + scrollY, room = innerHeight - top - 130 - 66 * listed.length, all = listed.reduce((sum, row) => sum + row.height, 0);
    return Math.max(1, Math.min(2.4, room / all));
  }

  const drawnRows = () => rows;
  // Everything that the plots show, also the lines that are switched off
  function fillTable() {
    if (!results) return;
    // The rows that a card can show on demand are in its table also while they are not shown
    const rows = spec.small ? spec.small.map(row => ({row, all: linesOf(row)})) : drawnRows(), edges = rows.flatMap(r => r.all)[0]?.edges || [];
    const all = rows.flatMap(({row, all}) => all.map((line, n) => ({...line, first: !n, write: row.unit?.write ?? level}))), exact = Math.min(1, (edges.at(-1) - edges[0]) / 2000), old = frame.table.querySelector(".scroll");
    const scroll = h("div", {class: "scroll", tabindex: 0, role: "region", "aria-label": `${spec.title} as a table`}, h("table", {},
      h("thead", {}, h("tr", {}, h("th", {colspan: 2}), rows.map(({row, all}) => all.length ? h("th", {class: "group first", scope: "colgroup", colspan: all.length}, row.label) : null)),
        h("tr", {}, h("th", {scope: "col"}, "from"), h("th", {scope: "col"}, "to"), all.map(line => h("th", {scope: "col", class: line.first ? "first" : null}, line.label)))),
      h("tbody", {}, edges.slice(0, -1).map((t, n) => h("tr", {}, h("td", {}, stamp(t, exact)), h("td", {}, stamp(edges[n + 1], exact)), all.map(line => h("td", {class: line.first ? "first" : null}, isRange(line) ? between(line, n, line.write) : line.write(line.value[n]))))))));
    const text = h("p", {class: "quiet"}), border = h("div", {class: "frame-of-table"}, scroll);
    const look = () => {
      const {scrollWidth: w, clientWidth: cw, scrollHeight: t, clientHeight: ct, scrollLeft: l, scrollTop: d} = scroll;
      border.classList.toggle("more-right", w - cw - l > 2);
      border.classList.toggle("more-down", t - ct - d > 2);
      const ways = [w - cw > 2 ? "to the side" : null, t - ct > 2 ? "down" : null].filter(Boolean).join(" and ");
      text.textContent = `${some(edges.length - 1, "row")} and ${some(all.length, "column")} of numbers${ways ? `, scroll ${ways} to see all of them` : ""}.`;
    };
    scroll.addEventListener("scroll", look, {passive: true});
    frame.table.replaceChildren(text, border);
    if (old) scroll.scrollTo(old.scrollLeft, old.scrollTop);
    look();
  }

  // ---------------------------------------------------------------------------------------------------- pointing

  function pointed(at) {
    mine = at?.source && rows.some(r => r.svg === at.source) ? at : null;
    if (!x) return;
    const [a, b] = x.domain(), inside = at && at.time >= a && at.time <= b;
    for (const {cursor} of [...rows, ...(part ? [part] : [])]) {
      if (!cursor) continue;
      cursor.setAttribute("visibility", inside ? "visible" : "hidden");
      if (inside) { const place = Math.round(x(at.time)) + 0.5; cursor.setAttribute("x1", place); cursor.setAttribute("x2", place); }
    }
    if (!at) tooltip.hide();
    if (part && at?.source === part.svg) { part.pointed(at); return; }
    part?.pointed(null);
    if (!mine) return;
    const n = bucketAt(edges, at.time);
    if (n < 0) { tooltip.hide(); return; }
    const from = edges[n], to = edges[n + 1], exact = Math.min(1, (to - from) / 5), bucket = bucketOf(results);
    tooltip.show({
      x: at.x, y: at.y, title: `${stamp(from, exact)} to ${stamp(to, exact)}`, lines: [otherStamp(from), ...(bucket && isShort(edges, n) ? [`This step has ${duration(to - from)}, and the others ${duration(bucket)}`] : [])],
      groups: rows.map(({row, all}) => ({label: row.label, rows: all.filter(line => !line.off).map(line => ({
        label: line.label, colour: line.mark === "words" ? null : line.colour, ...(isRange(line) ? {mark: "range", text: between(line, n, row.unit?.write ?? level), more: "", off: !line.high[n]} : {mark: line.dash ? "dash" : line.hatched ? "hatched" : line.edged ? "edged" : line.mark, text: (row.unit?.write ?? level)(line.value[n]),
        more: line.low && line.low[n] !== line.high[n] ? between(line, n, row.unit?.write ?? level) : "", off: !line.value[n]})}))}))});
  }

  function keys(event) {
    const [a, b] = shown(), svg = event.currentTarget, now = mine?.time ?? (a + b) / 2;
    const to = {ArrowLeft: -1, ArrowRight: 1}[event.key];
    if (event.key === "Enter") { event.preventDefault(); if (mine) openMoment(now); return; }
    if (keyed(event, now) || !to) return;
    const n = Math.max(0, Math.min(edges.length - 2, bucketAt(edges, now) + (mine ? to : 0))), box = svg.getBoundingClientRect(), time = (edges[n] + edges[n + 1]) / 2;
    point({time, x: box.left + x(time), y: box.top + box.height / 2, source: svg});
    event.preventDefault();
  }

  // ------------------------------------------------------------------------------------------------------- life

  const leave = printing(paint), size = new ResizeObserver(() => { const now = frame.node.clientWidth; if (now && now !== wide) { wide = now; paint(); } });
  size.observe(frame.node);
  const stops = [() => part?.stop(), onPointer(pointed), () => size.disconnect(), leave, asked.stop, listen((_, changed) => {
    // At once with the data that is there, then with the right buckets
    if (changed.has("open") && x) markNow([...rows, ...(part ? [part] : [])], x);
    if (changed.has("hide") || changed.has("clock") || spec.redraw && changed.has(spec.redraw) || asked.near() && (changed.has("from") || changed.has("to"))) paint();
  })];
  return {node: frame.node, stop: () => stops.forEach(stop => stop())};
}
