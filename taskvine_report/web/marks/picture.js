// The small picture of a run in the list, which has the cores in each state over time on top of each other.

import {s} from "../core/dom.js";
import {ink, named} from "../core/style.js";

const ORDER = ["success", "recovery", "failed", "cancelled", "unfinished", "waiting", "other", "idle"], HEIGHT = 100;

// levels is {state: [percent of the most connected cores in each step]}
export function picture(levels) {
  const shown = ORDER.filter(name => levels[name]), steps = levels[shown[0]]?.length ?? 0, base = Array(steps).fill(0);
  return s("svg", {class: "picture", viewBox: `0 0 ${steps || 1} ${HEIGHT}`, preserveAspectRatio: "none", "aria-hidden": "true"}, shown.map(name => {
    const edge = (n, v) => `${n},${(HEIGHT - v).toFixed(1)} ${n + 1},${(HEIGHT - v).toFixed(1)}`, low = base.map((v, n) => edge(n, v)).reverse().map(pair => pair.split(" ").reverse().join(" "));
    levels[name].forEach((v, n) => { base[n] += v; });
    return s("polygon", {points: [...base.map((v, n) => edge(n, v)), ...low].join(" "), fill: ink(named("core_states", name).colour)});
  }));
}
