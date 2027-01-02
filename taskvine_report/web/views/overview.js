// The page about the whole run, with what every core did, what happened, what its length was made of, and what stands out.

import {address, get, rowsOf} from "../core/api.js";
import {chart, row} from "../core/charts.js";
import {h} from "../core/dom.js";
import {inLog} from "../core/evidence.js";
import {coreTime, count, duration, id, level, list, percent, perSecond, size, some, stamp, stamped, upper} from "../core/format.js";
import {cardLink, cards, pages, rows as rowsLink, to} from "../core/open.js";
import {state} from "../core/state.js";
import {named} from "../core/style.js";
import {headline, rich} from "../core/terms.js";
import {grid} from "../marks/table.js";
import {lastSteps, spec} from "./laststeps.js";
import {cardOf, missing, viewOf, viewsOf} from "./page.js";
import {BAD, FAILED, failsLater, inQueue} from "./parts.js";
import {timeline} from "./timeline.js";

// ------------------------------------------------------------------------------------------------ what stands out

const ROW = {attempts: "attempt", sessions: "connection", transfers: "transfer", tasks: "task", libraries: ["library", "libraries"], waits: "wait", notices: "message"};
const rowsOfRule = r => { const [one, many] = [ROW[r.table]].flat(); return `List ${r.where === "{}" && r.rows > 1 ? "all " : "the "}${r.rows === 1 ? one : some(r.rows, one, many)}`; };
// Rules about attempts that were lost, which the timeline shows by their reasons
const LOST = ["workers_lost", "workers_reconnect", "tasks_fail"];

export const conclusions = {
  id: "what-stands-out",
  title: "Key Findings",
  question: "Which facts of this run stand out?",
  about: ["Failed tasks come first, and then the largest share.  The share is the core time that a fact is about, as part of the core time of all connected workers.  The same core time can count in several facts.  A fact that is about no core time has the share of its own kind instead, such as the transfers between machines.  It stands behind the others when that is less than half.", "At each moment the tasks that wait ask for some cores, and up to that many of the idle ones are counted.  A task counts with the cores that it got when it was sent, and one that was never sent with one core.  No line of the log says this.", "The log does not say why something happened, and this report does not say it either."],
  whole: true,
  ask: {found: {metric: "conclusions", whole: true, all: true}},
  early: true,
  draw: ({found}, {run}) => { const all = rowsOf(found.tables.main); return h("div", {class: "all-facts"}, all.length ? all.map(r => article(r, run)) : h("p", {}, "None of the rules found something.")); },
};

// A fact with everything that the log has about it, and a link to the chart that it came from
function article(r, run) {
  const length = run.run.duration_s, near = r.end - r.start >= 0.95 * length || r.end <= r.start ? null : [Math.max(0, Math.floor(r.start)), Math.min(length, Math.ceil(r.end))];
  const hosts = JSON.parse(r.hosts), view = JSON.parse(r.view), share = shareOf(r), told = new Set();
  return h("article", {class: "fact", id: `fact-${r.rule}`, "aria-labelledby": `fact-${r.rule}-title`}, h("h3", {id: `fact-${r.rule}-title`}, r.title),
    h("div", {class: "facts with-lines"}, h("p", {}, rich(stamped(r.text, JSON.parse(r.moments)), hosts, told)), JSON.parse(r.details).map(text => h("p", {}, rich(text, hosts, told))),
      share ? h("p", {}, `${share} of the ${r.share_of}${r.cost_core_s ? `, ${coreTime(r.cost_core_s)}` : ""}.`) : null,
      h("p", {class: "links"}, r.card && pages[r.page] && cards[r.card] ? to({page: r.page, ...view}, {card: r.card, title: `On the page ${pages[r.page]}`}, cards[r.card]) : null, near ? to({from: near[0], to: near[1]}, {card: `fact-${r.rule}`}, `Show only ${stamp(near[0])} to ${stamp(near[1])}`) : null,
        LOST.includes(r.rule) ? cardLink("overview", "timeline", `${cards.timeline}, coloured by reason`, undefined, {pick: {...state().pick, "timeline.colours": "reason"}}) : null, r.table !== null && r.rows > 0 ? rowsLink(r.table, JSON.parse(r.where), rowsOfRule(r), null) : null,
        r.lines.length ? inLog(run, r.lines.map(line => ({label: "evidence", line})), undefined, `${r.lines.length === 1 ? "Line" : "Lines"} ${list(r.lines.map(id))} of the log`) : null)));
}
const shareOf = r => r.share > 0 ? percent(r.share, 1) : null;

