// The page about workers and machines.

import {rowsOf} from "../core/api.js";
import {h, s} from "../core/dom.js";
import {brief, coreTime, count, duration, id, level, often, partOf, percent, size, some, times, stamp} from "../core/format.js";
import {isHidden, legend} from "../core/legend.js";
import {inLog} from "../core/evidence.js";
import {buttons} from "../core/more.js";
import {domain, shorten, shortNames, tail} from "../core/names.js";
import {link, machineLink, rows as rowsLink, show} from "../core/open.js";
import {key, shade} from "../core/ramp.js";
import {picked} from "../core/state.js";
import {ink, named} from "../core/style.js";
import {share as shares} from "../core/units.js";
import {here} from "../core/window.js";
import {dots, nearest, ratioScale} from "../marks/dots.js";
import {heatmap, stepOf} from "../marks/heatmap.js";
import {bar, bars, grid} from "../marks/table.js";
import {viewsOf} from "./page.js";
import {IDLE, leavesOf, total, lowHigh} from "./parts.js";
import {gone, LOG, unplanned} from "./words.js";

const pickOf = (result, series, column, name = "whole") => { const {data} = result.tables[name]; return data[column][data.series.indexOf(series)]; };
const during = name => ({idle}) => { const row = rowsOf(idle.tables.time).find(r => r.state === name); return percent(row?.share ?? 0); };

// ---------------------------------------------------------------------------------------------------------- idle cores

export const cores = {
  id: "cores", room: 290,
  title: "Idle cores",
  question: "How many cores were idle, and what was the state of the run at that time?",
  about: ["The state of idle cores is worked out from what was connected, in use and waiting at each time, and no line of the log says it."],
  ask: {time: {metric: "core_time"}, idle: {metric: "idle_states", what: "The states of idle cores"}},
  tell: ({time}) => {
    const by = Object.fromEntries(rowsOf(time.tables.main).map(r => [r.use, r])), all = rowsOf(time.tables.main).reduce((sum, r) => sum + r.core_s, 0);
    if (!all) return `No worker was connected ${here()}.`;
    return `Of ${coreTime(all)}, ${percent(by.idle?.share ?? 0)} were idle.`;
  },
  rows: ({time}) => !rowsOf(time.tables.main).some(r => r.core_s > 0) ? [] : [
    {id: "idle", label: IDLE, height: 160, nothing: "no core was idle", lines: ["tasks waited", "never used", "no task waited"].map(series => ({ask: "idle", series, mark: "stack", number: during(series)})).concat(lowHigh("idle", "idle", "idle, lowest to highest"))},
  ],
};

// ------------------------------------------------------------------------------------------------- workers that come and go

// Those that were there already, without which a few that came and a larger number at the same time do not go together
const before = n => n ? `${some(n, "worker")} ${n === 1 ? "was" : "were"} connected when the time range began.  In it ` : "";
// A worker that connects again makes another connection
export const came = (workers, times) => !times ? "no worker connected" : `${some(workers, "worker")} connected ${workers === times ? times === 1 ? "once" : "once each" : often(times)}`;
export const joins = {
  id: "joins", room: 420,
  title: "Workers connected and left",
  question: "How many workers were there, and how did they leave?",
  about: ["Lost means that reading from the worker or sending to it failed, and that the log gives no other reason.  Read errors, timeouts and workers that stopped without a notice are all among them."],
  ask: {workers: {metric: "workers_connected"}, leaves: {metric: "joins_leaves"}},
  leads: [["sessions", {}, "connections"]],
  tell: ({workers, leaves}) => !(pickOf(workers, "connected", "high") > 0) ? `No worker was connected ${here()}.` : `${before(leaves.tables.whole.data.before[0])}${came(leaves.tables.whole.data.workers[0], leaves.tables.totals.data.count[0])}, and at most ${count(pickOf(workers, "connected", "high"))} ${pickOf(workers, "connected", "high") === 1 ? "was" : "were"} connected at the same time.`,
  rows: ({workers, leaves}) => !(pickOf(workers, "connected", "high") > 0) ? [] : [
    {id: "connected", label: "Connected workers", height: 110, nothing: "no worker was connected", lines: [{ask: "workers", series: "connected", mark: "line", band: true, number: ({workers}) => `mean ${level(pickOf(workers, "connected", "mean"))}`}]},
    {id: "changes", label: "New connections, and ends below the line", perBucket: true, height: 130, nothing: "no worker connected or left", lines: [{ask: "leaves", series: "joined", mark: "bars", number: total("leaves", "joined")}, ...leavesOf(leaves)]},
  ],
};

