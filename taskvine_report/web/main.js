// Starts the page and puts together what the address asks for.

import * as api from "./core/api.js";
import {busy, NAMES, whileLoading} from "./core/card.js";
import {watchClicks} from "./core/clicks.js";
import {h, put} from "./core/dom.js";
import {brief, count, duration, size, stamp, timesBy, some} from "./core/format.js";
import {gestures} from "./core/gestures.js";
import {misfits} from "./core/misfits.js";
import {cards, lists, opened, pages, to} from "./core/open.js";
import {toCard, toPlace, watch, withKeys} from "./core/place.js";
import {watchPrint} from "./core/print.js";
import {copyWhole} from "./core/names.js";
import {change, FRESH, listen, start, state} from "./core/state.js";
import {strip} from "./core/strip.js";
import {load as loadStyle} from "./core/style.js";
import {ofServer, trouble, whenBack} from "./core/trouble.js";
import {isWhole, setRun, shown} from "./core/window.js";
import {hide} from "./core/tooltip.js";
import * as laststepsCards from "./views/laststeps.js";
import * as overviewCards from "./views/overview.js";
import {compare, others} from "./views/compare.js";
import {explorer, LISTS, listViews} from "./views/explorer.js";
import {list} from "./views/runs.js";
import {side} from "./views/side.js";
import * as timelineCards from "./views/timeline.js";
import * as tasksCards from "./views/tasks.js";
import * as dataCards from "./views/data.js";
import * as workersCards from "./views/workers.js";

// The pages.  views(run, all runs) gives the entries of the menu in the margin, which stand below each other on the page.  A page with make draws itself for all of
// its entries, and still is for a page where the window of time has no meaning
const PAGES = {overview: {title: "Overview", views: overviewCards.overview}, tasks: {title: "Tasks", views: tasksCards.tasks}, workers: {title: "Workers", views: workersCards.workers}, data: {title: "Files", views: dataCards.data},
  compare: {title: "Compare Runs", views: others, make: compare, still: true}};
for (const [name, {title}] of Object.entries(PAGES)) pages[name] = title;
for (const made of [overviewCards, timelineCards, tasksCards, workersCards, dataCards]) for (const spec of Object.values(made)) if (spec.id && spec.title) cards[spec.id] = spec.title;
cards[laststepsCards.spec.id] = laststepsCards.spec.title;
Object.assign(lists, LISTS);
const app = document.getElementById("app");
const picker = h("select", {"aria-label": "Run", onchange: () => change({...FRESH, run: picker.value, ...(state().page === "compare" ? {other: state().other} : {})})});     // Compare keeps the other run
const nav = h("nav", {class: "pages-of", "aria-label": "Pages"}), top = h("div", {class: "top"}, h("div", {class: "bar"}, to({...FRESH, run: null, page: "overview"}, {class: "name", title: "Show the list of runs"}, h("img", {src: new URL("logo.svg", import.meta.url), alt: "", width: 28, height: 28}), "TaskVine Report"), picker, nav, gestures())), notes = h("div", {class: "notes"}), unfit = h("div", {class: "notes", role: "status"}), page = h("main", {tabindex: -1});
const entries = h("nav", {class: "views", "aria-label": "Views of this page"}), short = h("select", {class: "views-short", "aria-label": "View", onchange: () => goTo(short.value)});
const margin = h("div", {class: "margin"}, entries);
let run = null, running = [], axis = null, beside = null, opening = null, all = {runs: []}, reading = null;            // reading is the id of the view that is at the top of the screen

