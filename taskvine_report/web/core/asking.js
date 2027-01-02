// Gets the numbers of a card, again whenever the window or the filter changes.  The cards on the screen come first, then
// the ones near to it.  A card that is far from the screen waits until it comes near, so a long page is as fast as the part
// of it that is seen.

import {about, address, filtered, get} from "./api.js";
import {busy, whileLoading} from "./card.js";
import {listen, state} from "./state.js";
import {quietly} from "./print.js";
import {isHeld, isWhole, onRelease, shown} from "./window.js";

const NEAR = "250px", REST = 150;        // milliseconds without a movement after which also a drag gets new numbers
const behind = new Set();       // cards near the screen that wait for the ones on it
let first = 0;                  // cards on the screen that have no numbers yet

const seen = change => { document.documentElement.dataset.seen = first += change; };         // for tests and for measuring, like busy

function others() {
  if (first) return;
  const next = [...behind];
  behind.clear();
  next.forEach(load => load());
}

//   ask     {name: {metric, params, where, what, whole, all}}, where params and where can be functions that give them, what says in words what
//           the numbers are, for a note, and whole is true for numbers of the whole run, which do not follow the window.  all is true for
//           numbers that do not follow the filter, since others beside them cannot, and then the note is about all of them
//   again   names of the state after which the numbers have to be asked for again, beside the window and the filter
//   early   true for a card that is on the first screen for sure
export function asking({ask, run, frame, early = false, again = []}, done) {
  const times = Object.values(ask).every(a => a.whole) ? [] : ["from", "to"];
  let wait = null, stale = true, near = early, onScreen = early, resting = null;

  async function load() {
    wait?.abort();
    stale = false;
    behind.delete(load);
    const urgent = onScreen;
    if (urgent) seen(1);
    const controller = wait = new AbortController(), window = isWhole() ? null : shown();
    busy(1);
    const loaded = whileLoading(() => frame.loading("mark"), () => frame.loading("words"));
    try {
      const chosen = state().where, known = Object.keys(chosen).length ? await about() : null;
      const found = await Promise.all(Object.entries(ask).map(async ([key, {metric, params, where, what, whole, all}]) => {
        const own = typeof where === "function" ? where() : where;
        const {where: usable, left} = known ? filtered(all ? [] : known[metric].filters, chosen, own) : {where: own, left: []};
        const answer = await get(address(run, metric, {window: whole ? null : window, params: typeof params === "function" ? params() : params, where: usable}), controller.signal);
        return [key, {...answer, what: typeof what === "function" ? what() : what, left: [...left, ...answer.no_effect.filter(name => Object.hasOwn(chosen, name))]}];
      }));
      controller.signal.throwIfAborted();
      frame.fail(null);
      done(Object.fromEntries(found), String(window));
    } catch (error) {
      if (error.name === "AbortError") return;
      if (error.code === "changed") dispatchEvent(new CustomEvent("changed"));
      else frame.fail(error);
    } finally {
      loaded();
      if (wait === controller) { frame.loading(null); frame.node.style.minHeight = ""; }
      if (urgent) { seen(-1); others(); }
      busy(-1);
    }
  }

  // The others are asked after all cards have heard of the change
  const soon = () => { if (onScreen) load(); else { stale = true; behind.add(load); queueMicrotask(others); } };
  const screen = new IntersectionObserver(all => { onScreen = all.at(-1).isIntersecting; if (onScreen && behind.has(load)) load(); });
  const eye = new IntersectionObserver(all => {
    const {isIntersecting, boundingClientRect: {top, bottom}} = all.at(-1);
    near = isIntersecting;
    onScreen ||= near && top < innerHeight && bottom > 0;               // this one can be told first
    if (near && stale) soon(); else if (!near) behind.delete(load);
  }, {rootMargin: NEAR});
  screen.observe(frame.node);
  eye.observe(frame.node);
  const stop = listen((_, changed) => {
    if (![...times, "where", ...again].some(name => changed.has(name))) return;
    clearTimeout(resting);
    if (!near) { stale = true; wait?.abort(); }
    else if (isHeld()) { stale = true; resting = setTimeout(missing, REST); }
    else soon();
  });
  const missing = () => { clearTimeout(resting); if (near && stale) soon(); };
  const released = onRelease(missing);
  const leave = quietly(() => stale && !near && !isHeld() ? load() : null);
  if (early) load();
  return {load, near: () => near, stop: () => { stop(); released(); leave(); clearTimeout(resting); frame.loading(null); screen.disconnect(); eye.disconnect(); behind.delete(load); wait?.abort(); }};
}
