// One attempt with all that the log says about it, and the lines of the log.

import * as api from "../core/api.js";
import {h} from "../core/dom.js";
import {evidence} from "../core/evidence.js";
import {brief, count, duration, id, level, some, stamp, otherStamp} from "../core/format.js";
import {called} from "../core/names.js";
import {link, machineLink, to} from "../core/open.js";
import {change, state} from "../core/state.js";
import {ink, named} from "../core/style.js";
import {detailOf} from "./words.js";

const MOST = 400;                       // tries that are listed
const colour = a => named("core_states", a.result === "success" ? a.kind === "recovery" ? "recovery" : "success" : ["unfinished", "cancelled"].includes(a.result) ? a.result : "failed").colour;
const words = a => a.result === "success" ? "succeeded" : a.result === "unfinished" ? "had not finished when the log ended" : `${called("result", a.result)}${a.reason ? `, ${called("reason", a.reason)}` : ""}`;

// The attempts at one place of the picture, which the timeline says before it opens one of them
let together = [];
export const atOnePlace = attempts => { together = attempts; };

function list(title, rows, now, text) {
  // The open one is in sight when there are many
  requestAnimationFrame(() => { for (const one of document.querySelectorAll('.tries [aria-current="true"]')) { const box = one.closest("ul"); box.scrollTop = one.offsetTop - box.offsetTop - box.clientHeight / 2; } });
  return h("div", {class: "tries"}, h("p", {class: "quiet"}, title), h("ul", {}, rows.map(r => h("li", {}, to({open: `attempt-${r.attempt}`}, {"data-key": `attempt-${r.attempt}`, "aria-current": r.attempt === now.attempt ? "true" : null, title: `${words(r)}, ${brief(r.category, 60)}, sent at ${stamp(r.dispatched, 0.01)}`},
    h("i", {class: "swatch", style: {"--ink": ink(colour(r))}}), text(r))))));
}

export async function attempt(run, n, signal) {
  const ask = (where, more) => api.table(run, "attempts", {where: JSON.stringify(where), ...more}, signal), others = together.includes(n) ? together : [];
  const [a] = api.rowsOf(await ask({attempt: [n]}));
  if (!a) return {title: `Attempt ${id(n)}`, node: h("p", {}, "There is no such attempt.")};
  const [tries, near, sessions] = await Promise.all([ask({task: [a.task]}, {sort: "try", size: MOST}), others.length > 1 ? ask({attempt: others}, {size: MOST}) : null, api.table(run, "sessions", {where: JSON.stringify({session: [a.session]})}, signal)]), [{worker}] = api.rowsOf(sessions);
  const at = t => t == null ? "not in the log" : [stamp(t, 0.001), h("span", {class: "quiet"}, `, ${otherStamp(t, 0.001)}`)];
  const only = (name, value, text) => h("button", {type: "button", class: "link", title: `Show only this ${name}`, onclick: () => change({where: {...state().where, [name]: [value]}})}, text);
  const facts = [
    ["Category", a.category === null ? "unknown" : only("category", a.category, a.category)], ["Machine", machineLink(a.host)], ["Worker", [link("worker", worker), " ", only("worker", String(worker), "show only this worker")]], ["Cores", level(a.cores)],
    ["Sent", at(a.dispatched)], ["Began", at(a.exec_start)], ["Ended at the worker", a.exec_end == null ? "not in the log" : [at(a.exec_end), a.ran_s == null ? null : h("span", {class: "quiet"}, `, after ${duration(a.ran_s)}`)]],
    [a.result === "success" ? "Result at the manager" : "Given up", a.end == null ? "not in the log" : at(a.end)], ...(a.detail ? [["Detail", detailOf(a.detail)]] : []), ...(a.exit_code != null ? [["Exit code or signal", String(a.exit_code)]] : [])];
  return {title: [link("task", a.task, `Task ${id(a.task)}`), `, attempt ${count(a.try)} of ${count(tries.matched)}`], node: [
    h("p", {class: "lead"}, h("i", {class: "swatch", style: {"--ink": ink(colour(a))}}), ` ${words(a)[0].toUpperCase()}${words(a).slice(1)}.`),
    a.kind === "recovery" ? h("p", {class: "quiet"}, "A recovery task, which makes a lost file again.") : null,
    h("dl", {}, facts.map(([name, value]) => h("div", {}, h("dt", {class: "quiet"}, name), h("dd", {}, value)))),
    tries.matched > 1 ? list(`All ${some(tries.matched, "attempt")} of this task`, api.rowsOf(tries), a, r => count(r.try)) : null,
    near ? list(`${some(near.matched, "attempt")} at this place of the picture`, api.rowsOf(near), a, r => `task ${id(r.task)}`) : null,
    h("h3", {}, "In the debug log"),
    evidence(run, [{label: "sent", line: a.dispatched_line}, {label: "finished at the worker", line: a.finished_line}, {label: a.result === "success" ? "result at the manager" : "given up", line: a.end_line}, {label: "reason", line: a.reason_line}], signal)]};
}
