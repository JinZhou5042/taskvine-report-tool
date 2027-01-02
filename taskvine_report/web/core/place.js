// Keeps a part of the page where the reader looks at it, while the cards above it still get their numbers and change their height.

const REST = 60, CALM = 5, MOST = 8000;         // milliseconds between two looks, looks without work until it is over, and the longest time
let going = null;

// The height of what stays at the top, which is the whole header, or only the axis on a narrow page
const bar = () => { const top = [".top", ".strip-plot"].map(name => document.querySelector(name)).find(node => node && getComputedStyle(node).position === "sticky"); return top?.getBoundingClientRect().height ?? 0; };

// Words above the plot that the header would cut in half go behind it as a whole or come out as a whole, whichever is nearer
function uncut(off) {
  for (const words of document.querySelectorAll(".notes > .alert, main :is(.headline, .told):not([hidden])")) {
    const {top, bottom} = words.getBoundingClientRect(), behind = bar() - (top - off), below = bottom - off - bar();
    if (behind > 1 && below > 1) return off + (behind < below ? -behind : below);
  }
  return off;
}

// find gives the element, which can be a new one after a card was drawn again, and top is where its upper edge has to be
function hold(find, top, whole = off => off) {
  going?.();
  let calm = 0, timer = null;
  const until = performance.now() + MOST, events = ["wheel", "pointerdown", "keydown", "touchstart"];
  const stop = () => { clearTimeout(timer); for (const name of events) removeEventListener(name, stop, true); going = null; };
  const look = () => {
    const node = find(), off = node ? whole(node.getBoundingClientRect().top - top) : 0;
    if (Math.abs(off) > 1) scrollBy({top: off, behavior: "instant"});
    calm = document.documentElement.dataset.busy === "0" ? calm + 1 : 0;
    if (calm > CALM || performance.now() > until) stop(); else timer = setTimeout(look, REST);
  };
  look();
  if (timer !== null) { for (const name of events) addEventListener(name, stop, true); going = stop; }
}

// Goes as far down as before, which is as soon as the cards have their height again
export function toPlace(y) { if (y !== undefined) hold(() => document.documentElement, -y); }

// Goes to a card or a fact by its id, below what stays at the top, which can show its last line of pixels above it
export const toCard = id => hold(() => document.getElementById(id), bar() + 12);

// Where the reader has just clicked or is with the keyboard.  Rows are found again by their number in the card, since a card that gets
// another width draws them again
const PART = "tr, li, figure";
let pressed = null, keys = false;
export function watch() {
  addEventListener("pointerdown", event => { pressed = event.target; keys = false; }, true);
  addEventListener("keydown", () => { pressed = null; keys = true; }, true);
}

// Whether the last thing that the reader did was with the keyboard
export const withKeys = () => keys;

// A part of a card that is found again after the card was drawn again
function again(part, parts) {
  const card = part.closest(".card[id]"), n = card ? [...card.querySelectorAll(parts)].indexOf(part) : -1;
  return () => part.isConnected ? part : card && document.getElementById(card.id)?.querySelectorAll(parts)[n];
}

export function stay() {
  const at = pressed ?? document.activeElement, part = at?.closest?.(`main :is(${PART})`);
  if (!part?.closest(".card[id]")) return;
  const {top, bottom} = part.getBoundingClientRect();
  if (bottom < 0 || top > innerHeight) return;
  hold(again(part, PART), Math.max(top, Math.min(bar(), top + 1)), uncut);
}

// Keeps a plot where it is on the screen while another window makes the words above it longer or shorter.  Called before the
// window changes, since the plot is drawn anew at once
export function keep(plot) {
  const part = plot.closest("main figure") ?? plot;
  hold(again(part, "figure"), part.getBoundingClientRect().top);
}
