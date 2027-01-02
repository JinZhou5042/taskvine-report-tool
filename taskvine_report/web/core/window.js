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

// The end of a sentence about the time that is shown.  result is the answer that the sentence is about, when it does not follow all filters
export const here = result => `${isWhole() ? "in this run" : "in this time range"}${Object.keys(state().where).some(name => !result?.left?.includes(name)) ? " with this filter" : ""}`;
export const isWhole = () => { const [a, b] = shown(); return a <= 0 && b >= length(); };

// Shows from a to b.  A window has at least a millisecond, and a window over the whole run is no window.
export function show(a, b, how = "push", more = {}) {
  const end = length(), least = Math.min(end, 0.001);
  if (b - a < least) { const mid = (a + b) / 2; a = mid - least / 2; b = mid + least / 2; }
  if (a < 0) { b = Math.min(end, b - a); a = 0; }
  if (b > end) { a = Math.max(0, a - (b - end)); b = end; }
  // As exact as the picture can show, so that addresses stay short
  const digits = Math.min(3, Math.max(0, 3 - Math.floor(Math.log10(b - a)))), round = t => Number(t.toFixed(digits));
  if (a <= 0 && b >= end) change({from: null, to: null, ...more}, how);
  else change({from: Math.max(0, round(a)), to: Math.min(end, Math.max(round(b), round(a) + least)), ...more}, how);
}

export const whole = how => change({from: null, to: null, lanes: null}, how);
export const zoom = (factor, at, how, more) => { const [a, b] = shown(); show(at - (at - a) * factor, at + (b - at) * factor, how, more); };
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
  const {from, to, lanes} = state(), same = () => state().from === from && state().to === to && String(state().lanes) === String(lanes);
  let begun = false;
  const end = () => { release(); if (begun && same()) history.back(); };
  return {
    show(a, b, more) { hold(); show(a, b, begun ? "replace" : "push", more); begun ||= !same(); },
    end,
    undo() { if (begun) change({from, to, lanes}, "replace"); end(); },
  };
}

// Twice the time around a moment, and the whole run with all of its rows as soon as it reaches that
export const further = (at, how) => { const [a, b] = shown(); if ((b - a) * 2 >= length()) whole(how); else zoom(2, at, how); };

function rest() { hold(); clearTimeout(resting); resting = setTimeout(release, 60); }

