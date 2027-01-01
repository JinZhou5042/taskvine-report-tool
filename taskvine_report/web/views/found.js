// What the Explorer says about the rows that it found, and what it offers when it found none.

import * as api from "../core/api.js";
import {h} from "../core/dom.js";
import {brief, count, duration, some} from "../core/format.js";
import {change} from "../core/state.js";

// What a number in the search is in each list, and what its rows are about
const NUMBER = {tasks: "task", attempts: "task", waits: "task", workers: "worker", sessions: "worker", files: "file", transfers: "file", libraries: "instance", notices: "line"};
const RECOVERY = {tasks: "recovery tasks", attempts: "attempts of recovery tasks", waits: "waits of recovery tasks"};
const OF_FILES = ["files", "transfers"];
export const isNumber = text => /^#?(\d+|[1-9]\d{0,2}([ ,]\d{3})+)$/.test(text.trim());

// The range of a length, as a bar of a chart has it
export const range = ({from, to}) => from === null ? `less than ${duration(to)}` : to === null ? `${duration(from)} or more` : `${duration(from)} to ${duration(to)}`;

// What the search was taken for
function meant(list, search, words) {
  if (!search) return words ? `with "${brief(words, 60)}"` : null;
  const {by, kind, number} = search, text = `"${brief((search.text ?? "").replace(/^"(.*)"$/, "$1"), 60)}"`;
  if (by === "number") return kind === "line" ? `those of line ${number} of the log` : `those of ${OF_FILES.includes(list) && kind === "task" ? "the files of " : ""}${kind} ${number}`;
  return by === "parts" ? `with all parts of ${text} in one name` : `with ${text}`;
}

// The sentence above the rows
export function told(list, {matched, total, recovery, search}, {words, whole, ended, only = []}) {
  if (!total) return "";
  const rows = matched === total ? some(total, "row") : `${count(matched)} of ${some(total, "row")}`;
  const time = ended ? whole ? "only those that have ended" : "only those that ended in the time range" : whole ? null : "only those that touch the time range";
  const again = !recovery || matched === 1 ? null : `${recovery === matched ? "all" : count(recovery)} of them ${RECOVERY[list]}`;
  return `${[rows, ...only, time, meant(list, search, words), again].filter(Boolean).join(", ")}.`;
}

// More ways to read the words of the search, as [sentence, text of the link, search], so that nobody takes one thing for another
export function otherWays(list, {search, matched}, words) {
  if (!isNumber(words)) return [];
  const kind = NUMBER[list], number = words.replace(/\D/g, ""), here = `A number is ${kind === "instance" ? "an" : "a"} ${kind} here.`, out = [];
  if (search?.by === "text") out.push([/^0\d/.test(number) ? `A number with a 0 in front is looked for in names.` : `No ${kind} here has the number ${number}.`]);
  if (search?.in_text) out.push([`${some(search.in_text, "row")} ${search.in_text === 1 ? "has" : "have"} ${number} in a name or another word.`, "Show them", search.text]);
  if (OF_FILES.includes(list)) out.push([here, `Look for task ${number}`, `task ${number}`]);
  else if (!matched) out.push([here]);
  return out;
}
export const waysOf = (ways, find) => ways.map(([text, link, search]) => h("p", {class: "quiet"}, text, link ? [" ", h("button", {type: "button", class: "link", "data-key": link, onclick: () => find({search, start: 0})}, link), "."] : null));

// When the time range or a filter leaves nothing, the rows of the whole run that the search finds
export async function outside(run, list, words, signal) {
  const {matched} = await api.table(run, list, {search: words, size: 1}, signal);
  if (!matched) return null;
  return h("p", {}, `${some(matched, "row")} of the whole run ${matched === 1 ? "fits" : "fit"} the search, outside of the time range or the filter.  `,
    h("button", {type: "button", class: "link", "data-key": "whole run", onclick: () => change({from: null, to: null, where: {}, find: {list, search: words}})}, "Search the whole run"), ".");
}
