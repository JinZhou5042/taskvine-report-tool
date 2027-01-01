// The names of the lines with their numbers.  A click switches a line off and on, a double click shows only this line.

import {h} from "./dom.js";
import {change, state} from "./state.js";
import {ink} from "./style.js";
import {termsIn} from "./terms.js";

export const isHidden = name => state().hide.includes(name);

const fixed = line => line.mark === "words" || line.mark === "tick";        // these cannot be switched off

export function legend(lines, group) {
  const says = line => h("span", {}, line.label, line.text ? [" ", h("b", {}, line.text)] : null), names = lines.map(line => `${group}.${line.word ?? line.series}`);
  return h("ul", {class: "legend"}, lines.map((line, n) => {
    if (fixed(line)) return h("li", {class: "said"}, line.mark === "tick" ? h("i", {class: "swatch tick", style: {"--ink": ink(line.colour)}}) : null, says(line));
    const name = names[n], off = isHidden(name);
    return h("li", {}, h("button", {type: "button", "data-key": name, "aria-pressed": String(!off), title: [...termsIn(line.label).map(([, meaning]) => meaning), "Click to switch it off or on, double click to see only this one"].join("\n"), onclick: () => {
      const {hide} = state();
      change({hide: hide.includes(name) ? hide.filter(x => x !== name) : [...hide, name]}, "replace");
    }, ondblclick: () => {
      const others = names.filter((x, k) => x !== name && !fixed(lines[k])), rest = state().hide.filter(x => !names.includes(x));
      const alone = others.every(isHidden) && !isHidden(name);
      change({hide: alone ? rest : [...rest, ...others]}, "replace");
    }}, h("i", {class: `swatch ${line.dash ? "dash" : line.hatched ? "hatched" : line.edged ? "edged" : line.mark}`, style: {"--ink": ink(line.colour)}}), says(line)));
  }));
}
