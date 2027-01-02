// The page about files and the transfers that move them.

import {rowsOf} from "../core/api.js";
import {chart, labelOf, row, titled} from "../core/charts.js";
import {h} from "../core/dom.js";
import {inLog} from "../core/evidence.js";
import {brief, count, duration, level, often, partOf, percent, size, some, within, took, stamp, list} from "../core/format.js";
import {buttons} from "../core/more.js";
import {domain, shorten, tail} from "../core/names.js";
import {fileLink, link, machineLink, rows as rowsLink} from "../core/open.js";
import {key, shade} from "../core/ramp.js";
import {change, picked} from "../core/state.js";
import {ink, named} from "../core/style.js";
import {COUNTS, SIZES, speedOf, wholeNumbers} from "../core/units.js";
import {here} from "../core/window.js";
import {flow} from "../marks/flow.js";
import {matrix} from "../marks/matrix.js";
import {bar, bars, grid} from "../marks/table.js";
import {read} from "../marks/timeplot.js";
import {viewsOf} from "./page.js";
import {BAD} from "./parts.js";
import {ofFiles, spreads} from "./spreads.js";
import {LOG, words} from "./words.js";
import {oneByOne} from "./inorder.js";
import {byWorker} from "./workers.js";

const wholeOf = (result, series, column) => { const {data} = result.tables.whole, n = data.series.indexOf(series); return n < 0 ? null : data[column][n]; };
const WAYS = ["manager to worker", "worker to worker", "url to worker", "worker to manager"], way = name => named("routes", name).label;
// Rows of the Explorer that ended in the window, with the filter of the page
const listed = (list, where, text) => rowsLink(list, where, text, undefined, true, true);

// ---------------------------------------------------------------------------------------------------- data over time

export const moved = {
  ...chart("throughput", {rate: {lines: ({tables: {main: {data}}}) => read({tables: {main: {data: {...data, mean: data.rate}}}})}}), room: 700,
  about: ["A transfer to a worker begins when the worker starts to fetch, with the time to connect.  One to or from the manager begins at its request.  The log has no end for an empty file and for some small files that the manager fetched, and these are left out."],
  tell: ({rate}) => {
    const all = rowsOf(rate.tables.whole), [first] = WAYS.map(name => [name, sum(all.filter(r => isWay(r.series, name)))]).sort((p, q) => q[1] - p[1]);
    if (!first[1]) return `No data moved ${here()}.`;
    const steps = new Map();
    for (const {start, series, rate: value} of rowsOf(rate.tables.main)) if (isWay(series, first[0])) steps.set(start, (steps.get(start) ?? 0) + value);
    const [at, most] = [...steps].reduce((p, q) => q[1] > p[1] ? q : p);
    return [`${way(first[0])} the most was ${speedOf(most)}, as the mean of the ${duration(rate.bucket_s)} at `, link("moment", at, stamp(at)), "."];
  },
  rows: ({rate, open}) => [
    ...WAYS.map(name => [name, rowsOf(rate.tables.whole).filter(r => r.bytes > 0 && isWay(r.series, name))]).filter(([, rows]) => rows.length).sort((p, q) => sum(q[1]) - sum(p[1])).map(([name, rows], n) => row("throughput", "way", n ? 80 : 150, {id: name.replaceAll(" ", "-"), label: labelOf("throughput", "way").replace("{}", way(name)),
      lines: rows.map(r => ({ask: "rate", series: r.series, mark: "stack", number: () => size(r.bytes)}))})),
    ...(open.total ? [row("throughput", "open", 80)] : []),
  ],
};
const isWay = (series, name) => series.startsWith(`${name}, `);
const sum = rows => rows.reduce((all, r) => all + r.bytes, 0);

