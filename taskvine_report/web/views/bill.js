// The bill of a run, which is the core time of Task Execution Details pressed into one column.  Each part has its share, its core time and the
// facts that it is about, and a click on it shows only this part of the picture.

import {rowsOf} from "../core/api.js";
import {asking} from "../core/asking.js";
import {h, put} from "../core/dom.js";
import {coreTime, percent} from "../core/format.js";
import {isWhole} from "../core/window.js";
import {isHidden, legend, press} from "../core/legend.js";
import {to} from "../core/open.js";
import {listen, state} from "../core/state.js";
import {ink, named} from "../core/style.js";
import {fail} from "../core/trouble.js";
import {byReason, reasonsOf, timeline} from "./timeline.js";

// From the top to the bottom of the column
const PARTS = ["idle", "waiting", "other", "cancelled", "unfinished", "failed", "recovery", "success"];
// The part whose core time a rule counts.  A rule without core time stands below all parts
const PART_OF = {cores_idle: "idle", long_tail: "idle", workers_unused: "idle", results_wait: "waiting", workers_gone_at_once: "failed", workers_lost: "failed", workers_reconnect: "failed", tasks_fail: "failed", libraries_do_not_start: "failed", files_lost: "recovery", slow_machines: "success"};
const CHART = "timeline.cores", LEAST = 360, GAP = 18;           // pixels, the least height of the column and the room between two parts

export const factLink = ({id, title, patch, value}) => to(patch, {card: id, class: "fact-of", "data-key": `view ${id}`, "aria-current": state().card === id ? "true" : null}, h("span", {}, title), value ? h("span", {class: "value"}, value) : null);

// facts() gives what stands out as views of the page, as soon as they are known
export function bill(run, facts) {
  const column = h("div", {class: "column", "aria-hidden": "true"}), groups = h("div", {class: "parts"}), scope = h("p", {class: "quiet scope"}), wrong = h("div", {class: "wrong", hidden: true}), node = h("section", {class: "bill", "aria-label": "Where the core time went"}, wrong, scope, column, groups);
  const frame = {node, loading: on => node.classList.toggle("waiting", !!on), fail: error => fail(wrong, error, () => asked.load())};
  let found = null, place = null;            // place is the picture, {node, height}
  const asked = asking({ask: {states: {metric: "core_states"}, reasons: timeline.ask.reasons, reasons_again: timeline.ask.reasons_again}, run, frame, early: true}, results => { found = results; draw(); });

  function draw() {
    if (!found) return;
    const all = new Map(rowsOf(found.states.tables.time).map(r => [r.state, r])), shown = PARTS.filter(name => all.get(name)?.core_s > 0), reasons = byReason() ? reasonsOf(found) : [];
    // With the colours of the reasons the part without success has one line for each of them
    const linesOf = name => (name === "failed" && reasons.length ? reasons.map(line => line.series) : [name]).map(line => `${CHART}.${line}`), names = shown.flatMap(linesOf);
    const of = new Map([...shown, null].map(name => [name, []]));
    for (const fact of facts()) of.get(fact.costs && of.has(PART_OF[fact.rule]) ? PART_OF[fact.rule] : null).push(fact);
    // The share of the idle cores is large above it already, so this fact is named by its chart
    const list = facts => facts.length ? h("ul", {}, facts.map(fact => h("li", {}, factLink(fact.rule === "cores_idle" ? {...fact, title: "Idle cores over time"} : fact)))) : null;
    put(column, shown.map(name => h("i", {"data-part": name, style: {"flex-grow": String(all.get(name).share), "--ink": ink(named("core_states", name).colour)}, onclick: event => press(names, linesOf(name), event)})));
    put(groups, shown.map(name => {
      const {share, core_s: time} = all.get(name), {label, colour} = named("core_states", name);
      return h("div", {class: "part", "data-part": name}, h("button", {type: "button", "data-key": `${CHART}.${name}`, "aria-pressed": String(!linesOf(name).every(isHidden)), title: "Click to see only this part, and again for all of them", onclick: event => press(names, linesOf(name), event)},
        h("b", {}, percent(share)), h("span", {}, h("i", {class: "swatch", style: {"--ink": ink(colour)}}), label), h("span", {class: "value"}, coreTime(time))), name === "failed" && reasons.length ? legend(reasons, CHART, names) : null, list(of.get(name)));
    }), of.get(null).length ? h("div", {class: "part besides"}, h("h2", {}, "Besides the core time"), list(of.get(null))) : null);
    const rows = state().lanes, part = !isWhole() || Object.keys(state().where).length > 0;
    scope.textContent = [rows ? "The shares are those of all rows." : null, part && facts().length ? "The sentences are about the whole run." : null].filter(Boolean).join("  ");
    settle();
  }

  // The column is as high as the picture beside it, and each part stands at its piece of the column or as near to it as there is room
  function settle() {
    const beside = place && getComputedStyle(node).position === "absolute";
    if (beside && !node.offsetParent) return;            // on paper it is not there
    const top = beside ? Math.round(place.node.getBoundingClientRect().top + scrollY) : 0;
    node.style.top = beside ? `${Math.max(top - node.offsetParent.offsetTop, node.previousElementSibling.offsetHeight + GAP)}px` : "";
    const free = innerHeight - node.getBoundingClientRect().top - (getComputedStyle(node.parentElement).position === "fixed" ? 0 : scrollY) - GAP, height = beside ? top + place.height - node.offsetParent.offsetTop - node.offsetTop : Math.max(LEAST, free);
    column.style.height = `${height}px`;
    const parts = [...groups.children], pieces = [...column.children], tops = [];
    let next = 0;
    parts.forEach((part, n) => { tops[n] = Math.max(next, pieces[n] ? pieces[n].offsetTop : next); next = tops[n] + part.offsetHeight + GAP; });
    let last = Math.max(height, tops.reduce((sum, _, n) => sum + parts[n].offsetHeight + GAP, -GAP));
    for (let n = parts.length - 1; n >= 0; n--) { tops[n] = Math.min(tops[n], last - parts[n].offsetHeight); last = tops[n] - GAP; }
    parts.forEach((part, n) => { part.style.top = `${tops[n]}px`; });
    groups.style.height = `${Math.max(height, ...parts.map((part, n) => tops[n] + part.offsetHeight))}px`;
  }

  const drawn = ({detail}) => { if (detail.top === place?.top && detail.height === place?.height && detail.node === place?.node) return; place = detail; settle(); };
  addEventListener("drawn", drawn);
  const size = new ResizeObserver(settle), stop = listen((_, changed) => { if (["hide", "pick", "card", "lanes"].some(name => changed.has(name))) draw(); });
  size.observe(groups);
  addEventListener("resize", settle);
  return {node, draw, settle, leave: () => { place = null; settle(); }, stop: () => { stop(); asked.stop(); size.disconnect(); removeEventListener("drawn", drawn); removeEventListener("resize", settle); }};
}
