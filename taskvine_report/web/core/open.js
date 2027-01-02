// Links to one thing.  Every place that names a task, a worker, a machine or a file is such a link, on all pages.  What it opens stands
// beside the page and in the address, so the page behind it stays as it is.

import {h} from "./dom.js";
import {id, stamp} from "./format.js";
import {cutName} from "./names.js";
import {addressOf, change, state} from "./state.js";

// The titles of the pages that there are, by their names, which main.js fills in
export const pages = {};
// The titles of the cards by their ids, which main.js fills in too
export const cards = {};
// The lists of the Explorer with their titles and pages, in the same way
export const lists = {};
export const KINDS = ["task", "attempt", "worker", "machine", "file", "moment"];

// What is open now as {kind, number}, or null.  A machine has its name in the place of the number
export function opened(open = state().open) {
  const [kind, ...rest] = (open ?? "").split("-"), text = rest.join("-"), number = kind === "machine" ? text : Number(text);
  return KINDS.includes(kind) && text && (kind === "machine" || Number.isFinite(number)) ? {kind, number} : null;
}

export const show = (kind, number) => change({open: `${kind}-${number}`});

// A link that changes the state by patch.  It has a real address, so it opens in a new tab as every link does, and only a plain click
// stays in this page.  card is the view to go to, and a page without one begins with its first.  The address is made again before it is used, since the rest of the state may have changed
export function to(patch, {card, ...attributes}, ...children) {
  if (card || "page" in patch) patch = {card: card ?? null, find: null, ...patch};
  const address = () => addressOf(patch), again = () => { node.href = address(); };
  const node = h("a", {class: "link", href: address(), ...attributes, onpointerdown: again, onfocus: again, onkeydown: again, onclick: event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    change(patch);
  }}, children);
  return node;
}

// A link to a task, a worker or a file by its number in the tables, or to a moment in seconds.  Without a text it is the
// number.  A number that the log does not say gives the text alone.
export function link(kind, number, text = kind === "moment" ? stamp(number, 0.01) : id(number)) {
  if (number === null || number === undefined) return text;
  const title = kind === "moment" ? `Show what was going on at ${stamp(number, 0.01)}` : `Open ${kind} ${id(number)}`;
  return to({open: `${kind}-${number}`}, {title, "data-key": `${kind}-${number}`}, text);
}

// A machine by its name, which text can cut short
export const machineLink = (host, text = host) => host === null || host === undefined ? "unknown" : link("machine", host, h("span", {class: typeof text === "string" && text.includes("…") ? "cut" : null, title: host}, text));

// A long name of a file, with its whole name at the pointer
export const fileLink = (file, name, most = 40) => link("file", file, name === null || name === undefined ? "unknown" : cutName(name, most));

// A link to a card of a page, with a window as in rows.  Without such a page there is no link.  view is what has to be
// chosen there, as names of the state
export const cardLink = (page, card, text, window, view = {}) => !pages[page] ? null : to({page, ...view, ...at(window)}, {card, title: `On the page ${pages[page]}`}, text, window ? ` from ${stamp(window[0])} to ${stamp(window[1])}` : over(window));
// A link that leaves the chosen time range says so, which css/page.css shows only while there is one
const over = window => window === null ? h("span", {class: "over-all"}, ", whole run") : null;
const at = window => window === undefined ? {} : {from: window?.[0] ?? null, to: window?.[1] ?? null};

// A link to the rows of a list in the Explorer.  where is {column: [values]} of that list, with null for a missing value, and
// window is a pair of seconds, null for the whole run, or left out to keep the one that is chosen.  keep leaves the filter of the page.
// ended is true for a number of things that ended in the window, and else it is of all that touch it
export const tableOf = (list, find = {}) => ({page: lists[list].page, card: null, find: {list, ...find}});
export const showRows = list => `Show these rows in ${lists[list].title}`;
export function rows(list, where, text, window, keep = false, ended = false) {
  return to({...tableOf(list, {pick: where, ...(ended ? {ended} : {})}), ...(keep ? {} : {where: {}}), ...at(window)}, {title: showRows(list)}, text, over(window));
}

// An attempt in the timeline, with everything about it beside the page
export const timelineLink = attempt => to({page: "overview", open: `attempt-${attempt}`}, {card: "timeline", title: `Show it in ${cards.timeline}`}, "timeline");