export const together = {
  id: "together", room: 130,
  title: "Workers lost together",
  question: "Which machines lost three or more connections within 10 s?",
  about: ["The log has each connection alone.  That they ended together is worked out from the times."],
  ask: {leaves: {metric: "joins_leaves"}},
  tell: ({leaves}) => {
    const rows = rowsOf(leaves.tables.together), hosts = new Set(rows.map(r => r.host));
    return rows.length ? `${rows.length === 1 ? "Once" : `${count(rows.length)} times`} on ${some(hosts.size, "machine")}, with ${count(rows.reduce((sum, r) => sum + r.sessions, 0))} connections and ${some(rows.reduce((sum, r) => sum + r.attempts, 0), "attempt")} at them in all.` : "No machine lost three or more connections within 10 s.";
  },
  draw: ({leaves}, {run}) => {
    const rows = rowsOf(leaves.tables.together).sort((p, q) => q.sessions - p.sessions || p.time - q.time), end = domain(rows.map(r => r.host)), most = Math.max(...rows.map(r => r.sessions), 1);
    return rows.length ? grid({rows, sort: "together.sort", columns: [
      {name: "Machine", left: true, by: "host", cell: r => machineLink(r.host, shorten(r.host, end))}, {name: "Time", left: true, by: "time", cell: r => link("moment", r.time, stamp(r.time))}, {name: "Connections lost", left: true, by: "sessions", cell: r => bar([{value: r.sessions, colour: "failed"}], most, count(r.sessions))},
      {name: "Attempts at them", by: "attempts", cell: r => count(r.attempts)}, {name: LOG, left: true, cell: r => inLog(run, [{label: "the first of these workers was removed", line: r.first_line}])}]}) : null;
  },
};

export const reconnects = {
  id: "reconnects", room: 130,
  title: "Workers that connected again",
  question: "Which workers connected more than once, and for how long were they away?",
  about: ["The manager closes a connection after repeated failed transfers, after tasks that the worker gave back, for the run time of a task, and when a worker gives no sign of life.  A worker ends its connection when it uses more disk or memory than it offered, at the end of its time, and after a signal.  A worker is the same when it has the same id."],
  ask: {again: {metric: "reconnects"}},
  tell: ({again}) => {
    const [w] = rowsOf(again.tables.whole);
    return !w.workers ? `No worker was connected ${here()}.` : !w.again ? w.workers === 1 ? "The only worker connected once." : `Each of ${count(w.workers)} workers connected once.`
      : `${partOf(w.again, w.workers, "worker")} connected more than once.  There were ${some(w.sessions, "connection")}, ${unplanned(w)}.`;
  },
  draw: ({again}, {run}) => {
    const [w] = rowsOf(again.tables.whole), rows = rowsOf(again.tables.main).filter(r => r.sessions > 1), end = domain(rows.map(r => r.host)), most = Math.max(...rows.map(r => r.sessions), 1);
    return rows.length ? [grid({rows, sort: "reconnects.sort", columns: [
      {name: "Worker", left: true, by: "worker", cell: r => link("worker", r.worker)}, {name: "Machine", left: true, by: "host", cell: r => machineLink(r.host, shorten(r.host, end))}, {name: "Connections", left: true, by: "sessions", cell: r => bar([{value: r.lost + r.closed + r.stopped + r.unknown, colour: "failed"}, {value: r.sessions - r.closed - r.stopped - r.unknown - r.lost, colour: "harmless"}], most, `${count(r.sessions)}, ${unplanned(r)}`)},
      {name: "Attempts", by: "attempts", cell: r => count(r.attempts)}, {name: "Median stay", by: "stayed_p50_s", cell: r => duration(r.stayed_p50_s)}, {name: "Median time away", by: "away_p50_s", cell: r => duration(r.away_p50_s)}, {name: "Time connected", by: "connected", cell: r => r.connected === null ? "" : percent(r.connected)},
      {name: LOG, left: true, cell: r => inLog(run, [{label: "its first connection", line: r.first_line}])}]}), h("p", {class: "quiet more-of"}, `The median length of a connection is ${duration(w.stayed_p50_s)} and the median time away ${duration(w.away_p50_s)}.  The most connections of one worker are ${count(w.most)}.`)] : null;
  },
};

