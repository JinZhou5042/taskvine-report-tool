// One task, one worker, one machine or one file with everything that the log says about it.  Each part leads on to the others.

import {address, get} from "../core/api.js";
import {h} from "../core/dom.js";
import {inLog} from "../core/evidence.js";
import {brief, coreTime, count, duration, id, level, list, often, percent, size, some, stamp, otherStamp} from "../core/format.js";
import {called, domain} from "../core/names.js";
import {fileLink, link, rows, show, timelineLink} from "../core/open.js";
import {change, state} from "../core/state.js";
import {named} from "../core/style.js";
import {names, small} from "../marks/small.js";
import {bars, grid} from "../marks/table.js";
import {read} from "../marks/timeplot.js";
import {all, became, colourOf, detailOf, gone, LOG, long, machine, outcome, swatch, taskOutcome, leftColour, time, whyLeft, words} from "./words.js";

const wide = () => Math.max(280, (document.querySelector(".side-body")?.clientWidth || 480) - 32);
const facts = list => h("dl", {}, list.filter(Boolean).map(([name, value]) => h("div", {}, h("dt", {class: "quiet"}, name), h("dd", {}, value))));
const ask = (run, kind, n, signal) => get(`/runs/${run.id}/details/${kind}/${encodeURIComponent(n)}?v=${run.version}`, signal);
const when = t => t === null ? "not in the log" : [link("moment", t, stamp(t, 0.01)), h("span", {class: "quiet"}, `, ${otherStamp(t)}`)];
const none = text => h("p", {class: "quiet"}, text);

// ---------------------------------------------------------------------------------------------------------- a task

const WAITS = {empty_s: "no worker", full_s: "all in use", free_s: "some free"};
const why = w => { const parts = Object.entries(WAITS).filter(([part]) => w[part] > 0).sort(([p], [q]) => w[q] - w[p]); return parts.length ? parts.map(([part, state]) => `${duration(w[part])} ${named("wait_states", state).label}`).join(", ") : "no time"; };

