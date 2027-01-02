// Lines that more than one chart has, so that they have the same words, colours and numbers everywhere.

import {count, level, some} from "../core/format.js";
import {endsOf} from "../core/style.js";

// The number of a line for the whole window, from the table totals
export const total = (ask, series) => results => { const {data} = results[ask].tables.totals, n = data.series.indexOf(series); return n < 0 ? "0" : count(data.count[n]); };

// The lowest and the highest value of the sum of a stack, which shows only means.  They are words in the legend where the stack has the parts
// of a total, since a veil would change the colours of these, and range draws them where nothing lies behind
export const lowHigh = (ask, series, label, write = level) => ({ask, series, label, mark: "words", colour: "limit", number: results => {
  const {data} = results[ask].tables.whole, n = data.series.indexOf(series);
  return `${write(data.low[n])} to ${write(data.high[n])}`;
}});
export const range = (ask, series, label, colour) => ({...lowHigh(ask, series, label), mark: "range", colour});
export const IN_USE = "in use, lowest to highest";

// Attempts that ended.  The attempts of the tasks of the workflow are the main number, as in the terminal, and those of
// recovery tasks have their own, so that no chart has a sum of both that no other place shows.
export const bothKinds = by => ({
  ended: {metric: "attempts_ended", params: {by}, where: {kind: ["workflow"]}},
  again: {metric: "attempts_ended", params: {by: "result"}, where: {kind: ["recovery"]}},
});
export const againGood = {ask: "again", series: "recovery", mark: "bars", optional: true, number: total("again", "recovery")};
export const againFailed = {ask: "again", series: "failed", word: "recovery failed", mark: "bars", side: -1, optional: true, number: total("again", "failed")};

// Why workers left, first what hurts, so that the losses stand next to the line of the workers
export function leavesOf({tables: {totals: {data: {series}}}}) {
  const left = series.filter(name => name !== "joined"), planned = endsOf("planned");
  return [...left.filter(name => !planned.includes(name)), ...left.filter(name => planned.includes(name))]
    .map(series => ({ask: "leaves", series, fallback: "failed-3", mark: "bars", side: -1, number: total("leaves", series)}));
}

// The same split of the idle cores on two pages, with the same whole
export const IDLE = "Idle cores by the state at that time, as part of all idle core time";

// What picks the attempts and the transfers that the charts count as failed.  A transfer fails also when its worker leaves
export const FAILED = {result: ["failed"], kind: ["workflow"]}, BAD = ["failed", "worker left"];
// Tasks that never came to a worker are in no number of attempts, so the sentence about those has to name them
export const inQueue = ({counted, tables: {totals}}) => {
  if (!counted) return null;
  const {data} = totals, n = data.series.indexOf("failed"), failed = n < 0 ? 0 : data.count[n];
  return `${some(counted, "task")} ${failed === counted ? "failed" : "ended"} in the queue, where no worker had ${counted === 1 ? "it" : "them"}${failed && failed < counted ? `, and ${count(failed)} of them failed` : ""}`;
};

// A time range can have cores in attempts without success without an attempt that failed in it
export const failsLater = (lost, ended) => lost && total("ended", "failed")({ended}) === "0" ? "No attempt of the workflow failed in this time range.  The cores in attempts without success were held by attempts that ended without success later, or by recovery tasks." : null;
