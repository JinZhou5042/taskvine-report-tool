// What a click does on every page beside what the thing under it does, and which keys go through things of one kind.

import {h} from "./dom.js";

// A double click on a link or a fact is one click, and its second half does not press what has come under the pointer meanwhile
const ONCE = "a, summary, .link, .filter li button", THING = "a, button, summary, select, input, label, abbr";
const same = (one, other) => one === other || !!one?.dataset.key && one.dataset.key === other?.dataset.key;
function onlyOnce() {
  let first = null, dropped = false;
  const stop = event => { event.preventDefault(); event.stopPropagation(); };
  addEventListener("click", event => {
    const on = event.target.closest?.(THING) ?? null;
    dropped = event.detail > 1 && (!same(on, first) || !!on?.matches(ONCE));
    if (dropped) stop(event); else first = on;
  }, true);
  addEventListener("dblclick", event => { if (dropped) stop(event); }, true);
}

// A press beside something that is open closes it, and the chart below does not take this click for its own.  Clicks that come from a key
// or from the page itself, as for a file that is ready, have no number and go through
const OPEN = ':popover-open, .popup > [aria-expanded="true"], .filter > [aria-expanded="true"]';
function onlyCloses() {
  let closes = false;
  addEventListener("pointerdown", event => { closes = !!event.target.closest?.("svg") && [...document.querySelectorAll(OPEN)].some(open => !open.parentElement.contains(event.target) || open.matches(":popover-open")); }, true);
  const stop = event => { if (closes && event.detail) { event.preventDefault(); event.stopPropagation(); } };
  addEventListener("click", stop, true);
}

// A row that begins with a link opens it from everywhere, and css/page.css lights up only such rows
function wholeRows() {
  addEventListener("click", event => {
    const row = event.target.closest?.("tbody tr"), link = row?.cells[0]?.querySelector("a");
    if (!link || event.defaultPrevented || event.target.closest(`${THING}, .under`) || String(getSelection())) return;
    link.dispatchEvent(new MouseEvent("click", {bubbles: true, cancelable: true, ctrlKey: event.ctrlKey, metaKey: event.metaKey, shiftKey: event.shiftKey}));
  });
}

// The meaning of a dotted word, below it.  The browser closes it with Escape and with a click beside it, and it closes when the word
// has moved away.  A scroll that keeps the word in its place, as when a card above gets its numbers, leaves it open
function meanings() {
  const box = h("div", {class: "meaning", popover: "auto", role: "status"});
  document.body.append(box);
  let of = null, at = 0;
  const tell = (event, word) => {
    event.preventDefault();                       // in the line of a fact the word does not open the fact
    event.stopPropagation();
    box.replaceChildren(h("b", {}, word.dataset.term), h("p", {}, word.title));
    box.showPopover();
    const {left, bottom, top} = word.getBoundingClientRect(), {width, height} = box.getBoundingClientRect();
    [of, at] = [word, top];
    box.style.left = `${Math.max(8, Math.min(left, document.documentElement.clientWidth - width - 8))}px`;
    box.style.top = `${bottom + 6 + height < innerHeight ? bottom + 6 : Math.max(8, top - 6 - height)}px`;
  };
  addEventListener("click", event => { const word = event.target.closest?.("abbr[data-term]"); if (word) tell(event, word); }, true);
  addEventListener("keydown", event => { if (["Enter", " "].includes(event.key) && event.target.matches?.("abbr[data-term]")) tell(event, event.target); }, true);
  addEventListener("scroll", () => { if (box.matches(":popover-open") && Math.abs(of.getBoundingClientRect().top - at) > 2) box.hidePopover(); }, {passive: true});
}

// Things of one kind beside each other are one stop for Tab, and the arrows go through them.  A group is a legend, the buttons of a choice,
// or a row of a table, where up and down go to the other rows
const GROUPS = ".legend, .choice, .scroll tbody tr:not(.under), .scroll thead tr", ENTRIES = ":is(a, button):not(:disabled)";
const entriesOf = group => [...group.querySelectorAll(ENTRIES)];
function oneStop() {
  const sort = group => { const all = entriesOf(group), now = all.find(e => e === document.activeElement) ?? all.find(e => e.getAttribute("aria-pressed") === "true" && group.matches(".choice")) ?? all[0]; for (const entry of all) entry.tabIndex = entry === now ? 0 : -1; };
  new MutationObserver(all => {
    const groups = new Set();
    for (const {target, addedNodes} of all) for (const node of [target, ...addedNodes]) if (node.nodeType === 1) { const mine = node.closest(GROUPS); if (mine) groups.add(mine); if (node !== target) for (const inside of node.querySelectorAll(GROUPS)) groups.add(inside); }
    groups.forEach(sort);
  }).observe(document.body, {childList: true, subtree: true, attributeFilter: ["aria-pressed"]});
  addEventListener("keydown", event => {
    const way = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -1, ArrowDown: 1}[event.key], group = way && !event.ctrlKey && !event.altKey && !event.metaKey && event.target.closest?.(GROUPS);
    if (!group || !event.target.matches(ENTRIES)) return;
    const all = entriesOf(group), n = all.indexOf(event.target), row = group.matches("tr") && /Up|Down/.test(event.key);
    let to = all[n + way];
    if (row) { const rows = [...group.closest("table").querySelectorAll("tr:not(.under)")].filter(r => entriesOf(r).length), next = rows[rows.indexOf(group) + way]; to = next && (entriesOf(next)[n] ?? entriesOf(next).at(-1)); }
    event.preventDefault();
    to?.focus();
  });
  addEventListener("focusin", event => { const group = event.target.closest?.(GROUPS); if (group && event.target.matches(ENTRIES)) sort(group); });
}

export function watchClicks() { onlyOnce(); onlyCloses(); wholeRows(); meanings(); oneStop(); }