export async function task(run, n, signal) {
  const {task: t, recovers, attempts, waits, inputs, outputs, users, again, path_s} = await ask(run, "task", n, signal), ends = domain(attempts.rows.map(a => a.host).filter(Boolean));
  const result = {success: "succeeded", failed: `failed${t.reason ? `, ${called("reason", t.reason)}` : ""}`, cancelled: t.attempts ? "ended with the result not retrieved" : "ended with the result not retrieved, and it was never sent", unfinished: "had not finished when the log ended"}[t.result];
  return {title: `${t.kind === "recovery" ? "Recovery task" : "Task"} ${id(t.task)}`, node: [
    h("p", {class: "lead"}, swatch(named("core_states", t.result === "success" ? t.kind === "recovery" ? "recovery" : "success" : ["unfinished", "cancelled"].includes(t.result) ? t.result : "failed").colour), ` It ${result}, ${t.attempts ? `after ${some(t.attempts, "attempt")}` : "with no attempt"}${t.failed_attempts ? `, ${count(t.failed_attempts)} of them failed` : ""}.`),
    path_s ? h("p", {}, `It has ${duration(path_s)} of the critical path.`) : null,
    facts([["Category", t.category === null ? "not known, it was never sent" : t.category], t.command === null ? null : ["Command", h("code", {}, t.command)], t.library === null ? null : ["Library", t.library],
      recovers ? ["Makes again", fileLink(recovers.file, recovers.name)] : null, ["Submitted", [when(t.created), " ", inLog(run, [{label: "submitted", line: t.created_line}], signal)]], ["Result", t.done === null ? "not in the log" : [when(t.done), " ", inLog(run, [{label: "end", line: t.done_line}, {label: "reason", line: t.reason_line}], signal)]],
      ["In the queue", long(t.waited_s)], ["In failed attempts", long(t.lost_s)], t.exit_code === null ? null : ["Exit code or signal", String(t.exit_code)], t.max_tries === null ? null : ["Tries allowed", count(t.max_tries)]]),

    h("h3", {}, `Attempts${all(attempts.total, attempts.rows.length)}`), attempts.total ? grid({narrow: true, rows: attempts.rows, columns: [
      {name: "", cell: a => count(a.try)}, {name: "Result", left: true, long: true, cell: a => [outcome(a), a.detail && !a.reason?.includes(a.detail) ? h("span", {class: "quiet"}, `, ${brief(detailOf(a.detail), 60)}`) : null, a.failed_there ? h("span", {class: "quiet failed-there"}, `.  Between these two lines of the log ${some(a.failed_there, "transfer")} to this worker failed, ${a.failed_inputs === a.failed_there ? a.failed_there === 1 ? "which was of its input" : "all of its inputs" : a.failed_inputs ? `${count(a.failed_inputs)} of them of its inputs` : "none of them of its inputs"}`) : null]}, {name: "Worker", left: true, cell: a => [link("worker", a.worker), h("br", {}), machine(a.host, 14, ends)]},
      {name: "Sent", cell: a => link("moment", a.dispatched, stamp(a.dispatched))}, {name: "Took", cell: a => h("span", {title: a.ran_s === null ? "The log does not say how long it ran" : `It ran for ${duration(a.ran_s)}`}, a.end === null ? "no end" : duration(a.end - a.dispatched))},
      {name: LOG, left: true, cell: a => [inLog(run, [{label: "sent", line: a.dispatched_line}, {label: "finished at the worker", line: a.finished_line}, {label: a.result === "success" ? "result at the manager" : "given up", line: a.end_line}, {label: "reason", line: a.reason_line}, {label: "the first failed transfer to this worker in between", line: a.failed_line ?? null}], signal, "lines"), h("br", {}), timelineLink(a.attempt)]}]}) : none("It was never sent to a worker."),

    h("h3", {}, `Waits${all(waits.total, waits.rows.length)}`), waits.total ? grid({narrow: true, rows: waits.rows, columns: [{name: "Before attempt", cell: w => count(w.try)}, {name: "Began", cell: w => link("moment", w.start, stamp(w.start))}, {name: "Took", cell: w => duration(w.seconds)}, {name: "State of the run", left: true, long: true, cell: w => `${why(w)}${{"given up": ", then it was given up", "run ended": ", until the run ended"}[w.ended] ?? ""}`}]}) : none("It never waited."),

    h("h3", {}, `Inputs and who made them${all(inputs.total, inputs.rows.length)}`), inputs.total ? grid({narrow: true, rows: inputs.rows, columns: [{name: "File", left: true, cell: f => fileLink(f.file, f.path ?? f.name ?? f.sandbox, 30)}, {name: "Size", cell: f => size(f.bytes)},
      {name: "Made by", left: true, cell: f => f.producer === null ? h("span", {class: "quiet"}, "no task") : ["task ", link("task", f.producer), f.producer_category ? h("span", {class: "quiet"}, ", ", words(f.producer_category, 18)) : null]},
      {name: "No new transfer", cell: f => `${count(f.cached)} of ${count(f.attempts)}`}, {name: "Lost", cell: f => f.times_lost ? often(f.times_lost) : ""}]}) : none("The log names no input file of it."),

    h("h3", {}, `Outputs${all(outputs.total, outputs.rows.length)}`), outputs.total ? grid({narrow: true, rows: outputs.rows, columns: [{name: "File", left: true, cell: f => fileLink(f.file, f.path ?? f.name ?? f.sandbox, 36)}, {name: "Size", cell: f => size(f.bytes)}, {name: "Read by", cell: f => some(f.readers ?? 0, "task")}, {name: "Lost", cell: f => f.times_lost ? often(f.times_lost) : ""}]}) : none("The log names no output file of it."),
    again.total ? h("p", {}, `${some(again.total, "recovery task")} made an output again, `, again.rows.slice(0, 10).map((r, k) => [k ? ", " : "", link("task", r.task)]), again.total > 10 ? " and more" : "", ".") : null,
    h("h3", {}, `Tasks that used its outputs${all(users.total, users.rows.length)}`), users.total ? grid({narrow: true, rows: users.rows, columns: [{name: "Task", left: true, cell: u => link("task", u.task)}, {name: "Category", left: true, cell: u => words(u.category, 28)}, {name: "Result", left: true, cell: u => taskOutcome({...u, reason: null})}, {name: "File", left: true, cell: u => link("file", u.file)}]}) : none("No task read them."),
  ]};
}

