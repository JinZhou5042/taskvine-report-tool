// The rows behind the card Task Time Distributions, which are the ones of a bar and the longest one of all.

import * as api from "../core/api.js";
import {busy} from "../core/card.js";
import {h} from "../core/dom.js";
import {duration, id} from "../core/format.js";
import {link, to} from "../core/open.js";
import {change, state} from "../core/state.js";
import {isWhole, shown} from "../core/window.js";

// For each time the list of the Explorer that has it, its column there, and what else a row needs so that the card counts it
const LISTS = {
  execution: {list: "attempts", column: "ran_s", pick: {result: ["success"]}},
  "time until lost": {list: "attempts", column: "until_lost_s", pick: {result: ["failed"]}},
  waiting: {list: "waits", column: "seconds", pick: {}},
  response: {list: "tasks", column: "response_s", pick: {}},
  retrieval: {list: "attempts", column: "until_result_s", pick: {}},
};

// The card leaves recovery tasks out unless the filter asks for a kind
const rowsOfCard = what => ({...LISTS[what].pick, ...(state().where.kind ? {} : {kind: ["workflow"]})});

function inList(what, more = {}) {
  const {list, column} = LISTS[what];
  return {page: "explorer", find: {list, pick: {...rowsOfCard(what), ...more}, ended: true, sort: `-${column}`}};
}

const last = new Map();         // the last answer of each time, {key, row}

// Opens the rows of one bar
export const openBar = (what, {low, high}) => change(inList(what, {[LISTS[what].column]: {from: low, to: high}}));

// A sentence with the longest one, which comes after the card was drawn and has its room before
export function longest(run, what) {
  const {list, column} = LISTS[what], node = h("p", {class: "longest"}, "\u00a0");
  const window = isWhole() ? {} : {from: shown()[0], to: shown()[1]}, where = JSON.stringify({...state().where, ...rowsOfCard(what)});
  const name = r => list === "attempts" ? [link("attempt", r.attempt, `attempt ${id(r.try)} of task ${id(r.task)}`)] : list === "waits" ? ["before ", link("task", r.task, `attempt ${id(r.try)} of task ${id(r.task)}`)] : [link("task", r.task, `task ${id(r.task)}`)];
  const query = {...window, where, ended: 1, sort: `-${column}`, size: 1}, key = JSON.stringify([run.version, list, query]);
  const fill = row => node.replaceChildren(...row ? [h("span", {}, `The longest one is ${duration(row[column])}, `, name(row), ".  "), to(inList(what), {title: "Show these rows in Log Records"}, "List all, the longest first"), "."] : []);
  if (last.get(what)?.key === key) { fill(last.get(what).row); return node; }               // a print waits for nothing
  busy(1);
  api.table(run, list, query).then(found => { const [row] = api.rowsOf(found); last.set(what, {key, row}); fill(row); }, () => node.replaceChildren()).finally(() => busy(-1));                 // the bars do not need this sentence
  return node;
}
