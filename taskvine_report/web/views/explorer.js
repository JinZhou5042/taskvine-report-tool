// Every task, attempt, worker, connection, file, transfer and library as a table, to find the one that is looked for.

import * as api from "../core/api.js";
import {busy, NAMES, whileLoading} from "../core/card.js";
import {h, put} from "../core/dom.js";
import {inLog} from "../core/evidence.js";
import {brief, count, duration, id, level, size, some, stamp} from "../core/format.js";
import {called, errorOf, tellApart, wholeNames} from "../core/names.js";
import {fileLink, link, timelineLink} from "../core/open.js";
import {change, listen, state} from "../core/state.js";
import {named} from "../core/style.js";
import {fail} from "../core/trouble.js";
import {isHeld, isWhole, length, onRelease, shown} from "../core/window.js";
import {outside, range, told as toldOf, otherWays, waysOf} from "./found.js";
import {detailOf, LOG, long, machine, outcome, swatch, taskOutcome, leftColour, whyLeft, words} from "./words.js";

const PAGE = 200, TYPING = 100, MOST = 1000, SOON = 2000;         // rows of one answer, milliseconds, the most rows that the server gives at once, and pixels before the end
const ALWAYS = ["result", "exit_code"];         // columns that stay when all rows have the same value
const ASKED = ["until_lost_s", "until_result_s"];       // columns that are there only when they sort or limit the list
// What a cell shows besides the column that it is sorted by, which all have to be the same in every row before the list says so
const BESIDE = {source_host: ["source_worker", "route"], dest_host: ["dest_worker"]};
const isSame = (same, column) => [column, ...BESIDE[column] ?? []].every(name => Object.hasOwn(same, name));
// A column with one value for all rows is a sentence above the table, but not the first one, the one that sorts, and those in ALWAYS
export const shownColumns = (columns, same, sorted, pick = {}) => columns.filter(([, column]) => !ASKED.includes(column) || column === sorted || column in pick).filter(([, column], n) => !n || column === null || !isSame(same, column) || ALWAYS.includes(column) && same[column] !== null || column === sorted);
// Two moments of a long run differ in the seconds, and the exact one is at the pointer
const at = t => t === null ? "not in the log" : h("span", {title: stamp(t, 0.001)}, stamp(t, length() < 100 ? 0.01 : 1)), only = v => v === null ? "" : count(v), text = most => v => v === null ? "" : words(v, most);
// [title, column of the table, cell, left]
const num = (title, column, cell = only) => [title, column, r => cell(r[column])], word = (title, column, most = 40) => [title, column, r => text(most)(r[column]), true];
const ran = v => v === null ? "" : duration(v);
// The end of an error says what went wrong, so it stands first
const error = r => { if (r.error === null) return ""; const {end, before} = errorOf(r.error); return h("span", {title: r.error}, end, before ? h("span", {class: "quiet"}, `, ${brief(before, 60)}`) : null); };
const place = (host, id) => [["Machine", host, r => r[host] === null ? "" : machine(r[host]), true], ["Worker", id, r => link("worker", r[id], r[id] === null ? "" : undefined)]];

// The lines with the reasons of the attempts of a task that failed
async function reasonsOf(run, r, signal) {
  if (!r.failed_attempts) return [];
  const attempts = api.rowsOf(await api.table(run, "attempts", {where: JSON.stringify({task: [r.task], result: ["failed"]})}, signal));
  return attempts.map(a => ({label: `attempt ${a.try} failed, ${called("reason", a.reason)}`, line: a.reason_line ?? a.end_line}));
}

// What the grammar calls by a name that says nothing to a reader
const KINDS = {leave_xfer: "worker closed after failed transfers", exposed: "security warning", application: "message of the program"};

