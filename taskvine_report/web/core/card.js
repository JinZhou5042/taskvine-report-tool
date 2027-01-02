// The frame of every chart, with its fact, its title, the explanation, the table and the notes.

import {h, put} from "./dom.js";
import {exporting} from "./export.js";
import {about} from "./api.js";
import {duration, some} from "./format.js";
import {rows} from "./open.js";
import {popup} from "./popup.js";
import {headline, termsIn} from "./terms.js";
import {fail} from "./trouble.js";

// What a filter is called
export const NAMES = {kind: "kind", result: "result", reason: "reason", category: "category", host: "machine", worker: "worker"};

let open = 0;
// Work that is still going on.  The attribute is for tests and for measuring.
export function busy(change) {
  open += change;
  document.documentElement.dataset.busy = open;
}

// A part that loads gets a mark after a moment, and when it takes long it says so in words.  Gives the function for the end of it
export function whileLoading(mark, say) {
  const timers = [setTimeout(mark, 120), setTimeout(say, 1000)];
  return () => timers.forEach(clearTimeout);
}

// whole is a sentence for a card that stays on the whole run, or true for the usual one.  It is seen as soon as a window is chosen, beside
// the title, so that the charts below do not move away from the pointer that chooses it
const WHOLE = "Whole run";

// The fact that tell gives stands first and large, and the title below it names the chart.  The question and about are in the explanation.
// room is about how high the card will be, so that before the first numbers come not all cards of a page look as if they were on the screen
export function card({id, title, question, metrics, onTable, onAgain, leads, run, room, whole, each, about: more = []}) {
  const file = exporting(id, run, each?.());
  const plot = h("div", {class: "plot"}), table = h("div", {class: "table", hidden: true, id: `${id}-table`}), help = h("div", {class: "help", id: `${id}-help`});
  const told = h("p", {class: "told", hidden: true}), notes = h("div", {class: "notes"}), limits = h("div", {class: "limits"}), wrong = h("div", {class: "wrong", hidden: true});
  const late = h("p", {class: "late quiet", role: "status", hidden: true}, "Loading the numbers");
  let last = null;
  const numbers = onTable && h("button", {type: "button", "aria-pressed": "false", onclick: () => {
    table.hidden = !table.hidden;
    plot.hidden = !table.hidden;
    numbers.setAttribute("aria-pressed", String(!table.hidden));
    if (!table.hidden) onTable();
  }}, "Table");
  const figure = popup("Export", file.panel, {fill: file.fill}), explained = popup("i", help, {class: "info", title: `What ${title} shows`, "aria-label": `Explain ${title}`,
    fill: async () => help.replaceChildren(h("p", {}, h("b", {}, question)), ...more.map(text => h("p", {}, text)), ...explain(await about(), metrics, last), meanings(node))});
  figure.node.hidden = true;
  file.known.then(known => { figure.node.hidden = !known; });
  const lists = (leads ?? []).map(([list, where, text, ended, some]) => ({node: rows(list, where, `List the ${text}`, undefined, true, ended), some}));          // some says from the numbers whether there are any
  // A check of the log that does not hold is said once, in the view of the checks.  The cards that it touches have a small mark
  const mark = h("button", {type: "button", class: "touched", hidden: true, title: "A check of the log does not hold for these numbers", onclick: () => dispatchEvent(new CustomEvent("checks"))}, "check");
  const node = h("section", {class: "card", id, "aria-labelledby": `${id}-title`},
    h("header", {}, h("div", {}, h("h2", {id: `${id}-title`}, title), whole ? h("span", {class: whole === true ? "of-whole" : "of-whole over-all"}, whole === true ? WHOLE : whole) : null, mark), h("div", {class: "actions"}, numbers, figure.node, explained.node)),
    told, late, wrong, limits, plot, table, notes, lists.length ? h("p", {class: "links"}, lists.map(({node}) => node)) : null);
  if (room) node.style.minHeight = `${room}px`;
  return {
    node, plot, table,
    tell: text => { told.hidden = !text; put(told, text ? headline(typeof text === "string" ? text[0].toUpperCase() + text.slice(1) : text) : null); },
    note: (lines, results = null) => { last = results; if (results) for (const {node, some} of lists) node.hidden = !!some && !some(results); mark.hidden = !lines.some(line => line.check); for (const [place, above] of [[limits, true], [notes, false]]) place.replaceChildren(...lines.filter(line => !line.check && !!line.above === above).map(({text}) => h("p", {class: "quiet"}, text))); },
    // how is "mark", or "words" when it takes long, or null at the end
    loading: how => { node.classList.toggle("loading", !!how); node.setAttribute("aria-busy", String(!!how)); late.hidden = how !== "words"; },
    fail: error => fail(wrong, error, onAgain)};
}

// What the card counts, how long a step of its charts is, and from which messages of the log it is made
function explain(all, metrics, results) {
  const used = [...new Set(metrics)].map(name => all[name]), sources = [...new Set(used.flatMap(({sources}) => sources))].sort();
  const steps = [...new Set(Object.values(results ?? {}).map(r => r.bucket_s).filter(Boolean))].map(duration);
  return [...new Set(used.map(({counts}) => counts))].map(text => h("p", {}, text)).concat(
    steps.length ? h("p", {}, `Each step of the charts is ${steps.join(" or ")} long.  A line or an area shows the mean of a step, and a bar counts what happened in it.`) : [],
    h("p", {}, `Made from ${some(sources.length, "message")} of the debug log.`), h("ul", {}, sources.map(source => h("li", {}, h("code", {}, source)))));
}

// The words of TaskVine that the card shows, with what they mean
function meanings(node) {
  const found = termsIn(node.textContent);
  return found.length ? h("dl", {}, found.flatMap(([word, meaning]) => [h("dt", {}, word), h("dd", {}, meaning)])) : "";
}

// What a metric says about itself, the things that are not shown and the checks that do not hold.  What does not follow the filter stands above
// the numbers, since a table below it can be long
export function notesOf(results) {
  const out = new Map();
  for (const r of Object.values(results)) {
    const of = r.params?.what ? r.what : null;            // one of several quantities in a card
    for (const [n, why] of r.left_out) out.set(`${of} ${why}`, {text: `Not shown${of ? ` in ${of}` : ""}, ${n === 1 ? why.replace(/^(recovery )?(attempt|task|transfer|worker|check|value|event)s/, "1 $1$2") : `${n.toLocaleString("en-US")} ${why}`}.`});
    for (const name of r.failed_checks) out.set(name, {check: name});
  }
  const left = new Map();
  for (const {left: names = [], what = "These numbers", metric, total} of Object.values(results)) if (names.length && !(metric === "queue_ends" && !total)) left.set(what, new Set([...(left.get(what) || []), ...names]));
  for (const [what, names] of left) out.set(what, {above: true, text: `${what} cannot be limited to a ${[...names].map(name => NAMES[name] ?? name).join(" or a ")}, so they do not follow that part of the filter.`});
  return [...out.values()];
}
