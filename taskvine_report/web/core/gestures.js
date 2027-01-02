// What the mouse, the fingers and the keys do on the pages, behind one small button.  gestures() gives the button and the list, and both can
// stand anywhere.  The browser closes the list with Escape and with a click beside it.

import {h} from "./dom.js";
import {WORDS} from "./terms.js";

const LISTS = {
  "On a chart over time": [["Drag", "moves what is shown, when it is enlarged"], ["Shift and drag", "chooses a time range, as a drag on the axis at the top does"], ["Click", "opens that moment, or the thing under the pointer"], ["Double click", "zooms in there, and Whole run above goes back"], ["Ctrl and wheel", "zooms in and out around the pointer"], ["Wheel sideways", "moves the time"]],
  "On Task Execution Details": [["Ctrl and wheel, or a double click", "enlarges the time and the rows"], ["The same over the numbers at the left", "enlarges only the rows"], ["The same over the times below", "enlarges only the time"], ["Wheel", "moves the rows, when they are enlarged"]],
  "With the fingers": [["Two fingers apart", "zoom in"], ["Tap", "opens what a click opens, and shows the meaning of a dotted word"], ["Drag sideways", "moves the time on a chart, and chooses a time range on the axis at the top"], ["Drag up or down", "moves the page"], ["Drag a handle", "moves this end of the range at the top"]],
  "With the keys, on a chart that has the focus": [["← →", "read the values along the time"], ["↑ ↓", "go from row to row in a picture with rows"], ["Enter", "opens what the pointer is at"], ["+ and -", "zoom in and out"], ["0", "goes back to the whole run"], ["Shift and ← →", "move the time range"], ["Shift and ↑ ↓", "move the rows, when they are enlarged"]],
  "Names of colours and lines": [["Click", "shows only this line, and again all of them"], ["Ctrl and click", "switches a line off and on"]],
  "Everywhere": [["/", "goes to the search in Log Records"], ["← → ↑ ↓", "go through a row of buttons, the names of a chart and the rows of a table"], ["Escape", "stops a drag, and closes a list or the panel at the side"], ["Ctrl and click", "opens a link in a new tab"]],
};

export function gestures() {
  const list = h("div", {class: "gestures", id: "gestures", popover: "auto", "aria-label": "Words, mouse, fingers and keys"}, h("h3", {}, "Words of these pages"), h("dl", {class: "words"}, WORDS.map(([word, meaning]) => h("div", {}, h("dt", {}, word), h("dd", {}, meaning)))), Object.entries(LISTS).map(([title, all]) => [h("h3", {}, title), h("dl", {}, all.map(([what, does]) => h("div", {}, h("dt", {}, what), h("dd", {}, does))))]));
  return h("div", {class: "gestures-of"}, h("button", {type: "button", popovertarget: list.id, title: "Words, mouse, fingers and keys", "aria-label": "Words, mouse, fingers and keys", class: "info"}, "i"), list);
}