// Somebody can have typed the title of a page, or its name in capitals
function namedPage() {
  const typed = state().page.toLowerCase(), meant = Object.keys(PAGES).find(name => [name, PAGES[name].title.toLowerCase()].includes(typed));
  if (meant && meant !== state().page) change({page: meant}, "replace");
}
// The table that is open in the place of the charts of its page, or null
const tableNow = () => Object.hasOwn(LISTS, state().find?.list ?? "") ? LISTS[state().find.list] : null;
const pageNow = () => tableNow()?.page ?? (Object.hasOwn(PAGES, state().page) ? state().page : "overview");
// What draws the whole page by itself, if it is not made of charts below each other
const whole = () => tableNow() ? explorer : PAGES[pageNow()].make;
// The menu has a fact below the chart that it came from, and the page about the whole run has all of them
const factsNow = () => (run?.facts ?? []).filter(fact => pageNow() === "overview" || fact.page === pageNow());
const viewsNow = () => run ? [...PAGES[pageNow()].views(run, all.runs), ...(PAGES[pageNow()].make ? [] : listViews(run, pageNow())), ...factsNow()] : [];
const factLink = ({id, title, patch, value}) => to(patch, {card: id, class: "fact-of", "data-key": `view ${id}`, "aria-current": state().card === id ? "true" : null}, h("span", {}, title), value ? h("span", {class: "value"}, value) : null);
// A page that draws itself says which entry is chosen, and else the address has its id
const chosen = views => whole() ? views.find(v => v.now) : views.find(v => v.id === state().card) ?? views.find(v => v.make);
// The views that stand below each other, without the facts, which are together in one of them
const stacked = () => viewsNow().filter(view => view.make && !view.rule);
const placeOf = ({id, patch}) => patch ? {card: null, ...patch} : {card: id, find: null};
const drawing = () => `${pageNow()} ${!!tableNow()}`;
let drawn = null;              // what the page shows now, as drawing says it
const halt = () => { for (const part of running.splice(0)) part.stop?.(); };
const without = part => { part?.stop(); part?.node.remove(); return null; };
const stop = () => { halt(); axis = without(axis); };
const message = (...children) => page.replaceChildren(h("section", {class: "card message"}, ...children));
const allRuns = () => to({...FRESH, run: null, page: "overview"}, {}, "Show the list of runs");

function menu() {
  picker.replaceChildren(...all.runs.map(r => h("option", {value: r.id, selected: r.id === state().run}, r.state === "failed" ? `${r.name}, cannot be read` : r.name)));
  // Without this the first run of the list would look chosen
  if (state().run && !all.runs.some(r => r.id === state().run)) picker.prepend(h("option", {value: state().run, selected: true, disabled: true}, all.runs.length ? "not in the list of runs" : ""));
  if (!state().run) picker.prepend(h("option", {value: "", selected: true, disabled: true}, "choose a run"));
  document.body.classList.toggle("no-run", !run);
  put(nav, (run ? Object.entries(PAGES) : []).map(([name, {title}]) => to({page: name}, {class: null, "data-key": name, "data-name": title, "aria-current": pageNow() === name ? "page" : null}, title)));
  const views = viewsNow(), now = views.find(view => view.id === reading) ?? chosen(views);
  // On Overview the facts stand below the view that has all of them, and on another page below the one that they came from
  put(entries, views.filter(view => !view.rule).map(view => view.head ? h("h2", {}, view.head) : [to(placeOf(view), {class: null, "data-key": `view ${view.id}`, title: view.about, "aria-current": view === now ? "true" : null}, h("span", {"data-name": view.title}, view.title), view.value ? h("span", {class: "value"}, view.value) : null),
    ...views.filter(fact => fact.rule && (pageNow() === "overview" ? overviewCards.conclusions.id : fact.of) === view.id).map(factLink)]));
  // Without a chosen one the first would look chosen
  const option = view => view.head ? null : h("option", {value: view.id, selected: view === now}, view.title), many = views.findIndex(view => view.rule);
  put(short, now ? null : h("option", {value: "", selected: true, disabled: true}, views.find(view => view.head)?.head ?? ""), views.slice(0, many < 0 ? undefined : many).map(option), many < 0 ? null : h("optgroup", {label: "Key Findings"}, views.slice(many).map(option)));
  short.hidden = views.length < 2;
}

// The mark of a check leads to what is said about it
addEventListener("checks", () => change({page: "overview", card: "checks", find: null}));