// -------------------------------------------------------------------------------------------------------- a worker

const states = ["success", "recovery", "failed", "cancelled", "unfinished", "waiting", "idle"];

// What a worker and a machine have in common
async function coresOf(run, life, where, label, signal) {
  if (!(life[1] > life[0])) return none("It was connected for no time.");
  const found = read(await get(address(run, "core_states", {window: life, where}), signal));
  const lines = states.filter(name => found.get(name)?.value.some(v => v > 0)).map(name => ({...found.get(name), ...named("core_states", name), mark: "stack"})).concat({...found.get("connected"), ...named("core_states", "connected"), mark: "line", dash: true});
  return h("figure", {}, h("figcaption", {}, names(lines)), small({run: run.run, lines, window: life, width: wide(), label, clicked: t => show("moment", Number(t.toFixed(2)))}));
}
const inUse = w => ["Cores in use", w.core_s ? `${percent(w.busy_core_s, w.core_s)} of ${coreTime(w.core_s)}` : "it never had a core"];
const connections = (run, list, signal, worker) => [h("h3", {}, `Connections and how they ended${all(list.total, list.rows.length)}`), grid({narrow: true, rows: list.rows, columns: [...(worker ? [{name: "Worker", left: true, cell: s => link("worker", s.worker)}] : []),
  {name: "Connected", cell: s => link("moment", s.connected, stamp(s.connected))}, {name: "Connection Time", cell: s => duration(s.end - s.connected)}, {name: "Ended", left: true, cell: s => [swatch(leftColour(s)), " ", whyLeft(s)]}, {name: "Attempts", cell: s => count(s.attempts)},
  {name: LOG, left: true, cell: s => inLog(run, [{label: "connected", line: s.connected_line}, {label: "reason", line: s.reason_line}, {label: "gone", line: s.left_line}], signal, "lines")}]})];
const attemptsOf = (run, w, where, signal, worker) => [h("h3", {}, "What became of its attempts"), w.results.length ? [bars(w.results.map(r => ({label: `${became(r)}${r.kind === "recovery" ? ", recovery" : ""}`, value: r.attempts, colour: r.result === "failed" ? named("attempts_ended", r.reason, "failed-3").colour : colourOf(r), text: count(r.attempts), more: r.result === "unfinished" ? "" : duration(r.seconds)}))),
  grid({title: `Its last attempts${all(w.attempts.total, w.attempts.rows.length, "")}`, rows: w.attempts.rows, columns: [{name: "Task", left: true, cell: a => link("task", a.task)}, {name: "Attempt", cell: a => count(a.try)}, ...(worker ? [{name: "Worker", left: true, cell: a => link("worker", a.worker)}] : []), {name: "Result", left: true, cell: outcome}, {name: "Sent", cell: a => link("moment", a.dispatched, stamp(a.dispatched))}, {name: "Took", cell: a => a.end === null ? "no end" : duration(a.end - a.dispatched)},
    {name: LOG, left: true, cell: a => inLog(run, [{label: "sent", line: a.dispatched_line}, {label: "end", line: a.end_line}, {label: "reason", line: a.reason_line}], signal, "lines")}]}),
  h("p", {}, rows("attempts", where, w.attempts.total === 1 ? "Show it in the table" : `Show all ${some(w.attempts.total, "attempt")}`, null))] : none("It never got a task.")];
