// Words for things that more than one page tells about, the same everywhere.

import {h} from "../core/dom.js";
import {brief, count, duration, list, partOf, percent, stamp} from "../core/format.js";
import {called, shorten, tail} from "../core/names.js";
import {machineLink} from "../core/open.js";
import {ink, named} from "../core/style.js";

export const swatch = (colour, look = "") => h("i", {class: `swatch ${look}`, style: {"--ink": ink(colour)}});

// The colour of an attempt by what became of it, as in the timeline
export const colourOf = a => named("core_states", a.result === "success" ? a.kind === "recovery" ? "recovery" : "success" : ["unfinished", "cancelled"].includes(a.result) ? a.result : "failed").colour;
// An attempt fails, and a task fails
const ended = (a, kind) => `${called(kind, a.result)}${a.result === "failed" && a.reason ? `, ${called("reason", a.reason)}` : ""}`;
export const became = a => ended(a, "result"), taskBecame = t => t.result === "unfinished" && t.done != null ? "result not in the log" : ended(t, "task_result");
export const outcome = a => [swatch(colourOf(a)), " ", became(a)], taskOutcome = t => [swatch(colourOf(t)), " ", taskBecame(t)];

// What became of n connections, for a sentence
export function gone(reason, n = 1) {
  const be = n === 1 ? "was" : "were";
  return {lost: `${be} lost`, "send failed": `${be} lost when a task was sent`, kicked: `${be} closed after failed transfers`, "keeps failing": `${be} closed for giving tasks back`, "too slow": `${be} closed for the run time of a task`, "no heartbeat": `${be} closed without a sign of life`, "bad message": `${be} closed after a message that the manager could not read`,
    evicted: `${be} closed by the manager on purpose`, rejected: `${be} turned away at the beginning`, "turned away": `${be} turned away when max-workers was reached`, released: `${be} told to disconnect`, "idle exit": "asked to leave after a time without tasks", "disk full": "ended when the worker used more disk than it offered", "memory full": "ended when the worker used more memory than it offered",
    "disk error": "ended when the disk was smaller than the worker had offered", "wall time": "ended at the end of the time of the worker", vacated: "ended when the worker got a signal", "never used": "never got a task", "stayed to the end": `${be} still connected at the end`, unknown: "ended, and the log has no reason"}[reason];
}

// The connections that did not end by plan, {lost, closed, stopped, unknown}, counted in the same groups everywhere, also in the lane of the axis
export function unplanned({lost, closed, stopped, unknown = 0}, all) {
  const parts = [[lost, "lost"], [closed, "closed by the manager"], [stopped, "ended by the worker"], [unknown, "ended and the log has no reason"]].filter(([n]) => n).map(([n, how]) => `${n === all ? n === 1 ? "" : "all " : `${count(n)} `}${how}`);
  return parts.length ? list(parts) : "no unplanned end";
}

export const whyLeft = s => called("left_reason", s.left === null ? null : s.left_reason);
export const leftColour = s => s.left === null ? "neutral" : named("joins_leaves", s.left_reason, "failed-3").colour;

// How the attempts that ended did so, from their numbers by result
export function howEnded({failed = 0, cancelled = 0}, all) {
  if (!failed) return cancelled ? `${partOf(cancelled, all, "attempt")} ended with the result not retrieved${cancelled < all ? ", and the others succeeded" : ""}` : `${partOf(all, all, "attempt")} succeeded`;
  return `${partOf(failed, all, "attempt")} failed${failed < all ? `, ${percent(failed, all)}` : ""}${cancelled ? `, and ${count(cancelled)} with the result not retrieved` : ""}`;
}

// The head of the column with the lines, which must not break
export const LOG = "In\u00a0the\u00a0log";

// A time that the log may not say
export const time = (t, exact = 0.01) => t === null ? "not in the log" : stamp(t, exact);
export const long = seconds => seconds === null ? "not known" : duration(seconds);
// A long name is cut, and a click on it shows all of it, which a finger can do too
export const words = (value, most = 40) => value === null ? "unknown" : value.length > most ? h("span", {class: "cut", title: value, onclick: event => { event.target.textContent = value; }}, brief(value, most)) : value;
// The end of a name tells machines apart.  Where there is little room the part that all of them share is left out, which is end, and
// then the beginning is cut
// The detail of an attempt.  For a limit the log has it as {"memory":[100,"MB"]}
export const detailOf = text => { if (!text?.startsWith("{")) return text; try { return list(Object.entries(JSON.parse(text)).map(([name, [most, unit]]) => `${name.replaceAll("_", " ")} limit ${most} ${unit}`)); } catch { return text; } };
export const machine = (host, most = 34, end = null) => machineLink(host, host === null || end === null ? brief(host, most) : tail(shorten(host, end), most));
export const plural = (n, one, many = `${one}s`) => n === 1 ? one : many;
export const all = (total, shown, which = "the first ") => total > shown ? `, ${which}${count(shown)} of ${count(total)}` : "";