// What the address asks for and the run does not have
async function fits() {
  const mine = run, out = mine ? await misfits(mine) : [], {card} = state();
  // The facts come later
  if (run === mine && mine?.facts && card && !whole() && !viewsNow().some(view => view.id === card)) out.push(card.startsWith("fact-") ? "The fact of this link does not stand out in this run, so this is the top of the page." : `There is no view "${brief(card, 60)}" on this page, so this is its top.`);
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
  if (here.length > 1) out.push(`This log has ${count(here.length)} managers, one after the other.  This is only ${run.name}, and the ${here.length === 2 ? "other is" : "others are"} in the list above.`);
  if (!there) out.push("The debug log is not there any more.  The pages show what was read before.");
  notes.replaceChildren(...out.map(text => h("p", {class: "alert"}, text)), wrong.length ? h("p", {class: "alert"}, to({page: "overview"}, {card: "checks"}, `${count(wrong.length)} of ${count(checks.length)} checks of the log ${wrong.length === 1 ? "does" : "do"} not hold`), ".") : "");
}

// The focus goes to nothing that lies behind what stays in sight, css/page.css.  On a phone this is only the small picture of the axis
const bar = new ResizeObserver(() => {
  const stays = getComputedStyle(top).display === "contents" ? top.querySelector(".strip-plot") : top;
  document.documentElement.style.setProperty("--bar", `${stays?.offsetHeight ?? 0}px`);
});
bar.observe(top);

// The page that the address asks for, with all its views below each other.  Their numbers are asked for when they come near to the screen
function show() {
  halt();
  reading = null;
  menu();
  const {title, still} = PAGES[pageNow()], make = whole(), made = make ? [make(run)] : stacked().map((view, n) => view.make(run, n === 0)), inside = page.contains(document.activeElement);
  document.title = `${tableNow()?.title ?? title}, ${run.name}`;
  drawn = drawing();
  running.push(...made);
  notes.hidden = !!still;             // such a page says for each of its runs what is doubtful
  if (still) axis = without(axis);
  else if (!axis) {
    axis = strip(run);
    top.insertBefore(axis.node, trouble());
    bar.observe(axis.node.querySelector(".strip-plot"));
  }
  page.replaceChildren(...made.map(({node}) => node));
  trouble();
  if (inside || nav.contains(document.activeElement) && withKeys()) page.focus({preventScroll: true});              // the link that had the focus is gone, and the keys go on in the page
  spy();
}

// Goes to a view or a fact of this page.  It stays there while the cards around it get their numbers
function goTo(card) {
  const {patch} = viewsNow().find(view => view.id === card) ?? {};
  if (patch) { change({card: null, ...patch}); return; }
  change({card, find: null}, state().card === card ? "replace" : "push");
  arrive();
}
function arrive() {
  const {card} = state();
  if (!card || whole()) return;
  // Links of before had the facts on the page of their chart
  if (card.startsWith("fact-") && pageNow() !== "overview" && viewsNow().some(view => view.id === card)) { change({page: "overview"}, "replace"); return; }
  if (stacked()[0]?.id === card) scrollTo(0, 0); else toCard(card);
}
entries.addEventListener("click", event => {
  const key = event.target.closest("a")?.dataset.key;
  if (key && !whole() && `view ${state().card}` === key) arrive();           // another one has changed the address, which is heard below
});

// The menu marks the view that is being read
function spy() {
  if (!run || whole()) return;
  // A card that was gone to is 12 pixels below the header, core/place.js
  const edge = top.getBoundingClientRect().bottom + 60, shownNow = stacked().filter(({id}) => document.getElementById(id)), end = innerHeight + scrollY >= document.documentElement.scrollHeight - 2 && scrollY > 0;
  const at = end ? shownNow.at(-1) : shownNow.findLast(({id}) => document.getElementById(id).getBoundingClientRect().top <= edge) ?? shownNow[0];
  if (!at || at.id === reading) return;
  reading = at.id;
  for (const link of entries.querySelectorAll("a:not(.fact-of)")) if (link.dataset.key === `view ${reading}`) { link.setAttribute("aria-current", "true"); link.scrollIntoView({block: "nearest"}); } else link.removeAttribute("aria-current");
  short.value = reading;
}
let looking = 0;
const look = () => { looking ||= requestAnimationFrame(() => { looking = 0; spy(); }); };
addEventListener("scroll", look, {passive: true});
new ResizeObserver(look).observe(page);                     // cards that get their numbers move the others without a scroll

