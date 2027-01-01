// A card without a time axis.  A page describes it with plain values, docs/pages.md says how.

import {asking} from "./asking.js";
import {card, notesOf} from "./card.js";
import {put} from "./dom.js";
import {printing} from "./print.js";
import {listen} from "./state.js";
import {grid} from "../marks/table.js";

export function dataCard(spec, run, early = false) {
  const room = () => frame.node.firstElementChild.clientWidth;          // the title is always there, also when the table hides the plot
  const frame = card({...spec, run, metrics: Object.values(spec.ask).map(a => a.metric), onTable: spec.table ? () => fill() : null, onAgain: () => asked.load()});
  let results = null, width = 0;
  const fill = () => { if (results) put(frame.table, spec.table(results).map(grid)); };
  function paint() {
    width = room();
    if (!results || width < 50) return;
    put(frame.plot, spec.draw(results, {run, width}));
    frame.node.classList.toggle("bare", !frame.plot.childElementCount);
    frame.tell(spec.tell?.(results));
    frame.note(notesOf(results), results);
    if (!frame.table.hidden) fill();
  }
  const asked = asking({ask: spec.ask, again: spec.again, run, frame, early}, found => { results = found; paint(); });
  const leave = printing(paint), again = listen((_, changed) => { if (changed.has("clock")) paint(); }), size = new ResizeObserver(() => { const now = room(); if (now && now !== width) paint(); });
  size.observe(frame.node);
  return {node: frame.node, stop: () => { asked.stop(); again(); leave(); size.disconnect(); }};
}
