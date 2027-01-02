// The button Export of a card.  The server draws the figure that vine_report --export makes, for the window, the filter and the lines
// of the page.  A card has the button when there is a figure with its id, and nothing else has to be done for it.

import {get, Problem} from "./api.js";
import {busy} from "./card.js";
import {choice} from "./choice.js";
import {h} from "./dom.js";
import {stamp} from "./format.js";
import {state} from "./state.js";
import {isWhole, shown} from "./window.js";

const KINDS = {pdf: "PDF", svg: "SVG", png: "PNG", csv: "CSV"};
const WIDTHS = {one: "One column, 3.33 inches", two: "Both columns, 7 inches"};
const TITLES = {"": "No", 1: "Below the figure"};
// What the browser keeps, as long as it allows that
const stored = (where, name, value) => { try { if (value === undefined) return JSON.parse(where().getItem(name)); where().setItem(name, JSON.stringify(value)); } catch { /* then it is asked for again */ } return null; };
const choices = () => localStorage, files = () => sessionStorage;
let {width = "one", title = ""} = stored(choices, "export") ?? {};          // the last choices, for the next card and the next visit too
const keep = () => stored(choices, "export", {width, title});
// The files that a reload interrupted, as {key: {address: format}}.  The server goes on with them, so they only have to be fetched
const begun = () => stored(files, "files") ?? {};

// What the page shows now, as the question for the file
// one is the part of a card with several pictures, since a file has one of them
export function query({choices}, id, run, format, one = null, now = state(), window = isWhole() ? null : shown()) {
  const q = new URLSearchParams({v: run.version, format, width});
  if (title) q.set("title", title);
  if (window) { q.set("from", window[0]); q.set("to", window[1]); }
  if (Object.keys(now.where).length) q.set("where", JSON.stringify(now.where));
  // A choice that is not known is the first one, as on the page
  if (choices.length) q.set("choice", choices.map(({name, values}) => { const value = one ?? (name.includes(".") ? now.pick[name] : now[name]); return values.includes(value) ? value : values[0]; }).join(":"));
  for (const line of now.hide) if (line.startsWith(`${id}.`)) q.append("hide", line.slice(id.length + 1));
  return q;
}

// The file, as soon as it is drawn
async function bring(address, signal) {
  for (let pause = 250; ; pause = Math.min(1000, pause * 1.3)) {
    let answer;
    try {
      answer = await fetch(address, {signal});
    } catch (error) {
      if (error.name === "AbortError") throw error;
      throw new Problem(0, "gone", "The server does not answer.  Is vine_report still running?");
    }
    if (answer.status === 200) {
      const [, name] = /filename="([^"]+)"/.exec(answer.headers.get("Content-Disposition")) ?? [];
      return {name, notes: JSON.parse(answer.headers.get("X-Notes") || "[]"), content: await answer.blob()};
    }
    if (answer.status !== 202) {
      const found = await answer.json().catch(() => null);
      throw new Problem(answer.status, found?.error?.code, found?.error?.message || `The server answered with ${answer.status}`);
    }
    await new Promise(done => setTimeout(done, pause));
    signal.throwIfAborted();
  }
}

function save({name, content}) {
  const address = URL.createObjectURL(content), link = h("a", {href: address, download: name});
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(address), 60000);
}

// The files of each card that are being made or were made last.  They stay when the page shows something else in the meantime
const made = new Map();
function filesOf(key) {
  if (!made.has(key)) made.set(key, {files: h("div", {class: "files-of", role: "status"}), going: new Set()});
  return made.get(key);
}

// What the entry opens.  fill is called as it opens, and known promises whether there is a figure for this card
export function exporting(id, run, each = null) {
  const key = `${run?.id} ${id}`, {files: lines, going} = filesOf(key);          // going has the files that are being made, by their addresses
  const widths = choice("Width", WIDTHS, () => width, name => { width = name; keep(); widths.show(); });
  const titles = choice("Name of the run", TITLES, () => title, name => { title = name; keep(); titles.show(); });

  // A card that shows several pictures at once asks which of them the file has
  let one = each && Object.keys(each)[0], figure = null;
  const which = each && choice("Figure", each, () => one, name => { one = name; which.show(); });

  function remember(address, format) { const all = begun(), mine = {...all[key]}; if (format) mine[address] = format; else delete mine[address]; stored(files, "files", {...all, [key]: mine}); }

  // Each file has its own line, so one can be asked for while another is still being made
  async function make(format, address = `/api/v2/runs/${run.id}/figures/${id}?${query(figure, id, run, format, one)}`) {
    const asked = new URLSearchParams(address.split("?")[1]), size = asked.get("width") === "two" ? "both columns" : "one column", part = asked.has("from") ? `, ${stamp(Number(asked.get("from")))} to ${stamp(Number(asked.get("to")))}` : "", mine = new AbortController();
    if (going.has(address)) return;
    if (!going.size) lines.replaceChildren();
    going.add(address);
    const seconds = h("span", {class: "quiet"}), line = h("div", {}), tell = (...lines) => line.replaceChildren(...lines.map((text, n) => h("p", {class: n ? "quiet" : null}, text)));
    line.append(h("div", {class: "so-far"}, h("span", {}, format === "csv" ? `Writing the numbers${part}` : `Drawing the ${KINDS[format]}, ${size}${part}`), seconds, h("button", {type: "button", onclick: () => mine.abort()}, "Cancel")));
    lines.append(line);
    remember(address, format);
    const began = Date.now(), count = () => { seconds.textContent = `${Math.round((Date.now() - began) / 1000)} s so far`; }, clock = setInterval(count, 1000);
    count();
    busy(1);
    try {
      const file = await bring(address, mine.signal);
      save(file);
      tell(`${file.name} is saved.`, ...file.notes);
    } catch (error) {
      tell(error.name === "AbortError" ? `${KINDS[format] ?? "The csv file"} was stopped.` : error.message);
    } finally {
      clearInterval(clock);
      going.delete(address);
      remember(address, null);
      busy(-1);
    }
  }

  const panel = h("div", {class: "export", id: `${id}-export`}, which?.node, widths.node, titles.node,
    h("div", {class: "choice files", role: "group", "aria-label": "Format"}, h("span", {class: "quiet"}, "Save as"), Object.entries(KINDS).map(([format, name]) => h("button", {type: "button", onclick: () => make(format)}, name))),
    lines);
  const known = run ? get("/figures").then(all => { figure = all[id]; return !!figure; }, () => false) : Promise.resolve(false);
  known.then(there => { if (there) for (const [address, format] of Object.entries(begun()[key] ?? {})) make(format, address); });
  return {panel, known, fill: () => { widths.show(); titles.show(); }};
}