// ---------------------------------------------------------------------------------------------------- machines over time

const ORDERS = {first: "First connection", name: "Name", lost: "Most without success"}, SHOWS = {busy: "Cores in use", lost: "Cores in attempts without success"}, STEPS = 5;
const ramp = {busy: "neutral", lost: "failed"}, part = step => [0, 0.28, 0.46, 0.64, 0.82, 1][step];
const fillOf = (what, step) => step ? shade(ramp[what], part(step), "idle") : ink("idle");
const LABELS = ["none", "up to 25%", "up to 50%", "up to 75%", "more", "all"];
const nameOf = (r, end) => r.machines > 1 ? `${shorten(r.first, end)} to ${shorten(r.last, end)}, ${some(r.machines, "machine")}` : r.first;

// The rows with a worker in the time range, which stay in the order of the whole run
const rowsIn = ({tables}) => { const there = new Set(tables.main.data.row); return rowsOf(tables.rows).filter(r => there.has(r.row)); };

// The height of so many rows, which have room for their names when they are few, and the time of a bucket
const heightOf = (n, most) => n * (n > 220 ? 2 : Math.max(n <= 60 ? 14 : 3, Math.min(24, Math.floor(most / Math.max(n, 1)))));
const spanOf = ({start, end}, n) => { const exact = Math.min(1, (end[n] - start[n]) / 5); return `${stamp(start[n], exact)} to ${stamp(end[n], exact)}`; };

