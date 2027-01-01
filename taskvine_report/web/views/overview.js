// The page about the whole run, with what every core did, what happened, what its length was made of, and what stands out.

import {address, get, rowsOf} from "../core/api.js";
import {h, put} from "../core/dom.js";
import {inLog} from "../core/evidence.js";
import {coreTime, count, duration, id, level, list, percent, perSecond, size, some, stamp, stamped, upper} from "../core/format.js";
import {cardLink, cards, rows as rowsLink, to} from "../core/open.js";
import {state} from "../core/state.js";
import {named} from "../core/style.js";
import {headline, rich} from "../core/terms.js";
import {popup} from "../core/popup.js";
import {grid} from "../marks/table.js";
import {lastSteps, spec} from "./laststeps.js";
import {cardOf, missing, specs, viewOf, viewsOf} from "./page.js";
import {BAD, FAILED, failsLater, IN_USE, inQueue, leavesOf, total, lowHigh} from "./parts.js";
import {timeline} from "./timeline.js";

// ------------------------------------------------------------------------------------------------ what stands out

const ROW = {attempts: "attempt", sessions: "connection", transfers: "transfer", tasks: "task", libraries: ["library", "libraries"], waits: "wait", notices: "message"};
const rowsOfRule = r => { const [one, many] = [ROW[r.table]].flat(); return `List ${r.where === "{}" && r.rows > 1 ? "all " : "the "}${r.rows === 1 ? one : some(r.rows, one, many)}`; };
// Rules about attempts that were lost, which the timeline shows by their reasons
const LOST = ["workers_lost", "workers_reconnect", "tasks_fail"];

export const conclusions = {
  id: "what-stands-out",
  title: "What stands out",
  question: "Which facts of this run stand out?",
  about: ["Failed tasks come first, and then the largest share.  The share is the core time that a fact is about, as part of the core time of all connected workers.  The same core time can count in several facts.  A fact that is about no core time has the share of its own kind instead, such as the transfers between machines.  It stands behind the others when that is less than half.", "At each moment the tasks that wait ask for some cores, and up to that many of the idle ones are counted.  A task counts with the cores that it got when it was sent, and one that was never sent with one core.  No line of the log says this.", "The log does not say why something happened, and this report does not say it either."],
  ask: {found: {metric: "conclusions", whole: true}},
  facts: ({found}, run) => rowsOf(found.tables.main).map(r => fact(r, run)),
};

const explained = ({title, question, about}) => popup("i", h("div", {id: "facts-help"}, h("p", {}, h("b", {}, question)), about.map(text => h("p", {}, text))), {class: "info", title: `What ${title} shows`, "aria-label": `Explain ${title}`}).node;

// A fact as a view, with everything that the log has about it and the card that it came from, so that nothing else has to be looked for
function fact(r, run) {
  const length = run.run.duration_s, near = r.end - r.start >= 0.95 * length || r.end <= r.start ? null : [Math.max(0, Math.floor(r.start)), Math.min(length, Math.ceil(r.end))];
  const hosts = JSON.parse(r.hosts), view = JSON.parse(r.view), share = r.share > 0 ? percent(r.share, 1) : null, spec = specs[r.card];
  const make = () => {
    const told = new Set(), shown = spec ? cardOf(spec, run) : null;
    const node = h("article", {class: "fact", id: `fact-${r.rule}`, "aria-labelledby": "fact-title"}, h("header", {}, h("h2", {class: "headline", id: "fact-title"}, r.title), h("span", {class: "of-whole"}, "Whole run"), explained(conclusions)),
      h("div", {class: "facts with-lines"}, h("p", {}, rich(stamped(r.text, JSON.parse(r.moments)), hosts, told)), JSON.parse(r.details).map(text => h("p", {}, rich(text, hosts, told))),
        share ? h("p", {}, `${share} of the ${r.share_of}${r.cost_core_s ? `, ${coreTime(r.cost_core_s)}` : ""}.`) : null,
        h("p", {class: "links"}, near ? to({from: near[0], to: near[1]}, {card: `fact-${r.rule}`}, `Show only ${stamp(near[0])} to ${stamp(near[1])}`) : null,
          LOST.includes(r.rule) ? cardLink("overview", "timeline", `${cards.timeline}, coloured by reason`, undefined, {pick: {...state().pick, "timeline.colours": "reason"}}) : null, r.table !== null && r.rows > 0 ? rowsLink(r.table, JSON.parse(r.where), rowsOfRule(r), null) : null,
          r.lines.length ? inLog(run, r.lines.map(line => ({label: "evidence", line})), undefined, `${r.lines.length === 1 ? "Line" : "Lines"} ${list(r.lines.map(id))} of the log`) : null)),
      shown?.node);
    return {node, stop: () => shown?.stop()};
  };
  return {id: `fact-${r.rule}`, title: r.title, value: share, patch: view, make};
}

