// One small window for the whole page that follows the pointer.  It shows values and never takes the pointer.

import {h} from "./dom.js";
import {ink} from "./style.js";

let box = null;

// It stands beside the pointer, or below the height that under gives
export function show({title, colour, lines, groups, x, y, under}) {
  if (!box) document.body.append(box = h("div", {class: "tooltip", hidden: true, role: "status"}));
  const marked = groups.some(g => g.rows.some(r => r.colour));                  // then a row without a mark has its label below the marks
  box.replaceChildren(
    h("div", {class: "tooltip-title"}, colour ? h("i", {class: "swatch", style: {"--ink": ink(colour)}}) : null, title), ...(lines || []).map(line => h("div", {class: "quiet"}, line)),
    h("table", {}, groups.map(({label, rows}) => h("tbody", {}, label ? h("tr", {}, h("th", {colspan: 4}, label)) : null, rows.map(r => h("tr", {class: r.off ? "off" : null},
      r.colour ? h("td", {}, h("i", {class: `swatch ${r.mark || ""}`, style: {"--ink": ink(r.colour)}})) : null, h("td", {class: r.colour ? null : "quiet", colspan: marked && !r.colour ? 2 : null}, r.label), h("td", {class: "number"}, r.text), h("td", {class: "number quiet"}, r.more || "")))))));
  box.hidden = false;
  const {width, height} = box.getBoundingClientRect(), room = document.documentElement.clientWidth;
  // Beside the pointer, on the side with more room
  const left = x + 18 + width < room ? x + 18 : x - 18 - width;
  box.style.left = `${Math.max(4, Math.min(left, room - width - 4))}px`;
  box.style.top = `${Math.max(4, Math.min(under ?? y - height / 2, innerHeight - height - 4))}px`;
}

export const hide = () => { if (box) box.hidden = true; };
