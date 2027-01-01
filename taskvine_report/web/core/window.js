// Everything that chooses the window of time.  Used in the same way by all time charts and by the axis at the top.

import {busy} from "./card.js";
import {change, state} from "./state.js";
import {keep} from "./place.js";
import {point, pointsAt} from "./pointer.js";
import {s} from "./dom.js";

let run = null;
export const setRun = value => { run = value; };
export const length = () => run?.run.duration_s ?? 0;

// The window as two seconds, the whole run when nothing is chosen
export function shown() {
  const {from, to} = state(), end = length();
  if (from === null || from >= end || to <= 0) return [0, end];
  return [Math.max(0, from), Math.min(to, end)];
}

// The end of a sentence about the time that is shown
export const here = () => isWhole() ? "in this run" : "in this time range";
export const hereFiltered = () => Object.keys(state().where).length ? `${here()} with this filter` : here();          // for numbers that follow the filter
export const isWhole = () => { const [a, b] = shown(); return a <= 0 && b >= length(); };

// Shows from a to b.  A window has at least a millisecond, and a window over the whole run is no window.
export function show(a, b, how = "push") {
  const end = length(), least = Math.min(end, 0.001);
  if (b - a < least) { const mid = (a + b) / 2; a = mid - least / 2; b = mid + least / 2; }
  if (a < 0) { b = Math.min(end, b - a); a = 0; }
  if (b > end) { a = Math.max(0, a - (b - end)); b = end; }
  // As exact as the picture can show, so that addresses stay short
  const digits = Math.min(3, Math.max(0, 3 - Math.floor(Math.log10(b - a)))), round = t => Number(t.toFixed(digits));
  if (a <= 0 && b >= end) change({from: null, to: null}, how);
  else change({from: Math.max(0, round(a)), to: Math.min(end, Math.max(round(b), round(a) + least))}, how);
}

export const whole = () => change({from: null, to: null});
export const zoom = (factor, at, how) => { const [a, b] = shown(); show(at - (at - a) * factor, at + (b - at) * factor, how); };
export const move = (part, how) => { const [a, b] = shown(), d = (b - a) * part; show(a + d, b + d, how); };

// While a window is still being dragged, or while the wheel turns, the charts move what they have and ask for nothing.  The
// server cannot stop a question that it has begun, so many of them would only hold up the last one.
let held = false, resting = null;
const waiting = new Set();
export const isHeld = () => held;
export const onRelease = fn => { waiting.add(fn); return () => waiting.delete(fn); };
export function hold() { if (!held) { held = true; busy(1); } }
export function release() {
  clearTimeout(resting);
  if (!held) return;
  held = false;
  for (const fn of [...waiting]) fn();
  busy(-1);
}

// A movement with the pointer that changes the window many times, and is one step for the back button.  undo brings back the window
// from before, and then the step is gone too
export function movement() {
  const {from, to} = state(), same = () => state().from === from && state().to === to;
  let begun = false;
  const end = () => { release(); if (begun && same()) history.back(); };
  return {
    show(a, b) { hold(); show(a, b, begun ? "replace" : "push"); begun ||= !same(); },
    end,
    undo() { if (begun) change({from, to}, "replace"); end(); },
  };
}

function rest() { hold(); clearTimeout(resting); resting = setTimeout(release, 60); }

// The keys that all plots share.  at is the moment that stays in its place, and the answer says whether it was one of them.
export function keyed(event, at) {
  const to = {ArrowLeft: -1, ArrowRight: 1}[event.key];
  if (event.repeat) rest();
  if (to && event.shiftKey) move(to * 0.25);
  else if (event.key === "+" || event.key === "=") zoom(0.5, at);
  else if (event.key === "-") zoom(2, at);
  else if (event.key === "0") whole();
  else { if (event.key === "Escape") point(null); return false; }
  event.preventDefault();
  return true;
}

// A click on a time axis opens the state of the cluster at that moment.  A second click belongs to a double click, so the
// first one waits a little.
let pressing = null;
export const openMoment = t => { const [a, b] = shown(), digits = Math.min(3, Math.max(0, 4 - Math.ceil(Math.log10(b - a || 1)))); change({open: `moment-${Number(Math.max(0, Math.min(length(), t)).toFixed(digits))}`}); };
export const cancel = () => clearTimeout(pressing);
function afterClick(open) { cancel(); pressing = setTimeout(open, 260); }
export const press = t => afterClick(() => openMoment(t));

