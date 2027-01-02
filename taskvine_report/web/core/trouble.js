// What could not be loaded.  When the server has an error or does not answer, one message at the top of the page says it for all parts of the
// page, with one button that asks for all of them again, which happens by itself when the server answers again.  Any other error stands at the part that it belongs to.

import {h, put} from "./dom.js";

const waiting = new Map();      // the element of a part -> {error, again}
let bar = null;                 // made when it is needed first, so that the module can be read without a page

// What a server that has an error did, or null when the error is about the question
export const ofServer = ({status}) => status === 0 ? "The report server does not answer" : status >= 500 ? `The report server had an error (${status})` : null;

// Calls fn once, as soon as the server answers again.  Gives the function that ends the waiting
const PAUSE = 3000;
export function whenBack(fn) {
  let timer = null;
  const stop = () => { clearTimeout(timer); timer = null; };
  const look = async () => {
    const there = await fetch("/api/v2/metrics").then(answer => answer.ok, () => false);
    if (timer === null) return;
    if (there) { stop(); fn(); } else timer = setTimeout(look, PAUSE);
  };
  timer = setTimeout(look, PAUSE);
  return stop;
}

let ending = null;              // ends the waiting for the server
const askAgain = () => { for (const {again} of [...waiting.values()]) again(); };

function show() {
  for (const part of waiting.keys()) if (!part.isConnected) waiting.delete(part);
  const [first] = waiting.values();
  bar ??= h("div", {class: "trouble", role: "alert", hidden: true});
  bar.hidden = !first;
  const silent = [...waiting.values()].some(({error}) => error.status === 0);
  if (!silent) { ending?.(); ending = null; } else ending ??= whenBack(() => { ending = null; askAgain(); });
  put(bar, first ? [h("p", {}, h("b", {}, `${ofServer(first.error)}.`), "  Some numbers could not be loaded.", first.error.code === "http" ? null : h("span", {class: "quiet"}, `  ${first.error.message}`)), h("button", {type: "button", "data-key": "again", onclick: askAgain}, "Try again")] : null);
}

// Writes an error into the element of a part, or takes it away with null.  again asks once more
export function fail(part, error, again) {
  const server = error && ofServer(error);
  if (server) waiting.set(part, {error, again}); else waiting.delete(part);
  part.hidden = !error;
  put(part, server ? h("p", {}, "This could not be loaded.") : error ? [h("p", {}, error.message), error.status === 404 ? null : h("button", {type: "button", onclick: again}, "Try again")] : null);
  show();
}

// The message, for the page to put it in its place.  Parts of a page that was left are forgotten when it is asked for
export function trouble() { show(); return bar; }
