// The time axis that all time charts and the axis at the top share, and the axis of the values.
/* global d3 */

import {s} from "./dom.js";
import {clockMark, moment} from "./format.js";
import {state} from "./state.js";

// The same margins everywhere, so that one moment stands at the same place in all charts of a page
export const margins = width => width < 560 ? {left: 74, right: 10} : {left: 100, right: 16};

export function timeScale([a, b], width) {
  const {left, right} = margins(width);
  return d3.scaleLinear([a, b], [left, Math.max(left + 1, width - right)]);
}

const STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800];

// Moments for the axis with round distances, and their text.  They are round for the clock of the run when its time is chosen, and else
// since the start
export function timeTicks(scale, run) {
  const {clock} = state(), [a, b] = scale.domain(), [x0, x1] = scale.range(), text = step => t => clock ? clockMark(run, t, step) : t === 0 ? "0" : moment(t, step);
  const list = step => {
    const out = [], before = clock ? (run.start_epoch + (run.utc_offset_s || 0)) % step : 0;          // from the last round time to the start
    for (let n = Math.ceil((a + before) / step - 1e-9); n * step - before <= b + 1e-9 * step; n++) out.push(n * step - before);
    return out;
  };
  // The first round step whose texts have room, about 7 pixels for each letter and some space between them
  const least = (b - a) * 56 / (x1 - x0) || 1, power = 10 ** Math.floor(Math.log10(least));
  const steps = least < 0.5 ? [1, 2, 5, 10, 20, 50].map(n => Number((n * power).toPrecision(1))) : STEPS;
  const fits = step => step >= least && step / (b - a) * (x1 - x0) >= 34 + 7 * Math.max(...list(step).map(t => text(step)(t).length), 1);
  const step = steps.find(fits) || Math.ceil(least * 2 / 604800) * 604800;
  return {step, ticks: list(step), text: text(step)};
}

// The texts of these moments below a plot, which stay inside of it at both ends
export function timeTexts({ticks, text}, x, y) {
  const [x0, x1] = x.range();
  return s("g", {class: "times"}, ticks.map(t => s("text", {x: x(t), y, "text-anchor": x(t) - x0 < 20 ? "start" : x1 - x(t) < 30 ? "end" : "middle"}, text(t))));
}

// The same for things that are counted, which have no marks between whole numbers, also when their mean is below one
export function wholeScale(up, down, height) {
  const {scale, ticks} = valueScale(up > 0 ? Math.max(up, 1) : 0, down > 0 ? Math.max(down, 1) : 0, height);
  return {scale, ticks: ticks.filter(Number.isInteger)};
}

// The largest values above and below the line, with round marks.  Values below the line are counts too, so they carry no minus.
export function valueScale(up, down, height, top = 6, bottom = 4) {
  const most = Math.max(up, 0), least = Math.max(down, 0), room = height > 150 ? 30 : 20;
  const ideal = ((most + least) || 1) * room / (height - top - bottom), power = 10 ** Math.floor(Math.log10(ideal));
  const sizes = [1, 2, power >= 10 ? 2.5 : 5, 5, 10].map(n => Number((n * power).toPrecision(2))), roomy = sizes.find(n => n >= ideal * 0.999) || 10 * power;
  // A low plot has at least one mark beside the 0
  const size = roomy > Math.max(most, least) && (most || least) ? sizes.findLast(n => n <= Math.max(most, least)) || roomy : roomy;
  const scale = d3.scaleLinear([-least, most || (least ? 0 : 1)], [height - bottom, top]);
  const ticks = d3.range(-Math.floor(least / size), Math.floor((most || (least ? 0 : 1)) / size) + 1).map(n => Number((n * size).toPrecision(12)));
  return {scale, ticks};
}
