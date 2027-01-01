// Starts the page and puts together what the address asks for.

import * as api from "./core/api.js";
import {busy, NAMES, whileLoading} from "./core/card.js";
import {watchClicks} from "./core/clicks.js";
import {h, put} from "./core/dom.js";
import {count, duration, size, stamp, timesBy, upper, some} from "./core/format.js";
import {gestures} from "./core/gestures.js";
import {misfits} from "./core/misfits.js";
import {cards, lists, opened, pages, to} from "./core/open.js";
import {toPlace, watch, withKeys} from "./core/place.js";
import {watchPrint} from "./core/print.js";
import {copyWhole} from "./core/names.js";
import {change, FRESH, listen, start, state} from "./core/state.js";
import {strip} from "./core/strip.js";
import {load as loadStyle} from "./core/style.js";
import {ofServer, trouble} from "./core/trouble.js";
import {isWhole, setRun, shown} from "./core/window.js";
import * as laststepsCards from "./views/laststeps.js";
import * as overviewCards from "./views/overview.js";
import {compare, others} from "./views/compare.js";
import {explorer, LISTS, listViews} from "./views/explorer.js";
import {specs} from "./views/page.js";
import {list} from "./views/runs.js";
import {side} from "./views/side.js";
import * as timelineCards from "./views/timeline.js";
import * as tasksCards from "./views/tasks.js";
import * as dataCards from "./views/data.js";
import * as workersCards from "./views/workers.js";

// The pages.  views(run, all runs) gives the entries of the menu at the left, of which one has the screen.  A page with make draws itself for all of
// its entries, and still is for a page where the window of time has no meaning
const PAGES = {overview: {title: "Run", views: overviewCards.overview}, tasks: {title: "Tasks", views: tasksCards.tasks}, workers: {title: "Workers", views: workersCards.workers}, data: {title: "Data", views: dataCards.data},
  explorer: {title: "Lists", views: listViews, make: explorer}, compare: {title: "Compare", views: others, make: compare, still: true}};
for (const [name, {title}] of Object.entries(PAGES)) pages[name] = title;
for (const made of [overviewCards, timelineCards, tasksCards, workersCards, dataCards]) for (const spec of Object.values(made)) if (spec.id && spec.title) { cards[spec.id] = spec.title; specs[spec.id] = spec; }
cards[laststepsCards.spec.id] = laststepsCards.spec.title;
specs[laststepsCards.spec.id] = {...laststepsCards.spec, made: laststepsCards.lastSteps};
for (const [name, {title}] of Object.entries(LISTS)) lists[name] = title;
const app = document.getElementById("app");
const picker = h("select", {"aria-label": "Run", onchange: () => change({...FRESH, run: picker.value, ...(state().page === "compare" ? {other: state().other} : {})})});     // Compare keeps the other run
const nav = h("nav", {class: "pages-of", "aria-label": "Pages"}), top = h("div", {class: "top"}, h("div", {class: "bar"}, nav, gestures())), notes = h("div", {class: "notes"}), unfit = h("div", {class: "notes", role: "status"}), page = h("main", {tabindex: -1});
const entries = h("nav", {class: "views", "aria-label": "Views of this page"}), short = h("select", {class: "views-short", "aria-label": "View", onchange: () => change(placeOf(viewsNow()[short.value]))});
const left = h("div", {class: "left"}, h("div", {class: "which"}, to({...FRESH, run: null, page: "overview"}, {class: "name", title: "Show the list of runs"}, "TaskVine report"), picker), short, entries);
let run = null, running = [], axis = null, beside = null, opening = null, all = {runs: []};

const pageNow = () => Object.hasOwn(PAGES, state().page) ? state().page : "overview";
const viewsNow = () => run ? PAGES[pageNow()].views(run, all.runs) : [];
// A page that draws itself says which entry is chosen, and else the address has its id
const chosen = (views, {make} = PAGES[pageNow()]) => make ? views.find(v => v.now) : views.find(v => v.id === state().card) ?? views.find(v => v.make);
const placeOf = ({id, patch = {}}) => ({...patch, ...(PAGES[pageNow()].make ? {} : {card: id})});
const halt = () => { for (const part of running.splice(0)) part.stop?.(); };
const stop = () => { halt(); axis?.stop(); axis?.node.remove(); axis = null; };
const message = (...children) => page.replaceChildren(h("section", {class: "card message"}, ...children));