export const map = {
  id: "host-use", room: 700,
  title: "Machines over time",
  question: "Which machine was connected, how many of its cores were in use, and how many were in attempts without success?",
  label: "Machines",
  choices: {"host-use.show": SHOWS, "host-use.order": ORDERS},
  ask: {map: {metric: "machine_map", params: () => ({order: picked("host-use.order", ORDERS)})}},
  again: ["pick"],
  nothing: "No worker was connected.",
  tell: ({map}) => {
    const rows = rowsOf(map.tables.rows), worst = rows.reduce((p, q) => q.lost_core_s > (p?.lost_core_s ?? 0) ? q : p, null);
    return !rows.length ? null : worst ? `In the whole run ${worst.machines > 1 ? `the machines from ${worst.first} to ${worst.last}` : worst.first} had the most core time in attempts without success, ${coreTime(worst.lost_core_s)}, with ${some(worst.sessions, "connection")}.` : "No attempt ended without success at any of the machines.";
  },
  height: ({map}) => heightOf(rowsIn(map).length, 480),
  above: ({map}) => {
    const what = picked("host-use.show", SHOWS), rows = rowsIn(map).map(r => r.machines), each = Math.max(...rows, 1), there = rows.reduce((sum, n) => sum + n, 0);
    return [buttons("Rows by", "host-use.order", ORDERS), buttons("Cells show", "host-use.show", SHOWS), key("Part of the connected cores", [{fill: ink("card"), label: "no worker", line: true}, ...LABELS.map((label, n) => ({fill: fillOf(what, n), label}))]),
      h("p", {class: "quiet"}, `${there < map.counted && each === 1 ? `${count(there)} of ${some(map.counted, "machine")} had a worker ${here()}` : some(map.counted, "machine")}${each > 1 ? `, ${count(each)} in each row` : ""}`)];
  },
  paint: ({map}, {x, height}) => {
    const {main: {data: raw}, times: {data: at}} = map.tables, rows = rowsIn(map), place = new Map(rows.map((r, n) => [r.row, n])), cells = {...raw, row: raw.row.map(r => place.get(r))}, what = picked("host-use.show", SHOWS), values = cells[what], end = domain(rows.flatMap(r => [r.first, r.last]));
    if (!rows.length) return null;
    const picture = heatmap({cells, rows: rows.length, times: at, x, height, step: n => stepOf(values[n], STEPS), fill: step => fillOf(what, step)}), {high} = picture, [x0] = x.range(), labels = shortNames(rows.map(r => shorten(r.first, end)), Math.floor((x0 - 8) / 7), tail);
    return {
      step: high,
      nodes: picture.nodes,
      left: high >= 14 ? rows.map((r, n) => s("text", {x: x0 - 8, y: (n + 0.5) * high, dy: "0.32em"}, labels.get(shorten(r.first, end)))) : [],
      hit: (time, _, y) => {
        const found = picture.at(time, y);
        if (!found) return null;
        const {bucket, cell: k} = found, row = rows[found.row];
        return {box: found.box, open: row.machines === 1 ? () => show("machine", row.first) : null,
          tip: {title: nameOf(row, end), lines: [spanOf(at, bucket)], groups: [{rows: k < 0 ? [{label: "no worker was connected", text: ""}] : [
            {label: "connected cores", text: level(cells.cores[k])}, {label: "in use", colour: "neutral", text: cells.busy[k] === null ? "unknown" : percent(cells.busy[k])}, {label: "in attempts without success", colour: "failed", text: cells.lost[k] === null ? "unknown" : percent(cells.lost[k]), off: !cells.lost[k]},
            {label: "connections", text: count(cells.sessions[k])}, {label: "attempts without success", text: count(cells.failed[k]), off: !cells.failed[k]}]}, {label: "Whole run", rows: [{label: "connections", text: count(row.sessions)}, {label: "core time without success", text: coreTime(row.lost_core_s)}]}]}};
      },
    };
  },
  table: ({map}) => [{title: "The rows of the picture, for the whole run", rows: rowsOf(map.tables.rows), columns: [{name: "Row", cell: r => count(r.row + 1)}, {name: "Machine", left: true, cell: r => nameOf(r, "")}, {name: "Connections", cell: r => count(r.sessions)}, {name: "Core time in attempts without success", cell: r => coreTime(r.lost_core_s)}]}],
};

// ------------------------------------------------------------------------------------------------------ workers over time

