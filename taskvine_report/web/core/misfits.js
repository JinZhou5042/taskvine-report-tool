// What the address asks for and this run does not have, as sentences.  Without them an old or a mistyped link would show something else
// without a word.

import {address, get} from "./api.js";
import {NAMES} from "./card.js";
import {list} from "./format.js";
import {called} from "./names.js";
import {lists, opened, pages} from "./open.js";
import {state} from "./state.js";
import {isWhole, length} from "./window.js";

const quoted = text => `"${text}"`;

function page() {
  const {page: name} = state();
  return Object.hasOwn(pages, name) ? null : `There is no page ${quoted(name)}, so this is the page ${pages.overview}.`;
}

function time(q) {
  if (!q.has("from") && !q.has("to")) return null;
  const from = Number(q.get("from") || (q.get("to") ? 0 : NaN)), to = Number(q.get("to") || (q.get("from") ? Infinity : NaN)), all = from <= 0 && to >= length();
  return !isWhole() || all ? null : "The time range in the address does not fit this run, so the whole run is shown.";
}

function listOf(q) {
  const {find} = state();
  if (q.has("find") && !find) return `The list in the address cannot be read, so this is the list ${lists.tasks}.`;
  return find && !Object.hasOwn(lists, find.list) ? `There is no list ${quoted(find.list)}, so this is the list ${lists.tasks}.` : null;
}
const beside = q => q.get("open") && !opened() ? `The address asks for ${quoted(q.get("open"))} beside the page, which nothing has as its name.` : null;

// The values that no attempt of the whole run has
async function filter(run, q) {
  const {where} = state(), names = Object.keys(where);
  if (!names.length) return q.has("where") && q.get("where") !== "{}" ? ["The filter in the address cannot be read, so nothing is left out."] : [];
  const {data} = (await get(address(run, "choices"))).tables.main, there = new Set(data.filter.map((name, n) => `${name} ${data.value[n]}`));
  return names.flatMap(name => {
    if (!Object.hasOwn(NAMES, name)) return [`There is no filter ${quoted(name)}, so it has no effect.`];
    const none = where[name].filter(value => !there.has(`${name} ${value}`));
    return none.length ? [`No attempt in this run has the ${NAMES[name]} ${list(none.map(value => quoted(called(name, value))))}.`] : [];
  });
}

export async function misfits(run) {
  const q = new URLSearchParams(location.search);
  return [page(), time(q), listOf(q), beside(q), ...await filter(run, q).catch(() => [])].filter(Boolean);
}
