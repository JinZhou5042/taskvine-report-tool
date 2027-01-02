// Two runs side by side, measured by the same metrics.

import * as api from "../core/api.js";
import {busy} from "../core/card.js";
import {h, put} from "../core/dom.js";
import {count, duration, level, list, percent, upper} from "../core/format.js";
import {change, FRESH, listen, state} from "../core/state.js";
import {named} from "../core/style.js";
import {ofServer, whenBack} from "../core/trouble.js";
import {names, small} from "../marks/small.js";
import {bar, grid} from "../marks/table.js";
import {read} from "../marks/timeplot.js";
import {inUnit, value} from "./overview.js";
import {runsOf} from "./runs.js";
import {STATES} from "./timeline.js";

export const shares = r => r.unit === "share";
const SMALL = 0.1;                       // below it the points alone hide that one share is many times the other
// How far two numbers are from each other, as points for shares, with the ratio of small ones, and as a ratio for all others
export const apart = r => { const [p, q] = [r.a.value, r.b.value]; return p === null || q === null ? "not known in both" : p === q ? "the same" : shares(r) ? `${percent(Math.abs(p - q), 1).replace("%", "")} percentage points${Math.max(p, q) < SMALL && r.times >= 1.05 ? `, ${level(r.times)}×` : ""}` : r.times == null ? "" : r.times < 1.05 ? "nearly the same" : `${level(r.times)}×`; };

function numberTable(found, title, rows, runs) {
  const cell = side => r => { const v = {...r, ...r[side]}, more = v.whole ? `${inUnit(r, v.part)} of ${inUnit(r, v.whole)}` : null; return shares(r) && v.value !== null ? bar([{value: v.value, colour: "neutral"}], 1, h("span", {title: more}, value(v))) : value(v); };
  return grid({title, rows, whole: true, columns: [{name: "Number", left: true, long: true, cell: r => h("span", {title: r.about}, upper(named("numbers", r.name).label))}, {name: runs[0], left: true, cell: cell("a")}, {name: runs[1], left: true, cell: cell("b")}, {name: "Difference", cell: apart}]});
}

// How each run ended, as the first thing to read.  A number that a log does not have is unknown
function ends(found, runs) {
  const by = Object.fromEntries([...found.size, ...found.rows].map(r => [r.name, r])), part = name => side => { const {value: share, part, whole} = by[name][side]; return share === null ? "unknown" : `${count(part)} of ${count(whole)}${part && part < whole ? `, ${percent(part, whole)}` : ""}`; };
  const lines = [["Length", side => duration(by.length[side].value)], ["Tasks that succeeded for each second", side => value({...by["tasks for each second"], ...by["tasks for each second"][side]})],
    ["Tasks that succeeded", part("succeeded")], ["Tasks that failed", part("failed tasks")], ["Failed attempts", part("failed attempts")], ["Connections to workers that were lost", part("lost connections")]];
  return h("table", {class: "ends"}, h("thead", {}, h("tr", {}, h("td", {}), runs.map(name => h("th", {scope: "col"}, name)))), h("tbody", {}, lines.map(([name, cell]) => h("tr", {}, h("th", {scope: "row"}, name), ["a", "b"].map(side => h("td", {}, cell(side)))))));
}

// The other runs as entries of the menu.  While none is chosen the page itself has them with their pictures
// Names with a folder stand below it
const folder = name => name.includes("/") ? name.slice(0, name.lastIndexOf("/")) : null;
export const others = (run, runs) => !state().other ? [] : runs.flatMap((r, n) => [folder(r.name) !== (n ? folder(runs[n - 1].name) : undefined) ? {head: folder(r.name) ? `Compare with ${folder(r.name)}` : "Compare with"} : null, {id: r.id, title: `${r.name.slice((folder(r.name)?.length ?? -1) + 1)}${r.state === "failed" ? ", cannot be read" : r.id === run.id ? ", the same run" : ""}`, patch: {other: r.id}, now: r.id === state().other}].filter(Boolean));