// The facts of a run, which the menu has below its views.  They are asked for once
const asked = new WeakMap();
export function factsOf(run) {
  if (!asked.has(run)) asked.set(run, get(address(run, "conclusions")).then(found => ({views: conclusions.facts({found}, run), checked: rowsOf(found.tables.checked)})));
  return asked.get(run);
}

// What was looked for without finding it, and the checks of the log itself
const checks = {id: "checks", title: "Other checks", made: run => {
  const body = h("div", {});
  factsOf(run).then(({checked}) => put(body, tables(run, checked)), error => put(body, h("p", {}, error.message)));
  return {node: h("section", {class: "card", id: "checks", "aria-labelledby": "checks-title"}, h("header", {}, h("h2", {id: "checks-title"}, "Other checks"), h("span", {class: "of-whole"}, "Whole run")), body), stop: () => {}};
}};
function tables(run, checked) {
  const wrong = run.checks.filter(c => !c.ok), rows = ["below the limit", "nothing to look at", "nothing found"].flatMap(state => checked.filter(r => r.state === state));
  return [wrong.length ? grid({title: `${count(wrong.length)} of ${count(run.checks.length)} checks of the log do not hold`, whole: true, rows: wrong, columns: [{name: "Check", left: true, cell: c => upper(c.name)}, {name: "Found", left: true, long: true, cell: c => c.found}]}) : null,
    grid({whole: true, nothing: "Every rule found something.", rows, columns: [{name: "Looked for", left: true, long: true, by: "about", cell: r => r.about}, {name: "Found", left: true, long: true, by: "state", cell: r => r.state === "nothing found" ? "nothing" : r.state === "below the limit" ? `below the limit, ${r.why.replace(/^[A-Z](?=[a-z])/, c => c.toLowerCase())}` : `nothing to look at, ${r.why}`}]})];
}

// --------------------------------------------------------------------------------------------------- the picture

const share = use => ({time}) => { const {data} = time.tables.main; return percent(data.share[data.use.indexOf(use)] ?? 0); };

