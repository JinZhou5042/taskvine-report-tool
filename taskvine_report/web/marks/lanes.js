// The lanes of the axis at the top of a page, which show a whole run in very little height.  The input is plain data and a time scale.

import {s} from "../core/dom.js";
import {draw, pile} from "./timeplot.js";

const GAP = 3, EDGE = 1, LEAST = 3;             // pixels, where LEAST is the height of the smallest mark of an event
// The names have a short form for a narrow page.  The cores have more height, since they are an area and not only marks
export const LANES = [{id: "cores", name: "Cores", height: 26}, {id: "queue", name: "Waiting tasks", short: "waiting", height: 13}, {id: "failed", name: "No success", short: "no success", height: 13}, {id: "ends", name: "Unplanned ends", short: "unplanned", height: 13}];
const tops = LANES.map((_, n) => EDGE + LANES.slice(0, n).reduce((sum, lane) => sum + lane.height + GAP, 0));
export const HEIGHT = tops.at(-1) + LANES.at(-1).height + EDGE;

// The names in front of the lanes, which begin where the page does, before the plots, and their ground
export function grounds(x, narrow) {
  const [x0, x1] = x.range();
  return LANES.map(({name, short = name, height}, n) => [s("text", {class: narrow ? "lane-name narrow-name" : "lane-name", x: narrow ? -11 : -24, y: tops[n] + height / 2, dy: "0.33em"}, narrow ? short : name), s("rect", {class: "ground", x: x0, y: tops[n], width: x1 - x0, height})]);
}

// What a lane shows, each on a scale of its own, since only the course of it can be read in so little height.  A single event beside
// thousands still has the least height
export function lane(id, lines, x) {
  const n = LANES.findIndex(lane => lane.id === id), {height} = LANES[n], base = tops[n] + height, piled = pile(lines), most = Math.max(0, ...piled.flatMap(line => line.top)), least = lines[0]?.mark === "bars" ? LEAST : 0;
  return most ? draw(piled, x, v => v ? base - Math.max(least, height * v / most) : base) : null;
}

// A sentence in the place of a lane
export const words = (text, id, x) => { const n = LANES.findIndex(lane => lane.id === id); return s("text", {class: "lane-words over", x: (x.range()[0] + x.range()[1]) / 2, y: tops[n] + LANES[n].height / 2, dy: "0.33em"}, text); };
