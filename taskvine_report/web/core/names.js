// Names of machines, which are long and mostly differ only in a part, and the words for values of the tables.

import {h} from "./dom.js";
import {brief} from "./format.js";
import {named} from "./style.js";

// The end of the name that all machines share, such as .one.example.org
export function domain(names) {
  names = names.filter(name => name != null);           // the log does not name the machine of every transfer
  if (names.length < 2) return "";
  let end = names[0];
  for (const name of names) while (!name.endsWith(end)) end = end.slice(1);
  const dot = end.indexOf(".");
  return dot < 0 ? "" : end.slice(dot);
}
export const shorten = (name, end) => name == null ? "unknown" : end && name.endsWith(end) && name.length > end.length ? name.slice(0, -end.length) : name;

// The end of a name, which tells machines apart, for a place with little room
export const tail = (name, most) => name == null ? "unknown" : name.length > most ? `…${name.slice(1 - most)}` : name;

// Short names for a list of names, Map(name -> short), where two different names never look alike.  Those that cut makes equal get the part
// where they differ, with what comes before and behind it left out, and when that is not enough they stay whole
export function shortNames(names, most, cut = brief) {
  const out = new Map(names.map(name => [name, cut(name, most)]));
  const equal = () => [...Map.groupBy(out.keys(), name => out.get(name)).values()].filter(alike => alike.length > 1);
  for (const alike of equal()) {
    // The dots are wider than a letter, so there is one letter less than the length allows
    const first = cut === tail ? 0 : Math.min(8, Math.floor(most / 4)), last = most < 10 ? 2 : 4, room = most - first - last - 3, [start, end] = differ(alike);
    for (const from of [name => name.length - end - room, () => start]) {
      const part = name => { const at = Math.max(first, from(name)); return `${name.slice(0, first)}${at > first ? "…" : ""}${name.slice(at, at + room)}…${name.slice(-last)}`; };
      if (new Set(alike.map(part)).size < alike.length) continue;
      for (const name of alike) out.set(name, part(name));
      break;
    }
  }
  for (const name of equal().flat()) out.set(name, name);
  return out;
}

// How many letters these names share at the beginning and at the end
function differ(names) {
  const [one, ...others] = names, same = (a, b) => { let n = 0; while (n < Math.min(a.length, b.length) && a[n] === b[n]) n++; return n; }, turned = name => [...name].reverse();
  return [Math.min(...others.map(name => same(one, name))), Math.min(...others.map(name => same(turned(one), turned(name))))];
}

// A name that is cut, with all of it at the pointer
export const cutName = (name, most, cut = brief) => name.length > most ? h("span", {class: "cut", title: name}, cut(name, most)) : name;

// Names of one card that were cut each by itself and look alike are cut again so that they differ
export function tellApart(node) {
  const places = Map.groupBy([...node.querySelectorAll(".cut")].filter(e => e.textContent.includes("…")), e => e.textContent);
  for (const [text, all] of places) {
    const names = [...new Set(all.map(e => e.title))];
    if (names.length < 2) continue;
    const short = shortNames(names, text.length, text.startsWith("…") ? tail : brief);
    for (const e of all) e.textContent = short.get(e.title);
  }
}

// Names in a table that were cut are whole while the table has room for them, which means that it does not get wider than its box and its
// rows do not get higher
export function wholeNames(box) {
  const cuts = [...box.querySelectorAll(".cut")].map(e => ({e, short: e.textContent, whole: e.title})), write = kind => { for (const c of cuts) c.e.textContent = c[kind]; };
  if (!cuts.length) return;
  let last = 0;
  const rows = box.querySelector("tbody");
  new ResizeObserver(() => {
    if (box.clientWidth === last) return;
    last = box.clientWidth;
    write("short");
    const height = rows.offsetHeight;
    write("whole");
    if (box.scrollWidth > box.clientWidth || rows.offsetHeight > height) write("short");
  }).observe(box);
}

// Who copies a name that is cut gets all of it.  The names are whole while the browser copies, and short again right after
export function copyWhole() {
  addEventListener("copy", () => {
    const chosen = getSelection();
    if (chosen.isCollapsed) return;
    const cuts = [...document.querySelectorAll(".cut")].filter(e => e.textContent !== e.title && chosen.containsNode(e, true)), range = chosen.getRangeAt(0), {startContainer, startOffset, endContainer, endOffset} = range;
    if (!cuts.length) return;
    const first = cuts.find(e => e.contains(startContainer)), last = cuts.find(e => e.contains(endContainer)), short = cuts.map(e => e.textContent);
    for (const e of cuts) e.firstChild.data = e.title;
    if (first) range.setStartBefore(first); else range.setStart(startContainer, startOffset);
    if (last) range.setEndAfter(last); else range.setEnd(endContainer, endOffset);
    setTimeout(() => cuts.forEach((e, n) => { e.firstChild.data = short[n]; }));
  });
}

// Machines of one kind have names that differ only in the number at the end.  Gives [{name, from, to}] for a list in order
export function families(names) {
  const out = [];
  names.forEach((name, n) => {
    const kind = (name ?? "unknown").replace(/\d+$/, "");
    if (out.at(-1)?.name === kind) out.at(-1).to = n + 1; else out.push({name: kind, from: n, to: n + 1});
  });
  return out;
}

// What a value of a column is called, the same in a list, in a choice of values and in the filter of the page
const CALLED = {result: {success: "succeeded", failed: "without success", unfinished: "not finished", cancelled: "no result taken"}, task_result: {success: "succeeded", failed: "failed", unfinished: "not finished", cancelled: "no result taken"}, left_reason: {null: "still connected when the log ended"}, end_reason: {null: "still there", stopped: "ended after kill", ended: "ended at the worker", "given back": "given back by the worker", "worker left": "its worker was gone"},
  how: {ok: "worked", "given up": "the manager gave the copy up", "worker left": "its worker was gone", "not there": "the worker did not have it", unfinished: "not finished"}};      // how a transfer ended
export const called = (column, value) => column === "state" ? named("wait_states", value).label : column === "reason" ? named("attempts_ended", value).label : column === "left_reason" && value !== null ? named("joins_leaves", value).label : CALLED[column]?.[value] ?? value;

// An error of a transfer as its end, which says what went wrong, and what stands before it.  "error transferring file" is in all of them
export function errorOf(text) {
  const said = text.replace(/^error transferring file: /i, ""), at = said.lastIndexOf(": ");
  return at < 0 ? {end: said, before: ""} : {end: said.slice(at + 2), before: said.slice(0, at)};
}
