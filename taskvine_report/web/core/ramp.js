// Steps of one colour for a picture with many cells.  The steps are mixed from the colours of style.json, so they follow the light, the
// dark and the printed look by themselves.

import {h} from "./dom.js";
import {ink} from "./style.js";

// A part of a colour on top of another one
export const shade = (name, part, ground = "card") => part >= 1 ? ink(name) : `color-mix(in oklab, ${ink(name)} ${Math.round(100 * part)}%, ${ink(ground)})`;

// What the colours of a picture mean, [{fill, label, line}], where line draws a frame around a colour that is hardly there
export const key = (title, steps) => h("p", {class: "key"}, h("span", {class: "quiet"}, title), steps.map(({fill, label, line}) => h("span", {}, h("i", {class: line ? "swatch framed" : "swatch", style: {"--ink": fill}}), label)));
