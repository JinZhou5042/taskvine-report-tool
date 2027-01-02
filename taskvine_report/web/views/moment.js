// The state of the cluster at one moment, and what happened in the seconds around it.

import {about, address, filtered, get, linesBetween, rowsOf} from "../core/api.js";
import {NAMES} from "../core/card.js";
import {choice} from "../core/choice.js";
import {h} from "../core/dom.js";
import {inLog, inLogFrom} from "../core/evidence.js";
import {count, duration, id, level, list, moment as since, otherStamp, percent, size, some, stamp} from "../core/format.js";
import {called} from "../core/names.js";
import {link, machineLink, rows, show} from "../core/open.js";
import {change, state} from "../core/state.js";
import {named} from "../core/style.js";
import {shown} from "../core/window.js";
import {bars} from "../marks/table.js";
import {gone, plural, swatch} from "./words.js";

export const AROUND = [1, 10, 60, 300, 1800];
const MOST = 60, FEW = 6;
// As much around the moment as about a bar of the charts covers, so a click on a bar shows what it counts
export const fitting = ([a, b]) => AROUND.find(n => n >= (b - a) / 200) ?? AROUND.at(-1);

const what = (one, many = `${one}s`) => n => plural(n, one, many);
const COUNTED = {"attempt failed": what("attempt failed", "attempts failed"), "transfer failed": what("transfer failed", "transfers failed"), "library failed": what("library failed", "libraries failed"),
  "recovery task submitted": what("recovery task was submitted", "recovery tasks were submitted"), message: what("message of the manager", "messages of the manager"), "worker joined": what("worker connected", "workers connected"), "attempt sent": what("attempt was sent", "attempts were sent"),
  "attempt succeeded": what("attempt succeeded", "attempts succeeded"), "attempt cancelled": what("attempt ended with the result not retrieved", "attempts ended with the result not retrieved"), "task submitted": what("task was submitted", "tasks were submitted"),
  "task failed in the queue": what("task failed in the queue", "tasks failed in the queue"), "task ended in the queue": what("task ended in the queue with the result not retrieved", "tasks ended in the queue with the result not retrieved"),
  "attempt finished": what("attempt was finished at its worker", "attempts were finished at their workers"), "transfer asked for": what("transfer was asked for", "transfers were asked for"), "transfer worked": what("transfer worked", "transfers worked"), "transfer without an answer": what("transfer ended without an answer", "transfers ended without an answer"),
  "library sent": what("library was sent", "libraries were sent"), "library started": what("library started", "libraries started"), "library ended": what("library ended", "libraries ended"), "file deleted": what("file was deleted by the program", "files were deleted by the program")};

const colour = e => e.what === "worker left" ? named("joins_leaves", e.text === "reason not known" ? "unknown" : e.text, "failed-3").colour : ["attempt failed", "task failed in the queue"].includes(e.what) ? named("attempts_ended", e.text?.replace(" of a recovery task", ""), "failed-3").colour
  : e.what === "attempt succeeded" ? "success" : e.what === "recovery task submitted" ? "recovery" : e.hurts ? "failed-3" : "neutral";

// The reason of a failure in the words of all pages
const said = ({what, text}) => ["attempt failed", "task failed in the queue"].includes(what) && text ? text.replace(/^(.*?)( of a recovery task)?$/, (_, reason, more = "") => called("reason", reason) + more) : text;

function tells(e) {
  const why = e.text ? `, ${said(e)}` : "", place = e.worker === null ? null : [" at ", link("worker", e.worker, `worker ${id(e.worker)}`)];
  switch (e.what) {
    case "attempt failed": return ["Task ", link("task", e.task), " failed", place, why];
    case "task failed in the queue": return ["Task ", link("task", e.task), " failed in the queue", why];
    case "task ended in the queue": return ["Task ", link("task", e.task), " ended in the queue with the result not retrieved"];
    case "attempt succeeded": return ["Task ", link("task", e.task), " succeeded", place];
    case "attempt cancelled": return ["Task ", link("task", e.task), " ended with the result not retrieved", place];
    case "attempt sent": return ["Task ", link("task", e.task), " was sent", e.worker === null ? null : [" to ", link("worker", e.worker, `worker ${id(e.worker)}`)]];
    case "task submitted": return ["Task ", link("task", e.task), " was submitted"];
    case "recovery task submitted": return ["Recovery task ", link("task", e.task), " was submitted", e.file === null ? null : [", to make ", link("file", e.file, `file ${id(e.file)}`), " again"]];
    case "worker left": return [link("worker", e.worker, `Worker ${id(e.worker)}`), ` ${gone(why === ", reason not known" ? "unknown" : e.text)}`, h("span", {class: "quiet"}, ", ", e.host === null ? "machine not known" : machineLink(e.host))];
    case "worker joined": return [link("worker", e.worker, `Worker ${id(e.worker)}`), " connected", h("span", {class: "quiet"}, ", ", e.host === null ? "machine not known" : machineLink(e.host))];
    case "transfer failed": return ["A transfer of ", link("file", e.file, e.file === null ? "a standard output" : `file ${id(e.file)}`), e.worker === null ? null : [" to ", link("worker", e.worker, `worker ${id(e.worker)}`)], " failed", why];
    case "library failed": return ["A library failed", place, why];
    default: return e.text ?? "";
  }
}