export function compare(run) {
  const about = h("p", {class: "quiet"}), told = h("div", {}), body = h("div", {}), swap = h("button", {type: "button", onclick: () => change({...FRESH, page: "compare", run: state().other, other: run.id})}, "Swap");
  const node = h("div", {class: "compared"}, h("div", {class: "against"}, swap, about), told, body);
  let wait = null, drawn = [], back = null;

  async function load() {
    wait?.abort();
    back?.();
    const mine = wait = new AbortController(), {other, from, where} = state();
    // The numbers of the runs before would stand under the names of these
    drawn = [];
    put(told);
    put(body, h("section", {class: "card message loading"}, h("p", {class: "quiet late"}, "Loading the numbers of both runs")));
    about.textContent = from !== null || Object.keys(where).length ? "Whole runs are compared, without the time range and the filter." : "";
    busy(1);
    try {
      const {runs} = await api.runs();
      if (mine.signal.aborted) return;
      swap.hidden = !other || other === run.id;
      if (!other) { put(body, h("section", {class: "card message"}, h("h2", {class: "headline"}, runs.length > 1 ? `Which run stands beside ${run.name}?` : "There is only one run in this folder"), runs.length > 1 ? null : h("p", {}, "Start vine_report with a folder that has both runs.")), runs.length > 1 ? runsOf(runs.filter(r => r.id !== run.id && r.state !== "failed"), r => ({other: r.id})) : null); return; }
      const second = await api.open(other, ({seconds}) => put(body, h("section", {class: "card message"}, h("h2", {}, "The other log is being read"), h("p", {class: "quiet"}, `${duration(Math.round(seconds))} so far`))), mine.signal);
      const ask = async r => api.get(api.address(r, "core_states"), mine.signal);
      const [found, ...uses] = await Promise.all([api.get(`/compare?${new URLSearchParams({a: run.id, b: second.id, va: run.version, vb: second.version})}`, mine.signal), ask(run), ask(second)]);
      if (mine.signal.aborted) return;
      show(found, [run, second], uses);
    } catch (error) {
      if (error.name === "AbortError") return;
      if (error.code === "changed") dispatchEvent(new CustomEvent("changed"));
      put(body, h("section", {class: "card message"}, h("h2", {}, ofServer(error) ?? "These runs cannot be compared"), h("p", {}, error.message), h("button", {type: "button", onclick: load}, "Try again")));
      if (error.status === 0) back = whenBack(load);
    } finally {
      busy(-1);
    }
  }

  function show(found, runs, uses) {
    const name = [found.a.name, found.b.name === found.a.name ? `${found.b.name}, again` : found.b.name], doubt = ["a", "b"].flatMap((side, n) => found[side].doubts.map(text => h("p", {class: "alert"}, h("b", {}, name[n]), `  ${text}`)));
    const card = (id, title, ...children) => h("section", {class: "card two-runs", id, "aria-labelledby": `${id}-title`}, h("header", {}, h("h2", {id: `${id}-title`}, title)), children);
    const facts = found.findings, known = found.rows.filter(r => r.difference), equal = found.rows.filter(r => r.difference === 0), missing = found.rows.filter(r => r.difference === null), cost = (p, side) => p[side] === null ? h("span", {class: "quiet"}, p.why[side] === null ? "none" : p.state[side] === "nothing to look at" ? `nothing to look at, ${p.why[side]}` : p.why[side].split(". ")[0]) : p[side].share > 0 ? bar([{value: p[side].share, colour: "neutral"}], 1, [p[side].title, p[side].title.includes(p[side].share_of) ? null : h("span", {class: "quiet"}, `, ${percent(p[side].share, 1)} of the ${p[side].share_of}`)]) : p[side].title;
    const silent = ["a", "b"].flatMap((side, n) => found[side].silent ? [`In ${name[n]}, ${count(found[side].silent)} of ${count(found.rules)} rules had nothing to look at.`] : []);
    const plots = h("div", {});
    drawn = uses.map((use, n) => ({run: runs[n], name: name[n], lines: read(use)}));
    put(told, found.same ? h("p", {class: "headline"}, found.sentence) : ends(found, name));
    put(body, doubt.length ? h("div", {class: "notes doubts"}, doubt) : null,
      card("compare-cores", "Core Use over Time", plots),
      card("compare-problems", "Key Findings", facts.length ? grid({whole: true, rows: facts, columns: [{name: "Looked for", left: true, long: true, cell: p => p.title}, {name: name[0], left: true, long: true, cell: p => cost(p, "a")}, {name: name[1], left: true, long: true, cell: p => cost(p, "b")}]}) : h("p", {class: "told"}, "No rule found anything in either of them."), silent.map(text => h("p", {class: "quiet"}, text))),
      card("compare-numbers", "Numbers that Differ", known.length ? numberTable(found, null, known, name) : null, equal.length ? h("p", {class: "quiet"}, `These numbers are the same in both runs.  ${list(equal.map(r => named("numbers", r.name).label), equal.length)}.`) : null, missing.length ? h("p", {class: "quiet"}, `These numbers are not known in at least one of the runs.  ${list(missing.map(r => named("numbers", r.name).label))}.`) : null),
      card("compare-size", "Run Size", numberTable(found, null, found.size, name)));
    paint(plots);
  }

  function paint(place = node.querySelector("#compare-cores > div")) {
    const width = node.querySelector("#compare-cores > header")?.clientWidth;
    if (!width || !place) return;
    const longest = Math.max(...drawn.map(({run}) => run.run.duration_s));          // one time axis for both, so the shorter run looks shorter
    put(place, drawn.map(({run: {run: about}, name, lines}) => {
      const shown = STATES.filter(name => lines.get(name)?.value.some(v => v > 0)).map(name => ({...lines.get(name), ...named("core_states", name), mark: "stack"})), all = {...lines.get("connected"), ...named("core_states", "connected"), mark: "line", dash: true};
      return h("figure", {}, h("figcaption", {}, h("h3", {}, `${name}, ${duration(about.duration_s)}`), names([...shown, all])), about.duration_s && shown.length ? small({run: about, lines: [...shown, all], window: [0, longest], width, height: 120, label: `Cores of ${name}`}) : h("p", {class: "quiet"}, "No worker was connected."));
    }));
  }

  let width = 0;
  const size = new ResizeObserver(() => { if (node.clientWidth !== width) { width = node.clientWidth; if (drawn.length) paint(); } });
  size.observe(node);
  const stop = listen((_, changed) => { if (changed.has("other") && !changed.has("run")) load(); });
  load();
  return {node, stop: () => { stop(); size.disconnect(); wait?.abort(); back?.(); }};
}
