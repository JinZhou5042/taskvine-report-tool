// The page about tasks and their attempts.

import {rowsOf} from "../core/api.js";
import {h} from "../core/dom.js";
import {inLog} from "../core/evidence.js";
import {brief, coreTime, count, duration, id, level, list, often, partOf, percent, size, some, stamp, within, took} from "../core/format.js";
import {called, cutName, shortNames} from "../core/names.js";
import {link, show} from "../core/open.js";
import {change, pick, state} from "../core/state.js";
import {named} from "../core/style.js";
import {COUNTS, wholeNumbers} from "../core/units.js";
import {here} from "../core/window.js";
import {graph} from "../marks/graph.js";
import {histogram, one, same} from "../marks/histogram.js";
import {bar, bars, grid} from "../marks/table.js";
import {viewsOf} from "./page.js";
import {againFailed, againGood, bothKinds, FAILED, failsLater, IDLE, inQueue, total, lowHigh} from "./parts.js";
import {oneByOne, panel, sideBySide} from "./inorder.js";
import {longest, openBar} from "./longest.js";
import {ofTimes, spreads, tooShort} from "./spreads.js";
import {howEnded, LOG, taskBecame, words} from "./words.js";

const STAGES = ["sent", "running", "ended there", "retrieval", "times not known"];
const mean = (series, ask = "load") => results => { const {data} = results[ask].tables.whole; return level(data.mean[data.series.indexOf(series)]); };
const running = ["runs and succeeds", "runs and fails", "runs and is not taken", "runs and never ends", "recovery runs", "waits for retrieval"];
const totals = result => Object.fromEntries(rowsOf(result.tables.totals).map(r => [r.series, r.count]));

export const load = {
  id: "attempts-over-time",
  title: "Attempts over time",
  question: "How many attempts were at the workers, how did they end, and how many tasks waited?",
  ask: {load: {metric: "load"}, ended: {metric: "attempts_ended", params: {by: "result"}, where: {kind: ["workflow"]}}, stages: {metric: "attempt_stages"}, sent: {metric: "attempts_sent"}},
  tell: ({load, ended}) => {
    const all = ended.counted, {data} = load.tables.whole, later = failsLater(data.mean[data.series.indexOf("runs and fails")] > 0, ended);
    return all ? `${howEnded(totals(ended), all)}.${later ? `  ${later}` : ""}` : `No attempt ended ${here()}.`;
  },
  rows: [
    {id: "running", label: "Attempts at the workers", height: 240, nothing: "no attempt was running", lines: [
      ...running.map(series => ({ask: "load", series, mark: "stack", optional: ["runs and is not taken", "runs and never ends", "recovery runs"].includes(series), number: mean(series)})),
      lowHigh("load", "at the workers", "at the workers, lowest to highest"),
      {ask: "load", series: "connected cores", mark: "line", dash: true, number: mean("connected cores")},
    ]},
    {id: "queue", label: "Waiting in the queue", height: 96, nothing: "no task was waiting", lines: ["queued tasks", "queued recovery"].map(series => (
      {ask: "load", series, mark: "stack", optional: series === "queued recovery", number: mean(series)}))},
    {id: "stages", label: "The same attempts by how far they were", height: 170, nothing: "no attempt was running", lines: STAGES.map(series => (
      {ask: "stages", series, mark: "stack", optional: !["running", "retrieval"].includes(series), number: mean(series, "stages")}))},
    {id: "sent", label: "Attempts sent, those after the first below the line", perBucket: true, height: 130, nothing: "no attempt was sent", lines: [
      {ask: "sent", series: "first", mark: "bars", number: total("sent", "first")}, {ask: "sent", series: "recovery", mark: "bars", optional: true, number: total("sent", "recovery")}, {ask: "sent", series: "again", mark: "bars", side: -1, number: total("sent", "again")}]},
  ],
};

