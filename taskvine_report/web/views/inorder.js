// Cards with every value of some quantities in the order in which they came, one picture for each quantity.

import {rowsOf} from "../core/api.js";
import {h} from "../core/dom.js";
import {count, id, some} from "../core/format.js";
import {show} from "../core/open.js";
import {named} from "../core/style.js";
import {here} from "../core/window.js";
import {SECONDS} from "../marks/histogram.js";
import {inOrder} from "../marks/inorder.js";

const WIDE = 1000, GAP = 16;            // pixels from which on two pictures stand side by side, and the room between them

//   title   what stands above the picture, and size is the number of values
//   look    (series) => {label, colour}, and kind is what the numbers are, task or file
//   write   writes a value, and places are good ones for the axis
export function panel({title, rows, size, width, look, kind, write, places = SECONDS}) {
  const series = [...new Set(rows.map(r => r.series))], looks = Object.fromEntries(series.map(name => [name, look(name)])), called = r => `${kind[0].toUpperCase()}${kind.slice(1)} ${id(r.number)}${r.try === null ? "" : `, attempt ${count(r.try)}`}`;
  const values = r => r.count === 1 ? [{label: looks[r.series].label, colour: looks[r.series].colour, text: write(r.high)}] : [{label: "smallest", text: write(r.low)}, {label: "median", colour: looks[r.series].colour, text: write(r.p50)}, {label: "largest", text: write(r.high)}];
  return h("figure", {}, h("figcaption", {}, h("h3", {}, title), series.length > 1 ? h("p", {class: "key"}, series.map(name => h("span", {}, h("i", {class: "swatch", style: {"--ink": `var(--${looks[name].colour})`}}), looks[name].label))) : null),
    !rows.length ? h("p", {class: "quiet"}, `nothing ${here()}`) : inOrder({rows, size, width, text: write, places, label: title, colours: Object.fromEntries(series.map(name => [name, looks[name].colour])), open: r => show(kind, r.number),
      tip: r => ({title: r.count === 1 ? called(r) : `${some(r.count, "value")} side by side`, lines: [r.count === 1 ? looks[r.series].label : `The largest one is of ${called(r).toLowerCase()}`], groups: [{rows: values(r)}]})}));
}

// Two panels side by side where there is room, and each gets its width
export function sideBySide(width, panels) {
  const two = width >= WIDE;
  return h("div", two ? {class: "split", style: {display: "grid", "grid-template-columns": "1fr 1fr"}} : {}, panels.map(draw => draw(two ? (width - GAP) / 2 : width)));
}

//   quantities  {name: {write, places}} by the names of the metric distribution, and kind is task or file
export function oneByOne({quantities, kind, ...card}) {
  const names = Object.keys(quantities), look = name => named("distribution", name);
  return {...card,
    ask: Object.fromEntries(names.map(name => [name, {metric: "one_by_one", params: {what: name}, what: () => look(name).label}])),
    draw: (results, {width}) => sideBySide(width, names.map(name => room => panel({title: look(name).label, rows: rowsOf(results[name].tables.main), size: results[name].counted, width: room, look, kind, ...quantities[name]})))};
}
