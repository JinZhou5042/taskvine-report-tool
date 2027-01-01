// The list of all runs in the folder, shown when none is chosen.

import {h} from "../core/dom.js";
import {clock, count, duration, percent, zone} from "../core/format.js";
import {to} from "../core/open.js";
import {FRESH} from "../core/state.js";

const state = {new: "not read yet, a click reads it", reading: "is being read", failed: "cannot be read"};

// A long name is shortened in the middle, since runs mostly differ at one of the ends
const middle = name => name.length > 72 ? `${name.slice(0, 40)}…${name.slice(-30)}` : name;

// An old or cut log must not look like a healthy run
const limits = run => [run.complete || run.headline.includes("log stops") ? null : "The log stops without an end of the manager.", run.checks_ok ? null : "Some numbers in this log do not agree with each other."].filter(Boolean).map(text => h("p", {class: "quiet"}, text));

export function list({path, runs}) {
  return h("section", {class: "card runs", "aria-labelledby": "runs-title"}, h("header", {}, h("h2", {id: "runs-title", title: path}, "Runs")),
    h("div", {class: "scroll whole"}, h("table", {}, h("thead", {}, h("tr", {}, [["Run", "text"], ["Started", "text"], ["Length"], ["Tasks"], ["Attempts without success"], ["How it went", "text"]].map(([name, kind]) => h("th", {scope: "col", class: kind}, name)))),
      h("tbody", {}, runs.map(run => h("tr", {}, h("td", {class: "text run-name"}, to({...FRESH, run: run.id}, {title: run.name}, middle(run.name))),
        run.state === "ready" ? [h("td", {class: "text"}, `${clock(run, 0)} ${zone(run)}`), h("td", {"data-what": "long"}, duration(run.duration_s)), h("td", {"data-what": "tasks"}, count(run.tasks)),
          h("td", {"data-what": "attempts without success"}, run.failed_attempts ? `${count(run.failed_attempts)}, ${percent(run.failed_attempts, run.attempts)}` : "0"), h("td", {class: "text long"}, run.headline, limits(run))]
          : h("td", {class: "text long quiet", colspan: 5}, run.error || state[run.state])))))));
}