const GOOD = ["success", "cancelled"];
export const ended = {
  id: "attempts-ended",
  title: "How attempts ended",
  question: "When did attempts end without success, and with which reason in the log?",
  about: ["The reason is what the log has about the end of an attempt.  For an attempt whose worker was gone the list of attempts also says how that connection ended.  No result taken means that the manager moved a task to its end after it had sent kill, or without the line that follows on a result."],
  ask: {...bothKinds("reason"), queue: {metric: "queue_ends", where: {kind: ["workflow"]}, what: "Tasks that ended in the queue"}},
  leads: [["attempts", FAILED, "attempts without success", true], ["attempts", {result: ["failed"], kind: ["recovery"]}, "attempts of recovery tasks without success", true]],
  tell: ({ended, again, queue}) => {
    if (!ended.counted && !again.counted) return queue.counted ? `${inQueue(queue)}.  No attempt at a worker ended ${here()}.` : `No attempt ended ${here()}.`;
    const reasons = Object.entries(totals(ended)).filter(([name, n]) => n && !GOOD.includes(name)), failed = reasons.reduce((sum, [, n]) => sum + n, 0), lost = totals(again).failed || 0;
    const main = ended.counted ? howEnded({failed, cancelled: totals(ended).cancelled}, ended.counted) : null, more = again.counted ? `${count(lost)} of ${some(again.counted, "recovery attempt")} ended without success` : null;
    const [[most, n] = []] = reasons;
    return `${[main, more].filter(Boolean).join(".  ")}.${!failed ? "" : n === failed ? `  The reason in the log is ${called("reason", most)}${n > 1 ? " for all of them" : ""}.` : `  The most common reason in the log is ${called("reason", most)}, ${often(n)}.`}${queue.counted ? `  ${inQueue(queue)}.` : ""}`;
  },
  rows: [{id: "ended", label: "Attempts", perBucket: true, height: 180, nothing: "no attempt ended", lines: ({ended}) => [
    {ask: "ended", series: "success", mark: "bars", number: total("ended", "success")}, {ask: "ended", series: "cancelled", mark: "bars", optional: true, number: total("ended", "cancelled")}, againGood,
    ...Object.keys(totals(ended)).filter(name => !GOOD.includes(name)).map(series => ({ask: "ended", series, fallback: "failed-3", mark: "bars", side: -1, number: total("ended", series)})), againFailed]}],
};

export const progress = {
  id: "progress",
  title: "Workflow progress",
  question: "How many tasks had succeeded at each time, and how long did the last ones take?",
  // Each step begins at its time with the number that was reached then
  ask: {progress: {metric: "progress", lines: ({total, tables: {main: {data}}}) => new Map([["success", data.success], ["failed", data.failed], ["cancelled", data.cancelled], ["all", data.time.map(() => total)]].map(([name, values]) => [name, {edges: data.time, value: values.slice(0, -1)}]))}},
  tell: ({progress}) => {
    if (!progress.total) return "There is no task.";
    const end = progress.tables.main.data.success.at(-1), all = `${partOf(end, progress.total, "task")} had succeeded at the end ${here(progress).replace("in", "of")}`;
    if (progress.total === 1) return `${all}.`;
    // Parts that were reached after the same time are one, the largest of them
    const marks = rowsOf(progress.tables.marks).filter(m => m.time !== null).map(m => [m.share, duration(m.time)]).filter(([, text], n, every) => every[n + 1]?.[1] !== text);
    return `${all}.${marks.length ? `  ${list(marks.map(([share, text], n) => `${share === 1 ? "all" : percent(share)} ${n ? "" : "of all tasks had succeeded "}after ${text}`))}.` : ""}`.replace("  all of all tasks", "  All tasks");
  },
  rows: [{id: "progress", label: "Tasks", height: 240, nothing: "there is no task", marks: ({progress}) => rowsOf(progress.tables.marks).filter(m => m.time !== null && m.share < 1).map(m => ({time: m.time, text: percent(m.share)})), lines: ({progress}) => [
    // A way in which tasks ended has its line also when they all did so at the very end
    ...[["success", "succeeded", "success"], ["failed", "failed", "failed"], ["cancelled", "no result taken", "cancelled"]].filter(([series]) => series === "success" || progress.tables.main.data[series].at(-1)).map(([series, label, colour]) => ({ask: "progress", series, label, colour, mark: "line", number: ({progress}) => count(progress.tables.main.data[series].at(-1))})),
    {ask: "progress", series: "all", label: "all tasks", colour: "limit", mark: "line", dash: true, number: ({progress}) => count(progress.total)},
  ]}],
};