// The machines that got most of what workers sent to each other, up to three when these have half of it, and else the first one alone
function receivers(hosts) {
  const rows = rowsOf(hosts.tables.main).filter(r => r.received_bytes > 0).sort((p, q) => q.received_bytes - p.received_bytes), got = rows.reduce((all, r) => all + r.received_bytes, 0);
  const part = n => rows.slice(0, n).reduce((all, r) => all + r.received_bytes, 0) / got, n = [1, 2, 3].find(n => n < rows.length && part(n) >= 0.5) ?? 1, end = domain(hosts.tables.main.data.host);
  if (rows.length < 2) return [];
  const names = rows.slice(0, n).map((r, k) => [k === 0 ? "" : k === n - 1 ? " and " : ", ", machineLink(r.host, shorten(r.host, end))]);
  return [`Of ${some(rows.length, "machine")} that received files from workers, `, ...names.flat(), ` got ${n === 1 ? "the most, " : ""}${percent(part(n))} of what workers sent to each other.  `];
}

export const ways = {
  ...chart("routes", {hosts: {metric: "host_transfers"}}), room: 620,
  leads: [["transfers", {}, "transfers", true]],
  about: ["A checkpoint is a copy of a temporary file that the manager asks a worker for.  A file that did not come is asked for again, and each request counts as a transfer."],
  tell: ({routes, hosts}) => {
    const rows = rowsOf(routes.tables.main), all = rows.reduce((n, r) => n + r.transfers, 0), bad = rows.reduce((n, r) => n + r.failed, 0), most = rows.find(r => 2 * r.failed > bad);
    if (!all) return `No transfer ended ${here()}.`;
    const of = most?.purpose === "checkpoint" ? `${count(most.failed)} of ${some(most.transfers, "request")} for a checkpoint failed` : null;
    const bytes = sum(rows), [first] = rows.toSorted((p, q) => q.bytes - p.bytes), by = first.purpose === "extra copy" ? "between workers as replication copies" : way(first.route).replace(/^./, c => c.toLowerCase());
    return [bytes ? `${size(bytes)} moved ${here()}, ${percent(first.bytes, bytes)} of it ${by}.  ` : "", ...receivers(hosts), `${partOf(bad, all, "transfer")} failed${bad && bad < all ? `, ${percent(bad, all)}` : ""}.${of && rows.length > 1 && bad > 1 ? `  ${of}.` : ""}`];
  },
  draw: ({routes}, {width}) => {
    const rows = rowsOf(routes.tables.main);
    if (!rows.length) return null;
    const band = name => { const mine = rows.filter(r => r.route === name), n = mine.reduce((all, r) => all + r.transfers, 0), bad = mine.reduce((all, r) => all + r.failed, 0); return n ? {value: sum(mine), text: size(sum(mine)), more: some(n, "transfer"), bad: bad ? `${count(bad)} failed` : null} : null; };
    const half = width >= 1100, picture = flow({width: half ? 600 : Math.min(width, 520), label: "Data between the manager, the workers and urls", manager: "", workers: "", ways: {down: band("manager to worker"), up: band("worker to manager"), loop: band("worker to worker"), url: band("url to worker")}});
    return h("div", {class: half ? "flow-and" : null}, h("figure", {}, picture), grid({rows, columns: [
      {name: "Route", left: true, cell: r => way(r.route)}, {name: "Purpose", left: true, cell: r => way(r.purpose)}, {name: "Transfers", cell: r => count(r.transfers)}, {name: "Failed", cell: r => r.failed ? listed("transfers", {route: [r.route], purpose: [r.purpose], result: BAD}, count(r.failed)) : "0"}, {name: "Size", cell: r => size(r.bytes)},
      {name: "Median speed", cell: r => r.p50_speed === null ? "" : speedOf(r.p50_speed)}, {name: "Longest time", cell: r => r.took_max_s === null ? "" : took(r.took_max_s)},
      {name: "Longest wait before", cell: r => r.waited_max_s === null ? "" : took(r.waited_max_s)}]}));
  },
};

// ------------------------------------------------------------------------------------------- transfers between workers