// One quantity for each worker over time.  A cell is as dark as its part of the largest one in the picture, and the legend has the numbers
const PARTS = [0.05, 0.2, 0.5], workersIn = r => r.workers > 1 ? `Workers ${id(r.first)} to ${id(r.last)}, ${count(r.workers)} by their first connection` : `Worker ${id(r.first)} on ${r.host}`;
// The steps of the legend keep two digits, so that no two of them read the same
const inOneRow = ({tables}) => Math.max(1, ...tables.rows.data.workers), twoDigits = v => String(Number(v.toPrecision(2)));
export const byWorker = (what, {question, write = level, step: words = twoDigits, ...card}) => ({
  ...card, question, room: 440,
  label: "Workers in the order of their first connection",
  ask: {cells: {metric: "worker_map", params: {what}}},
  nothing: ({cells}) => cells.tables.rows.rows ? `No worker was connected ${here()}.` : "No worker was connected.",
  tell: ({cells}) => { const [w] = rowsOf(cells.tables.whole), most = inOneRow(cells); return w.high === null ? null : w.high > 0 ? `The most at the same time was ${write(w.high)}, at ${most > 1 ? `the ${count(most)} workers of one row` : "one worker"}.` : `There was nothing of this ${here()}.`; },
  height: ({cells}) => heightOf(rowsIn(cells).length, 320),
  above: ({cells}) => {
    const [w] = rowsOf(cells.tables.whole), {colour} = named("worker_map", what), all = cells.tables.rows.data.workers;
    return [w.mean > 0 ? key("Mean of each step", [{fill: ink("card"), label: "not connected", line: true}, {fill: ink("idle"), label: "0"}, ...PARTS.map((p, n) => ({fill: shade(colour, part(n + 1), "idle"), label: `up to ${words(p * w.mean)}`})), {fill: shade(colour, part(STEPS), "idle"), label: `up to ${words(w.mean)}`}]) : null,
      h("p", {class: "quiet"}, `${some(all.reduce((sum, n) => sum + n, 0), "worker")}${inOneRow(cells) > 1 ? `, ${count(inOneRow(cells))} in each row` : ""}`)];
  },
  paint: ({cells: result}, {x, height}) => {
    const {main: {data: raw}, times: {data: at}, whole} = result.tables, rows = rowsIn(result), place = new Map(rows.map((r, n) => [r.row, n])), cells = {...raw, row: raw.row.map(r => place.get(r))}, most = whole.data.mean[0], {colour} = named("worker_map", what);
    if (!rows.length) return null;
    const step = n => { const value = raw.mean[n]; return value > 0 ? 1 + PARTS.filter(p => value > p * most).length : 0; };
    const picture = heatmap({cells, rows: rows.length, times: at, x, height, step, fill: n => n ? shade(colour, part(n > PARTS.length ? STEPS : n), "idle") : ink("idle")}), {high} = picture, [x0] = x.range();
    return {
      step: high, nodes: picture.nodes,
      left: high >= 14 ? rows.map((r, n) => s("text", {x: x0 - 8, y: (n + 0.5) * high, dy: "0.32em"}, r.workers > 1 ? `${id(r.first)}…` : id(r.first))) : [],
      hit: (time, _, y) => {
        const found = picture.at(time, y);
        if (!found) return null;
        const row = rows[found.row], n = found.cell;
        return {box: found.box, open: row.workers === 1 ? () => show("worker", row.first) : null, tip: {title: workersIn(row), lines: [spanOf(at, found.bucket)],
          groups: [{rows: n < 0 ? [{label: "was not connected", text: ""}] : [{label: "mean", colour, text: write(raw.mean[n])}, {label: "highest", text: write(raw.high[n])}]}, {label: "Whole run", rows: [{label: "connections", text: count(row.sessions)}]}]}};
      },
    };
  },
});
export const running = byWorker("running", {id: "worker-running", title: "Running attempts by worker", question: "How many attempts ran at each worker at each time?", about: ["Only attempts of which the log has the start at the worker are in it.  An attempt that was given back or whose worker was gone mostly has none."]});
export const unfetched = byWorker("retrieval", {id: "worker-retrieval", title: "Attempts waiting for the manager by worker", question: "At which workers did finished attempts wait until the manager took their result?"});

// ------------------------------------------------------------------------------------------------------- list of machines