// name of the list in lists.py: title, columns, lines of the log of a row, more of them that have to be asked for, columns to choose from, the filters of the page that it follows
export const LISTS = {
  tasks: {title: "All Tasks", page: "tasks", columns: [["Task", "task", r => link("task", r.task)], word("Category", "category", 34), ["Result", "result", taskOutcome, true], num("Attempts", "attempts"), num("Failed", "failed_attempts"), num("Longest run", "longest_s", ran), num("Submitted", "created", at), num("Ended", "done", at), num("Until the result", "response_s", long), num("In the queue", "waited_s", long), num("Time in failed attempts", "lost_s", long), word("Kind", "kind"), word("Command", "command", 40), word("Library", "library"), num("Exit code or signal", "exit_code", v => v === null ? "" : String(v))],
    lines: r => [{label: "submitted", line: r.created_line}, {label: "end", line: r.done_line}, {label: "reason", line: r.reason_line}], more: reasonsOf, pick: ["result", "reason", "category", "kind"], follows: ["kind", "category", "result", "reason"]},
  attempts: {title: "All Attempts", page: "tasks", columns: [["Task", "task", r => link("task", r.task)], num("Attempt", "try"), word("Category", "category", 28), ["Result", "result", outcome, true], ["Detail", "detail", r => text(30)(detailOf(r.detail)), true], ...place("host", "worker"), num("Sent", "dispatched", at), num("Sent to end", "took", v => v === null ? "no end" : long(v)), num("Running time", "ran_s", long), num("Until it was lost", "until_lost_s", long), num("Until the result after it", "until_result_s", long), num("End", "end", at), num("Cores", "cores", level), word("Kind", "kind"), num("Exit code or signal", "exit_code", v => v === null ? "" : String(v)),
      ["", null, r => timelineLink(r.attempt), true]],
    lines: r => [{label: "sent", line: r.dispatched_line}, {label: "finished at the worker", line: r.finished_line}, {label: r.result === "success" ? "result at the manager" : "given up", line: r.end_line}, {label: "reason", line: r.reason_line}], pick: ["result", "reason", "detail", "category", "host", "kind"], follows: ["kind", "category", "result", "reason", "host", "worker"]},
  workers: {title: "All Workers", page: "workers", columns: [["Worker", "worker", r => link("worker", r.worker)], ["Machine", "host", r => machine(r.host), true], num("Connections", "sessions"), num("Time connected", "connected_s", long), num("Attempts", "attempts"), num("Failed", "failed_attempts"), num("Run time", "ran_s", long), num("Mean run", "ran_mean_s", long), num("Largest cache", "most_bytes", size), num("Files", "cached_files"), num("Cores", "cores", level), num("First connected", "first_connected", at), num("Last seen", "last_seen", at), word("TaskVine", "version"), word("Name", "name", 36)],
    lines: null, pick: ["host", "version"], follows: ["host", "worker"]},
  sessions: {title: "All Connections", page: "workers", columns: [["Worker", "worker", r => link("worker", r.worker)], ["Machine", "host", r => machine(r.host), true], num("Connected", "connected", at), num("Left", "left", at), num("Connection Time", "stayed_s", long), ["How it left", "left_reason", r => [swatch(leftColour(r)), " ", whyLeft(r)], true], num("Attempts", "attempts"), num("Libraries", "libraries"), num("Cores", "cores", level), num("GPUs", "gpus", level), word("Address", "address")],
    lines: r => [{label: "connected", line: r.connected_line}, {label: "reason", line: r.reason_line}, {label: "gone", line: r.left_line}], pick: ["left_reason", "host"], follows: ["host", "worker"]},
  files: {title: "All Files", page: "data", columns: [["File", "file", r => link("file", r.file)], ["Name", "name", r => fileLink(r.file, r.path ?? r.name, 44), true], word("Kind", "kind"), num("Size", "bytes", size), ["Made by", "producer", r => r.producer === null ? "" : ["task ", link("task", r.producer)], true], num("Read by", "readers", v => v === null ? "" : some(v, "task")), num("Copies", "copies"), num("Most at a time", "most_copies"), num("Times lost", "times_lost"), num("First copy", "first_copy", at), num("With a copy", "kept_s", v => v === null ? "" : long(v))],
    lines: null, pick: ["kind", "copies", "times_lost"], follows: []},
  transfers: {title: "All Transfers", page: "data", columns: [["Asked for", "requested", r => link("moment", r.requested, at(r.requested))], ["File", "file_name", r => r.file === null ? h("span", {class: "quiet"}, "standard output") : fileLink(r.file, r.file_name, 30), true], ["Result", "result", r => [swatch(r.result === "ok" ? "transfer" : ["unfinished", "end not in the log", "not there"].includes(r.result) ? "neutral" : "failed"), " ", called("how", r.result)], true], ["Error", "error", error, true], word("Route", "route"), ["Purpose", "purpose", r => r.purpose === null ? "" : named("routes", r.purpose).label, true], ["From", "source_host", r => r.source_worker === null ? h("span", {class: "quiet"}, r.route.startsWith("url") ? "a url" : "the manager") : [link("worker", r.source_worker, `worker ${id(r.source_worker)}`), h("span", {class: "quiet"}, ", ", words(r.source_host, 22))], true],
      ["To", "dest_host", r => r.dest_worker === null ? h("span", {class: "quiet"}, "the manager") : [link("worker", r.dest_worker, `worker ${id(r.dest_worker)}`), h("span", {class: "quiet"}, ", ", words(r.dest_host, 22))], true], num("Size", "bytes", size), num("Took", "seconds", long)],
    lines: r => [{label: "asked for", line: r.line}, {label: "end", line: r.end_line}], pick: ["result", "route", "purpose", "same_machine", "error"], follows: ["host", "worker"]},
  libraries: {title: "All Libraries", page: "workers", columns: [["Instance", "library", r => id(r.library)], word("Library", "name"), ...place("host", "worker"), num("Sent", "sent", at), num("Started", "started", v => v === null ? "never" : at(v)), num("Ended", "ended", v => v === null ? "still there" : at(v)), ["How it ended", "end_reason", r => called("end_reason", r.end_reason), true], num("Calls while it was up", "calls"), num("Slots", "slots"), num("Cores", "cores", level)],
    lines: r => [{label: "sent", line: r.sent_line}, {label: "started", line: r.started_line}, {label: "gone", line: r.ended_line}], pick: ["end_reason", "name", "host"], follows: ["host", "worker"]},
  waits: {title: "All Queue Waits", page: "tasks", columns: [["Task", "task", r => link("task", r.task)], num("Before attempt", "try"), word("Category", "category", 34), num("Began", "start", at), num("Waited", "seconds", long), ["State for most of it", "state", r => named("wait_states", r.state).label, true], word("Ended", "ended"), num("No worker", "empty_s", long), num("All cores in use", "full_s", long), num("A core was free", "free_s", long), word("Kind", "kind")],
    lines: null, pick: ["state", "ended", "category", "kind"], follows: ["kind", "category"]},
  notices: {title: "Manager Messages", page: "overview", columns: [num("Time", "time", at), ["Kind", "kind", r => KINDS[r.kind] ?? r.kind.replaceAll("_", " "), true], ["Text", "text", r => h("span", {class: "said"}, r.text), true], num("How often", "count")], lines: r => [{label: "message", line: r.line}], pick: ["kind"], follows: []},
};
const LABEL = {left_reason: "how it left", end_reason: "how it ended", host: "machine", route: "route", purpose: "purpose", same_machine: "same machine", times_lost: "times lost", error: "error", ended: "ended", version: "TaskVine", name: "library", source_worker: "from worker", dest_worker: "to worker", source_host: "from machine", dest_host: "to machine", started: "started", ran_s: "ran", until_lost_s: "until it was lost", until_result_s: "until the result after it", response_s: "until the result", seconds: "waited"};
const label = column => LABEL[column] ?? column.replaceAll("_", " "), said = (column, value, list) => { if (column === "error" && value !== null) { const {end, before} = errorOf(value); return before ? `${end}, …${before.slice(-44)}` : brief(end, 60); } const v = column === "detail" ? detailOf(value) : called(column === "result" ? {tasks: "task_result", transfers: "how"}[list] ?? column : column, value); return v === null ? "none" : v === true ? "yes" : v === false ? "no" : brief(String(v), 60); };