function menu() {
  picker.replaceChildren(...all.runs.map(r => h("option", {value: r.id, selected: r.id === state().run}, r.state === "failed" ? `${r.name}, cannot be read` : r.name)));
  // Without this the first run of the list would look chosen
  if (state().run && !all.runs.some(r => r.id === state().run)) picker.prepend(h("option", {value: state().run, selected: true, disabled: true}, all.runs.length ? "not in the list of runs" : ""));
  if (!state().run) picker.prepend(h("option", {value: "", selected: true, disabled: true}, "choose a run"));
  document.body.classList.toggle("no-run", !run);
  put(nav, (run ? Object.entries(PAGES) : []).map(([name, {title}]) => to({page: name}, {class: null, "data-key": name, "aria-current": pageNow() === name ? "page" : null}, title)));
  const views = viewsNow(), now = chosen(views);
  put(entries, views.map(view => view.head ? h("h2", {}, view.head) : to(placeOf(view), {class: null, "data-key": `view ${view.id}`, title: view.about, "aria-current": view === now ? "true" : null}, h("span", {}, view.title), view.value ? h("span", {class: "value"}, view.value) : null)));
  put(short, views.map((view, n) => view.head ? null : h("option", {value: n, selected: view === now}, view.title)));
  short.hidden = views.length < 2;
}

// The mark of a check leads to what is said about it
addEventListener("checks", () => change({page: "overview", card: "checks"}));

// What the address asks for and the run does not have
async function fits() {
  const mine = run, out = mine ? await misfits(mine) : [];
  if (run === mine) put(unfit, out.map(text => h("p", {class: "alert"}, text)));
}

// What the log does not have and which checks do not hold, once at the top of every page
function doubts() {
  const {run: about, checks, log_there: there} = run, wrong = checks.filter(c => !c.ok);
  const out = [];
  if (!about.complete) out.push(`The log stops without an end of the manager.  What happened after ${duration(about.duration_s)} is not known.  ${run.open_tasks ? `${some(run.open_tasks, "task")} had no end then and ${run.open_tasks === 1 ? "is" : "are"} shown as open.` : "No task was open at that time."}`);
  if (!about.start_seen) out.push("The log does not have the start of the manager.  Time 0 is its first line.");
  if (about.unknown_lines) out.push(`${count(about.unknown_lines)} of ${count(about.lines)} lines of the log are not known to this program.`);
  // Each manager in a log is a run of its own, and whoever has opened one of them should know about the others
  const [log] = run.id.split("."), here = all.runs.filter(r => r.id.split(".")[0] === log);
  if (here.length > 1) out.push(`This log has ${count(here.length)} managers, one after the other.  This is only ${run.name}, and the others are in the list above.`);
  if (!there) out.push("The debug log is not there any more.  The pages show what was read before.");
  notes.replaceChildren(...out.map(text => h("p", {class: "alert"}, text)), wrong.length ? h("p", {class: "alert"}, to({page: "overview"}, {card: "checks"}, `${count(wrong.length)} of ${count(checks.length)} checks of the log ${wrong.length === 1 ? "does" : "do"} not hold`), ".") : "");
}

// The focus goes to nothing that lies behind what stays in sight, css/page.css.  On a phone these are only the lanes of the axis
const bar = new ResizeObserver(() => {
  const stays = getComputedStyle(top).display === "contents" ? top.querySelector(".strip-plot") : top;
  document.documentElement.style.setProperty("--bar", `${stays?.offsetHeight ?? 0}px`);
});
bar.observe(top);

// The view that the address asks for.  The axis at the top stays, so that only the view changes
function show() {
  halt();
  menu();
  const {title, still, make} = PAGES[pageNow()], view = chosen(viewsNow()), made = make ? make(run) : view.make(run), inside = page.contains(document.activeElement);
  document.title = `${view && !make ? view.title : title}, ${run.name}`;
  running.push(made);
  notes.hidden = !!still;             // such a page says for each of its runs what is doubtful
  if (still) { axis?.stop(); axis?.node.remove(); axis = null; }
  else if (!axis) {
    axis = strip(run);
    top.insertBefore(axis.node, trouble());
    bar.observe(axis.node.querySelector(".strip-plot"));
  }
  page.replaceChildren(made.node);
  trouble();
  if (inside || nav.contains(document.activeElement) && withKeys()) page.focus({preventScroll: true});              // the link that had the focus is gone, and the keys go on in the page
}

// What stands out comes after the first view, unless the address asks for it
async function facts() {
  const mine = run, asked = () => pageNow() === "overview" && state().card && !overviewCards.overview(mine).some(v => v.id === state().card), late = asked();
  const found = await overviewCards.factsOf(mine).catch(() => null);
  if (run !== mine || !found) return;
  mine.facts = found;
  if (late && pageNow() === "overview") show(); else if (pageNow() === "overview") menu();
}

