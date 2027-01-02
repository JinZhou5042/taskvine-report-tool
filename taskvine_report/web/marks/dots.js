// Dots in groups, one path for each group, so that many thousands are as fast as a few.
/* global d3 */

import {s} from "../core/dom.js";
import {ink} from "../core/style.js";

//   groups  [{colour, ring, square, places: [[x, y], ...]}], where ring leaves the middle open, and square gives the dots corners
export function dots(groups, size) {
  const path = (places, width, stroke, name, square) => s("path", {class: square ? `${name} square` : name, d: places.map(([x, y]) => `M${Math.round(x * 10) / 10},${Math.round(y * 10) / 10}h0`).join(""), "stroke-width": width, stroke});
  return groups.filter(g => g.places.length).flatMap(({colour, ring, square, places}) => [path(places, size + 2, "var(--card)", "dots", square), path(places, size, ink(colour), "dots", square), ring ? path(places, size - 3, "var(--card)", "dots", square) : null]).filter(Boolean);
}

// An axis of equal ratios from the top to the bottom, with the marks that fit
const MARKS = [0.01, 0.1, 1, 10, 60, 600, 3600, 36000, 86400, 864000];
export function ratioScale(low, high, height) {
  const scale = d3.scaleLog([low, Math.max(high, low * 10)], [height - 6, 8]).clamp(true);
  return {scale, ticks: MARKS.filter(t => t >= low && t <= Math.max(high, low * 10))};
}

// The nearest of the places [[x, y], ...], or -1 when none is within the distance
export function nearest(places, x, y, most) {
  let best = -1, least = most * most;
  places.forEach(([a, b], n) => { const d = (a - x) ** 2 + (b - y) ** 2; if (d <= least) { least = d; best = n; } });
  return best;
}