// Small steps that follow each other soon, as with the wheel or a key, are one step for the back button as well
let stepped = 0;
export function step() {
  const before = stepped;
  stepped = Date.now();
  return stepped - before > 600 ? "push" : "replace";
}

// Lets a plot follow the pointer.  scale() gives the time scale that is drawn now, and layer is the group for the marked range.
// clicked is called with the place {time, x, y} of a click that was no drag, and gives a function that opens what is there.
export function follow(svg, layer, scale, height, clicked = ({time}) => () => openMoment(time)) {
  // Nothing answers before the first drawing, which gives the scale
  const time = event => { const x = event.clientX - svg.getBoundingClientRect().left, [x0, x1] = scale().range(); return scale().invert(Math.max(x0, Math.min(x1, x))); };
  const mark = s("rect", {class: "range", y: 0, visibility: "hidden"});
  layer.append(mark);
  // up is where the button was released.  On a scaled display a click has its place without the part behind the point, and that can be
  // another thing than the one that the tooltip tells
  let from = null, x0 = 0, up = null, done = null;
  const drop = () => { from = null; mark.setAttribute("visibility", "hidden"); removeEventListener("keydown", stop, true); };
  const stop = event => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    drop();
    x0 = -Infinity;                     // what follows is no click
  };

  svg.addEventListener("pointermove", event => {
    // After a click the page can move below a pointer that rests, and what comes under it was not meant
    if (!scale() || done && Math.hypot(event.clientX - done.clientX, event.clientY - done.clientY) < 3) return;
    done = null;
    const t = time(event);
    if (from !== null) {
      const [l, r] = [scale()(Math.min(from, t)), scale()(Math.max(from, t))];
      for (const [k, v] of Object.entries({x: l, width: r - l, height: height(), visibility: "visible"})) mark.setAttribute(k, v);
    }
    if (from !== null || event.pointerType !== "touch") point({time: t, x: event.clientX, y: event.clientY, source: svg});
  });
  svg.addEventListener("pointerleave", () => { if (from === null) point(null); });
  svg.addEventListener("pointerdown", event => {
    if (!scale()) return;
    if (event.pointerType === "touch") point({time: time(event), x: event.clientX, y: event.clientY, source: svg});
    if (event.button) return;
    from = time(event);
    svg.setPointerCapture(event.pointerId);
    addEventListener("keydown", stop, true);
  });
  const end = event => {
    if (from === null) return;
    const [a, b] = [from, time(event)].sort((p, q) => p - q);
    drop();
    if (event.type === "pointercancel") point(null);              // the finger moves the page
    if (event.type !== "pointerup" || Math.abs(event.clientX - x0) <= 4) return;
    point(null);                        // what the tooltip tells belongs to the old window
    keep(svg);
    show(a, b);
  };
  svg.addEventListener("pointerup", event => { up = event; });
  svg.addEventListener("pointerup", end);
  svg.addEventListener("pointercancel", end);
  svg.addEventListener("pointerdown", event => { x0 = event.clientX; });
  svg.addEventListener("click", event => {
    if (!scale() || event.detail !== 1 || Math.abs(event.clientX - x0) > 4) return;
    const at = up ?? event, open = clicked({time: time(at), x: at.clientX, y: at.clientY});
    if (open) afterClick(() => { done = event; point(null); open(); });
  });
  // The keys have brought the tooltip, and nothing else would take it away.  A plot that was only drawn again has the focus back by then
  svg.addEventListener("blur", () => setTimeout(() => { if (pointsAt(svg)) point(null); }));
  svg.addEventListener("dblclick", () => { cancel(); keep(svg); whole(); });
  svg.addEventListener("wheel", event => {
    if (!event.ctrlKey && !event.metaKey) return;               // a plain wheel moves the page
    event.preventDefault();
    if (!scale()) return;
    rest();
    keep(svg);
    zoom(Math.exp(Math.max(-60, Math.min(60, event.deltaY)) * 0.004), time(event), step());
  }, {passive: false});
}
