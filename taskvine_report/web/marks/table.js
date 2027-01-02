// Tables, and bars inside of tables.

import {printing} from "../core/print.js";
import {h, put} from "../core/dom.js";
import {tellApart, wholeNames} from "../core/names.js";
import {pick, state} from "../core/state.js";
import {ink} from "../core/style.js";
import {count} from "../core/format.js";

const FEW = 14, CHUNK = 60, PAPER = 600;  // rows without a limit of the height, rows that are made at once, and the most of a print

const isBar = cell => Boolean(cell?.classList?.contains("inbar"));
// Only a number with its unit, such as 163 GiB, and not a number in a sentence
const isNumber = text => /^[\d.,]+ ?[^\s\d]*$/.test(text);

// The rows in the order of a column, where "-name" is the largest first and what is not known comes last
function sorted(rows, columns, by) {
  const down = by.startsWith("-"), column = columns.find(c => c.by === by.replace("-", ""));
  if (!column) return rows;
  const value = r => r[column.by], way = down ? -1 : 1;
  return rows.toSorted((p, q) => { const [a, b] = [value(p), value(q)]; return a == null ? b == null ? 0 : 1 : b == null ? -1 : way * (typeof a === "string" ? a.localeCompare(b) : a - b); });
}

//   columns  [{name, cell, left, by}], where cell(row) gives a text or an element, left is for words, and by names the value of a row that the
//            head of the column sorts by
//            about explains a column at the pointer, and colour is the meaning of its part in the bars
//   sort     the name of the order in the address, so that a link keeps it, and first the order at the beginning, as "-failed"
//   narrow   with less room between the columns, for a panel
//   group    the name that stands above the rows that have it in common, for a table without an order of its own
//   whole    without a limit of its height, which a short table never has
// A column of bars is two columns of the table, one with the bars and one with what stands behind them.  So all bars have the same length
// and all texts begin or end at the same place.  More rows are made as soon as somebody comes near to the last one
export function grid({title, columns, rows, nothing = "nothing in this time range", whole, narrow, sort, first = "", group}) {
  const heading = title ? h("h3", {}, title) : null;
  if (!rows.length) return h("div", {class: "grid-of"}, heading, h("p", {class: "quiet"}, nothing));
  const made = list => list.map(row => columns.map(c => c.cell(row)));
  let by = sort && state().pick[sort] || first, order = sorted(rows, columns, by), done = 0;
  const begin = made(order.slice(0, CHUNK)), looks = columns.map((c, n) => {
    const all = begin.map(cells => cells[n]).filter(cell => cell !== ""), bars = all.filter(isBar), side = [c.left ? "text" : "", c.long ? "long" : ""].join(" ").trim() || null;
    // Numbers stand at the right, unless the column has other texts too
    const numbers = all.length === bars.length && bars.every(cell => isNumber(cell.textContent));
    return {bars: bars.length > 0, side, behind: numbers ? null : c.long ? "text long" : "text"};
  });
  const cells = (cell, {bars, side, behind}) => {
    if (!isBar(cell) || !bars) return h("td", {class: side, colspan: bars ? 2 : null}, cell);
    const [track, text] = cell.children;
    return [h("td", {class: "bar-of"}, track), h("td", {class: behind}, text)];
  };
  const head = h("tr", {}), body = h("tbody", {}), table = h("table", {class: narrow ? "narrow" : null}, h("thead", {}, head), body);
  const box = h("div", {class: whole || rows.length <= FEW ? "scroll whole" : "scroll", tabindex: 0, role: "region", "aria-label": title || "Table"}, table);
  function heads() {
    put(head, columns.map((c, n) => {
      const {bars, side} = looks[n], on = c.by && by.replace("-", "") === c.by, down = by.startsWith("-"), words = typeof rows[0][c.by] === "string";
      return h("th", {scope: "col", colspan: bars ? 2 : null, class: bars ? "text wide" : side, title: c.about, "aria-sort": on ? down ? "descending" : "ascending" : null}, c.colour ? [h("i", {class: "swatch", style: {"--ink": ink(c.colour)}}), " "] : null, !c.by || rows.length < 2 ? c.name : h("button", {type: "button", class: "sort", "data-key": `sort ${c.by}`, onclick: () => {
        by = on ? `${down ? "" : "-"}${c.by}` : words ? c.by : `-${c.by}`;
        order = sorted(rows, columns, by);
        if (sort) pick(sort, by);
        put(body);
        done = 0;
        heads();
        more();
        box.scrollTop = 0;
        head.querySelector("[aria-sort]")?.scrollIntoView({block: "nearest", inline: "nearest"});
      }}, c.name, h("span", {"aria-hidden": "true"}, on ? down ? " ↓" : " ↑" : "")));
    }));
  }
  function more(ready = made(order.slice(done, done + CHUNK))) {
    body.append(...ready.flatMap((row, k) => {
      const at = done + k, name = group?.(order[at]), line = h("tr", {}, row.map((cell, n) => cells(cell, looks[n])));
      return name && (at === 0 || name !== group(order[at - 1])) ? [h("tr", {class: "group-of"}, h("th", {scope: "rowgroup", colspan: looks.reduce((sum, look) => sum + (look.bars ? 2 : 1), 0)}, name)), line] : [line];
    }));
    done += ready.length;
    tellApart(table);
  }
  heads();
  more(begin);
  box.addEventListener("scroll", () => { while (done < order.length && box.scrollHeight - box.clientHeight - box.scrollTop < 400) more(); }, {passive: true});
  wholeNames(box);
  const rest = h("p", {class: "quiet", hidden: true}), stop = printing(() => {
    if (!box.isConnected) { stop(); return; }
    const paper = document.documentElement.classList.contains("on-paper");
    while (paper && done < Math.min(order.length, PAPER)) more();
    rest.hidden = !paper || done >= order.length;
    rest.textContent = `${count(order.length - done)} more rows are on the page.`;
  });
  return h("div", {class: "grid-of"}, heading, box, rest);
}

// parts are [{value, colour, hatched}] beside each other, most is the value of a full bar, and text stands behind it
export const bar = (parts, most, text) => h("span", {class: "inbar"}, h("span", {class: "track"}, parts.filter(p => p.value > 0).map(({value, colour, hatched}) => h("i", {class: hatched ? "hatched" : null, style: {width: `${Math.max(1, 100 * value / most)}%`, "--ink": ink(colour)}}))), h("span", {class: "of"}, text));

// Bars below each other, [{label, value, colour, hatched, text, more}]
export function bars(rows, most = Math.max(...rows.map(r => r.value || 0), 1e-12)) {
  return h("table", {class: "bars-of"}, h("tbody", {}, rows.map(r => h("tr", {}, h("th", {scope: "row"}, r.label), h("td", {class: "wide"}, h("span", {class: "track"}, r.value > 0 ? h("i", {class: r.hatched ? "hatched" : null, style: {width: `${Math.max(0.5, 100 * r.value / most)}%`, "--ink": ink(r.colour)}}) : null)),
    h("td", {class: "number"}, h("b", {}, r.text)), h("td", {class: "number quiet"}, r.more ?? "")))));
}
