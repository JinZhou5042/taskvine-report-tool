// Reads a moment of the run that somebody has typed.  The answer is {time}, in seconds since the start, or {wrong}, a sentence that says
// what does not fit.

import {clock as clockOf, moment} from "./format.js";

const UNITS = {d: 86400, day: 86400, days: 86400, h: 3600, hour: 3600, hours: 3600, m: 60, min: 60, minute: 60, minutes: 60, s: 1, second: 1, seconds: 1, ms: 0.001};
const DAY = 86400, NUMBER = "\\d+(?:\\.\\d+)?";

// 1 h 20 min, where each unit stands once and the larger one first.  A last number without a unit has the next smaller one, as in 2h30
function withUnits(text) {
  text = text.replace(/(\d\s*(?:h|hours?))\s*(\d{1,2})$/, "$1 $2 min").replace(/(\d\s*(?:m|min|minutes?))\s*(\d{1,2})$/, "$1 $2 s");
  const parts = [...text.matchAll(new RegExp(`(${NUMBER})\\s*([a-z]+)\\s*`, "g"))], sizes = parts.map(([, , unit]) => UNITS[unit]);
  if (!parts.length || parts.map(([part]) => part).join("") !== text || sizes.some((size, n) => !size || n && size >= sizes[n - 1])) return null;
  return parts.reduce((sum, [, number], n) => sum + Number(number) * sizes[n], 0);
}

// 1:20:00 since the start
function withColons(text) {
  const found = text.match(/^(\d+):([0-5]\d):([0-5]\d(?:\.\d+)?)$/);
  return found && Number(found[1]) * 3600 + Number(found[2]) * 60 + Number(found[3]);
}

// 13:05, 13:05:30 or 2026-02-23 13:05:30 on the clock of the run.  Without a day it is the first time after the moment from that the clock
// says this.  A time without its seconds can also mean the minute in which from is
function onClock(text, run, from) {
  const found = text.match(/^(?:(\d{4}-\d\d-\d\d)\s+)?(\d{1,2}):([0-5]\d)(?::([0-5]\d(?:\.\d+)?))?$/);
  if (!found || Number(found[2]) > 23) return null;
  const [, day, hours, minutes, seconds] = found, start = run.start_epoch + (run.utc_offset_s || 0), ofDay = Number(hours) * 3600 + Number(minutes) * 60 + Number(seconds ?? 0);
  const midnight = day ? Date.parse(`${day}T00:00:00Z`) / 1000 : Math.floor((start + from) / DAY) * DAY;
  if (Number.isNaN(midnight) || day && new Date(midnight * 1000).toISOString().slice(0, 10) !== day) return null;
  const time = midnight + ofDay - start, same = seconds === undefined ? 60 : 1;
  if (time < from && time > from - same) return from;
  return !day && time < from ? time + DAY : time;
}

// 11, 11 am, 12:10 pm or 11:05:30 pm as a time that onClock reads, and null for all other texts
function hours(text) {
  const [, hour, rest = ":00", half] = text.match(/^(\d{1,2})((?::[0-5]\d){1,2})?\s*(am|pm|a\.m\.|p\.m\.)?$/) ?? [], n = Number(hour);
  if (hour === undefined || (half ? n < 1 || n > 12 : n > 23)) return null;
  return `${half ? n % 12 + (half[0] === "p" ? 12 : 0) : n}${rest}`;
}

const OF_CLOCK = "Write a time of the clock such as 13:05 or 2026-02-23 13:05:30.", OF_START = "Write a time such as 1 h 20 min, 1:20:00, or a number of seconds.";
const TO_CLOCK = "Clock time takes a time of the day.", TO_START = "Since the start takes a time such as 1 h 20 min.";
// What is wrong with a text that is no moment, with the name of the other switch where the text would fit there
function refuse(text, clock) {
  if (clock) return new RegExp(`^${NUMBER}$`).test(text) ? `${OF_CLOCK}  ${TO_START}` : OF_CLOCK;
  if (/^\d+:\d+$/.test(text)) return `This can mean hours or minutes.  Write it as 1:20:00 or as 1 min 20 s.  ${TO_CLOCK}`;
  return /[ap]\.?m\.?$|^\d{4}-\d\d-\d\d/.test(text) ? `${OF_START}  ${TO_CLOCK}` : OF_START;
}

//   run     what the server says of the run, with its length and its clock
//   clock   whether the times are those of the clock
//   from    a moment that a clock time without a day comes after
//   last    for the end of a range, where a time after the run is its end
export function readTime(typed, {run, clock, from = 0, last = false}) {
  const text = typed.trim().toLowerCase(), end = run.duration_s;
  if (["start", "end"].includes(text)) return {time: text === "end" ? end : 0};
  // 11 h is a length for one reader and 11:00 for another, and with minutes behind it is a length
  const lone = clock && text.match(/^(\d{1,2})\s*h$/);
  if (lone) {
    const fits = t => t !== null && t >= 0 && t <= end, after = Number(lone[1]) * 3600, stamp = clockOf(run, after).slice(0, 16), short = stamp.slice(11), there = onClock(short, run, from);
    // Without its day a time is the first one of this name, which can be another day
    const words = [fits(onClock(`${lone[1]}:00`, run, from)) ? `${lone[1]}:00` : null, fits(after) ? `${there !== null && Math.abs(there - after) < 60 ? short : stamp} for ${lone[1]} h after the start` : null].filter(Boolean);
    return {wrong: words.length ? `Clock time takes a time of the day.  Write ${words.join(", or ")}.` : `The run has neither ${lone[1]}:00 nor ${lone[1]} h after the start.`};
  }
  const time = clock ? onClock(hours(text) ?? text, run, from) ?? withUnits(text) : new RegExp(`^${NUMBER}$`).test(text) ? Number(text) : withUnits(text) ?? withColons(text);
  if (time === null) return {wrong: refuse(text, clock)};
  const name = t => clock ? `at ${clockOf(run, t)}` : `after ${moment(t, Math.min(1, end / 1000))}`;
  const inside = clock && !/^\d{4}-/.test(text) && `The run goes from ${clockOf(run, 0)} to ${clockOf(run, end)}.`;          // without a day it is not said which side this time is on
  const day = t => clockOf(run, t).slice(0, 10);
  if (inside && last && time > end && time - DAY >= 0 && day(time) !== day(from)) return {wrong: `The end has to be later than the start.  ${inside}`};          // it is before the start, and the next one is a day later
  if (inside && (time < 0 || time >= end + 1 && !last)) return {wrong: inside};
  if (time < 0) return {wrong: `The run began ${name(0)}.`};
  if (time >= end + 1 && !last) return {wrong: `The run ended ${name(end)}.`};
  return {time: Math.min(time, end)};              // the last second counts as the end, since the texts have whole seconds
}
