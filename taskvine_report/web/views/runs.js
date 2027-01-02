// The list of the runs in the folder, each with its picture.  It is shown when no run is chosen, and where another run has to be chosen.

import {h} from "../core/dom.js";
import {clock, count, duration, size, some, zone} from "../core/format.js";
import {to} from "../core/open.js";
import {FRESH} from "../core/state.js";
import {ink, named} from "../core/style.js";
import {picture} from "../marks/picture.js";

const state = {new: "Not read yet.  A click reads it", reading: "It is being read", failed: "It cannot be read"};

// An old or cut log must not look like a healthy run
const limits = run => [run.complete || /log stops|no end of the manager/.test(run.headline) ? null : "The log stops without an end of the manager.", run.checks_ok ? null : "Some numbers in this log do not agree with each other."].filter(Boolean);

const said = run => run.state === "ready" ? [h("p", {}, run.headline), h("p", {class: "quiet"}, `${clock(run, 0)} ${zone(run)}, ${duration(run.duration_s)}, ${run.failed_attempts ? `${count(run.failed_attempts)} of ${count(run.attempts)} attempts failed` : some(run.attempts, "attempt")}`), limits(run).map(text => h("p", {class: "quiet"}, text))]
  : h("p", {class: "quiet"}, run.error || `${state[run.state]}${run.bytes && run.state === "new" ? `, ${size(run.bytes)}` : ""}.`);

// go(run) gives what the address has for a run, and nothing for one that cannot be chosen
const entry = (run, go) => h("li", {}, to(go(run), {class: "run-of", title: run.name}, h("span", {class: "frame-of"}, run.picture ? picture(run.picture) : null), h("div", {}, h("b", {class: "run-name"}, run.name), said(run))));
export const runsOf = (runs, go) => h("ul", {class: "runs-of"}, runs.map(run => entry(run, go)));

// The list as {node, fill}.  fill changes only the entries that are different, so nothing moves under the pointer or loses the focus
export function list() {
  const here = [], head = h("h2", {id: "runs-title"}, "Runs"), rows = h("ul", {class: "runs-of"}), go = run => ({...FRESH, run: run.id});
  function fill({path, runs}) {
    head.title = path ?? "";
    runs.forEach((run, n) => {
      const key = JSON.stringify(run), old = here[n];
      if (old?.key === key) return;
      const node = entry(run, go), focused = old?.node.contains(document.activeElement);
      if (old) old.node.replaceWith(node); else rows.append(node);
      if (focused) node.querySelector("a").focus({preventScroll: true});
      here[n] = {key, node};
    });
    for (const {node} of here.splice(runs.length)) node.remove();
  }
  const key = h("ul", {class: "legend", "aria-label": "Colours of the pictures"}, ["success", "recovery", "failed", "waiting", "idle"].map(name => { const {label, colour} = named("core_states", name); return h("li", {class: "said"}, h("i", {class: "swatch", style: {"--ink": ink(colour)}}), h("span", {}, label)); }), h("li", {class: "said"}, h("span", {}, "cores over time, each run on its own scale")));
  return {node: h("section", {class: "card runs", "aria-labelledby": "runs-title"}, h("header", {}, head), key, rows), fill};
}
