// A card with the spread of several quantities, all of them on the page.  Each has its bars, and beside them the same numbers for every group.

import {rowsOf} from "../core/api.js";
import {h} from "../core/dom.js";
import {count, took, within} from "../core/format.js";
import {labels, named} from "../core/style.js";
import {here} from "../core/window.js";
import {histogram, one, same} from "../marks/histogram.js";
import {grid} from "../marks/table.js";

const WIDE = 860, GAP = 24, PART = 0.4;          // pixels from which on the table stands beside the bars, the room between them, and the part of the bars

// The columns for rows of the table summary
const numbers = (write, largest, more = []) => [{name: "Values", cell: r => count(r.n)},
  ...[["Median", "p50"], ["90% within", "p90"], ["99% within", "p99"], [largest, "max"]].map(([name, key]) => ({name, cell: r => r.n ? write(r[key]) : ""})), ...more];
const short = seconds => took(seconds).replace("less than ", "< ");          // on one line beside the bars
export const ofTimes = numbers(short, "Longest", [{name: "Mean", cell: r => r.n ? short(r.sum / r.n) : ""}]);
export const ofFiles = (write, sum) => numbers(write, "Largest", sum ? [{name: "Together", cell: r => r.n ? write(r.sum) : ""}] : []);

//   quantities  {name: {unit, write, columns, group, places, more, zero, open, title}}, by the names of the metric distribution
//                 unit     what is counted
//                 write    writes a value on the bars, and columns are those of the table
//                 group    (value) => what stands in front of a row, and first is the head of this column
//                 places   good values for the axis, when they are no seconds
//                 more     (run, all) => what stands below the bars, and zero(n) says what the values without a bar are
//                 open     (bar) lists what is in a bar, and title(bar) says its values when two edges do not
//   ask, after  more questions, and (results) => what stands below all quantities
export function spreads({quantities, ask = {}, after, ...card}) {
  const names = Object.keys(quantities), words = () => labels("distribution", names);
  const of = (result, name) => ({...quantities[name], label: words()[name], groups: rowsOf(result.tables.summary), bars: rowsOf(result.tables.main)});

  function spread(run, name, result, width) {
    const {label, unit, write, columns, group, first, places, more, zero, open, title = b => `${write(b.low)} to ${write(b.high)}`, groups: every, bars} = of(result, name), [all] = every, none = bars.find(b => b.low === null)?.count ?? 0, rest = bars.filter(b => b.low !== null);
    if (!all?.n) return h("section", {class: "spread", "data-what": name}, h("h3", {}, label), h("p", {class: "quiet"}, `nothing ${here()}`));
    // A single group is the same as all of them
    const groups = every.length === 2 && every[1].n === all.n ? [all] : every, beside = width >= WIDE, room = beside ? Math.round((width - GAP) * PART) : width;
    const picture = same(rest) ? h("p", {class: "lead"}, one(all.n - none, write, all)) : !rest.length ? null : h("figure", {}, histogram({bars: rest, log: true, width: room, text: write, unit, colour: named("distribution", name).colour, label: `${label}, how the values are spread`, ...(places ? {places} : {}),
      marks: [{value: all.p50, text: `median ${write(all.p50)}`}, {value: all.p99, text: `99% ${within(write(all.p99))}`}], title, ...(open ? {onpick: open, hint: "click to list them"} : {})}));
    return h("section", {class: beside ? "spread beside" : "spread", "data-what": name}, h("h3", {}, label),
      h("div", {}, picture, more?.(run, all), none ? h("p", {class: "quiet"}, `${count(none)} more ${zero(none)}.`) : null),
      grid({rows: groups, columns: [{name: first, left: true, cell: r => r.group === "all" ? "all" : group(r.group)}, ...columns]}));
  }

  return {...card,
    each: words,
    ask: {...Object.fromEntries(names.map(name => [name, {metric: "distribution", params: {what: name}, what: () => words()[name]}])), ...ask},
    draw: (results, {run, width}) => [names.map(name => spread(run, name, results[name], width)), after?.(results)],
    table: results => names.map(name => {
      const {label, write, bars} = of(results[name], name);
      return {title: label, rows: bars, columns: [{name: "from", cell: r => r.low === null ? "" : write(r.low)}, {name: "to", cell: r => write(r.high)}, {name: "count", cell: r => count(r.count)}]};
    })};
}

export const tooShort = n => `took less than one step of the clock of the log, and ${n === 1 ? "is" : "are"} not in the plot`;