export const picture = {
  id: "what-happened",
  title: "Cores, attempts and workers",
  question: "What were the cores used for, when did attempts end without success, and which workers left at that time?",
  ask: {
    use: {metric: "core_use"}, time: {metric: "core_time"},
    ended: {metric: "attempts_ended", params: {by: "result"}, where: {kind: ["workflow"]}},
    queue: {metric: "queue_ends", where: {kind: ["workflow"]}, what: "Tasks that ended in the queue"},
    workers: {metric: "workers_connected", what: "The numbers of workers"}, leaves: {metric: "joins_leaves", what: "The numbers of workers"},
  },
  leads: [["attempts", FAILED, "attempts without success", true], ["sessions", {}, "connections of workers"], ["transfers", {result: BAD}, "failed transfers", true]],
  tell: ({time, ended, queue}) => [queue.counted ? `${inQueue(queue)}.` : null, failsLater(rowsOf(time.tables.main).find(r => r.use === "lost")?.core_s > 0, ended)].filter(Boolean).join("  ") || null,
  rows: ({queue}) => [
    {id: "cores", label: "Cores", height: 168, nothing: "no worker was connected", lines: [
      ...["useful", "lost", "cancelled", "unfinished", "waiting", "other", "idle"].map(series => ({ask: "use", series, mark: "stack", optional: ["cancelled", "unfinished", "other"].includes(series), number: share(series)})),
      lowHigh("use", "in use", IN_USE),
      {ask: "use", series: "connected", mark: "line", dash: true, number: ({use}) => `mean ${level(whole(use, "connected"))}`},
    ]},
    {id: "attempts", label: "Attempts that ended", perBucket: true, height: 112, nothing: "no attempt ended", lines: [
      {ask: "ended", series: "success", mark: "bars", number: total("ended", "success")},
      {ask: "ended", series: "cancelled", mark: "bars", optional: true, number: total("ended", "cancelled")},
      {ask: "ended", series: "failed", mark: "bars", side: -1, number: total("ended", "failed")},
    ]},
    // Most runs have none of these, and then the row is not there
    ...(queue.counted ? [{id: "queue", label: "Tasks that ended in the queue", perBucket: true, height: 70, nothing: "no task ended in the queue", lines: ["cancelled", "failed"].map(series => ({ask: "queue", series, mark: "bars", side: series === "failed" ? -1 : 1, optional: true, number: total("queue", series)}))}] : []),
    {id: "workers", label: "Workers", height: 112, nothing: "no worker was connected", lines: ({leaves}) => [
      {ask: "workers", series: "connected", mark: "line", band: true, number: ({workers}) => `at most ${count(highest(workers, "connected"))}`},
      ...leavesOf(leaves),
    ]},
  ],
};

const pick = (result, series, column) => { const {data} = result.tables.whole; return data[column][data.series.indexOf(series)]; };
const whole = (result, series) => pick(result, series, "mean");
const highest = (result, series) => pick(result, series, "high");

// --------------------------------------------------------------------------------------------------- all numbers

export const mainNumbers = {
  id: "main-numbers",
  title: "All numbers",
  question: "How large was the run, and what came out of it?",
  whole: true,
  ask: {numbers: {metric: "numbers", whole: true, all: true}},
  draw: ({numbers}) => grid({whole: true, rows: rowsOf(numbers.tables.main), columns: [{name: "Number", left: true, cell: r => h("span", {title: r.about}, upper(named("numbers", r.name).label))}, {name: "Value", cell: r => value(r)},
    {name: "Made of", left: true, cell: r => r.whole === null ? "" : `${inUnit(r, r.part)} of ${inUnit(r, r.whole)}`}, {name: "What it is", left: true, long: true, cell: r => r.about}]}),
};
export const value = ({unit, value: v}) => v === null ? "not known" : unit === "share" ? percent(v, 1) : unit === "s" ? duration(v) : unit === "bytes" ? size(v) : unit === "per s" ? perSecond(v) : unit === "core s" ? coreTime(v) : level(v);
// What a share is made of.  The group says whether it is core time, a time, bytes, or a number of things
export const inUnit = (r, v) => r.group === "cores" ? coreTime(v) : r.group === "end" || r.name === "time without workers" ? duration(v) : r.name === "data from other workers" ? size(v) : count(v);

// The main chart of the run, below the sentence about how the run went
const main = {...viewOf(timeline), make: run => {
  const shown = cardOf(timeline, run);
  return {node: h("div", {}, h("p", {class: "headline"}, headline(run.headline), h("span", {class: "of-whole"}, "  Whole run")), shown.node), stop: shown.stop};
}};

export function overview(run) {
  const nothing = missing(run), {facts} = run, steps = run.counts.attempts ? [viewOf({...spec, made: lastSteps})] : [];
  const views = nothing ? viewsOf(run, null, []) : [main, ...[picture].map(viewOf), ...steps];
  return [...views, viewOf(mainNumbers), viewOf(checks), ...(facts?.views.length ? [{head: "What stands out"}, ...facts.views] : [])];
}
