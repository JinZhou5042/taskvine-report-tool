// Axes and words for values that are no plain counts.  A row of a card over time takes one of them as its unit.

import {count, duration, percent, size, some} from "./format.js";
import {valueScale} from "./scales.js";

// An axis with round marks in the largest unit that the values reach, for example whole hours, and none below the least value that has a text of its own
const stepped = (units, smallest) => (up, down, height) => {
  const most = Math.max(up, down), unit = units.findLast(u => most >= u) ?? units[0], {scale, ticks} = valueScale(up / unit, down / unit, height);
  return {scale: v => scale(v / unit), ticks: ticks.map(t => t * unit).filter(t => !t || Math.abs(t) >= smallest)};
};
export const BYTES = Array.from({length: 5}, (_, n) => 1024 ** n), TIMES = [1, 60, 3600, 86400];
// Sizes have marks at powers of two, which stay round in every unit
const binary = (up, down, height) => {
  const most = Math.max(up, 0), least = Math.max(down, 0), ideal = (most + least || 1) * (height > 150 ? 30 : 20) / (height - 10);
  let step = Math.max(1, 2 ** Math.ceil(Math.log2(ideal)));
  while (step > 1 && step > Math.max(most, least) && most + least) step /= 2;
  return {scale: valueScale(up, down, height).scale, ticks: Array.from({length: Math.floor(least / step) + Math.floor(most / step) + 1}, (_, n) => (n - Math.floor(least / step)) * step)};
};
const exact = n => { const unit = BYTES.findLast(u => n >= u) ?? 1; return `${Number((n / unit).toPrecision(4))} ${["B", "KiB", "MiB", "GiB", "TiB"][BYTES.indexOf(unit)]}`; };

export const speedOf = n => n === null || n === undefined ? "unknown" : `${size(n)}/s`;
export const bytes = {scale: binary, tick: exact, write: size};
export const speed = {scale: binary, tick: exact, write: speedOf};
export const seconds = {scale: stepped(TIMES, 0.01), tick: duration, write: duration};
export const share = {scale: valueScale, tick: v => `${Number((100 * v).toPrecision(3))}%`, write: v => v === null || v === undefined ? "unknown" : percent(v)};

// Good places for sizes and speeds on an axis of equal ratios, the best ones first
export const SIZES = [BYTES, BYTES.flatMap(b => [16 * b, 128 * b]), BYTES.flatMap(b => [4 * b, 64 * b, 512 * b])];

// The same for whole numbers, and the words for a bar of them, whose upper edge belongs to the next bar
export const COUNTS = [[1, 10, 100, 1000, 10000, 100000], [2, 5, 20, 50, 200, 500, 2000, 5000], [3, 4, 30, 300, 3000]];
export const wholeNumbers = (one, many = `${one}s`) => ({low, high}) => high - low <= 1 ? some(low, one, many) : `${count(low)} to ${count(high - 1)} ${many}`;
