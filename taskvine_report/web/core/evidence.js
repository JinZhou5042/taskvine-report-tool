// Lines of the debug log as they stand there, with some lines around them.  Every number of the pages ends here.

import * as api from "./api.js";
import {copy} from "./copy.js";
import {h} from "./dom.js";
import {id} from "./format.js";
import {ofServer} from "./trouble.js";

const AROUND = 2, MORE = 20;

// places are [{label, line}], where a line that is not known is null and a line that is there twice is shown once
export function evidence(run, places, signal) {
  const by = new Map();
  for (const {label, line} of places) if (line != null) by.set(line, [...(by.get(line) || []), label]);
  return h("div", {class: "evidence"}, [...by].sort(([p], [q]) => p - q).map(([line, labels]) => around(run, line, labels.join(", "), signal)));
}

// A link that shows and hides lines of the log below the row or the entry that it stands in, or else below itself
// more gives a promise of further places, which are asked for when the lines are opened
export function inLog(run, places, signal, text, more) {
  const known = places.filter(p => p.line != null);
  if (!known.length) return h("span", {class: "quiet"}, "no line");
  const button = h("button", {type: "button", class: "link", "aria-expanded": "false", title: "Show it in the debug log", onclick: event => {
    event.stopPropagation();
    const row = button.closest("tr, li, .with-lines") ?? button, open = button.getAttribute("aria-expanded") === "true";
    button.setAttribute("aria-expanded", String(!open));
    if (open) { row.nextElementSibling?.remove(); return; }
    if (row.nextElementSibling?.classList.contains("under")) row.nextElementSibling.remove();
    for (const other of row.querySelectorAll("[aria-expanded=true]")) if (other !== button) other.setAttribute("aria-expanded", "false");
    const lines = h("div", {}, more ? null : evidence(run, known, signal));
    more?.().catch(error => { if (error.name !== "AbortError") lines.append(h("p", {class: "quiet"}, ofServer(error) ?? error.message)); return []; }).then(others => lines.append(evidence(run, [...known, ...others], signal)));
    row.after(row.tagName === "TR" ? h("tr", {class: "under"}, h("td", {colspan: row.cells.length}, lines)) : h(row.tagName === "LI" ? "li" : "div", {class: "under"}, lines));
  }}, text ?? (known.length > 1 ? "lines" : `line ${id(known[0].line)}`));
  return button;
}

const numbered = (first, lines, mine = null) => lines.map((text, n) => h("li", {class: first + n === mine ? "this" : null}, h("span", {class: "line-number"}, id(first + n)), h("code", {}, text)));

// A button that shows the lines of the log from one to another, some at a time
export function inLogFrom(run, first, last, signal, text) {
  const list = h("ol", {class: "lines"}), button = h("button", {type: "button", class: "link", title: "Show them in the debug log", onclick: () => more()}, text);
  let next = first;
  async function more() {
    button.disabled = true;
    try {
      const {lines} = await api.lines(run, next, Math.min(last, next + MORE - 1), signal);
      list.append(...numbered(next, lines));
      next += lines.length;
      if (next > last || !lines.length) button.remove();
      button.textContent = "Show more lines";
    } catch (error) {
      if (error.name !== "AbortError") list.replaceChildren(h("li", {class: "quiet"}, ofServer(error) ?? error.message));
    }
    button.disabled = false;
  }
  return h("div", {class: "evidence"}, list, button);
}

function around(run, line, label, signal) {
  const list = h("ol", {class: "lines"}), more = h("button", {type: "button", class: "link", onclick: () => show(MORE)}, "Show more lines around it");
  const copied = h("button", {type: "button", class: "link", onclick: async () => { copied.textContent = await copy([...list.querySelectorAll("code")].map(code => code.textContent).join("\n")) ? "Copied" : "The browser does not allow it"; }}, "Copy these lines");
  const node = h("div", {}, h("p", {}, h("b", {}, label), h("span", {class: "quiet"}, `, line ${id(line)} of the debug log`)), list, h("div", {class: "links-of"}, copied, more));
  async function show(rows) {
    try {
      const {first, lines} = await api.lines(run, Math.max(1, line - rows), line + rows, signal);
      list.replaceChildren(...numbered(first, lines, line));
      const mine = list.querySelector(".this");
      if (mine) list.scrollTop = mine.offsetTop - (list.clientHeight - mine.offsetHeight) / 2;
      copied.textContent = "Copy these lines";
      if (rows > AROUND) more.remove();
    } catch (error) {
      if (error.name !== "AbortError") list.replaceChildren(h("li", {class: "quiet"}, ofServer(error) ?? error.message));
    }
  }
  show(AROUND);
  return node;
}
