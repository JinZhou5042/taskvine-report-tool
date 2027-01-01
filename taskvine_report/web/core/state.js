// What the page shows, all of it in the address, so a link or a reload shows the same again.
//
//   run    id of the run                       page   name of the page
//   from   start of the window in seconds      to     its end, both null for the whole run
//   lanes  the part of the timeline that is enlarged, as two places in the cores of all rows, null for all rows
//   where  {filter: [values]}                  hide   names of lines that are switched off, as "chart.row.line"
//   rows   the order of the rows of workers    what   the time whose spread is shown
//   open   what stands beside the page, as task-12, attempt-40, worker-3, file-7 or moment-93.5, core/open.js makes the links
//   around   the seconds before and after an open moment, null for a length that fits the window
//   find   the list of the Explorer, {list, pick: {column: [values] or {from, to} for a length}, search, ended, sort}, where ended leaves only what ended in the window, null for the first one
//   other  id of the run that this one is compared with
//   pick   the small choices of the cards, {"card.choice": value}
//   card   the view of the page that has the screen, null for the first one.  It stays when another run is chosen
//   clock  true when the time marks say the time of the clock, and else the time since the start

const EMPTY = {run: null, page: "overview", from: null, to: null, lanes: null, where: {}, hide: [], rows: "compact", what: "execution", open: null, around: null, find: null, other: null, pick: {}, card: null, clock: false};
// What belongs to one run and ends when another one is chosen
export const FRESH = {from: null, to: null, lanes: null, where: {}, hide: [], open: null, around: null, find: null, other: null, pick: {}};
export const ROWS = {compact: "Compact", join: "First connection", machine: "Machine"};
const listeners = new Set();
let now = {...EMPTY};

const number = text => text !== null && text !== "" && Number.isFinite(Number(text)) ? Number(text) : null;

const FAR = 1e12;
export function fromSearch(search) {
  const q = new URLSearchParams(search), out = {...EMPTY, run: q.get("run"), page: q.get("page") || EMPTY.page, from: number(q.get("from")), to: number(q.get("to")), hide: q.getAll("hide"),
    rows: Object.hasOwn(ROWS, q.get("rows")) ? q.get("rows") : EMPTY.rows, what: q.get("what") || EMPTY.what,
    open: q.get("open") ?? (q.get("attempt") ? `attempt-${q.get("attempt")}` : null),                       // links of before had the attempt by itself
    around: number(q.get("around")), find: null, other: q.get("other"), card: q.get("card"), clock: q.get("marks") === "clock"};
  const lanes = (q.get("lanes") ?? "").split(",").map(number);
  if (lanes.length === 2 && lanes[0] >= 0 && lanes[1] > lanes[0] && lanes[0] !== null) out.lanes = lanes;
  // One end alone goes as far as the run, which window.js knows
  if (out.from !== null) out.to ??= FAR; else if (out.to !== null) out.from = 0;
  if (out.from === null || out.to === null || out.to <= out.from) out.from = out.to = null;
  try {
    const where = JSON.parse(q.get("where") || "{}");
    if (where && typeof where === "object" && !Array.isArray(where) && Object.values(where).every(Array.isArray)) out.where = where;
  } catch { /* a broken filter in a link is no filter */ }
  try {
    const find = JSON.parse(q.get("find") || "null");
    if (find && typeof find.list === "string" && Object.values(find.pick ?? {}).every(given => Array.isArray(given) || given && typeof given === "object")) out.find = find;
  } catch { /* the same */ }
  out.pick = Object.fromEntries(q.getAll("pick").filter(text => text.includes(":")).map(text => [text.slice(0, text.indexOf(":")), text.slice(text.indexOf(":") + 1)]));
  return out;
}

export function toSearch(state) {
  const q = new URLSearchParams();
  if (state.run) q.set("run", state.run);
  if (state.page !== EMPTY.page) q.set("page", state.page);
  if (state.from !== null) { q.set("from", state.from); q.set("to", state.to); }
  if (state.lanes !== null) q.set("lanes", state.lanes.join(","));
  if (Object.keys(state.where).length) q.set("where", JSON.stringify(state.where));
  if (state.rows !== EMPTY.rows) q.set("rows", state.rows);
  if (state.what !== EMPTY.what) q.set("what", state.what);
  if (state.open !== null) q.set("open", state.open);
  if (state.around !== null) q.set("around", state.around);
  if (state.find !== null) q.set("find", JSON.stringify(state.find));
  if (state.other !== null) q.set("other", state.other);
  if (state.card) q.set("card", state.card);
  if (state.clock) q.set("marks", "clock");
  for (const name of state.hide) q.append("hide", name);
  for (const [name, value] of Object.entries(state.pick || {})) q.append("pick", `${name}:${value}`);
  const text = q.toString();
  return text ? `?${text}` : "";
}

export const state = () => now;
// Another order or filter gives other rows, so a place in them means nothing any more
const after = patch => ({...now, ...("rows" in patch || "where" in patch ? {lanes: null} : {}), ...patch});
// The address of the page after a change, for a link
export const addressOf = patch => toSearch(after(patch)) || "?";

// One of the small choices, where only the names in titles count and the first of them is chosen when nothing is
export const picked = (name, titles) => Object.hasOwn(titles, now.pick[name]) ? now.pick[name] : Object.keys(titles)[0];
export const pick = (name, value, how = "replace") => change({pick: value === null ? Object.fromEntries(Object.entries(now.pick).filter(([k]) => k !== name)) : {...now.pick, [name]: value}}, how);

// Changes the state and tells all listeners which names have changed.  "push" makes a step for the back button, "replace" does not.
export function change(patch, how = "push") {
  const old = now, next = after(patch);
  const changed = new Set(Object.keys(next).filter(k => JSON.stringify(next[k]) !== JSON.stringify(old[k])));
  if (!changed.size) return;
  now = next;
  const address = location.pathname + toSearch(now);
  if (how === "push") {
    history.replaceState({y: scrollY}, "");             // how far down the reader was, for the way back
    history.pushState(null, "", address);
  } else history.replaceState(history.state, "", address);
  tell(changed);
}

// fn gets the state, the names that have changed, and for the back button {y}, how far down the page was, which is undefined for the way forward
export function listen(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function tell(changed, back = null) {
  // One of them may stop others, as with another run, and these must not ask for the run that is left
  for (const fn of [...listeners]) if (listeners.has(fn)) fn(now, changed, back);
}

export function start() {
  now = fromSearch(location.search);
  addEventListener("popstate", event => {
    const old = now;
    now = fromSearch(location.search);
    const changed = new Set(Object.keys(now).filter(k => JSON.stringify(now[k]) !== JSON.stringify(old[k])));
    if (changed.size) tell(changed, {y: event.state?.y});
  });
  return now;
}