export const peers = {
  ...chart("peer-transfers"), room: 430,
  about: ["Replication is one that the manager wants by itself.  Which task a transfer was for is worked out from the inputs of the next tasks at that worker."],
  leads: [["transfers", {route: ["worker to worker"], result: BAD}, "failed transfers between workers", true]],
  tell: ({peers}) => {
    const rows = rowsOf(peers.tables.totals), all = rows.reduce((n, r) => n + r.count, 0), bad = rows.filter(r => r.series.endsWith("failed")).reduce((n, r) => n + r.count, 0);
    return all ? `${partOf(bad, all, "transfer")} failed${bad && bad < all ? `, ${percent(bad, all)}` : ""}.` : `Workers sent no file to each other ${here()}.`;
  },
  rows: ({peers}) => rowsOf(peers.tables.totals).some(r => r.count) ? [row("peer-transfers", "peers", 200)] : [],
};

export const failures = {
  ...chart("failed-transfers"), room: 430,
  about: ["The words after the error are those of the log.  Two workers with the same address are told apart from two with different ones here, since a machine can have several names.  On all other cards a machine is a name.  A transfer that had no end when the receiving worker left counts apart."],
  tell: ({peers}) => {
    const by = Object.fromEntries(rowsOf(peers.tables.places).map(r => [String(r.same_machine), r])), near = by.true, far = by.false, say = r => `${r.failed === r.transfers ? "all" : count(r.failed)} of ${count(r.transfers)}`;
    if (!rowsOf(peers.tables.errors).length) return `No transfer between workers failed ${here()}.`;
    return far && near ? `Between different addresses ${say(far)} failed, and between workers with the same address ${say(near)}.` : far ? `Between different addresses ${say(far)} failed, and no file went between workers with the same address.` : `Between workers with the same address ${say(near)} failed, and no file went between different addresses.`;
  },
  draw: ({peers}, {run}) => {
    const errors = rowsOf(peers.tables.errors), sources = rowsOf(peers.tables.sources).filter(r => r.failed), end = domain(sources.map(r => r.host)), most = Math.max(...errors.map(r => r.transfers), 1), worst = Math.max(...sources.map(r => r.failed), 1);
    return errors.length ? [grid({rows: errors, columns: [
      {name: "Error", left: true, cell: r => h("span", {title: r.example ?? ""}, named("peer_transfers", r.cause).label)}, {name: "Failed", left: true, cell: r => bar([{value: r.transfers, colour: "failed"}], most, count(r.transfers))}, {name: "Sources", cell: r => count(r.sources)},
      {name: "Where", left: true, cell: r => r.same_machine ? "same address" : "different addresses"}, {name: LOG, left: true, cell: r => inLog(run, [{label: r.cause === "worker left" ? "the worker was removed" : "the worker says that it failed", line: r.first_line}])}]}),
      grid({title: "Failed Transfers by Sending Machine", sort: "failures.sort", first: "-failed", rows: sources, columns: [{name: "Machine", left: true, cell: r => machineLink(r.host, shorten(r.host, end))}, {name: "Failed", left: true, cell: r => bar([{value: r.failed, colour: "failed"}], worst, listed("transfers", {route: ["worker to worker"], source_host: [r.host], result: BAD}, count(r.failed)))}, {name: "Of all it sent", cell: r => count(r.transfers)}, {name: "Share", cell: r => percent(r.failed, r.transfers)}]})] : null;
  },
};

// ------------------------------------------------------------------------------------------------ machine to machine

const MIB = 1024 ** 2, SPEEDS = [0, 4 * MIB, 16 * MIB, 64 * MIB, 256 * MIB], PARTS = [0.3, 0.4, 0.5, 0.6, 0.7];
const speedFill = v => shade("transfer", PARTS[SPEEDS.findLastIndex(least => v >= least)]);
const SOME_FAILED = shade("failed", 0.7), FILLS = [shade("harmless", 0.25), ...PARTS.map(p => shade("transfer", p)), SOME_FAILED, ink("failed")];
const fillOf = c => c.failed === c.transfers ? ink("failed") : c.failed ? SOME_FAILED : c.speed === null ? FILLS[0] : speedFill(c.speed);
// The same picture with the bytes, where only pairs of which nothing came are red
const MATRIX = chart("host-matrix").choices["host-matrix.show"], AMOUNTS = [0, 64 * MIB, 512 * MIB, 4096 * MIB, 32768 * MIB];
const amountFill = c => c.failed === c.transfers ? ink("failed") : shade("transfer", PARTS[AMOUNTS.findLastIndex(least => c.bytes >= least)]);