const only = (name, value, text) => h("button", {type: "button", class: "link", title: `${value}, click to see only this ${name}`, onclick: () => change({where: {...state().where, [name]: [value]}})}, text);
const category = value => value === null ? "unknown" : only("category", value, cutName(value, 23));

export const categories = {
  id: "categories",
  title: "Categories of tasks",
  question: "Which kind of task takes the core time, and which one has attempts without success?",
  ask: {categories: {metric: "categories"}},
  draw: ({categories}) => {
    const rows = rowsOf(categories.tables.main).sort((p, q) => q.useful_core_s + q.lost_core_s - p.useful_core_s - p.lost_core_s), most = Math.max(...rows.map(r => r.useful_core_s + r.lost_core_s), 1e-9);
    if (!rows.length) return h("p", {class: "quiet"}, `No task or attempt ended ${here()}.`);
    return grid({rows, sort: "categories.sort", columns: [
      {name: "Category", left: true, by: "category", cell: r => category(r.category)},
      {name: "Tasks", by: "tasks", cell: r => count(r.tasks)}, {name: "Attempts", by: "attempts", cell: r => count(r.attempts)},
      {name: "Attempts without success", left: true, by: "failed_attempts", cell: r => r.failed_attempts ? `${count(r.failed_attempts)}, ${r.main_reason_attempts < r.failed_attempts ? `of these ${count(r.main_reason_attempts)} ` : ""}${called("reason", r.main_reason)}` : "0"},
      {name: "Core time with success", colour: "success", about: "Core time of attempts that succeeded", left: true, by: "useful_core_s", cell: r => bar([{value: r.useful_core_s, colour: "success"}, {value: r.lost_core_s, colour: "failed"}], most, coreTime(r.useful_core_s))},
      {name: "without success", colour: "failed", about: "Core time of attempts that ended without success", by: "lost_core_s", cell: r => r.lost_core_s ? coreTime(r.lost_core_s) : "0"},
      {name: "Median", by: "p50_s", cell: r => r.p50_s === null ? "" : took(r.p50_s)}, {name: "99% within", by: "p99_s", cell: r => r.p99_s === null ? "" : took(r.p99_s)}, {name: "Recovery", about: "Recovery tasks", by: "recovery", cell: r => count(r.recovery)}, {name: "its core time", about: "Core time of recovery tasks", by: "recovery_core_s", cell: r => r.recovery_core_s ? coreTime(r.recovery_core_s) : ""}]});
  },
};