const onlyOf = (list, pick) => Object.entries(pick).map(([column, values]) => `only ${label(column)} ${Array.isArray(values) ? values.map(v => said(column, v, list)).join(" or ") : range(values)}`);

// How far down each list was, as [list with its query, {top, rows}], also after the page was loaded again
const depths = new Map(), KEPT = "places in lists", FEW = 50;
try { for (const [key, place] of JSON.parse(sessionStorage.getItem(KEPT) ?? "[]")) depths.set(key, place); } catch { /* without a storage a list begins at its top */ }
globalThis.addEventListener?.("pagehide", () => { try { sessionStorage.setItem(KEPT, JSON.stringify([...depths].slice(-FEW))); } catch { /* the same */ } });

// What the fields above the table hold and how much of the list the table has, for a page on paper
export function onPaper(list, {matched, rows}, {pick, sort}) {
  const only = onlyOf(list, pick);
  const by = LISTS[list].columns.find(([, column]) => column && column === sort.replace("-", ""))?.[0];
  return `${[`${LISTS[list].title}`, ...only, by ? `sorted by ${by.toLowerCase()}${sort.startsWith("-") ? ", the largest first" : ""}` : null].filter(Boolean).join(", ")}.  ${rows < matched ? `This paper has the first ${count(rows)} of ${count(matched)} rows.` : "All of these rows are on this paper."}`;
}