export const pairs = {
  ...chart("host-matrix"), room: 900,
  about: ["A machine is a name that its workers gave.  Two names can have the same address."],
  again: ["pick"],
  tell: ({pairs}) => {
    const rows = rowsOf(pairs.tables.main), dead = rows.filter(r => r.failed === r.transfers).length, part = rows.filter(r => r.failed && r.failed < r.transfers).length;
    return rows.length ? `${some(rows.length, "pair")} of ${some(pairs.tables.machines.rows, "machine")} had a transfer, ${dead ? `on ${count(dead)} of them everything failed` : "none of them failed completely"}${part ? `, on ${count(part)} a part` : ""}.` : `Workers sent no file to each other ${here(pairs)}.`;
  },
  draw: ({pairs}, {width}) => {
    const names = pairs.tables.machines.data.host, at = new Map(names.map((name, n) => [name, n])), rows = rowsOf(pairs.tables.main), end = domain(names);
    if (!rows.length) return null;
    const byBytes = picked("host-matrix.show", MATRIX) === "bytes", steps = byBytes ? AMOUNTS : SPEEDS, each = byBytes ? "" : "/s", text = steps.map((v, n) => n ? n === steps.length - 1 ? `${size(v)}${each} or more` : `from ${size(v)}${each}` : `below ${size(steps[1])}${each}`);
    const half = width >= 1000, slow = rows.filter(r => r.speed !== null).sort((p, q) => p.speed - q.speed).slice(0, 12), large = rows.toSorted((p, q) => q.bytes - p.bytes).slice(0, 12), moved = rows.reduce((all, r) => all + r.bytes, 0), open = r => listed("transfers", between(r), `${tail(shorten(r.source, end), 26)} to ${tail(shorten(r.target, end), 26)}`);
    const lists = h("div", {}, byBytes ? grid({title: "Machine Pairs with Most Bytes", rows: large, columns: [{name: "Transfers by Machine Pair", left: true, cell: open}, {name: "Size", cell: r => size(r.bytes)}, {name: "Share", cell: r => percent(r.bytes, moved)}]}) : slow.length ? grid({title: "Machine Pairs with Lowest Speed", rows: slow, columns: [{name: "Transfers by Machine Pair", left: true, cell: open}, {name: "Size", cell: r => size(r.bytes)}, {name: "Speed", cell: r => speedOf(r.speed)}]}) : null);
    return [buttons("Cells show", "host-matrix.show", MATRIX), key(MATRIX[byBytes ? "bytes" : "speed"], [...PARTS.map((p, n) => ({fill: shade("transfer", p), label: text[n]})), ...(byBytes ? [] : [{fill: FILLS[0], label: "only files below 1 MiB"}, {fill: SOME_FAILED, label: "some failed"}]), {fill: ink("failed"), label: "all failed"}, {fill: ink("page"), label: "no transfer", line: true}]),
      h("div", {class: half ? "matrix-and" : null}, matrix({names, end, width: half ? width - 420 : width, label: "Transfers from machine to machine", rows: "sent by", columns: "received by", fills: FILLS, cells: rows.map(r => ({...r, row: at.get(r.source), column: at.get(r.target), fill: byBytes ? amountFill(r) : fillOf(r)})),
        tip: (c, source, target) => ({title: `${shorten(source, end)} to ${shorten(target, end)}`, groups: [{rows: c ? [{label: "transfers", text: count(c.transfers)}, {label: "failed", text: count(c.failed), colour: "failed", off: !c.failed}, {label: "size", text: size(c.bytes)}, {label: "speed", colour: "transfer", text: c.speed === null ? "no large file" : speedOf(c.speed)}] : [{label: "no transfer", text: ""}]}]}),
        pick: c => change({page: "explorer", find: {list: "transfers", pick: between(c)}})}), lists),
      grid({title: `All ${some(rows.length, "pair")} of machines`, sort: "pairs.sort", first: byBytes ? "-bytes" : "-failed", rows, columns: [
        {name: "Transfers by Machine Pair", left: true, by: "source", cell: open}, {name: "Transfers", by: "transfers", cell: r => count(r.transfers)}, {name: "Failed", by: "failed", cell: r => count(r.failed)}, {name: "Size", by: "bytes", cell: r => size(r.bytes)}, {name: "Speed", by: "speed", about: "Of transfers of 1 MiB or more", cell: r => r.speed === null ? "" : speedOf(r.speed)}]})];
  },
};