// Key Findings comes after the page
async function facts() {
  const mine = run, late = state().card?.startsWith("fact-");
  const found = await overviewCards.factsOf(mine).catch(error => { if (error.status === 0 && run === mine) whenBack(() => { if (run === mine) facts(); }); });
  if (run !== mine || !found) return;
  mine.facts = found;
  fits();
  menu();
  if (late) arrive();
}

const nameOf = id => all.runs.find(r => r.id === id)?.name;
// Asks for a run, and says so while its log is being read.  With the signal the message ends too, so it never comes over another page
function ask(id) {
  const wait = new AbortController(), found = api.open(id, ({seconds, bytes, ahead}) => message(h("h2", {}, ahead ? "The log waits for another one" : "The log is being read"), nameOf(id) ? h("p", {}, nameOf(id)) : null,
    h("p", {class: "quiet"}, ahead ? `${ahead === 1 ? "Another log is" : `${count(ahead)} other logs are`} read before it, ${duration(Math.round(seconds))} so far.` : `${bytes ? `${size(bytes)}, ` : ""}${duration(Math.round(seconds))} so far.  This is done once, later the run opens at once.`)), wait.signal);
  found.catch(() => {});
  return {wait, found};
}

// The list of runs asks the server again, since a log can have been read in the meantime, and goes on while one is being read.  Logs that are read
// within seconds need no click
let following = null;
function showList() {
  const rows = list();
  rows.fill(all);
  page.replaceChildren(rows.node);
  const look = async () => {
    const mine = following, began = performance.now(), found = await api.runsRead().catch(error => error);
    if (mine !== following || state().run) return;
    if (found instanceof Error) { refused("The list of runs cannot be shown", found, () => openRun()); return; }
    const took = performance.now() - began;
    all = found;
    rows.fill(all);
    menu();
    if (all.runs.some(r => r.state === "reading")) following = setTimeout(look, Math.max(300, 4 * took));
  };
  following = setTimeout(look, 0);
}

// When the server does not answer, the page goes on by itself as soon as it does
let back = null;
function refused(title, error, again, text = error.message, ...links) {
  message(h("h2", {}, ofServer(error) ?? title), h("p", {}, text), h("p", {class: "steps-of"}, again ? h("button", {type: "button", onclick: again}, "Try again") : null, links));
  if (error.status === 0) back = whenBack(again);
}

// first is a question for the run that was asked already
async function openRun(first) {
  if (!first) opening?.abort();
  const {wait: mine, found: asked} = first ?? (state().run ? ask(state().run) : {wait: new AbortController()});
  opening = mine;
  back?.();
  clearTimeout(following);
  following = null;
  stop();
  beside?.stop();
  run = beside = null;
  notes.replaceChildren();
  unfit.replaceChildren();
  menu();
  if (!state().run) {
    document.title = "TaskVine Report";
    showList();
    return;
  }
  page.replaceChildren();
  const name = all.runs.find(r => r.id === state().run)?.name, loaded = whileLoading(() => {}, () => { if (!page.childElementCount) message(h("h2", {}, name ? `Opening ${name}` : "Opening the run"), h("p", {class: "quiet"}, "Waiting for the report server.")); });
  busy(1);
  try {
    const found = await asked;
    if (mine.signal.aborted) return;
    run = found;
    setRun(run);
    timesBy(run?.run ?? null, state().clock);
    windowed();
    // How many managers a log has is known only after it was read
    if (all.runs.find(r => r.id === run.id)?.name !== run.name) api.runs().then(list => { all = list; menu(); if (run === found) doubts(); }, () => {});
    doubts();
    show();
    if (before !== undefined) toPlace(before); else arrive();
    before = undefined;
    facts();
    fits();
    beside = side(run);
    app.append(beside.node);
  } catch (error) {
    if (error.name === "AbortError" || mine.signal.aborted) return;
    // Somebody can have typed its name.  A log with more than one manager opens the first, and the page names the others
    const unknown = ["unknown_run", "not_found"].includes(error.code), typed = state().run.toLowerCase(), named = unknown ? all.runs.find(r => [typed, `${typed}, run 1`].includes(r.name.toLowerCase())) : null;
    if (named) { change({run: named.id}, "replace"); return; }
    refused("This run cannot be shown", error, unknown ? null : () => openRun(), unknown ? `There is no run ${brief(state().run, 60)} here.` : error.message, all.runs.length > 1 || unknown ? allRuns() : null);
  } finally {
    loaded();
    busy(-1);
  }
}