// The tail of many attempts has few tasks, so the groups grow, with the same ends as on paper
const ENDS = [0, 1, 3, 10, 30, 100, 300, 1000, 3000, 10000, Infinity], NEARLY_ALL = 0.99;
export function triesInGroups(rows) {
  const most = rows.at(-1).attempts, ends = most <= 10 ? Array.from({length: most + 1}, (_, n) => n) : ENDS;
  return ends.map((to, n) => ({from: n ? ends[n - 1] + 1 : 0, to: Math.min(to, most)})).filter(({from, to}) => from <= to)
    .map(g => ({...g, inside: rows.filter(r => r.attempts >= g.from && r.attempts <= g.to)})).filter(g => g.inside.length)
    .map(({from, to, inside}) => ({from, to, tasks: inside.reduce((all, r) => all + r.tasks, 0), attempts: inside.reduce((all, r) => all + r.tasks * r.attempts, 0)}));
}
export const tries = {
  id: "tries",
  title: "Attempts for each task",
  question: "How often was a task sent, and which ones were sent most often?",
  about: ["Every sending counts as an attempt, also when the worker gave the task back.  TaskVine does not count those against the limit of retries."],
  ask: {tries: {metric: "tries"}},
  tell: ({tries}) => {
    const rows = rowsOf(tries.tables.main), once = rows.find(r => r.attempts === 1)?.tasks ?? 0;
    const never = rows.find(r => !r.attempts)?.tasks ?? 0, sent = n => `${n === 1 ? "was" : "were"} sent`, top = rows.at(-1);
    if (!rows.length || !top.attempts) return rows.length ? "No task was sent to a worker." : null;
    if (once === tries.counted) return `${partOf(once, once, "task")} ${sent(once)} once.`;
    return `${[`${once ? percent(once, tries.counted) : "None"} of ${some(tries.counted, "task")} ${sent(tries.counted)} once`, top.attempts > 1 ? `${some(top.tasks, "task")} ${sent(top.tasks)} ${often(top.attempts)}` : null, never ? `${count(never)} ${sent(never).replace(" sent", " never sent")}` : null].filter(Boolean).join(", ").replace(/, ([^,]*(?:,\d{3})*[^,]*)$/, ", and $1")}.`;
  },
  draw: ({tries}, {width}) => {
    const rows = rowsOf(tries.tables.main), most = rowsOf(tries.tables.most);
    if (!rows.length) return h("p", {class: "quiet"}, `no task ended ${here()}`);
    const once = rows.find(r => r.attempts === 1)?.tasks ?? 0, groups = once >= NEARLY_ALL * tries.counted ? [] : triesInGroups(rows), half = width >= 1100 && most.length && groups.length;
    const sent = ({from, to}) => !to ? "never sent" : from === to ? `sent ${often(to)}` : `sent ${count(from)} to ${count(to)} times`;
    return h("div", {class: half ? "split" : null}, !groups.length ? null : h("figure", {}, h("figcaption", {}, h("h3", {}, "Tasks by how often they were sent, and all attempts of these tasks")),
        bars(groups.map(g => ({label: sent(g), value: g.tasks, colour: "neutral", text: count(g.tasks), more: some(g.attempts, "attempt")})))),
      most.length ? grid({title: "Tasks that were sent most often", rows: most, columns: [
        {name: "Task", left: true, cell: r => link("task", r.task)}, {name: "Category", left: true, cell: r => category(r.category)},
        {name: "Attempts", cell: r => count(r.attempts)}, {name: "Without success", cell: r => count(r.failed)}, {name: "Time in these", cell: r => duration(r.lost_s)}, {name: "Result", left: true, cell: taskBecame}]}) : null);
  },
  table: ({tries}) => [{rows: rowsOf(tries.tables.main), columns: [{name: "Attempts", cell: r => r.attempts ? count(r.attempts) : "never sent"}, {name: "Tasks", cell: r => count(r.tasks)}]}],
};