// The keys that all plots share.  at is the moment that stays in its place, and the answer says whether it was one of them.
export function keyed(event, at) {
  const to = {ArrowLeft: -1, ArrowRight: 1}[event.key];
  if (event.repeat) rest();
  if (to && event.shiftKey) move(to * 0.25);
  else if (event.key === "+" || event.key === "=") zoom(0.5, at);
  else if (event.key === "-") further(at);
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

// Moves the time, and the rows of a picture that has them, with the pointer.  The plots are drawn anew on the way, so the page listens and
// not the plot.  done hears at the end whether something has moved
function carry(event, scale, rows, done) {
  const {clientX: x0, clientY: y0, pointerId} = event, [a, b] = shown(), [l, r] = scale().range(), each = (b - a) / (r - l), way = movement(), lift = rows?.lift(), root = document.documentElement;
  let moved = false;
  const go = now => {
    if (now.pointerId !== pointerId || !moved && Math.hypot(now.clientX - x0, now.clientY - y0) <= STILL) return;
    if (!moved) { moved = true; point(null); root.classList.add("carrying"); }
    const d = (x0 - now.clientX) * each;
    way.show(a + d, b + d, lift?.(y0 - now.clientY));
  };
  const finish = now => {
    if (now.type === "keydown" ? now.key !== "Escape" : now.pointerId !== pointerId) return;
    if (now.type === "keydown") { now.preventDefault(); now.stopPropagation(); }
    for (const [type, fn] of heard) removeEventListener(type, fn, true);
    root.classList.remove("carrying");
    if (now.type === "pointerup") way.end(); else way.undo();
    done(moved || now.type !== "pointerup");
  };
  const heard = [["pointermove", go], ["pointerup", finish], ["pointercancel", finish], ["keydown", finish]];
  for (const [type, fn] of heard) addEventListener(type, fn, true);
  return () => finish({type: "pointerup", pointerId});
}

// Two fingers enlarge what is between them, and what they hold stays under them.  As with carry the page listens, since the plot is drawn
// anew on the way.  places has where each finger is
function pinch(places, svg, scale, rows) {
  const way = movement(), box = svg.getBoundingClientRect(), [l, r] = scale().range(), part = x => (x - l) / (r - l);
  const hands = () => { const [p, q] = [...places.values()]; return {wide: Math.max(20, Math.hypot(p.x - q.x, p.y - q.y)), x: (p.x + q.x) / 2 - box.left, y: (p.y + q.y) / 2 - box.top}; };
  let last = hands();
  point(null);
  const go = event => {
    if (!places.has(event.pointerId)) return;
    places.set(event.pointerId, {x: event.clientX, y: event.clientY});
    const now = hands(), [a, b] = shown(), factor = last.wide / now.wide, at = a + part(last.x) * (b - a), from = at - part(now.x) * (b - a) * factor;
    way.show(from, from + (b - a) * factor, rows?.zoom(factor, now.y));
    last = now;
  };
  const finish = event => {
    if (!places.delete(event.pointerId)) return;
    for (const [type, fn] of heard) removeEventListener(type, fn, true);
    way.end();
  };
  const heard = [["pointermove", go], ["pointerup", finish], ["pointercancel", finish]];
  for (const [type, fn] of heard) addEventListener(type, fn, true);
}

for (const type of ["pointerup", "pointercancel"]) globalThis.addEventListener?.(type, event => fingers.delete(event.pointerId));

// Lets a plot follow the pointer.  scale() gives the time scale that is drawn now, and layer is the group for the marked range.
// A drag moves what is shown, and with Shift it chooses a range.  A double click and two fingers enlarge.
// clicked is called with the place {time, x, y} of a click that was no drag, and gives a function that opens what is there.
// rows is for a picture whose rows can be enlarged too.  lift() begins a drag and gives a function from pixels to a change of the state,
// zoom(factor, y) gives such a change, and both give nothing when nothing changes.
// The fingers on a plot and the drag of the first one belong to the page, since the plot under them is drawn anew on the way
const fingers = new Map();
let letGo = null;
export const CLOSER = 0.5;            // the part that a double click leaves
const STILL = 4, NOTCH = 0.0075;         // pixels that are no movement yet, and how much a pixel of the wheel enlarges
export function follow(svg, layer, scale, height, clicked = ({time}) => () => openMoment(time), rows = null) {
  // Nothing answers before the first drawing, which gives the scale
  const time = event => { const x = event.clientX - svg.getBoundingClientRect().left, [x0, x1] = scale().range(); return scale().invert(Math.max(x0, Math.min(x1, x))); };
  const mark = s("rect", {class: "range", y: 0, visibility: "hidden"});
  layer.append(mark);
  // up is where the button was released.  On a scaled display a click has its place without the part behind the point, and that can be
  // another thing than the one that the tooltip tells
  let from = null, x0 = 0, up = null, done = null, carried = false, dragged = false;
  const drop = () => { from = null; mark.setAttribute("visibility", "hidden"); removeEventListener("keydown", stop, true); };
  const stop = event => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    drop();
    dragged = true;                     // what follows is no click
  };


  svg.addEventListener("touchstart", event => { if (event.touches.length > 1 && event.cancelable) event.preventDefault(); }, {passive: false});         // else the browser takes them to move the page

  svg.addEventListener("pointermove", event => {
    if (fingers.size > 1) return;
    if (fingers.has(event.pointerId)) fingers.set(event.pointerId, {x: event.clientX, y: event.clientY});
    // After a click the page can move below a pointer that rests, and what comes under it was not meant
    if (!scale() || done && Math.hypot(event.clientX - done.clientX, event.clientY - done.clientY) < 3) return;
    done = null;
    if (carried && Math.hypot(event.clientX - carried.x, event.clientY - carried.y) > STILL) return;
    const t = time(event);
    if (from !== null) {
      const [l, r] = [scale()(Math.min(from, t)), scale()(Math.max(from, t))];
      for (const [k, v] of Object.entries({x: l, width: r - l, height: height(), visibility: "visible"})) mark.setAttribute(k, v);
    }
    if (from !== null || event.pointerType !== "touch") point({time: t, x: event.clientX, y: event.clientY, source: svg});
  });
  svg.addEventListener("pointerleave", () => { if (from === null) point(null); });
  svg.addEventListener("pointerdown", event => {
    dragged = false;
    svg.classList.add("by-mouse");
    if (!scale()) return;
    if (event.pointerType === "touch") {
      if (event.isPrimary) fingers.clear();
      if (fingers.size > 1) return;
      fingers.set(event.pointerId, {x: event.clientX, y: event.clientY});
      if (fingers.size === 2) {
        cancel();
        letGo?.();
        keep(svg);
        dragged = true;
        pinch(fingers, svg, scale, rows);
        return;
      }
      point({time: time(event), x: event.clientX, y: event.clientY, source: svg});
    }
    if (event.button || carried) return;
    x0 = event.clientX;
    svg.setPointerCapture(event.pointerId);
    if (!event.shiftKey) {
      carried = {x: event.clientX, y: event.clientY};
      keep(svg);
      letGo = carry(event, scale, rows, moved => { carried = false; dragged = moved; letGo = null; });
      return;
    }
    from = time(event);
    addEventListener("keydown", stop, true);
  });
  const end = event => {
    if (from === null) return;
    const [a, b] = [from, time(event)].sort((p, q) => p - q);
    drop();
    if (event.type === "pointercancel") point(null);              // the finger moves the page
    if (event.type !== "pointerup" || Math.abs(event.clientX - x0) <= STILL) return;
    dragged = true;
    point(null);                        // what the tooltip tells belongs to the old window
    keep(svg);
    show(a, b);
  };
  svg.addEventListener("pointerup", event => { up = event; });
  svg.addEventListener("pointerup", end);
  svg.addEventListener("pointercancel", end);
  svg.addEventListener("click", event => {
    if (!scale() || event.detail !== 1 || dragged) return;
    const at = up ?? event, open = clicked({time: time(at), x: at.clientX, y: at.clientY});
    if (open) afterClick(() => { done = event; point(null); open(); });
  });
  // The keys have brought the tooltip, and nothing else would take it away.  A plot that was only drawn again has the focus back by then
  svg.addEventListener("blur", () => setTimeout(() => { if (pointsAt(svg)) point(null); }));
  svg.addEventListener("dblclick", event => {
    cancel();
    if (!scale()) return;
    const box = svg.getBoundingClientRect(), y = event.clientY - box.top, more = rows && y <= height() ? rows.zoom(CLOSER, y) : undefined;
    keep(svg);
    if (rows && event.clientX - box.left < scale().range()[0]) show(...shown(), "push", more); else zoom(CLOSER, time(event), "push", more);
  });
  // The browser shows the focus as soon as a key is down, also when it is only held for the wheel or a drag
  svg.addEventListener("keydown", event => { if (!["Control", "Meta", "Shift", "Alt"].includes(event.key)) svg.classList.remove("by-mouse"); });
  // With Ctrl the wheel enlarges around the pointer, and the numbers beside and below a picture with rows only what they count.  Without it
  // the wheel moves enlarged rows, sideways it moves the time, and else the page
  svg.addEventListener("wheel", event => {
    if (!scale()) return;
    const {ctrlKey, metaKey, deltaX, deltaY} = event, box = svg.getBoundingClientRect(), [l, r] = scale().range(), [a, b] = shown();
    const go = change => { event.preventDefault(); rest(); keep(svg); change(step()); };
    if (ctrlKey || metaKey) {
      const factor = Math.exp(Math.max(-60, Math.min(60, deltaY)) * NOTCH), y = event.clientY - box.top, beside = rows && event.clientX - box.left < l;
      const more = rows && y <= height() ? rows.zoom(factor, y) : undefined;
      go(how => beside ? show(a, b, how, more) : zoom(factor, time(event), how, more));
    } else if (Math.abs(deltaX) > Math.abs(deltaY)) {
      if (!isWhole()) go(how => show(a + deltaX * (b - a) / (r - l), b + deltaX * (b - a) / (r - l), how));
    } else {
      const more = rows?.lift()?.(deltaY);
      if (more) go(how => show(a, b, how, more));
    }
  }, {passive: false});
}