// Cards that stay on the whole run say so while a part of it is chosen, css/page.css
const windowed = () => {
  const {classList} = document.documentElement, part = !!run && !isWhole();
  classList.toggle("with-window", part);
  classList.toggle("with-part", part || !!run && Object.keys(state().where).length > 0);
};

listen((_, changed, back) => {
  if (["run", "page", "card", "open", "find"].some(name => changed.has(name))) hide();          // what it was about is not under the pointer any more
  if (changed.has("clock")) timesBy(run?.run ?? null, state().clock);                  // before the cards draw, which listen after this
  if (["from", "to", "where"].some(name => changed.has(name))) windowed();
  if (changed.has("run")) { openRun(); return; }
  if (!run) return;
  if (changed.has("page") || drawing() !== drawn) { show(); if (back?.y !== undefined) toPlace(back.y); else { scrollTo(0, 0); arrive(); } }
  else if (changed.has("card") && !whole()) { menu(); if (back?.y !== undefined) toPlace(back.y); else if (state().card) arrive(); else scrollTo(0, 0); }
  else if (["find", "other", "pick"].some(name => changed.has(name))) menu();
  if (["page", "card", "from", "where", "find", "open"].some(name => changed.has(name))) fits();
});
addEventListener("changed", () => openRun());           // the log has grown, so all numbers have to come from the new version

start();
namedPage();
watch();
watchClicks();
const paper = h("p", {class: "paper"});              // what the menu and the axis at the top say, for a page on paper
copyWhole();
watchPrint(() => { const s = state(); paper.textContent = !run ? "" : `${run.name}, ${PAGES[pageNow()].title ?? ""}, ${isWhole() ? `the whole run${s.lanes ? ", some of the rows" : ""}` : `from ${stamp(shown()[0], 0.001)} to ${stamp(shown()[1], 0.001)}`}${Object.entries(s.where).map(([name, values]) => `, only ${NAMES[name] ?? name} ${values.join(" or ")}`).join("")}${opened() && run ? `.  The page also had ${document.getElementById("side-title")?.textContent ?? ""} beside it, which is not on paper` : ""}.`; });
top.append(trouble());
const skip = h("button", {type: "button", class: "skip", onclick: () => { page.focus({preventScroll: true}); page.scrollIntoView(); }}, "Go to the content");
app.replaceChildren(skip, top, short, margin, paper, notes, unfit, page);

// Where the reader was when this page was loaded again, which the browser forgets before the cards have their height
const PLACE = "vine_report place";
let before;
try { if (performance.getEntriesByType("navigation")[0]?.type === "reload") before = JSON.parse(sessionStorage.getItem(PLACE) ?? "null")?.[location.search]; } catch { /* a browser without storage begins at the top */ }
addEventListener("pagehide", () => { try { sessionStorage.setItem(PLACE, JSON.stringify({[location.search]: scrollY})); } catch { /* the same */ } });

async function begin() {
  opening?.abort();
  const first = state().run ? ask(state().run) : null;
  opening = first?.wait ?? null;
  back?.();
  const loaded = whileLoading(() => {}, () => { if (!page.childElementCount) message(h("h2", {}, "Opening the report"), h("p", {class: "quiet"}, "Waiting for the report server.")); });
  busy(1);
  try {
    [all] = await Promise.all([api.runs(), loadStyle(new URL(".", import.meta.url).pathname.replace(/\/$/, ""))]);
    if (!state().run && all.runs.length === 1) change({run: all.runs[0].id}, "replace"); else await openRun(first?.wait.signal.aborted ? undefined : first);         // Back can have left it meanwhile
  } catch (error) {
    opening?.abort();
    refused("The report cannot be opened", error, begin);
  } finally {
    loaded();
    busy(-1);
  }
}
await begin();