// How many workers had how much of their cores in use
function use(n) {
  const [all, part, none] = ["all cores", "some cores", "no core"].map(k => n(`workers with ${k} in use`)), one = n("workers") === 1;
  if (all === n("workers")) return `${one ? "It" : "Each of them"} had all cores in use`;
  if (none === n("workers")) return `${one ? "It" : "Each of them"} had no core in use`;
  return list([[all, "had all cores in use"], [part, "had some of the cores in use"], [none, "had none in use"]].filter(([k]) => k).map(([k, did], m) => `${m ? count(k) : some(k, "worker")} ${did}`));
}

export async function moment(run, t, signal) {
  const window = shown(), around = AROUND.includes(state().around) ? state().around : fitting(window), {where, left} = filtered((await about()).moment.filters, state().where);
  const end = run.run.duration_s, [{tables}, inThem] = await Promise.all([get(address(run, "moment", {params: {at: t, around, most: MOST}, where}), signal), linesBetween(run, Math.max(0, t - around), Math.min(end, t + around), signal).catch(error => { if (error.name === "AbortError") throw error; return {first: null}; })]);
  const now = Object.fromEntries(rowsOf(tables.now).map(r => [r.what, r.value])), cores = rowsOf(tables.cores), states = rowsOf(tables.states), moving = rowsOf(tables.moving), running = rowsOf(tables.running), events = rowsOf(tables.events), counts = rowsOf(tables.around);
  const n = name => now[name], instant = [Math.max(0, t - 0.001), t + 0.001], length = run.run.duration_s, exact = Math.min(1, around / 100);
  const go = (d, text) => h("button", {type: "button", disabled: t + d < 0 || t + d > length, onclick: () => show("moment", Number((t + d).toFixed(3)))}, text);
  const filters = Object.keys(state().where);

  const node = [
    h("p", {class: "quiet"}, otherStamp(t, exact)), h("p", {class: "steps-of"}, go(-around, `${duration(around)} earlier`), go(around, `${duration(around)} later`)),
    t >= length ? h("p", {class: "alert"}, `This is the last line of the log.${run.run.complete ? "" : "  The log stops here without an end of the manager."}`) : null,
    filters.length ? h("p", {class: "quiet"}, `Only what the filter leaves${left.length ? `, which cannot be limited to a ${left.map(name => NAMES[name] ?? name).join(" or a ")} here` : ""}.  Transfers and messages are for all categories.`) : null,

    h("h3", {}, "Cores"), n("workers") ? [
      h("p", {}, `${some(n("connected cores"), "core")} at ${some(n("workers"), "worker")} on ${some(n("machines"), "machine")}.  ${use(n)}.`),
      bars(cores.filter(r => r.cores > 0).map(r => ({label: named("core_states", r.use).label, value: r.share, colour: named("core_states", r.use).colour, text: level(r.cores), more: percent(r.share, 1)})), 1)]
      : h("p", {class: "quiet"}, "No worker was connected."),

    h("h3", {}, "Attempts"), h("p", {}, `${list([["running", "ran"], ["sent", `${plural(n("attempts sent"), "was", "were")} dispatched and not started`], ["ended there", "had ended, which the manager did not know yet"], ["retrieval", "had finished and waited for the manager"], ["times not known", `${plural(n("attempts times not known"), "was", "were")} there, and the log does not say since when ${plural(n("attempts times not known"), "it", "they")} ran`]].filter(([k]) => n(`attempts ${k}`)).map(([k, did]) => `${count(n(`attempts ${k}`))} ${did}`)) || "No attempt was at a worker"}.`),
    running.length ? [h("p", {class: "quiet"}, running.length > FEW ? "The ones that were sent first" : "All of them"), h("ul", {class: "events"}, running.slice(0, FEW).map(a => h("li", {}, h("span", {class: "when"}, duration(t - a.since)), h("span", {}, swatch(named("core_states", a.result === "success" ? a.kind === "recovery" ? "recovery" : "success" : ["unfinished", "cancelled"].includes(a.result) ? a.result : "failed").colour), " Task ", link("task", a.task), `, attempt ${count(a.try)}, at `, link("worker", a.worker, `worker ${id(a.worker)}`))))),
      h("p", {}, rows("attempts", {}, "Show all in Log Records", instant))] : null,

    h("h3", {}, "Tasks in the queue"), states.length ? [h("p", {}, `${some(n("tasks waiting"), "task")} waited, the longest for ${duration(t - Math.min(...states.map(c => c.since)))}.  Below is the state of the run for the largest part of each wait.`),
      bars(states.map(c => ({label: named("wait_states", c.state).label, value: c.tasks, colour: "neutral", text: count(c.tasks), more: c.recovery ? `${count(c.recovery)} recovery` : ""}))), h("p", {}, rows("waits", {}, "Show all in Log Records", instant))] : h("p", {class: "quiet"}, "No task was waiting."),

    h("h3", {}, "Transfers under way"), moving.length ? [h("ul", {class: "events"}, moving.map(m => h("li", {}, h("span", {class: "when"}, count(m.transfers)), h("span", {}, `${named("routes", m.route).label}, ${named("routes", m.purpose).label}`, h("span", {class: "quiet"}, `, ${m.bytes === null ? "size not known" : size(m.bytes)}`))))), h("p", {}, rows("transfers", {}, "Show all in Log Records", instant))] : h("p", {class: "quiet"}, "No data was moving."),

    h("h3", {}, "What happened around it"), choice("Before and after", Object.fromEntries(AROUND.map(s => [s, duration(s)])), () => String(around), s => change({around: Number(s)}, "replace")).node,
    counts.length ? h("ul", {class: "counts"}, counts.map(c => h("li", {class: c.hurts ? null : "quiet"}, swatch(colour(c)), " ", h("b", {}, count(c.count)), ` ${c.what === "worker left" ? `${plural(c.count, "worker")} ${gone(c.text === "reason not known" ? "unknown" : c.text, c.count)}` : `${COUNTED[c.what](c.count)}${c.text ? `, ${said(c)}` : ""}`}`))) : null, lines(run, inThem, counts.length, filters.length, signal),
    events.length ? [h("p", {class: "quiet"}, tables.events.rows === MOST ? `The ${count(events.length)} that are nearest to the moment, failures first` : "In the order of the log"),
      h("ul", {class: "events"}, events.map(e => h("li", {class: e.hurts ? null : "calm"}, link("moment", e.time, h("span", {class: "when"}, offset(e.time - t, exact))), h("span", {}, swatch(colour(e)), " ", tells(e), " ", inLog(run, [{label: e.what, line: e.line}], signal)))))] : null];
  return {title: `At ${stamp(t, exact)}`, node: h("div", {class: "moment"}, node)};
}

// How many lines the log has, whatever this page knows of them
function lines(run, {first, last}, kinds, filtered, signal) {
  const nothing = filtered ? "Of what the filter leaves, this page found nothing to count" : "This page found nothing to count";
  if (first === null) return kinds ? null : h("p", {class: "quiet"}, `${nothing}, and it could not count the lines of the log in these seconds.`);
  if (last < first) return h("p", {class: "quiet"}, "The log has no line in these seconds.");
  const n = last - first + 1;
  return [h("p", {class: "quiet"}, `${kinds ? "" : `${nothing}.  `}The log has ${some(n, "line")} in these seconds${filtered ? ", with those that the filter leaves out" : ""}.`), inLogFrom(run, first, last, signal, n === 1 ? "Show it" : "Show them")];
}

const offset = (d, exact) => Math.abs(d) < exact / 2 ? "now" : `${since(Math.abs(d), exact)} ${d < 0 ? "before" : "after"}`;