// The lists of a page as entries of its menu.  Each comes back as it was left
const kept = new Map();
const keptOf = (run, list) => `${run} ${list}`;
export const listViews = (run, page) => [{head: "Tables"}, ...Object.entries(LISTS).filter(([, list]) => list.page === page).map(([name, {title}]) =>
  ({id: `list-${name}`, title, patch: {page, find: kept.get(keptOf(run.id, name)) ?? {list: name}}, now: state().find?.list === name}))];

export function explorer(run) {
  const title = h("h2", {id: "explorer-title"}), search = h("input", {type: "search", "aria-label": "Search in this list", oninput: () => { clearTimeout(typing); typing = setTimeout(() => { typing = null; find({search: search.value.trim()}, "replace"); }, TYPING); }});
  const choices = h("div", {class: "choices"}), told = h("p", {class: "quiet rows-told"}), late = h("p", {class: "late quiet", role: "status", hidden: true}, "Loading the rows"), paper = h("p", {class: "paper-only"}), ways = h("div", {class: "ways"}), elsewhere = h("div", {class: "ways"}), notes = h("div", {class: "notes"}), wrong = h("div", {class: "wrong", hidden: true}), body = h("div", {});
  const node = h("section", {class: "card explorer", id: "explorer", "aria-labelledby": "explorer-title"}, late, h("header", {}, title), h("div", {class: "tools"}, search, choices), wrong, told, paper, ways, elsewhere, notes, body);
  let next = null, wait = null, typing = null, resting = null, chose = false, drawn = null, lines = new AbortController();

  const now = () => { const f = state().find ?? {}, list = Object.hasOwn(LISTS, f.list) ? f.list : "tasks"; return {list, pick: f.pick ?? {}, search: f.search ?? "", ended: f.ended === true, sort: f.sort ?? ""}; };
  // Only what is not the usual goes into the address
  const find = (patch, how) => { const next = {...now(), ...patch}, short = {list: next.list}; if (Object.keys(next.pick).length) short.pick = next.pick; for (const key of ["search", "ended", "sort"]) if (next[key]) short[key] = next[key]; if (JSON.stringify(short) === JSON.stringify(state().find)) return; chose = true; change({find: short}, how); };
  // What is above and in the table belongs to one question, so nothing of it stays when another one has no answer
  const empty = () => { for (const part of [told, notes, ways, elsewhere, paper, body]) put(part); drawn = null; };

  // The filter of the page as far as this list has it, together with what was chosen here
  function asked() {
    const {list, pick} = now(), {follows} = LISTS[list], where = {}, left = [];
    for (const [name, values] of Object.entries(state().where)) if (follows.includes(name)) where[name] = name === "worker" ? values.map(Number) : values; else left.push(name);
    for (const [name, values] of Object.entries(pick)) { if (!Array.isArray(values)) { where[name] = values; continue; } const both = where[name] ? values.filter(v => where[name].includes(v)) : values; where[name] = both.length ? both : [""]; }
    const window = isWhole() ? null : shown();
    return {where, left, query: {...(Object.keys(where).length ? {where: JSON.stringify(where)} : {}), ...(window ? {from: window[0], to: window[1]} : {}), ...(now().ended ? {ended: 1} : {}), ...(now().search ? {search: now().search} : {})}};
  }

  async function load() {
    wait?.abort();
    const mine = wait = new AbortController(), {list, sort} = now(), {query, left} = asked();
    const key = JSON.stringify([run.id, list, query, sort]);
    if (chose) depths.delete(key);                     // another order or choice begins at the top
    chose = false;
    const was = depths.get(key);
    busy(1);
    const loaded = whileLoading(() => node.classList.add("loading"), () => { late.hidden = false; });
    try {
      next = (start, size = PAGE) => api.table(run, list, {...query, size, ...(sort ? {sort} : {}), ...(start ? {start} : {})}, mine.signal);
      const found = await next(0, Math.min(MOST, Math.max(PAGE, was?.rows ?? 0)));
      // Who was further down has all rows up to there again
      for (let more = found; was && more.rows && found.rows < Math.min(was.rows, found.matched);) {
        more = await next(found.rows, MOST);
        for (const [name, values] of Object.entries(more.data)) found.data[name] = found.data[name].concat(values);
        found.rows += more.rows;
      }
      fail(wrong, null);
      paint(found, left, key, was?.top ?? 0);
      if (!found.matched && now().search && (Object.keys(asked().where).length || query.from !== undefined || query.ended)) put(elsewhere, await outside(run, list, now().search, mine.signal));
      pickers(list, query, mine.signal);
    } catch (error) {
      if (error.name === "AbortError") return;
      if (error.code === "changed") dispatchEvent(new CustomEvent("changed"));
      empty();
      fail(wrong, error, load);
    } finally {
      loaded();
      if (wait === mine) { node.classList.remove("loading"); late.hidden = true; }
      busy(-1);
    }
  }

  function paint(found, left, key, top) {
    const {list, sort, search: words_, pick} = now(), {columns, lines: places, more} = LISTS[list], rows = api.rowsOf(found), {same, matched, total} = found;
    const seen = shownColumns(columns, same, sort.replace("-", ""), pick), alike = columns.filter(c => !seen.includes(c) && isSame(same, c[1]) && same[c[1]] !== null);
    let there = rows.length, stuck = false;
    lines.abort();
    lines = new AbortController();
    const head = ([title, column, , isLeft]) => {
      const on = sort.replace("-", "") === column && column !== null, down = sort.startsWith("-");
      return h("th", {scope: "col", class: isLeft ? "text" : null, "aria-sort": on ? down ? "descending" : "ascending" : null}, column === null ? title : h("button", {type: "button", class: "sort", "data-key": `sort ${column}`, title: `Sort by ${title.toLowerCase()}`, onclick: () => find({sort: on ? `${down ? "" : "-"}${column}` : isLeft ? column : `-${column}`})}, title, h("span", {"aria-hidden": "true"}, on ? down ? " ↓" : " ↑" : "")));
    };
    const line = r => h("tr", {}, seen.map(([, , cell, isLeft]) => h("td", {class: isLeft ? "text" : null}, cell(r))), places ? h("td", {class: "text at-end"}, inLog(run, places(r), lines.signal, "lines", more && (() => more(run, r, lines.signal)))) : null);
    // In another order the columns keep their widths, so that the next head is still under the pointer
    const old = body.querySelector(".scroll"), across = old?.scrollLeft ?? 0, about = JSON.stringify(asked().query) + list;
    const wide = new Map(about === drawn ? [...old?.querySelectorAll("th > [data-key]") ?? []].map(button => [button.dataset.key, button.parentElement.getBoundingClientRect().width]) : []);
    drawn = about;
    put(body, rows.length ? h("div", {class: "scroll whole", tabindex: 0, role: "region", "aria-label": LISTS[list].title}, h("table", {}, h("thead", {}, h("tr", {}, seen.map(head), places ? h("th", {scope: "col", class: "text at-end"}, LOG) : null)),
      h("tbody", {}, rows.map(line)), h("tfoot", {hidden: rows.length >= matched}, h("tr", {}, h("td", {class: "text quiet", colspan: seen.length + 1}, "More rows are on their way"))))) : h("p", {class: "quiet nothing-here"}, total ? ["No row fits.  ", words_ ? null : h("button", {type: "button", class: "link", "data-key": "whole list", onclick: () => change({from: null, to: null, where: {}, find: {list}})}, "Show the whole list")] : `This run has no ${LISTS[list].title.toLowerCase()}.`));
    for (const button of body.querySelectorAll("th > [data-key]")) if (wide.has(button.dataset.key)) button.parentElement.style.minWidth = `${wide.get(button.dataset.key)}px`;
    tellApart(body);
    marked();
    // What is under the last column fades out as long as there is more to the right
    const box = body.querySelector(".scroll"), edge = () => box.classList.toggle("more", box.scrollWidth - box.clientWidth - box.scrollLeft > 2);
    if (box) { wholeNames(box); box.scrollLeft = across; box.scrollTop = top; box.addEventListener("scroll", () => { edge(); depths.delete(key); depths.set(key, {top: box.scrollTop, rows: there}); if (!stuck) further(); }, {passive: true}); new ResizeObserver(edge).observe(box); }
    told.textContent = toldOf(list, found, {words: words_, whole: isWhole(), ended: now().ended, only: [...new Set([...onlyOf(list, Object.fromEntries(Object.entries(state().where).filter(([name]) => LISTS[list].follows.includes(name)))), ...onlyOf(list, pick)])]});
    put(ways, waysOf(otherWays(list, found, words_), find));
    put(elsewhere);
    // The next rows come before somebody reaches the last one
    let going = false;
    const mine = next, rest = body.querySelector("tbody");
    async function further() {
      if (going || there >= matched || box.scrollHeight - box.clientHeight - box.scrollTop > SOON) return;
      going = true;
      busy(1);
      try {
        const added = api.rowsOf(await mine(there));
        if (next !== mine) return;
        rest.append(...added.map(line));
        there = added.length ? there + added.length : matched;
        body.querySelector("tfoot").hidden = there >= matched;
        tellApart(body);
        marked();
        put(paper, onPaper(list, {matched, rows: there}, {pick, sort}));
      } catch (error) {
        if (error.name === "AbortError" || next !== mine) return;
        if (error.code === "changed") dispatchEvent(new CustomEvent("changed"));
        stuck = body.querySelector("tfoot").hidden = true;             // the rows that are there stay, and the next try goes on below them
        fail(wrong, error, () => { stuck = body.querySelector("tfoot").hidden = false; fail(wrong, null); further(); });
        return;
      } finally { going = false; busy(-1); }
      further();
    }
    if (box) further();
    put(notes, alike.length && rows.length ? h("p", {class: "quiet"}, "The same in every row, so not shown, ", alike.map(([title, , cell], n) => [n ? ", " : "", `${title.toLowerCase()} `, cell(rows[0])]), ".") : null,
      left.length ? h("p", {class: "quiet"}, `This list cannot be limited to a ${left.map(name => NAMES[name] ?? name).join(" or a ")}, so that part of the filter has no effect.`) : null);
    chips(pick);
    put(paper, onPaper(list, found, {pick, sort}));
  }

  // The row of what stands beside the page
  function marked() { for (const row of body.querySelectorAll("tbody tr")) { const on = !!state().open && row.cells[0]?.querySelector("a")?.dataset.key === state().open; row.classList.toggle("open-row", on); if (on) row.setAttribute("aria-current", "true"); else row.removeAttribute("aria-current"); } }

  // A choice of the values of some columns, each with its number of rows
  const boxes = h("div", {class: "boxes"}), chosen = h("div", {class: "chips"}), lost = h("div", {class: "wrong", hidden: true});
  choices.append(boxes, chosen, lost);
  function chips(pick) {
    const {pick: listed} = LISTS[now().list];
    put(chosen, Object.entries(pick).filter(([column, values]) => !listed.includes(column) || values.length > 1).map(([column, values]) => h("span", {class: "chip"}, h("span", {class: "inside"}, h("span", {class: "quiet"}, `${label(column)} `), !Array.isArray(values) ? range(values) : values.map(v => said(column, v, now().list)).join(", ")),
      h("button", {type: "button", "aria-label": `Remove the condition ${label(column)}`, onclick: () => { const rest = {...now().pick}; delete rest[column]; find({pick: rest}); }}, "×"))),
      now().ended ? h("span", {class: "chip"}, h("span", {class: "inside"}, isWhole() ? "has ended" : "ended in the time range"), h("button", {type: "button", "aria-label": "Remove the condition ended", onclick: () => find({ended: false})}, "×")) : null);
  }
  async function pickers(list, query, signal) {
    const {pick: listed} = LISTS[list], {pick} = now();
    busy(1);
    try {
      const all = await Promise.all(listed.map(column => api.get(`/runs/${run.id}/values/${list}/${column}?${new URLSearchParams({v: run.version, ...query})}`, signal)));
      fail(lost, null);
      put(boxes, all.map(({column, values, rows: n, total}) => {
        const mine = pick[column], one = mine?.length === 1 ? mine[0] : undefined, known = values.map(v => JSON.stringify(v));
        if (total < 2 && !mine) return null;
        const select = h("select", {"aria-label": label(column), "data-key": column, class: mine ? "chosen-one" : null, onchange: () => { const rest = {...now().pick}; delete rest[column]; if (select.value) rest[column] = [JSON.parse(select.value)]; find({pick: rest}); }},
          h("option", {value: ""}, mine && mine.length > 1 ? `${label(column)}, ${count(mine.length)} values` : mine ? `any ${label(column)}` : `${label(column)[0].toUpperCase()}${label(column).slice(1)}`), one !== undefined && !known.includes(JSON.stringify(one)) ? h("option", {value: JSON.stringify(one), selected: true}, `${said(column, one, now().list)} (0)`) : null,
          values.map((v, k) => h("option", {value: known[k], selected: one !== undefined && JSON.stringify(one) === known[k]}, `${said(column, v, now().list)} (${count(n[k])})`)), total > values.length ? h("option", {disabled: true}, `${count(total - values.length)} more, search for them`) : null);
        return select;
      }));
    } catch (error) {
      if (error.name === "AbortError") return;
      put(boxes);
      fail(lost, error, load);
    } finally {
      busy(-1);
    }
  }

  function show() {
    const {list, search: words_} = now();
    title.textContent = LISTS[list].title;
    if (state().find) kept.set(keptOf(run.id, list), state().find);
    if (typing === null && search.value.trim() !== words_) search.value = words_;
    search.placeholder = {tasks: "Task number, category or command", attempts: "Task number, category or reason", workers: "Worker number, machine or address", sessions: "Worker number, machine or address", files: "File number, name or task 12", transfers: "File number, machine or task 12", libraries: "Name or machine", waits: "Task number or state", notices: "Words"}[list];
    load();
  }
  let listed = now().list;
  const missing = () => { clearTimeout(resting); if (resting) { resting = null; load(); } };
  const stops = [listen((_, changed, back) => {
    if (back) { clearTimeout(typing); typing = null; }
    if (changed.has("open")) marked();
    if (changed.has("clock")) load();
    if (changed.has("find")) { if (now().list !== listed) { listed = now().list; clearTimeout(typing); typing = null; put(boxes); empty(); } show(); }
    else if (["from", "to", "where"].some(name => changed.has(name))) { if (isHeld()) { clearTimeout(resting); resting = setTimeout(missing, 150); } else load(); }
  }), onRelease(missing)];
  // The key that most lists on the web have for their search
  const slash = event => { if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey || event.target.closest?.("input, select, textarea")) return; event.preventDefault(); search.focus(); search.select(); };
  document.addEventListener("keydown", slash);
  show();
  return {node, stop: () => { document.removeEventListener("keydown", slash); stops.forEach(stop => stop()); clearTimeout(typing); clearTimeout(resting); wait?.abort(); lines.abort(); }};
}