// The facts of a run as entries of the menu and of the bill, which stand beside the picture of the run and below the view that each of them came from.  They are asked for once
const asked = new WeakMap();
export function factsOf(run) {
  if (!asked.has(run)) asked.set(run, get(address(run, "conclusions")).then(found => rowsOf(found.tables.main).map(r => ({id: `fact-${r.rule}`, title: r.title, patch: {page: "overview"}, value: shareOf(r), rule: r.rule, costs: r.cost_core_s > 0, page: r.page, of: r.card}))));
  return asked.get(run);
}

// What was looked for without finding it, and the checks of the log itself
export const checks = {
  id: "checks",
  title: "Rules and Log Checks",
  question: "What else was looked for, and does the log agree with itself?",
  whole: true,
  ask: {found: {metric: "conclusions", whole: true, all: true}},
  draw: ({found}, {run}) => tables(run, rowsOf(found.tables.checked)),
};
function tables(run, checked) {
  const wrong = run.checks.filter(c => !c.ok), rows = ["below the limit", "nothing to look at", "nothing found"].flatMap(state => checked.filter(r => r.state === state));
  return [wrong.length ? grid({title: `${count(wrong.length)} of ${count(run.checks.length)} checks of the log do not hold`, whole: true, rows: wrong, columns: [{name: "Check", left: true, cell: c => upper(c.name)}, {name: "Found", left: true, long: true, cell: c => c.found}]}) : null,
    grid({whole: true, nothing: "Every rule found something.", rows, columns: [{name: "Looked for", left: true, long: true, by: "about", cell: r => r.about}, {name: "Found", left: true, long: true, by: "state", cell: r => r.state === "nothing found" ? "nothing" : r.state === "below the limit" ? `below the limit, ${r.why.replace(/^[A-Z](?=[a-z])/, c => c.toLowerCase())}` : `nothing to look at, ${r.why}`}]})];
}

// --------------------------------------------------------------------------------------------------- the picture

export const picture = {
  ...chart("run-overview"),
  leads: [["attempts", FAILED, "failed attempts", true], ["sessions", {}, "connections of workers"], ["transfers", {result: BAD}, "failed transfers", true]],
  tell: ({states, ended, queue}) => [queue.counted ? `${inQueue(queue)}.` : null, failsLater(rowsOf(states.tables.time).find(r => r.state === "failed")?.core_s > 0, ended)].filter(Boolean).join("  ") || null,
  // Most runs have no task that ended in the queue, and then its row is not there
  rows: ({queue}) => Object.entries({cores: 168, attempts: 112, queue: 70, workers: 112}).filter(([name]) => name !== "queue" || queue.counted).map(([name, height]) => row("run-overview", name, height)),
};

// --------------------------------------------------------------------------------------------------- the manager

// Only a run with a performance log beside its debug log has it
export const managerTime = {
  ...chart("manager-time"),
  about: ["Polling and waiting is the time in which the manager looked for news of the workers and waited for it.  It is the closest that the log has to idle time."],
  tell: ({time}) => { const [most] = rowsOf(time.tables.time).filter(r => r.spent_s > 0).sort((p, q) => q.spent_s - p.spent_s); return most ? `${upper(named("manager_time", most.series).label)} took ${percent(most.share)} of the time of the manager, ${duration(most.spent_s)}.` : null; },
  rows: ({time}) => !time.tables.time.data.spent_s.some(v => v > 0) ? [] : [
    row("manager-time", "parts", 190, {number: ({time}, name) => { const r = rowsOf(time.tables.time).find(r => r.series === name); return `${percent(r.share)}, ${duration(r.spent_s)}`; }}),
    row("manager-time", "capacity", 130),
  ],
};

// --------------------------------------------------------------------------------------------------- all numbers

export const mainNumbers = {
  id: "main-numbers",
  title: "Run Statistics",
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
const main = {...viewOf(timeline), make: (run, early) => {
  const shown = cardOf(timeline, run, early);
  return {node: h("div", {}, h("p", {class: "headline"}, headline(run.headline), h("span", {class: "of-whole"}, "  Whole run")), shown.node), stop: shown.stop};
}};

export function overview(run) {
  const nothing = missing(run), steps = run.counts.attempts ? [viewOf({...spec, made: lastSteps})] : [];
  const views = nothing ? viewsOf(run, null, []) : [main, viewOf(picture), ...(run.performance ? [viewOf(managerTime)] : []), ...steps];
  return [...views, viewOf(conclusions), viewOf(mainNumbers), viewOf(checks)];
}
