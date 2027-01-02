// The chosen part of the axis at the top, a frame with two handles.  It is moved with the mouse, a finger and the keys.

import {s} from "./dom.js";
import {clock, moment} from "./format.js";
import {point} from "./pointer.js";
import {state} from "./state.js";
import {cancel, CLOSER, hold, isWhole, keyed, length, movement, press, release, show, shown, step, whole, zoom} from "./window.js";

const KNOB = 5, REACH = 24, NEAR = 3, FINEST = 2000;          // pixels from the middle of a handle to the end of its knob, that take hold of a handle, pixels that are no movement yet, and the steps of a handle over the whole run
const set = (node, values) => { for (const [k, v] of Object.entries(values)) node.setAttribute(k, v); };

// svg is the axis, scale() its time scale or null, and run what the server says of the run
export function grips(svg, scale, height, run) {
  const shade = () => s("rect", {class: "shade", y: 0, height}), before = shade(), after = shade(), frame = s("rect", {class: "frame", y: 0.75, height: height - 1.5});
  const left = grip("left", "Start of the time range"), right = grip("right", "End of the time range");
  let going = null;                           // the movement with the pointer, {id, kind, first, from, moved, way}

  function grip(side, label) {
    const touch = s("rect", {class: "touch", width: REACH, height}), node = s("g", {class: "grip", tabindex: 0, role: "slider", "aria-label": label, "aria-valuemin": 0, "aria-valuemax": length(), onkeydown: event => keys(event, side), onkeyup: release, onblur: release},
      touch, s("rect", {class: "knob", x: -4, y: height / 2 - 10, width: 8, height: 20, rx: 3}), [-1.5, 1.5].map(x => s("line", {x1: x, x2: x, y1: height / 2 - 4, y2: height / 2 + 4})));
    return {node, touch};
  }

  function place() {
    const x = scale();
    if (!x) return;
    const [a, b] = shown(), [x0, x1] = x.range(), l = x(a), r = Math.max(x(b), l + 2), name = t => state().clock ? clock(run, t) : moment(t, Math.min(1, (b - a) / 1000));
    set(before, {x: x0, width: Math.max(0, l - x0)});
    set(after, {x: r, width: Math.max(0, x1 - r)});
    set(frame, {x: l, width: r - l});
    // A narrow frame keeps a part between its handles that moves it, so they reach more to the outside, as far as there is room
    const inside = Math.min(REACH / 2, (r - l) / 3), room = Number(svg.getAttribute("width")) - r;
    set(left.touch, {x: inside - REACH});
    set(right.touch, {x: -Math.max(inside, REACH - room)});
    set(left.node, {transform: `translate(${l},0)`, "aria-valuenow": a, "aria-valuetext": name(a)});
    set(right.node, {transform: `translate(${r},0)`, "aria-valuenow": b, "aria-valuetext": name(b)});
    svg.classList.toggle("all", isWhole());
  }

  // A handle stays this far from the other one
  const least = () => { const [a, b] = shown(); return Math.min(length() / FINEST, b - a); };

  // ------------------------------------------------------------------------------------------------------- pointer

  const time = event => { const x = scale(), [x0, x1] = x.range(); return x.invert(Math.max(x0, Math.min(x1, event.clientX - svg.getBoundingClientRect().left))); };
  const kindOf = (target, t) => { const [a, b] = shown(); return left.node.contains(target) ? "left" : right.node.contains(target) ? "right" : !isWhole() && t >= a && t <= b ? "move" : "new"; };

  function begin(event) {
    if (event.button || going || !scale()) return;
    const first = time(event);
    going = {id: event.pointerId, kind: kindOf(event.target, first), first, from: shown(), x: event.clientX, moved: false, way: movement()};
    svg.setPointerCapture(event.pointerId);
    addEventListener("keydown", escape, true);
    if (event.pointerType === "touch") hover(event);
  }

  function drag(event) {
    if (!going) { hover(event); return; }
    if (event.pointerId !== going.id || !going.moved && Math.abs(event.clientX - going.x) < NEAR) return;
    if (!going.moved) point(null);
    going.moved = true;
    const t = time(event), {kind, first, from: [a, b], way} = going;
    if (kind === "move") { way.show(a + t - first, b + t - first); return; }
    // A handle that is moved over the other one changes places with it
    const other = kind === "left" ? b : kind === "right" ? a : first, far = Math.max(Math.abs(t - other), length() / FINEST), to = t < other || t === other && kind === "left" ? other - far : other + far;
    way.show(Math.min(to, other), Math.max(to, other));
  }

  function finish(event) {
    if (!going || event.pointerId !== going.id) return;
    const {moved, way, kind, first} = going;
    stop();
    // A handle covers the marks beside it, so only its knob takes a click for itself, and a finger has nothing finer than the handle
    const x = scale(), [a, b] = shown(), beside = event.pointerType === "touch" || Math.abs(x(first) - x(kind === "left" ? a : b)) > KNOB;
    if (!moved && event.type === "pointerup" && (["new", "move"].includes(kind) || beside)) press(first);
    if (event.type === "pointerup") way.end(); else way.undo();
  }
  function escape(event) {
    if (event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    const {way} = going;
    stop();
    way.undo();
  }
  function stop() { going = null; removeEventListener("keydown", escape, true); }
  const hover = event => { if (scale()) point({time: time(event), x: event.clientX, y: event.clientY, source: svg}); };

  svg.addEventListener("pointerdown", begin);
  svg.addEventListener("pointermove", drag);
  svg.addEventListener("pointerup", finish);
  svg.addEventListener("pointercancel", finish);
  svg.addEventListener("pointerleave", () => { if (!going?.moved) point(null); });
  svg.addEventListener("dblclick", event => { cancel(); zoom(CLOSER, time(event)); });

  // ---------------------------------------------------------------------------------------------------------- keys

  function keys(event, side) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;           // these belong to the browser
    const [a, b] = shown(), now = side === "left" ? a : b, way = {ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1}[event.key], far = least();
    const to = way ? now + way * (b - a) * (event.shiftKey ? 0.1 : 0.01) : event.key === "Home" ? 0 : event.key === "End" ? length() : null;
    if (to === null) { keyed(event, (a + b) / 2); return; }
    event.preventDefault();
    if (event.repeat) hold();
    if (side === "left") show(Math.min(to, b - far), b, step()); else show(a, Math.max(to, a + far), step());
  }

  return {
    nodes: [before, after, frame], handles: [left.node, right.node], place,
    stop() { const way = going?.way; stop(); if (way) way.end(); release(); }};
}