// Core time in an attempt without success counts where it was spent, and the attempt where it ended
const endsLater = r => !r.failed && r.lost_core_s > 0;
export const machines = {
  id: "machines", room: 560,
  title: "Machines",
  question: "How much core time of each machine was in attempts without success, and how long did its tasks take?",
  ask: {hosts: {metric: "hosts"}},
  leads: [["workers", {}, "workers"], ["sessions", {}, "connections"], ["attempts", {result: ["failed"]}, "attempts without success", true]],
  tell: ({hosts}) => {
    const rows = rowsOf(hosts.tables.main), lost = rows.filter(r => r.failed), later = rows.filter(endsLater).length, slow = rows.filter(r => r.slowness > 1.5).length;
    return rows.length ? `${lost.length ? `${rows.length === 1 ? `This machine had ${some(rows[0].failed, "attempt")}` : `${partOf(lost.length, rows.length, "machine")} had attempts`} without success.` : "No attempt ended without success at any of the machines."}${later ? `  ${count(later)} ${lost.length ? "more " : ""}had core time in attempts that ended without success later.` : ""}${slow ? `  ${some(slow, "machine")} took more than 1.5 times the mean of ${slow === 1 ? "its" : "their"} categories.` : ""}` : `No worker was connected ${here(hosts)}.`;
  },
  draw: ({hosts}) => {
    const rows = rowsOf(hosts.tables.main), most = Math.max(...rows.map(r => r.core_s), 1e-9), worst = Math.max(...rows.map(r => r.failed), 1), end = domain(rows.map(r => r.host)), left = Math.max(...rows.map(r => r.sessions), 1);
    return !rows.length ? null : grid({rows, sort: "machines.sort", first: "-lost_core_s", columns: [
      {name: "Machine", left: true, by: "host", cell: r => machineLink(r.host, shorten(r.host, end))},
      {name: "Core time", left: true, by: "core_s", cell: r => bar([{value: r.lost_core_s, colour: "failed"}, {value: r.used_core_s, colour: "success"}, {value: r.other_core_s, colour: "other"}, {value: r.idle_core_s, colour: "idle"}], most, coreTime(r.core_s))}, {name: "without success", colour: "failed", about: "Core time in attempts that ended without success", by: "lost_core_s", cell: r => coreTime(r.lost_core_s)}, {name: "idle", colour: "idle", about: "Core time that no attempt used", by: "idle_core_s", cell: r => coreTime(r.idle_core_s)},
      ...(rows.some(r => r.other_core_s) ? [{name: "other attempts", colour: "other", about: "Core time in attempts that the filter leaves out", by: "other_core_s", cell: r => coreTime(r.other_core_s)}] : []),
      {name: "Attempts", by: "attempts", cell: r => count(r.attempts)}, {name: "Attempts without success", left: true, by: "failed", cell: r => bar([{value: r.failed, colour: "failed"}], worst, r.failed ? rowsLink("attempts", {host: [r.host], result: ["failed"]}, `${count(r.failed)}${r.failed_recovery ? `, ${r.failed_recovery === r.failed ? "all" : count(r.failed_recovery)} of recovery tasks` : ""}`, undefined, true, true) : endsLater(r) ? "0, ended later" : "0")},
      {name: "Connections", left: true, by: "sessions", cell: r => bar([{value: r.lost + r.closed + r.stopped + r.unknown, colour: "failed"}, {value: r.sessions - r.lost - r.closed - r.stopped - r.unknown, colour: "harmless"}], left, rowsLink("sessions", {host: [r.host]}, `${count(r.sessions)}, ${unplanned(r)}`, undefined, true))},
      {name: "Run time", about: "Against the mean of its categories", by: "slowness", cell: r => r.slowness === null ? "" : times(r.slowness)}]});
  },
};

// --------------------------------------------------------------------------------------------------- how long they stayed