const movedBy = (w, what, name) => w.moved.filter(m => m.route.length).map(m => grid({title: m.way === "sent" ? "What it sent" : "What it received", rows: m.route.map((route, k) => ({route, transfers: m.transfers[k], failed: m.failed[k], bytes: m.bytes[k]})), columns: [{name: "Route", left: true, cell: r => named("routes", r.route).label}, {name: "Transfers", cell: r => rows("transfers", {route: [r.route], [`${m.way === "sent" ? "source" : "dest"}_${what}`]: [name]}, count(r.transfers), null)}, {name: "Failed", cell: r => count(r.failed)}, {name: "Size", cell: r => size(r.bytes)}]}));

export async function machineOf(run, host, signal) {
  const w = await ask(run, "machine", host, signal), {machine: about, sessions} = w, only = (state().where.host ?? []).join() === host;
  return {title: host, node: [
    h("p", {class: "lead"}, `It had ${some(about.workers, "worker")} with ${some(sessions.total, "connection")}.  ${list([...w.left.map(r => `${count(r.sessions)} ${gone(r.left_reason, r.sessions)}`), ...(w.still ? [`${count(w.still)} ${w.still === 1 ? "was" : "were"} still there when the log ended`] : [])])}.`),
    h("p", {class: "steps-of"}, h("button", {type: "button", "aria-pressed": String(only), onclick: () => { const {host: _, ...rest} = state().where; change({where: only ? rest : {...rest, host: [host]}}); }}, only ? "Show all machines again" : "Show only this machine on the pages")),
    facts([[about.addresses.length === 1 ? "Address" : "Addresses", about.addresses.slice(0, 4).join(", ") + (about.addresses.length > 4 ? ` and ${count(about.addresses.length - 4)} more` : "")], ["First connected", when(about.first_connected)], ["Last seen", when(about.last_seen)], inUse(w)]),
    h("h3", {}, "Its cores over time"), await coresOf(run, [about.first_connected, about.last_seen], {host: [host]}, `Cores of ${host} over time`, signal),
    ...connections(run, sessions, signal, true), sessions.total > sessions.rows.length ? h("p", {}, rows("sessions", {host: [host]}, "Show all", null)) : null,
    ...attemptsOf(run, w, {host: [host]}, signal, true), ...movedBy(w, "host", host),
  ]};
}