const during = name => named("wait_states", name).label;
export const waits = {
  id: "waits",
  title: "Waiting tasks and idle cores",
  question: "What was the state of the run while tasks waited, and while cores were idle?",
  about: ["The time of a wait counts for every state that it passed, and the wait itself for the longest of them.  Each wait that ended in the time range counts with its whole length, also the part before the range.", "These are counts of what was true at the same time.  The cores in use are added up over all connected workers, from the lines about workers and attempts.  A free core does not have to fit a task.", "The log has no line about what the manager waits for before it sends a task.  A limit of a category, a start time, a feature of a worker, a blocked machine and the time after a result other than success leave none.  A task in the queue counts for idle cores with the cores that it got when it was sent."],
  ask: {waits: {metric: "wait_states", what: "The states of waiting tasks"}, idle: {metric: "idle_states", what: "The states of idle cores"}},
  tell: ({waits}) => {
    const rows = rowsOf(waits.tables.main).filter(r => r.seconds > 0);
    const [w] = rowsOf(waits.tables.whole), none = rowsOf(waits.tables.main).find(r => r.state === "no wait")?.waits ?? 0;
    return rows.length ? `${w.waits === 1 ? `The only wait in the queue lasted ${took(w.p50_s)}` : `Half of ${some(w.waits, "wait")} in the queue lasted ${took(w.p50_s)} or less, and the mean is ${took(w.mean_s)}`}.  ${percent(rows[0].share)} of the time in the queue passed while ${during(rows[0].state)}.${none ? `  ${some(none, "wait")} lasted 0 s by the clock of the log.` : ""}` : `No task waited ${here(waits)}.`;
  },
  draw: ({waits, idle}, {width}) => {
    const rows = rowsOf(waits.tables.main), again = rowsOf(waits.tables.whole).slice(1);
    return h("div", {class: width >= 1000 ? "split" : null}, !rows.some(r => r.seconds > 0) ? null : h("figure", {}, h("figcaption", {}, h("h3", {}, "Time in the queue, by the state at that time")), bars(rows.filter(r => r.seconds > 0).map(r => ({label: during(r.state), value: r.share, colour: "neutral", text: percent(r.share, 1)})), 1),
      again.map(r => h("p", {class: "quiet"}, `Recovery tasks are not in it.  They had ${some(r.waits, "wait")} with a median of ${took(r.p50_s)} and a mean of ${took(r.mean_s)}.`))),
      h("figure", {}, h("figcaption", {}, h("h3", {}, IDLE)), bars(rowsOf(idle.tables.time).map(r => ({...named("idle_states", r.state), value: r.share, text: percent(r.share ?? 0, 1), more: coreTime(r.core_s)})), 1)));
  },
  table: ({waits, idle}) => [{title: "Time in the queue", rows: rowsOf(waits.tables.main), columns: [{name: "State", left: true, cell: r => during(r.state)}, {name: "Share of the time", cell: r => r.share === null ? "" : percent(r.share, 1)}, {name: "Waits with this state for most of the time", cell: r => count(r.waits)}]},
    {title: IDLE, rows: rowsOf(idle.tables.time), columns: [{name: "State", left: true, cell: r => named("idle_states", r.state).label}, {name: "Core time", cell: r => coreTime(r.core_s)}, {name: "Share", cell: r => r.share === null ? "" : percent(r.share, 1)}]}],
};

const timeOf = (name, unit) => ({unit, write: duration, columns: ofTimes, first: "Category", group: value => value === "unknown" ? value : category(value), more: run => longest(run, name), zero: tooShort, open: found => openBar(name, found)});
export const spread = spreads({
  id: "times", room: 1500,
  title: "How long things took",
  question: "How long did tasks wait and run, and which of them took much longer than the others?",
  about: ["The end of the waiting is the time when the manager had finished sending the task.  When a task began and ended at the worker is by the clock of that worker, corrected with the times of its other messages.  A function call begins when the library gets it, and ends when the worker sees the end."],
  quantities: Object.fromEntries([["execution", "attempts"], ["waiting", "waits"], ["response", "tasks"], ["time until lost", "attempts"], ["retrieval", "attempts"]].map(([name, unit]) => [name, timeOf(name, unit)])),
  ask: {phases: {metric: "phases"}},
  after: ({phases}) => { const rows = rowsOf(phases.tables.main); return rows.some(r => r.n) ? grid({title: "All phases", rows, columns: [{name: "Phase", left: true, cell: r => named("phases", r.phase).label}, ...ofTimes]}) : null; },
});

export const order = oneByOne({
  id: "times-in-order", room: 700, kind: "task",
  title: "Every attempt in order",
  question: "How long did each attempt wait, run and hold on for its result, in the order of the submission?",
  about: ["An attempt has its place by the moment when it began to wait.  One without success has the time until it was lost, since the log does not say for how long it ran."],
  quantities: Object.fromEntries(["waiting", "execution", "retrieval", "response"].map(name => [name, {write: duration}])),
});