const howLong = stays => {
  const rows = rowsOf(stays.tables.groups), of = column => rows.reduce((sum, r) => sum + r[column], 0), [all, joined, unused] = ["sessions", "joined", "unused"].map(of), [most] = rows;
  if (!most) return null;
  const long = most.sessions === 1 ? `, and it lasted ${duration(most.p50_s)}` : most.sessions === all && most.group === "stayed to the end" ? "" : `, with a median length of ${duration(most.p50_s)}`;
  return `${partOf(most.sessions, all, "connection")} ${gone(most.group, most.sessions)}${long}.${unused ? `  ${partOf(unused, all, "connection")} never got a task.` : ""}${joined < all ? `  ${count(joined)} of ${count(all)} began ${here()} and have a dot.` : ""}`;
};
const placesOf = ({main: {data}}, x, y) => data.connected.map((t, n) => [x(t), y(data.lifetime[n])]);
export const stays = {
  id: "lifetimes", room: 420,
  title: "How long workers stayed",
  question: "Did workers stay to the end, and how did their connections end?",
  label: "Length of each connection, at the moment when it began",
  ask: {stays: {metric: "lifetimes"}},
  nothing: ({stays}) => stays.tables.groups.rows ? howLong(stays) : "No worker was connected.",
  height: () => 260,
  tell: ({stays}) => howLong(stays),
  above: ({stays}) => legend(entriesOf(stays), "lifetimes.length"),
  paint: ({stays}, {x, height, run}) => {
    const {data} = stays.tables.main, low = Math.max(0.1, Math.min(1, ...data.lifetime.filter(t => t > 0))), {scale: y, ticks} = ratioScale(low, run.run.duration_s, height), [x0, x1] = x.range(), [a, b] = x.domain();
    const off = name => isHidden(`lifetimes.length.${name}`), shownReasons = reasonsOf(stays).filter(g => !off(g.series)), places = placesOf(stays.tables, x, y), names = new Set(shownReasons.map(g => g.series));
    const there = data.connected.map((t, n) => t >= a && t <= b && names.has(data.group[n]) && (data.used[n] || !off("never used")));
    const dotsOf = (g, used) => ({colour: g.colour, ring: !used, square: g.mark === "square", places: places.filter((_, n) => there[n] && data.group[n] === g.series && data.used[n] === used)});
    return {
      left: ticks.map(t => s("text", {x: x0 - 8, y: y(t), dy: "0.32em"}, duration(t))),
      nodes: [s("g", {class: "grid"}, ticks.map(t => s("line", {x1: x0, x2: x1, y1: y(t), y2: y(t)}))), off("until the end") ? null : s("path", {class: "line dash", d: untilTheEnd(run.run.duration_s, a, b, x, y), stroke: ink("limit")}),
        dots(shownReasons.flatMap(g => [dotsOf(g, false), dotsOf(g, true)]), 7)],
      hit: (_, px, py) => {
        const n = nearest(places.map((p, k) => there[k] ? p : [-99, -99]), px, py, 14);
        if (n < 0) return null;
        const [cx, cy] = places[n], look = named("lifetimes", data.group[n], "failed-3");
        return {box: [cx - 7, cy - 7, 14, 14], open: () => show("worker", data.worker[n]), tip: {title: `Worker ${id(data.worker[n])} on ${data.host[n]}`, colour: look.colour, lines: [look.label], groups: [{rows: [{label: "connected at", text: stamp(data.connected[n])}, {label: "stayed", text: duration(data.lifetime[n])}, {label: "attempts", text: data.used[n] ? count(data.attempts[n]) : "never got a task"}]}]}};
      },
    };
  },
  table: ({stays}) => [{rows: rowsOf(stays.tables.groups), columns: [{name: "End", left: true, cell: r => named("lifetimes", r.group).label}, {name: "Connections", cell: r => count(r.sessions)}, {name: `Began ${here()}`, cell: r => count(r.joined)}, {name: "Never got a task", cell: r => count(r.unused)}, {name: "Median length", cell: r => duration(r.p50_s)}]}],
};
// The reasons in the colours of the dots, a dot for those that never got a task, and the line, which all can be switched off
const reasonsOf = stays => rowsOf(stays.tables.groups).map(r => { const {hatched, ...look} = named("lifetimes", r.group, "failed-3"); return {series: r.group, ...look, mark: hatched ? "square" : "dot", text: withDots(r.sessions, r.joined)}; });
// The same numbers as on the other cards.  A connection has its dot where it began, which can be before the time range
const withDots = (all, drawn) => drawn === all ? count(all) : `${count(all)}, ${count(drawn)} with a dot`;
const entriesOf = stays => {
  const [unused, drawn] = ["unused", "joined_unused"].map(column => rowsOf(stays.tables.groups).reduce((sum, r) => sum + r[column], 0));
  return [...reasonsOf(stays), ...(unused ? [{series: "never used", ...named("lifetimes", "never used"), mark: "ring", text: withDots(unused, drawn)}] : []), {series: "until the end", ...named("lifetimes", "until the end"), dash: true}];
};
// A worker that stays to the end of the run lies on this line, and no dot is above it
const untilTheEnd = (length, a, b, x, y) => Array.from({length: 101}, (_, n) => a + (b - a) * n / 100).map((t, n) => `${n ? "L" : "M"}${Math.round(x(t) * 10) / 10},${Math.round(y(Math.max(length - t, 1e-3)) * 10) / 10}`).join("");

// ----------------------------------------------------------------------------------------------------------- resources