export async function worker(run, n, signal) {
  const w = await ask(run, "worker", n, signal), about = w.worker, sessions = w.sessions.rows, life = [about.first_connected, about.last_seen], last = sessions.at(-1);
  const chart = await coresOf(run, life, {worker: [String(n)]}, `Cores of worker ${id(n)} over time`, signal);
  const reasons = Object.values(Object.groupBy(sessions, whyLeft)).sort((p, q) => q.length - p.length);
  return {title: `Worker ${id(about.worker)}`, node: [
    h("p", {class: "lead"}, sessions.length === 1 ? [swatch(leftColour(last)), last.left === null ? ` It was ${whyLeft(last)}.` : ` It stayed for ${duration(last.end - last.connected)} and ${gone(last.left_reason)}.`]
      : `It connected ${often(w.sessions.total)}.  ${w.sessions.total > sessions.length ? `Of the first ${count(sessions.length)} connections ` : ""}${list(reasons.map(([s, ...rest]) => `${count(rest.length + 1)} ${s.left === null ? "was still there when the log ended" : gone(s.left_reason, rest.length + 1)}`))}.`),
    facts([["Machine", machine(about.host)], about.name === null ? null : ["Name", h("code", {}, about.name)], ["Cores", level(about.cores)], last?.memory_mb == null ? null : ["Memory", size(last.memory_mb * 2 ** 20)], last?.disk_mb == null ? null : ["Disk", size(last.disk_mb * 2 ** 20)],
      last?.gpus ? ["GPUs", level(last.gpus)] : null, ["TaskVine", about.version ?? "version not known"], ["First connected", when(about.first_connected)], ["Last seen", when(about.last_seen)],
      inUse(w), w.heartbeats.asked ? ["Longest answer", `${long(w.heartbeats.slowest_s)}, asked ${often(w.heartbeats.asked)}`] : null]),
    h("h3", {}, "Its cores over time"), chart,

    ...connections(run, w.sessions, signal), ...attemptsOf(run, w, {worker: [about.worker]}, signal),
    w.libraries.total ? [h("h3", {}, `Libraries${all(w.libraries.total, w.libraries.rows.length)}`), grid({narrow: true, rows: w.libraries.rows, columns: [{name: "Library", left: true, cell: l => words(l.name, 30)}, {name: "Sent", cell: l => stamp(l.sent)}, {name: "Started after", cell: l => l.started === null ? "never" : duration(l.started - l.sent)}, {name: "Calls while it was up", cell: l => count(l.calls)}, {name: "Ended", left: true, cell: l => called("end_reason", l.end_reason)}, {name: LOG, left: true, cell: l => inLog(run, [{label: "sent", line: l.sent_line}, {label: "started", line: l.started_line}, {label: "gone", line: l.ended_line}], signal, "lines")}]})] : null,

    h("h3", {}, `Files that it had, the largest first${all(w.files.total, w.files.rows.length)}`), w.files.total ? [h("p", {}, `${some(w.file_count, "file")}${w.files.total > w.file_count ? ` in ${count(w.files.total)} copies` : ""}, at most ${size(w.most_bytes)} at the same time.`), grid({narrow: true, rows: w.files.rows, columns: [{name: "File", left: true, cell: f => fileLink(f.file, f.name, 28)}, {name: "Size", cell: f => size(f.bytes)}, {name: "From", left: true, cell: f => f.source}, {name: "There from", cell: f => stamp(f.start)}, {name: "Gone", left: true, cell: f => f.end === null ? "still there" : `${stamp(f.end)}, ${f.end_reason}`}]})] : none("It never held a file."),
    ...movedBy(w, "worker", about.worker),
  ]};
}

// ---------------------------------------------------------------------------------------------------------- a file