// The transfers of a pair of machines as rows of the Explorer
const between = ({source, target}) => ({route: ["worker to worker"], source_host: [source], dest_host: [target]});

const anyMoved = senders => rowsOf(senders.tables.main).some(r => r.sent || r.received || r.from_manager_bytes > 0);
export const senders = {
  id: "senders", room: 500,
  title: "Transfers by Machine",
  question: "How much did each machine send and receive, with which speed, and how many of its transfers failed?",
  ask: {senders: {metric: "host_transfers"}},
  tell: ({senders}) => {
    const rows = rowsOf(senders.tables.main).filter(r => r.slow), [w] = rowsOf(senders.tables.whole), end = domain(senders.tables.main.data.host), names = rows.sort((p, q) => p.send_speed - q.send_speed).map(r => shorten(r.host, end));
    return !anyMoved(senders) ? `No file went to or from a worker ${here()}.` : w.usual_speed === null ? "No machine has 20 transfers to others of 10 ms or more." : `The median speed of the machines with 20 transfers or more was ${speedOf(w.usual_speed)}.${rows.length ? `  ${some(rows.length, "machine")} had less than a tenth of that, ${names.slice(0, 5).join(", ")}${names.length > 5 ? ` and ${count(names.length - 5)} more` : ""}.` : ""}`;
  },
  draw: ({senders}) => {
    if (!anyMoved(senders)) return null;
    const rows = rowsOf(senders.tables.main);
    const most = Math.max(...rows.flatMap(r => [r.sent_bytes, r.received_bytes, r.from_manager_bytes]), 1), end = domain(rows.map(r => r.host)), failed = (n, all, where) => n ? listed("transfers", {route: ["worker to worker"], ...where, result: BAD}, `${count(n)} of ${count(all)}`) : all ? `0 of ${count(all)}` : "";
    return grid({rows, sort: "senders.sort", first: "-sent_bytes", columns: [
      {name: "Machine", left: true, by: "host", cell: r => machineLink(r.host, shorten(r.host, end))}, {name: "Sent to workers", left: true, by: "sent_bytes", cell: r => bar([{value: r.sent_bytes, colour: "transfer"}], most, size(r.sent_bytes))}, {name: "Failed", by: "send_failed", cell: r => failed(r.send_failed, r.sent, {source_host: [r.host]})},
      {name: "Median speed", by: "send_speed", cell: r => r.send_speed === null ? "" : r.slow ? h("b", {}, speedOf(r.send_speed)) : speedOf(r.send_speed)}, {name: "Received from workers", left: true, by: "received_bytes", cell: r => bar([{value: r.received_bytes, colour: "transfer"}], most, size(r.received_bytes))},
      {name: "Failed", by: "receive_failed", cell: r => failed(r.receive_failed, r.received, {dest_host: [r.host]})}, {name: "Median speed", by: "receive_speed", cell: r => r.receive_speed === null ? "" : speedOf(r.receive_speed)}, {name: "From the manager", by: "from_manager_bytes", cell: r => size(r.from_manager_bytes)}, {name: "Skipped as Source", by: "avoided", cell: r => r.avoided ? often(r.avoided) : ""}]});
  },
};

