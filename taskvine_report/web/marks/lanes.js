// The lanes of the axis at the top of a page, which show a whole run in very little height.  The input is plain data and a time scale.

import {s} from "../core/dom.js";
import {shade} from "../core/ramp.js";
import {ink} from "../core/style.js";
import {draw, pile} from "./timeplot.js";

const LANE = 17, GAP = 3, EDGE = 1, LEAST = 3;             // pixels, where LEAST is the height of the smallest mark
const topOf = n => EDGE + n * (LANE + GAP);
export const HEIGHT = topOf(3) - GAP + EDGE;               // of the three lanes
const NAMES = [["Cores in use", "in use"], ["No success", "no success"], ["Unplanned ends", "unplanned"]];           // and for a narrow page

// The names in front of the lanes, which begin where the page does, before the plots, and their ground
export function grounds(x, narrow) {
  const [x0, x1] = x.range();
  return NAMES.map((names, n) => [s("text", {class: narrow ? "lane-name narrow-name" : "lane-name", x: narrow ? -11 : -24, y: topOf(n) + LANE / 2, dy: "0.33em"}, names[narrow ? 1 : 0]), s("rect", {class: "ground", x: x0, y: topOf(n), width: x1 - x0, height: LANE})]);
}

// How many of the connected cores were in use, the darker the more, in the colour of plain numbers, since the
// cores can be in attempts of any result.  Without a connected core there is only a thin line
export function use(used, connected, x) {
  const out = [], at = t => Math.round(x(t)), y = topOf(0);
  connected.value.forEach((cores, n) => {
    const left = at(connected.edges[n]), width = at(connected.edges[n + 1]) - left;
    if (width <= 0) return;
    if (!connected.high[n]) { out.push(s("rect", {class: "no-core", x: left, y: y + LANE / 2 - 0.5, width, height: 1})); return; }
    const part = cores ? used.value[n] / cores : 0;
    out.push(s("rect", {class: "share", x: left, y, width, height: LANE, fill: part > 0 ? shade("neutral", 0.12 + 0.88 * part, "idle") : ink("idle")}));
  });
  return out;
}

// Events as marks whose height is their number.  A single one beside thousands still has the least height
export function events(line, n, x) {
  const most = Math.max(1, ...line.value), base = topOf(n) + LANE, y = v => v ? base - Math.max(LEAST, LANE * v / most) : base;
  return draw(pile([{...line, mark: "bars", colour: "failed"}]), x, y);
}

// A sentence in the place of a lane
export const words = (text, n, x) => s("text", {class: "lane-words over", x: (x.range()[0] + x.range()[1]) / 2, y: topOf(n) + LANE / 2, dy: "0.33em"}, text);