export async function file(run, n, signal) {
  const f = await ask(run, "file", n, signal), ends = domain(f.copies.rows.map(c => c.host).filter(Boolean)), about = f.file, {time: times, copies} = f.copies_over_time, length = run.run.duration_s;
  const window = times.length ? [times[0], Math.min(length, about.last_gone ?? length)] : null;
  const line = window && window[1] > window[0] ? {edges: [...times.filter(t => t < window[1]), window[1]], value: copies.slice(0, times.filter(t => t < window[1]).length), label: "copies", colour: "neutral", mark: "stack"} : null;
  const name = about.path ?? about.name, end = (host, w, manager) => w === null ? manager : ["worker ", h("span", {title: host}, link("worker", w))];
  return {title: `File ${id(about.file)}`, node: [
    h("p", {class: "lead"}, about.copies ? `It had ${some(about.copies, "copy", "copies")} in the run, at most ${count(about.most_copies)} at the same time${about.times_lost ? `, and all of them were gone ${often(about.times_lost)} while tasks still ran` : ""}.` : "It never had a copy at a worker."),
    facts([["Name", h("code", {}, about.name)], about.path === null || about.path === about.name ? null : ["At the manager", h("code", {}, about.path)], ["Kind", about.kind ?? "unknown"], ["Size", size(about.bytes)], ["Kept until", {0: "the task is done", 1: "the workflow is done", 2: "the worker is gone", 3: "it is deleted by hand"}[about.cache_level] ?? "not known"],
      ["First copy", when(about.first_copy)], ["Last copy gone", about.first_copy === null ? "there was none" : about.last_gone === null ? "a copy was left at the end" : when(about.last_gone)], ["With a copy", long(about.kept_s)], about.deleted === null ? null : ["Deleted", when(about.deleted)]]),
    h("h3", {}, "Copies over time"), line ? h("figure", {}, small({run: run.run, lines: [line], window, width: wide(), label: `Copies of ${name} over time`, clicked: t => show("moment", Number(t.toFixed(2)))})) : none(about.copies ? "Its copies were there for no time." : "There is nothing to draw."),

    h("h3", {}, `Made by${all(f.makers.total, f.makers.rows.length)}`), f.makers.total ? grid({narrow: true, rows: f.makers.rows, columns: [{name: "Task", left: true, cell: m => link("task", m.task)}, {name: "Attempt", cell: m => count(m.try)}, {name: "Category", left: true, cell: m => words(m.category, 28)}, {name: "Result", left: true, cell: m => m.success ? "succeeded" : "did not succeed"}]}) : none("No task made it, it came from the program."),
    f.again.total ? h("p", {}, `${some(f.again.total, "recovery task")} ${f.again.total === 1 ? "was" : "were"} submitted to make it again, `, f.again.rows.slice(0, 10).map((r, k) => [k ? ", " : "", link("task", r.task), ` at ${stamp(r.created)}`]), ".") : null,
    h("h3", {}, `Read by${all(f.readers.total, f.readers.rows.length)}`), f.readers.total ? grid({narrow: true, rows: f.readers.rows, columns: [{name: "Task", left: true, cell: r => link("task", r.task)}, {name: "Category", left: true, cell: r => words(r.category, 28)}, {name: "Attempts", cell: r => count(r.attempts)}, {name: "No new transfer", cell: r => count(r.cached)}, {name: "Result", left: true, cell: r => taskOutcome({...r, reason: null})}]}) : none("No task read it."),

    h("h3", {}, `Copies${all(f.copies.total, f.copies.rows.length)}`), f.copies.total ? grid({narrow: true, rows: f.copies.rows, columns: [{name: "Worker", left: true, cell: c => link("worker", c.worker)}, {name: "Machine", left: true, cell: c => machine(c.host, 14, ends)}, {name: "From", left: true, cell: c => c.source}, {name: "There from", cell: c => link("moment", c.start, stamp(c.start))}, {name: "For", cell: c => duration((c.end ?? length) - c.start)}, {name: "How it ended", left: true, cell: c => c.end === null ? "still there" : c.end_reason}, {name: LOG, left: true, cell: c => inLog(run, [{label: "there", line: c.start_line}, {label: "gone", line: c.end_line}], signal, "lines")}]}) : none("There was no copy."),
    h("h3", {}, `Transfers${all(f.transfers.total, f.transfers.rows.length)}`), f.transfers.total ? [f.failed_transfers ? h("p", {}, `${count(f.failed_transfers)} of ${count(f.transfers.total)} failed.`) : null, grid({narrow: true, rows: f.transfers.rows, columns: [{name: "Asked for", cell: t => link("moment", t.requested, stamp(t.requested))}, {name: "From", left: true, cell: t => end(t.source_host, t.source_worker, t.route.startsWith("url") ? "a url" : "the manager")}, {name: "To", left: true, cell: t => end(t.dest_host, t.dest_worker, "the manager")}, {name: "Took", cell: t => long(t.seconds)}, {name: "Result", left: true, long: true, cell: t => [swatch(t.result === "ok" ? "transfer" : t.result === "unfinished" ? "neutral" : "failed"), " ", t.result, t.error ? h("span", {class: "quiet", title: t.error}, `, ${brief(t.error, 50)}`) : null]}, {name: LOG, left: true, cell: t => inLog(run, [{label: "asked for", line: t.line}, {label: "end", line: t.end_line}], signal, "lines")}]}),
      f.transfers.total > f.transfers.rows.length ? h("p", {}, rows("transfers", {file: [about.file]}, "Show all", null)) : null] : none("It was never moved."),
  ]};
}