export const recovery = {
  id: "recovery",
  title: "Recovery and libraries",
  question: "How much core time did recovery tasks take, and how many libraries started?",
  about: ["TaskVine submits a recovery task when a task needs a temporary file of which no worker has a copy.  A wave is a group of recovery tasks that were submitted close to each other, which the log does not name.", "A library counts as started when the worker says that its process runs.  The log does not say when a library was ready for calls, which can be much later."],
  ask: {recovery: {metric: "recovery"}, libraries: {metric: "libraries"}},
  leads: [["attempts", {kind: ["recovery"]}, "attempts of recovery tasks"], ["libraries", {}, "libraries"]],
  tell: ({recovery}) => {
    const [w] = rowsOf(recovery.tables.whole);
    return w.tasks ? `${some(w.tasks, "recovery task")} in ${some(w.waves, "wave")} took ${percent(w.share)} of the core time of the run, and ${w.failed ? count(w.failed) : "none"} of their ${some(w.attempts, "attempt")} ended without success.` : `No recovery task was submitted ${here(recovery)}.`;
  },
  draw: ({recovery, libraries}, {run}) => {
    const waves = rowsOf(recovery.tables.main).sort((p, q) => q.core_s - p.core_s), most = Math.max(...waves.map(w => w.core_s), 1e-9), names = rowsOf(libraries.tables.main);
    return [waves.length ? grid({title: "Waves of recovery tasks", sort: "recovery.sort", first: "-core_s", rows: waves, columns: [
      {name: "Began", left: true, by: "start", cell: w => link("moment", w.start, stamp(w.start))}, {name: "Took", cell: w => took(w.end - w.start)},
      {name: "Tasks", by: "tasks", cell: w => count(w.tasks)}, {name: "Attempts", by: "attempts", cell: w => count(w.attempts)}, {name: "Without success", by: "failed", cell: w => count(w.failed)},
      {name: "Core time", left: true, by: "core_s", cell: w => bar([{value: w.core_s, colour: "recovery"}], most, coreTime(w.core_s))}, {name: "Workers lost before", about: "Workers that left in the minute before, and their machines", left: true, by: "workers_lost", cell: w => w.workers_lost ? [`${count(w.workers_lost)}, `, cutName(w.hosts, 44)] : "0"},
      {name: LOG, left: true, cell: w => inLog(run, [{label: "first submission of the wave", line: w.first_line}])}]}) : null, names.length ? grid({title: "Libraries", rows: names, columns: [
      {name: "Library", left: true, cell: r => words(r.name, 40)}, {name: "Sent", cell: r => count(r.sent)}, {name: "Started", cell: r => count(r.started)}, {name: "Never started", cell: r => count(r.failed)},
      {name: "Median time until the start", cell: r => r.start_p50_s === null ? "" : took(r.start_p50_s)}, {name: "Longest", cell: r => r.start_max_s === null ? "" : took(r.start_max_s)}, {name: "Calls", cell: r => count(r.calls)},
      {name: "Slots in use", cell: r => r.slot_use === null ? "" : percent(r.slot_use, 1)}]}) : null];
  },
};

const MOST_BOXES = 30;
export const feeds = {
  id: "dependencies",
  title: "Files between kinds of tasks",
  question: "Which kinds of tasks make the files that others need?",
  whole: true,
  ask: {feeds: {metric: "dependencies", whole: true}},
  draw: ({feeds}, {width}) => {
    const nodes = rowsOf(feeds.tables.nodes), edges = rowsOf(feeds.tables.edges), own = new Map(edges.filter(e => e.source === e.target).map(e => [e.source, e]));
    if (!edges.length) return h("p", {class: "quiet"}, "No task reads a file that another one made.");
    if (nodes.length > MOST_BOXES) return grid({rows: edges, columns: feedColumns});
    const titles = shortNames(nodes.map(n => n.category ?? "unknown"), 20);
    return graph({width, label: "Categories of tasks and the files between them", nodes: nodes.map(n => ({id: n.category, title: titles.get(n.category ?? "unknown"), bad: n.failed_attempts > 0,
      lines: [some(n.tasks, "task"), ...(n.failed_attempts ? [`${count(n.failed_attempts)} without success`] : []), ...(own.has(n.category) ? [`feeds itself, ${some(own.get(n.category).files, "file")}`] : [])]})),
      edges: edges.map(e => ({source: e.source, target: e.target, value: e.bytes, text: size(e.bytes), title: `${some(e.files, "file")}, ${size(e.bytes)}, read ${some(e.reads, "time")}`}))});
  },
  table: ({feeds}) => [{rows: rowsOf(feeds.tables.edges), columns: feedColumns}],
};
const feedColumns = [{name: "Made by", left: true, cell: e => words(e.source, 40)}, {name: "Read by", left: true, cell: e => words(e.target, 40)}, {name: "Files", cell: e => count(e.files)}, {name: "Size", cell: e => size(e.bytes)}, {name: "Reads", cell: e => count(e.reads)}];