const WRITE = {cores: level, bytes: size, GPUs: level}, TITLE = {cores: "Cores", memory: "Memory", disk: "Disk", GPUs: "GPUs"};
export const resources = {
  id: "resources", room: 400,
  title: "What the workers offered",
  question: "Did the attempts ask for the memory, the disk and the GPUs that were there?",
  ask: {resources: {metric: "resources"}},
  tell: ({resources}) => {
    const gpus = rowsOf(resources.tables.main).find(r => r.resource === "GPUs");
    return !rowsOf(resources.tables.main).some(r => r.sessions) ? `No worker was connected ${here()}.` : !gpus.sessions ? "No worker had a GPU." : gpus.attempts ? `${some(gpus.attempts, "attempt")} asked for a GPU.` : `${some(gpus.sessions, "connection")} had GPUs, with at most ${some(gpus.most, "GPU")} at the same time, and no attempt asked for one.`;
  },
  draw: ({resources}, {run}) => {
    const rows = rowsOf(resources.tables.main).filter(r => r.sessions), [never] = rowsOf(resources.tables.never);
    return !rows.length ? null : [grid({title: "Mean over the time", rows, columns: [
      {name: "Resource", left: true, cell: r => TITLE[r.resource]}, {name: "Offered", cell: r => WRITE[r.unit](r.offered)}, {name: "Given to attempts", cell: r => r.given === null ? "unknown" : WRITE[r.unit](r.given)},
      {name: "Share", left: true, cell: r => r.share === null ? "" : bar([{value: r.share, colour: "success"}], 1, percent(r.share))}, {name: "Attempts that got some", cell: r => r.given === null ? "unknown" : count(r.attempts)}]}),
      rows.some(r => r.given === null) ? h("p", {class: "quiet"}, "A function call runs inside of its library, and the log does not say how much memory and disk it had.") : null,
      never.sessions ? h("div", {class: "grid-of"}, h("h3", {}, "Workers that never got a task"), bars([{label: `${count(never.sessions)} of ${some(never.of, "connection")}`, value: never.sessions / never.of, colour: "neutral", text: percent(never.sessions, never.of)},
        {label: `${coreTime(never.core_s)} of the core time`, value: never.share, colour: "neutral", text: never.share === null ? "unknown" : percent(never.share)}], 1), h("p", {class: "quiet with-lines"}, `Their median length is ${duration(never.stayed_p50_s)}.  `, rowsLink("sessions", {attempts: [0], libraries: [0]}, "Show all of them", undefined, true), ", or the first one in the log at ", h("span", {class: "as-one"}, inLog(run, [{label: "the first worker that never got a task connected", line: never.first_line}]), "."))) : h("p", {class: "quiet"}, never.of ? "Every worker got a task." : "")];
  },
};

// Lines from a table whose columns are the lines
export const columnsOf = names => ({tables: {main: {data}}}) => new Map(names.map(name => [name, {edges: data.start.length ? [data.start[0], ...data.end] : [], value: data[name]}]));
// Below this part in use a picture of the disks says nothing that the sentence does not
const LEAST_OF_A_DISK = 0.01;
export const disk = {
  id: "disk-use", room: 400,
  title: "Disks of the workers",
  question: "Which part of the offered disk did the cached files take?",
  about: ["Only files in the cache count, and the size of the disk is what the worker offered.  What tasks wrote into their own folders is not in it."],
  ask: {disk: {metric: "disk_use", lines: columnsOf(["max", "p90", "p50"])}},
  tell: ({disk}) => { const [r] = rowsOf(disk.tables.fullest); return r ? !(r.share > 0) ? `Nothing was on the disks ${here()}.` : [`The highest share was ${percent(r.share)} of ${size(r.disk_bytes)}, on `, machineLink(r.host, brief(r.host, 26)), " at ", link("moment", r.time, stamp(r.time)), "."] : "The log does not say how large the disks were."; },
  rows: ({disk}) => !rowsOf(disk.tables.fullest).some(r => r.share >= LEAST_OF_A_DISK) ? [] : [{id: "disk", label: "Files in the cache, as part of the disk", height: 190, unit: shares, nothing: "nothing was on the disks", lines: ["max", "p90", "p50"].map(series => ({ask: "disk", series, mark: "line", dash: series === "max", number: ({disk}) => { const known = disk.tables.main.data[series].filter(v => v !== null); const most = known.length ? percent(Math.max(...known)) : null; return most && (series === "p90" ? most.replace("less than ", "") : most.startsWith("less") ? most : `at most ${most}`); }}))}],
};

export const workers = run => viewsOf(run, null, [machines, map, running, unfetched, joins, stays, together, reconnects, cores, resources, disk]);