async function openRun(first) {
  opening?.abort();
  const mine = opening = new AbortController();
  stop();
  beside?.stop();
  run = beside = null;
  notes.replaceChildren();
  unfit.replaceChildren();
  menu();
  if (!state().run) {
    document.title = "TaskVine report";
    page.replaceChildren(list(all));
    return;
  }
  page.replaceChildren();
  const name = all.runs.find(r => r.id === state().run)?.name, loaded = whileLoading(() => {}, () => { if (!page.childElementCount) message(h("h2", {}, name ? `Opening ${name}` : "Opening the run"), h("p", {class: "quiet"}, "Waiting for the report server.")); });
  busy(1);
  try {
    const found = await (first || api.open(state().run, ({seconds, bytes}) => message(h("h2", {}, "The log is being read"),
      h("p", {class: "quiet"}, `${bytes ? `${size(bytes)}, ` : ""}${duration(Math.round(seconds))} so far.  This is done once, later the run opens at once.`)), mine.signal));
    if (mine.signal.aborted) return;
    run = found;
    setRun(run);
    timesBy(run?.run ?? null, state().clock);
    windowed();
    // How many managers a log has is known only after it was read
    if (all.runs.find(r => r.id === run.id)?.name !== run.name) api.runs().then(list => { all = list; menu(); if (run === found) doubts(); }, () => {});
    doubts();
    show();
    facts();
    fits();
    beside = side(run);
    app.append(beside.node);
  } catch (error) {
    if (error.name === "AbortError") return;
    message(h("h2", {}, ofServer(error) ?? "This run cannot be shown"), h("p", {}, error.message), h("button", {type: "button", onclick: () => openRun()}, "Try again"));
  } finally {
    loaded();
    busy(-1);
  }
}

// Cards that stay on the whole run say so while a window is chosen, css/page.css
const windowed = () => document.documentElement.classList.toggle("with-window", !!run && !isWhole());

listen((_, changed, back) => {
  if (changed.has("clock")) timesBy(run?.run ?? null, state().clock);                  // before the cards draw, which listen after this
  if (changed.has("from") || changed.has("to")) windowed();
  if (changed.has("run")) { openRun(); return; }
  if (!run) return;
  if (changed.has("page") || changed.has("card") && !PAGES[pageNow()].make) { show(); if (back) toPlace(back.y); else scrollTo(0, 0); }
  else if (["find", "other", "pick"].some(name => changed.has(name))) menu();
  if (["page", "from", "where", "find", "open"].some(name => changed.has(name))) fits();
});
addEventListener("changed", () => openRun());           // the log has grown, so all numbers have to come from the new version

start();
watch();
watchClicks();
const paper = h("p", {class: "paper"});              // what the menu and the axis at the top say, for a page on paper
copyWhole();
watchPrint(() => { const s = state(); paper.textContent = !run ? "" : `${run.name}, ${PAGES[s.page]?.title ?? ""}, ${isWhole() ? "the whole run" : `from ${stamp(shown()[0], 0.001)} to ${stamp(shown()[1], 0.001)}`}${Object.entries(s.where).map(([name, values]) => `, only ${NAMES[name] ?? name} ${values.join(" or ")}`).join("")}${opened() && run ? `.  The page also had ${document.getElementById("side-title")?.textContent ?? ""} beside it, which is not on paper` : ""}.`; });
top.append(trouble());
const skip = h("button", {type: "button", class: "skip", onclick: () => { page.focus({preventScroll: true}); page.scrollIntoView(); }}, "Go to the content");
app.replaceChildren(skip, left, top, paper, notes, unfit, page);

async function begin() {
  const first = state().run ? api.open(state().run, ({seconds}) => message(h("h2", {}, "The log is being read"), h("p", {class: "quiet"}, `${duration(Math.round(seconds))} so far`))) : null;
  first?.catch(() => {});
  const loaded = whileLoading(() => {}, () => { if (!page.childElementCount) message(h("h2", {}, "Opening the report"), h("p", {class: "quiet"}, "Waiting for the report server.")); });
  busy(1);
  try {
    [all] = await Promise.all([api.runs(), loadStyle(new URL(".", import.meta.url).pathname.replace(/\/$/, ""))]);
    if (!state().run && all.runs.length === 1) change({run: all.runs[0].id}, "replace"); else await openRun(first);
  } catch (error) {
    message(h("h2", {}, ofServer(error) ?? "The report cannot be opened"), h("p", {}, error.message), h("button", {type: "button", onclick: begin}, "Try again"));
  } finally {
    loaded();
    busy(-1);
  }
}
await begin();