// ------------------------------------------------------------------------------------------- what each task needs from others

const LINKS = {before: "How many other tasks made the files that a task reads", after: "How many other tasks read the files that a task made"};
export const links = {
  id: "links", room: 700,
  title: "Tasks that need each other",
  question: "From how many other tasks does each task need files, and how many need its own?",
  about: ["Another task counts once, however many files it gives.  Only tasks of the workflow are in it."],
  whole: true,
  ask: {links: {metric: "task_links", whole: true}},
  tell: ({links}) => { const [before, after] = rowsOf(links.tables.summary); return !links.counted ? "There is no task." : !before.max ? "No task reads a file that another one made." : `A task reads files of at most ${some(before.max, "other task")}, and at most ${some(after.max, "other task")} read the files of one.`; },
  draw: ({links}, {width}) => {
    const [before] = rowsOf(links.tables.summary), of = (table, name) => rowsOf(links.tables[table]).filter(r => r.direction === name);
    if (!before?.max) return null;
    return Object.entries(LINKS).map(([name, title]) => {
      const bars = of("bars", name), none = bars.find(b => b.low === null)?.count ?? 0, rest = bars.filter(b => b.low !== null), look = () => named("task_links", name), [all] = of("summary", name);
      return sideBySide(width, [
        room => h("figure", {}, h("figcaption", {}, h("h3", {}, title)), same(rest) ? h("p", {class: "lead"}, one(all.n - none, count, {...all, min: rest.find(b => b.count).low})) : histogram({bars: rest, log: true, width: room, text: count, places: COUNTS, unit: "tasks", colour: look().colour, label: title, title: wholeNumbers("other task"), marks: []}), none ? h("p", {class: "quiet"}, `${some(none, "more task")} ${none === 1 ? "has" : "have"} none.`) : null),
        room => panel({title: "For each task in the order of the submission", rows: of("order", name).map(r => ({...r, series: name})), size: all.n, width: room, look, kind: "task", write: count, places: COUNTS})]);
    });
  },
};

