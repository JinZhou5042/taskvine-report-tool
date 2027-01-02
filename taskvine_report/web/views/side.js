// What stands beside the page, which is one task, one attempt, one worker, one machine, one file, or the cluster at one moment.  The page makes room for
// it when there is some, else it lies over the page.

import {busy, whileLoading} from "../core/card.js";
import {focusBack, h, put} from "../core/dom.js";
import {opened} from "../core/open.js";
import {stay, withKeys} from "../core/place.js";
import {fail} from "../core/trouble.js";
import {attempt} from "./attempt.js";
import {file, machineOf, task, worker} from "./details.js";
import {moment} from "./moment.js";
import {change, listen} from "../core/state.js";

// kind -> a function of the run, the number and a signal that ends when it closes, which promises {title, node}
export const VIEWS = {moment, task, attempt, worker, machine: machineOf, file};

export function side(run) {
  const title = h("h2", {id: "side-title", tabindex: -1}), body = h("div", {class: "side-body"}), wrong = h("div", {class: "wrong", hidden: true});
  const close = h("button", {type: "button", onclick: () => change({open: null})}, "Close");
  const node = h("aside", {class: "side", "aria-labelledby": title.id, hidden: true}, h("header", {}, title, close), wrong, body);
  let wait = null, width = 0, last = null, resting = null, leave = null;

  // Who opens it with the keyboard goes on in it, and comes back to the same place when it closes
  function turn(open) {
    if (open && withKeys() && node.hidden) leave = focusBack();
    const inside = node.contains(document.activeElement);
    stay();                                     // the page gets another width, and what was clicked stays where it is
    node.hidden = !open;
    document.body.classList.toggle("with-side", open);
    if (open && leave) title.focus({preventScroll: true});
    if (open) return;
    if (inside) leave?.();
    leave = last = null;
    fail(wrong, null);
    put(title);
    put(body);
  }

  async function show() {
    wait?.abort();
    const what = opened(), now = JSON.stringify(what);
    if (node.hidden === !!what) turn(!!what);
    if (!what) return;
    const mine = wait = new AbortController(), named = `${what.kind[0].toUpperCase()}${what.kind.slice(1)}`, other = now !== last;
    const loaded = whileLoading(() => node.classList.add("loading"), () => { if (other) { begin(named); put(body, h("p", {class: "quiet"}, "Loading what the log says about it")); } });
    busy(1);
    try {
      const made = await VIEWS[what.kind](run, what.number, mine.signal);
      if (mine.signal.aborted) return;
      fail(wrong, null);
      if (other) begin(made.title); else put(title, made.title);
      put(body, made.node);
      width = body.clientWidth;
      last = now;
    } catch (error) {
      if (error.name === "AbortError" || mine.signal.aborted) return;
      if (error.code === "changed") dispatchEvent(new CustomEvent("changed"));
      begin(named);
      put(body);
      fail(wrong, error, show);
    } finally {
      loaded();
      if (wait === mine) node.classList.remove("loading");
      busy(-1);
    }
  }

  // Something else is shown from its top.  The focus does not stay at a link that is gone
  function begin(text) {
    if (body.contains(document.activeElement) || title.contains(document.activeElement)) title.focus({preventScroll: true});
    put(title, text);
    node.scrollTop = 0;
  }

  // Its plots have the width of the panel, which changes with the window of the browser
  const size = new ResizeObserver(() => { clearTimeout(resting); if (last && body.clientWidth && body.clientWidth !== width) resting = setTimeout(show, 150); });
  size.observe(body);
  // Escape closes what lies on top first, and that has said so or is still open now
  const key = event => { if (event.key === "Escape" && !event.defaultPrevented && !node.hidden && !document.querySelector(":popover-open")) change({open: null}); };
  document.addEventListener("keydown", key);
  const stop = listen((_, changed) => { if (changed.has("open") || changed.has("clock") || opened()?.kind === "moment" && ["around", "from", "to", "where"].some(name => changed.has(name)) || opened()?.kind === "machine" && changed.has("where")) show(); });
  show();
  return {node, stop: () => { stop(); size.disconnect(); clearTimeout(resting); wait?.abort(); document.removeEventListener("keydown", key); document.body.classList.remove("with-side"); node.remove(); }};
}