// --------------------------------------------------------------------------------------------------------- inputs and files

// The kinds of files have the words of the caches over time, here at the beginning of a line
const kindOf = kind => named("cached_bytes", kind ?? "unknown").label.replace(/^./, c => c.toUpperCase());
export const hits = {
  ...chart("input-cache-hits"), room: 380,
  about: ["An input needed no new transfer when the worker had it or when it was already on its way there.  This is counted from the requests in the log at the time when the attempt was sent."],
  tell: ({hits}) => { const rows = rowsOf(hits.tables.main), there = rows.filter(r => r.source === "cached").reduce((n, r) => n + r.inputs, 0); return hits.counted ? `${there ? `${percent(there, hits.counted)} of ${some(hits.counted, "input")} needed no new transfer` : `${some(hits.counted, "input")}, and each of them needed a new transfer`}.` : `No attempt with an input was sent ${here()}.`; },
  draw: ({hits}) => { const rows = rowsOf(hits.tables.main); return [...new Set(rows.map(r => r.kind))].map(kind => h("figure", {}, h("figcaption", {}, h("h3", {}, kindOf(kind))),
    bars(rows.filter(r => r.kind === kind).map(r => ({label: `${named("cache_hits", r.source ?? "unknown").label}, ${size(r.bytes)}`, value: r.share, colour: named("cache_hits", r.source ?? "unknown").colour, text: percent(r.share, 1), more: count(r.inputs)})), 1))); },
};

const BY = {bytes: "Moved bytes", transfers: "Transfers", failed: "Failed transfers"};
const madeBy = r => r.origin === "from the program" ? r.origin : words(r.category, 32);
export const costs = {
  id: "costs", room: 600,
  title: "Most Transferred Files",
  question: "Which files moved again and again?",
  ask: {costs: {metric: "file_costs", params: () => ({by: picked("costs.by", BY)})}},
  again: ["pick"],
  tell: ({costs}) => {
    const rows = rowsOf(costs.tables.groups), [r] = rows, own = rows.find(r => r.origin === "from the program");
    if (!r) return `No file moved ${here(costs)}.`;
    const parts = [r.origin === "from the program" ? null : `Files made by ${brief(r.category, 32)} moved the most, ${size(r.moved_bytes)} for ${size(r.bytes)} of files.`, own && own.moved_bytes > 0 ? `The ${some(own.files, "file")} of the program have ${size(own.bytes)}, and ${size(own.moved_bytes)} were sent for them, one of them ${often(own.most)}.` : null];
    return parts.filter(Boolean).join("  ");
  },
  draw: ({costs}, {run}) => {
    const groups = rowsOf(costs.tables.groups), rows = rowsOf(costs.tables.main), most = Math.max(...groups.map(r => r.moved_bytes), 1), top = Math.max(...rows.map(r => r.moved_bytes), 1);
    if (!groups.length) return null;
    return [grid({title: "Files by Producing Category", rows: groups, columns: [{name: "Made by", left: true, cell: madeBy}, {name: "Files", cell: r => count(r.files)}, {name: "Size of one copy", cell: r => size(r.bytes)}, {name: "Moved for a task, and as replication copies", left: true, cell: r => bar([{value: r.moved_bytes - r.extra_bytes, colour: "transfer"}, {value: r.extra_bytes, colour: "transfer", hatched: true}], most, `${size(r.moved_bytes)}, ${size(r.extra_bytes)} for replication`)},
      {name: "Transfers", cell: r => count(r.transfers)}, {name: "Failed", cell: r => count(r.failed)}, {name: "Most of one file", cell: r => count(r.most)}]}),
    buttons("Files with the most", "costs.by", BY), grid({rows, columns: [{name: "File", left: true, cell: r => fileLink(r.file, r.path ?? r.name, 44)}, {name: "Made by", left: true, cell: madeBy}, {name: "Size", cell: r => size(r.bytes)}, {name: "Moved", left: true, cell: r => bar([{value: r.moved_bytes - r.extra_bytes, colour: "transfer"}, {value: r.extra_bytes, colour: "transfer", hatched: true}], top, size(r.moved_bytes))},
      {name: "Transfers", cell: r => listed("transfers", {file: [r.file]}, count(r.transfers))}, {name: "Failed", cell: r => r.failed ? listed("transfers", {file: [r.file], result: BAD}, count(r.failed)) : "0"}, {name: "Tasks that read it", cell: r => count(r.readers)}, {name: LOG, left: true, cell: r => inLog(run, [{label: "its first transfer", line: r.first_line}])}]})];
  },
};

