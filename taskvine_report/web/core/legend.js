// The names of the lines with their numbers.  A click shows only this line, and again all of them.  With Ctrl it switches one line off and on.

import {h} from "./dom.js";
import {change, state} from "./state.js";
import {ink} from "./style.js";
import {termsIn} from "./terms.js";

export const isHidden = name => state().hide.includes(name);

const fixed = line => line.mark === "words" || line.mark === "tick";        // these cannot be switched off

// What a click on one of the names does, or on several that belong together.  names are all that they can be alone among
export function press(names, pressed, event) {
  const mine = [pressed].flat(), {hide} = state(), rest = hide.filter(x => !names.includes(x)), others = names.filter(x => !mine.includes(x)), without = hide.filter(x => !mine.includes(x));
  const less = mine.every(x => hide.includes(x)) ? without : [...without, ...mine];
  // With nothing left to see all of them come back
  if (event.ctrlKey || event.metaKey || event.shiftKey) change({hide: names.every(x => less.includes(x)) ? rest : less}, "replace");
  else change({hide: !mine.some(x => hide.includes(x)) && others.every(x => hide.includes(x)) ? rest : [...rest, ...others]}, "replace");
}

// among are the names of all lines of the picture, where this is only a part of them
export function legend(lines, group, among) {
  const says = line => h("span", {}, line.label, line.text ? [" ", h("b", {}, line.text)] : null), names = lines.map(line => `${group}.${line.word ?? line.series}`), usable = among ?? names.filter((_, n) => !fixed(lines[n]));
  return h("ul", {class: "legend"}, lines.map((line, n) => {
    if (fixed(line)) return h("li", {class: "said"}, line.mark === "tick" ? h("i", {class: "swatch tick", style: {"--ink": ink(line.colour)}}) : null, says(line));
    const name = names[n], off = isHidden(name);
    return h("li", {}, h("button", {type: "button", "data-key": name, "aria-pressed": String(!off), title: [...termsIn(line.label).map(([, meaning]) => meaning), "Click to see only this one, Ctrl and click to switch it off or on"].join("\n"), onclick: event => press(usable, name, event)}, h("i", {class: `swatch ${line.dash ? "dash" : line.hatched ? "hatched" : line.edged ? "edged" : line.mark}`, style: {"--ink": ink(line.colour)}}), says(line)));
  }));
}