const middle = () => state().pick["groups.task"];
const showAround = task => pick("groups.task", String(task));
// The field for the task in the middle, which Enter or leaving it takes
const asked = task => h("p", {class: "choice"}, h("label", {}, h("span", {class: "quiet"}, "Around the task "), h("input", {type: "text", inputmode: "numeric", size: 9, value: task ?? "", onchange: event => { const number = event.target.value.replace(/\D/g, ""); if (number) showAround(Number(number)); }})));
export const groups = {
  id: "groups", room: 900,
  title: "Groups of tasks that share files",
  question: "Which tasks hang together by their files, and which ones stand around one task?",
  about: ["Two tasks are in one group when files lead from one to the other, over as many tasks as it takes.  Files of the program make no group."],
  whole: true,
  ask: {links: {metric: "task_links", whole: true}, near: {metric: "task_graph", whole: true, params: () => middle() ? {task: middle()} : {}}},
  again: ["pick"],
  tell: ({links}) => { const [w] = rowsOf(links.tables.whole), [largest] = rowsOf(links.tables.groups); return !largest ? "There is no task." : w.alone === links.counted ? "No two tasks share a file that one of them made." : `${some(links.counted, "task")} ${links.counted === 1 ? "is" : "are"} in ${some(w.groups, "group")}, and the largest one has ${some(largest.tasks, "task")}.${w.alone ? `  ${count(w.alone)} of the groups ${w.alone === 1 ? "is a single task" : "are single tasks"}.` : ""}`; },
  draw: ({links, near}, {width}) => {
    const [w] = rowsOf(links.tables.whole), [at] = rowsOf(near.tables.whole), nodes = rowsOf(near.tables.nodes), edges = rowsOf(near.tables.edges), sizes = rowsOf(links.tables.sizes);
    if (!links.counted || w.alone === links.counted) return null;
    const titled = at.task === null ? null : h("h3", {}, `${nodes.length === at.tasks ? `All ${some(at.tasks, "task")}` : `The ${some(nodes.length, "task")} nearest to task ${id(at.task)}, of ${count(at.tasks)}`} in group ${count(at.group)}`);
    return [h("div", {class: sizes.length > 1 ? "split" : null}, grid({title: w.groups > links.tables.groups.rows ? `The largest ${count(links.tables.groups.rows)} of ${count(w.groups)} groups` : "Groups", rows: rowsOf(links.tables.groups), columns: [
      {name: "Group", cell: g => h("button", {type: "button", class: "link", title: "Show its first task and those around it", onclick: () => showAround(g.task)}, count(g.group))}, {name: "Tasks", cell: g => count(g.tasks)}, {name: "with success", cell: g => count(g.succeeded)}, {name: "Attempts without success", cell: g => count(g.failed_attempts)},
      {name: "Files between them", cell: g => count(g.files)}, {name: "First submission", cell: g => link("moment", g.created, stamp(g.created))}, {name: "Last end", cell: g => g.done === null ? "" : link("moment", g.done, stamp(g.done))}, {name: "First task", cell: g => link("task", g.task)}]}),
      sizes.length > 1 ? grid({title: "How many groups have how many tasks", rows: sizes.toReversed(), columns: [{name: "Tasks", cell: r => count(r.tasks)}, {name: "Groups", cell: r => count(r.groups)}]}) : null),
    h("div", {class: "grid-of"}, titled, asked(at.task), at.task === null ? h("p", {class: "quiet"}, `The workflow has no task ${middle()}.`) : graph({width, small: 124, space: 10, label: "Tasks and the files between them",
      nodes: nodes.map(n => ({id: n.task, title: `Task ${id(n.task)}`, bad: n.failed_attempts > 0 || n.result === "failed", open: () => show("task", n.task), lines: [brief(n.category ?? "never sent", 15), n.ran_s === null ? named("task_result", n.result ?? "unfinished").label : `ran ${duration(n.ran_s)}`, [n.failed_attempts ? `${count(n.failed_attempts)} without success` : "", n.recoveries ? `${count(n.recoveries)} made again` : ""].filter(Boolean).join(", ")]})),
      edges: edges.map(e => ({source: e.source, target: e.target, value: e.bytes, text: size(e.bytes), title: `${e.files === 1 ? e.name : `${e.name} and ${count(e.files - 1)} more`}, ${size(e.bytes)}${e.waited_s === null ? "" : e.waited_s < 0 ? `, there ${duration(-e.waited_s)} after the first dispatch of the reader` : `, there ${duration(e.waited_s)} before the first dispatch of the reader`}`}))}))];
  },
  table: ({near}) => [{title: "Files between the tasks in the picture", rows: rowsOf(near.tables.edges), columns: [{name: "Made by", cell: e => link("task", e.source)}, {name: "Read by", cell: e => link("task", e.target)}, {name: "Files", cell: e => count(e.files)}, {name: "First of them", left: true, cell: e => words(e.name, 40)}, {name: "Size", cell: e => size(e.bytes)}, {name: "There before the first dispatch of the reader", cell: e => e.waited_s === null ? "" : e.waited_s < 0 ? "no" : duration(e.waited_s)}]}],
};

export const tasks = run => viewsOf(run, "tasks", [ended, waits, categories, spread, order, tries, progress, load, recovery, feeds, links, groups]);
