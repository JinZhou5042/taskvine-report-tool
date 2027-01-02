// What charts.json says about the charts that the figures for papers show too, which are their words, their questions and their lines.  A page adds what only it has, such as the heights.

import {count, level, percent} from "./format.js";
import {endsOf} from "./style.js";
import {bytes, seconds, share, speed} from "./units.js";

const CHARTS = await (await fetch(new URL("../charts.json", import.meta.url))).json();
const UNITS = {bytes, seconds, share, "bytes/s": speed};

export const titled = id => { const {title, question} = CHARTS[id]; return {id, title, question}; };

// A card with its choices too, and with what it asks for.  more has for a question what it has besides, such as how its answer becomes lines, and the questions that only the page has
export function chart(id, more = {}) {
  const {ask, choices} = CHARTS[id];
  return {...titled(id), ask: Object.fromEntries(Object.keys({...ask, ...more}).map(name => [name, {...ask[name], ...more[name]}])), ...(choices ? {choices} : {})};
}

// A row of a card over time.  number(results, series) gives the number of a line where no word of charts.json does
export function row(id, name, height, {number, ...more} = {}) {
  const {label, nothing, per_bucket: perBucket, unit: of, lines} = CHARTS[id].rows[name], unit = UNITS[of], write = unit?.write ?? level;
  return {id: name, label, nothing, perBucket, unit, height, lines: results => lines.flatMap(line => linesOf(line, results, write, number)), ...more};
}
export const labelOf = (id, name) => CHARTS[id].rows[name].label;

// The number of a series for the whole window, by the word that charts.json has for it
const find = (table, column, series, by = "series") => table.data[column][table.data[by].indexOf(series)];
const NUMBERS = {
  total: ({totals}, series) => count(find(totals, "count", series) ?? 0),
  mean: ({whole}, series, write) => write(find(whole, "mean", series)),
  high: ({whole}, series, write) => write(find(whole, "high", series)),
  share: ({time}, series) => percent(find(time, "share", series, "state") ?? 0),
  // Of the sum of a stack, which shows only means.  They are words in the legend where the stack has the parts of a total, since a veil would change the colours of these, and range draws them where nothing lies behind
  between: ({whole}, series, write) => `${write(find(whole, "low", series))} to ${write(find(whole, "high", series))}`,
};
export const total = (result, series) => NUMBERS.total(result.tables, series);
export const shareOf = (result, state) => NUMBERS.share(result.tables, state);

// others stands for all series of the answer but these, with the ends of connections that were planned behind the rest
function others({tables: {totals, whole}}, known) {
  const names = (totals ?? whole).data.series.filter(name => !known.includes(name)), planned = endsOf("planned");
  return [...names.filter(name => !planned.includes(name)), ...names.filter(name => planned.includes(name))];
}

function linesOf({ask, mark, series, others: known, number: word = ["range", "words"].includes(mark) ? "between" : null, before = "", label, colour = mark === "words" ? "limit" : undefined, ...line}, results, write, own) {
  return (series ?? others(results[ask], known)).map(name => {
    const has = key => line[key] === true || !!line[key]?.includes?.(name);
    return {ask, series: name, mark, side: has("below") ? -1 : 1, dash: has("dash"), band: has("band"), optional: has("optional"), word: line.word, fallback: line.fallback, ...(label ? {label} : {}), ...(colour ? {colour} : {}),
      number: word ? results => `${before}${NUMBERS[word](results[ask].tables, name, write)}` : own ? results => own(results, name) : undefined};
  });
}
