// Two fields in which the start and the end of the window are typed.  They stand in the place of the words that say what is chosen.

import {h} from "./dom.js";
import {clock, moment} from "./format.js";
import {readTime} from "./readtime.js";
import {state} from "./state.js";
import {length, show, shown} from "./window.js";

// closed is called when the fields go away, with true when the focus has to go back to the words
export function typed(run, closed) {
  const field = name => h("input", {type: "text", "aria-label": name, "aria-describedby": "typed-wrong", autocomplete: "off", spellcheck: "false"});
  const start = field("Start of the time range"), end = field("End of the time range"), wrong = h("p", {class: "typed-wrong", id: "typed-wrong", role: "alert", hidden: true});
  const node = h("form", {class: "typed", hidden: true, onsubmit: event => { event.preventDefault(); apply(); }, onkeydown: event => { if (event.key === "Escape") { event.stopPropagation(); close(true); } },
    onfocusout: event => { if (!node.contains(event.relatedTarget) && document.hasFocus()) leave(); }},
    start, h("span", {class: "quiet"}, "to"), end, h("button", {type: "submit"}, "Show"), h("button", {type: "button", onmousedown: event => event.preventDefault(), onclick: () => close(true)}, "Cancel"), wrong);
  let before = [];                          // what stood in the fields at first

  const write = t => state().clock ? clock(run, t, length() < 100 ? 2 : 0) : moment(t, Math.min(1, length() / 1000));
  function open() {
    before = shown().map(write);
    [start.value, end.value] = before;
    complain(null);
    node.hidden = false;
    start.focus();
    start.select();
  }
  function close(back = false) {
    if (node.hidden) return;
    node.hidden = true;
    closed(back);
  }

  function complain(input, text = "") {
    for (const one of [start, end]) one.setAttribute("aria-invalid", String(one === input));
    wrong.hidden = !input;
    wrong.textContent = text;
    input?.focus();
    input?.select();
  }

  // What nobody has changed keeps its exact value, and an empty field is the start or the end of the run
  function read(input, n, from) {
    if (input.value === before[n]) return {time: shown()[n]};
    if (!input.value.trim()) return {time: n ? length() : 0};
    return readTime(input.value, {run, clock: state().clock, from, last: n === 1});
  }
  // Some browsers give a pressed button no focus, so the press on Cancel leaves it where it is.  Who goes on somewhere else has chosen what stands in the fields, when it is a range
  function leave() {
    if (node.hidden) return;
    const a = read(start, 0, 0), b = a.wrong ? a : read(end, 1, a.time), usable = !b.wrong && b.time > a.time, same = start.value === before[0] && end.value === before[1];
    close();
    if (usable && !same) show(a.time, b.time);
  }
  function apply() {
    const a = read(start, 0, 0);
    if (a.wrong) { complain(start, a.wrong); return; }
    const b = read(end, 1, a.time);
    if (b.wrong) { complain(end, b.wrong); return; }
    if (b.time <= a.time) { complain(end, `The end has to be later than the start.  These are ${write(a.time)} and ${write(b.time)}.`); return; }
    show(a.time, b.time);
    close(true);
  }
  return {node, open, close};
}
