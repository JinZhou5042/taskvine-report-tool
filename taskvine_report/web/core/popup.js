// A button and what it opens, which lies over the page below it, so nothing moves.  Escape, the button and a click beside it close it.

import {h} from "./dom.js";

export function popup(text, panel, {fill = () => {}, ...attributes} = {}) {
  panel.hidden = true;
  const button = h("button", {type: "button", "aria-expanded": "false", "aria-controls": panel.id, onclick: () => turn(panel.hidden), ...attributes}, text);
  const node = h("div", {class: "popup"}, button, panel);
  const outside = event => { if (!node.contains(event.target)) turn(false); };
  const key = event => { if (event.key !== "Escape") return; event.preventDefault(); event.stopPropagation(); turn(false); button.focus({preventScroll: true}); };
  function turn(open) {
    if (panel.hidden === !open) return;
    panel.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
    for (const change of [open ? "addEventListener" : "removeEventListener"]) { document[change]("pointerdown", outside); document[change]("keydown", key, true); }
    if (open) fill();
  }
  return {node, button, close: () => turn(false)};
}
