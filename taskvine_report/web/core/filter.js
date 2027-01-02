// The filter of the page, which is the state where.  Every chart that can be limited in this way follows it, and the
// others say that they do not.

import {address, get} from "./api.js";
import {busy, NAMES} from "./card.js";
import {h, put} from "./dom.js";
import {brief, count, some} from "./format.js";
import {called} from "./names.js";
import {withKeys} from "./place.js";
import {change, listen, state} from "./state.js";
import {whenBack} from "./trouble.js";
import {isWhole, shown} from "./window.js";

const MOST = 100;               // values that are listed at once
const PLURAL = {kind: "kinds", result: "results", reason: "reasons", category: "categories", host: "machines", worker: "workers"};

export function filter(run) {
  const add = h("button", {type: "button", "aria-expanded": "false", onclick: () => toggle()}, "Filter"), chips = h("div", {class: "chips"});
  const search = h("input", {type: "search", hidden: true, placeholder: "Search", "aria-label": "Search the values", oninput: () => list(), onkeydown: event => { if (event.key === "Enter" && search.value.trim()) values.querySelector("button")?.click(); }}), tabs = h("div", {class: "tabs", role: "group", "aria-label": "What to filter by"}), values = h("ul", {class: "values-of"}), more = h("p", {class: "quiet"});
  const panel = h("div", {class: "panel", hidden: true, role: "dialog", "aria-label": "Filter"}, tabs, h("div", {class: "values-side"}, search, values, more));
  const node = h("div", {class: "filter"}, add, chips, panel);
  let name = "category", known = null, wait = null, back = null;

  const set = (key, chosen) => { const where = {...state().where}; if (chosen.length) where[key] = chosen; else delete where[key]; change({where}); };

  function toggle(open = panel.hidden) {
    panel.hidden = !open;
    add.setAttribute("aria-expanded", String(open));
    if (open) { search.value = ""; load().then(write); }
  }

  // With a mouse the letters go to the search at once.  A finger would only bring the keys of the phone over the list
  const write = () => { if (!panel.hidden && !search.hidden && matchMedia("(hover: hover)").matches) search.focus({preventScroll: true}); };

  async function load() {
    wait?.abort();
    const controller = wait = new AbortController();
    busy(1);
    try {
      const {data} = (await get(address(run, "choices", {window: isWhole() ? null : shown()}), controller.signal)).tables.main;
      known = Object.fromEntries(Object.keys(NAMES).map(key => [key, []]));
      data.filter.forEach((key, n) => known[key].push({value: data.value[n], attempts: data.attempts[n], machine: data.machine[n]}));
      list();
    } catch (error) {
      if (error.name !== "AbortError") put(values, h("li", {}, error.message));
      if (error.status === 0) { back?.(); back = whenBack(() => { if (!panel.hidden) load(); }); }
    } finally {
      busy(-1);
    }
  }

  function list() {
    if (!known) return;
    const down = tabs.contains(document.activeElement) ? 0 : values.scrollTop;
    const chosen = state().where[name] || [], words = search.value.trim().toLowerCase();
    // A chosen value stays in the list also when nothing in this window has it
    const all = [...known[name], ...chosen.filter(v => !known[name].some(k => k.value === v)).map(value => ({value, attempts: 0}))];
    const found = all.filter(({value, machine}) => !words || `${value} ${machine ?? ""}`.toLowerCase().includes(words));
    // What is typed in full comes first, so that Enter takes worker 36 and not 369
    if (words) found.sort((p, q) => (String(q.value).toLowerCase() === words) - (String(p.value).toLowerCase() === words));
    put(tabs, Object.entries(NAMES).map(([key, title]) => h("button", {type: "button", "data-key": `tab ${key}`, "aria-pressed": String(key === name), onclick: () => { name = key; search.value = ""; list(); if (!withKeys()) write(); }},
      h("span", {}, title[0].toUpperCase() + title.slice(1)), h("span", {class: "quiet"}, count(known[key].length)))));
    search.hidden = all.length <= 8;
    put(values, found.slice(0, MOST).map(({value, attempts, machine}) => h("li", {}, h("button", {type: "button", "data-key": `value ${value}`, "aria-pressed": String(chosen.includes(value)), title: machine ? `worker ${value} at ${machine}` : value,
      onclick: () => set(name, chosen.includes(value) ? chosen.filter(v => v !== value) : [...chosen, value])},
      h("span", {class: "tick"}, chosen.includes(value) ? "✓" : ""), h("span", {class: "word"}, name === "worker" ? `worker ${value}` : called(name, value), machine ? h("span", {class: "quiet"}, `, ${machine}`) : null), h("span", {class: "quiet number"}, some(attempts, "attempt"))))));
    values.scrollTop = down;
    more.textContent = found.length > MOST ? `${count(found.length - MOST)} more, search for them.` : found.length ? name !== "kind" && known.kind.some(k => k.value === "recovery") ? `Only what had an attempt in this time range.  Recovery attempts are included.` : "Only what had an attempt in this time range." : all.length ? "Nothing has these letters." : `No attempt in this time range has a ${NAMES[name]}.`;
  }

  function show() {
    const {where} = state(), names = Object.keys(where);
    put(chips, names.map(key => h("span", {class: "chip"},
      h("button", {type: "button", title: `${NAMES[key] ?? key} ${where[key].map(v => called(key, v)).join(", ")}`, "aria-label": `Filter ${NAMES[key] ?? key} ${where[key].map(v => called(key, v)).join(", ")}`, onclick: () => { name = NAMES[key] ? key : name; toggle(true); }}, where[key].length === 1 ? brief(String(called(key, where[key][0])), 30) : `${count(where[key].length)} ${PLURAL[key] ?? "values"}`),
      h("button", {type: "button", "aria-label": `Remove the filter ${NAMES[key] ?? key}`, onclick: () => set(key, [])}, "×"))),
      names.length > 1 ? h("button", {type: "button", class: "link", onclick: () => change({where: {}})}, "Remove all") : null);
    if (!panel.hidden) list();
  }

  const outside = event => { if (!panel.hidden && !node.contains(event.target)) toggle(false); };
  const key = event => { if (event.key === "Escape" && !panel.hidden) { event.preventDefault(); toggle(false); add.focus(); } };
  document.addEventListener("pointerdown", outside);
  document.addEventListener("keydown", key, true);
  const stop = listen((_, changed) => {
    if (changed.has("where")) show();
    if (!panel.hidden && (changed.has("from") || changed.has("to"))) load();
  });
  show();
  return {node, stop: () => { stop(); back?.(); wait?.abort(); document.removeEventListener("pointerdown", outside); document.removeEventListener("keydown", key, true); }};
}