// ------------------------------------------------------------------------------------------------------- copies and losses

export const copies = {
  ...chart("copies"), room: 480,
  tell: ({copies, lost}) => { const [w] = rowsOf(lost.tables.whole); return !copies.total ? "The run made no temporary file." : w.files ? `Files that tasks made lost their last copy ${often(w.files)} while tasks still ran.  ${w.back ? `A copy came back ${often(w.back)}, ${w.back === 1 ? "" : "half of the time "}${within(duration(w.back_p50_s))}.` : "No copy came back."}` : "No file that a task made lost its last copy while tasks still ran."; },
  rows: ({copies}) => copies.total ? [row("copies", "copies", 190), row("copies", "lost", 96)] : [],
};

export const losses = {
  id: "losses", room: 450,
  title: "Lost Files",
  question: "On which machines were the last copies, and were the files made again?",
  about: ["That a file lost its last copy is worked out from all copies and from the ends of the connections.  No line of the log says it."],
  ask: {lost: {metric: "files_lost"}},
  tell: ({lost}) => { const [w] = rowsOf(lost.tables.whole); return !w.files && !w.at_end ? `No file that a task made lost its last copy ${here(lost)}.` : `${w.files ? `${size(w.bytes)} lost their last copy while tasks still ran.${w.back || w.back_later ? `  ${list([w.back ? `${count(w.back)} of these files had a copy again ${here(lost)}` : null, w.back_later ? `${count(w.back_later)}${w.back ? "" : " of these files"} only later` : null].filter(Boolean))}.` : ""}` : ""}${w.at_end ? `${w.files ? "  " : ""}${some(w.at_end, "file")} lost their last copy after the last attempt.` : ""}`; },
  draw: ({lost}, {run}) => {
    const rows = rowsOf(lost.tables.events).filter(r => !r.at_end), end = domain(rows.map(r => r.host ?? "")), most = Math.max(...rows.map(r => r.files), 1);
    return rows.length ? grid({rows, sort: "losses.sort", columns: [{name: "Machine", left: true, by: "host", cell: r => machineLink(r.host, shorten(r.host ?? "", end))}, {name: "Time", left: true, by: "time", cell: r => link("moment", r.time, stamp(r.time))},
      {name: "Files whose last copy it had", left: true, by: "files", cell: r => bar([{value: r.files, colour: "failed"}], most, `${count(r.files)}, ${size(r.bytes)}`)}, {name: "There again later", by: "back", cell: r => count(r.back)}, {name: "Median time without a copy", cell: r => r.back_p50_s === null ? "" : duration(r.back_p50_s)},
      {name: "Made by, for most of them", left: true, cell: r => words(r.category, 32)}, {name: LOG, left: true, cell: r => inLog(run, [{label: "the first of these copies went away", line: r.first_line}])}]}) : null;
  },
};

// ------------------------------------------------------------------------------------------------------- cache over time

