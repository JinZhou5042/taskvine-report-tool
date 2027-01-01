// The button Export of a card.  The server draws the figure that vine_report --export makes, for the window, the filter and the lines
// of the page.  A card has the button when there is a figure with its id, and nothing else has to be done for it.

import {get, Problem} from "./api.js";
import {busy} from "./card.js";
import {choice} from "./choice.js";
import {h} from "./dom.js";
import {state} from "./state.js";
import {isWhole, shown} from "./window.js";

const KINDS = {pdf: "PDF", svg: "SVG", png: "PNG", csv: "CSV"};
const WIDTHS = {one: "One column, 3.33 inches", two: "Both columns, 7 inches"};
const TITLES = {"": "No", 1: "Below the figure"};
let width = "one", title = "";  // the last choices, for the next card too

// What the page shows now, as the question for the file
export function query({choices}, id, run, format, now = state(), window = isWhole() ? null : shown()) {
  const q = new URLSearchParams({v: run.version, format, width});
  if (title) q.set("title", title);
  if (window) { q.set("from", window[0]); q.set("to", window[1]); }
  if (Object.keys(now.where).length) q.set("where", JSON.stringify(now.where));
  // A choice that is not known is the first one, as on the page
  if (choices.length) q.set("choice", choices.map(({name, values}) => { const value = name.includes(".") ? now.pick[name] : now[name]; return values.includes(value) ? value : values[0]; }).join(":"));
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

// What the entry opens.  fill is called as it opens, and known promises whether there is a figure for this card
export function exporting(id, run) {
  const said = h("div", {role: "status"}), widths = choice("Width", WIDTHS, () => width, name => { width = name; widths.show(); });
  const titles = choice("Name of the run", TITLES, () => title, name => { title = name; titles.show(); });
  const seconds = h("span", {class: "quiet"}), stop = h("button", {type: "button", onclick: () => { going?.abort(); tell("It was stopped."); }}, "Cancel"), under = h("div", {class: "so-far", hidden: true}, seconds, stop);
  let figure = null, going = null;
  const tell = (...lines) => said.replaceChildren(...lines.map((line, n) => h("p", {class: n ? "quiet" : null}, line)));

  async function make(format) {
    going?.abort();
    const mine = going = new AbortController();
    tell(format === "csv" ? "Writing the numbers" : `Drawing the ${KINDS[format]}`);
    const began = Date.now(), count = () => { seconds.textContent = `${Math.round((Date.now() - began) / 1000)} s so far`; }, clock = setInterval(count, 1000);
    count();
    under.hidden = false;
    busy(1);
    try {
      const file = await bring(`/api/v2/runs/${run.id}/figures/${id}?${query(figure, id, run, format)}`, mine.signal);
      save(file);
      tell(`${file.name} is saved.`, ...file.notes);
    } catch (error) {
      if (error.name !== "AbortError") tell(error.message);
    } finally {
      clearInterval(clock);
      if (going === mine) under.hidden = true;
      busy(-1);
    }
  }

  const panel = h("div", {class: "export", id: `${id}-export`}, widths.node, titles.node,
    h("div", {class: "choice files", role: "group", "aria-label": "Format"}, h("span", {class: "quiet"}, "Save as"), Object.entries(KINDS).map(([format, name]) => h("button", {type: "button", onclick: () => make(format)}, name))),
    said, under);
  const known = run ? get("/figures").then(all => { figure = all[id]; return !!figure; }, () => false) : Promise.resolve(false);
  return {panel, known, fill: () => { widths.show(); titles.show(); }};
}