export const cache = {
  ...chart("cached-bytes"), room: 380,
  tell: ({cached, one}) => { const all = wholeOf(cached, "all", "mean"), single = wholeOf(one, "one copy", "mean"); return all ? `The caches held ${size(all)} on average and ${size(wholeOf(cached, "all", "high"))} at most, ${single < 0.9995 * all ? `and ${percent(all - single, all)} of it were further copies.` : "and less than 0.1% of it were further copies."}` : `Nothing was in the caches ${here()}.`; },
  rows: ({cached}) => wholeOf(cached, "all", "mean") ? [row("cached-bytes", "cached", 190), row("cached-bytes", "copied", 130)] : [],
};

const filesOf = (name, {write = size, unit = "files", zero = n => n === 1 ? "has the value 0" : "have the value 0", ...more} = {}) => [name, {unit, write, zero, columns: ofFiles(write, name.endsWith("size")), first: "Group", group: value => words(name === "input size" ? kindOf(value) : value, 40), ...more}];
const empty = {places: SIZES, zero: n => n === 1 ? "is empty" : "are empty"};
export const sizes = spreads({
  ...titled("file-sizes"), room: 1000,
  quantities: Object.fromEntries([filesOf("input size", empty), filesOf("output size", empty), filesOf("transfer speed", {write: speedOf, unit: "transfers", places: SIZES}), filesOf("retention", {write: duration}), filesOf("other retention", {write: duration}), filesOf("most copies", {write: level, places: COUNTS, title: wholeNumbers("copy", "copies")})]),
});

export const order = oneByOne({
  id: "files-in-order", room: 700, kind: "file",
  title: "File Sizes and Lifetimes by Creation Order",
  question: "How large was each file, how many copies did it have, and how long was it kept, in the order of the first copies?",
  quantities: {"input size": {write: size, places: SIZES}, "output size": {write: size, places: SIZES}, "most copies": {write: count, places: COUNTS}, retention: {write: duration}, "other retention": {write: duration}},
});

// Who sent and received at each time, and what each worker had
export const incoming = byWorker("incoming", {id: "worker-incoming", title: "Incoming Transfers by Worker", question: "How many transfers to each worker were under way at each time?", about: ["A transfer counts from the start of the fetch to its end.  One that failed has no start in the log, and counts from its request."]});
export const outgoing = byWorker("outgoing", {id: "worker-outgoing", title: "Outgoing Transfers by Worker", question: "How many transfers from each worker were under way at each time?", about: ["A transfer counts from the start of the fetch to its end.  One that failed has no start in the log, and counts from its request."]});
export const cached = byWorker("cached", {id: "worker-cached", title: "Cache Usage by Worker", question: "How much data did each worker hold at each time?", write: size, step: size});

export const manager = {
  ...chart("manager", {manager: {lines: ({tables: {main: {data}}}) => new Map([["sending", data.sending], ["fetching", data.fetching], ["longest", data.answer_max_s], ["median", data.answer_p50_s]].map(([name, value]) => [name, {edges: data.start.length ? [data.start[0], ...data.end] : [], value}]))}}), room: 380,
  tell: ({manager}) => { const {data} = manager.tables.main, most = data.sending.map((v, n) => (v ?? 0) + (data.fetching[n] ?? 0)), n = most.indexOf(Math.max(...most)); return most[n] > 0 ? ["In the busiest part, at ", link("moment", data.start[n], stamp(data.start[n])), `, it spent ${percent(Math.min(1, most[n]))} of the time on moving files.`] : "By the clock of the log, whose steps are 10 ms, the manager spent no time on moving files."; },
  rows: ({manager}) => [
    ...(["sending", "fetching"].some(name => manager.tables.whole.data[name][0] > 0) ? [row("manager", "files", 96, {number: ({manager}, name) => percent(manager.tables.whole.data[name][0])})] : []),
    ...(manager.counted ? [row("manager", "answers", 80, {number: ({manager}, name) => took(manager.tables.whole.data[{longest: "answer_max_s", median: "answer_p50_s"}[name]][0])})] : []),
  ],
};

export const data = run => viewsOf(run, "files", [ways, moved, costs, pairs, senders, peers, failures, incoming, outgoing, cache, cached, hits, copies, losses, sizes, order, manager]);
