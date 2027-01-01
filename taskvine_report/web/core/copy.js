// Copies a text.  Gives whether the browser did it.

import {h} from "./dom.js";

export async function copy(text) {
  // A page that comes from another machine without https has no clipboard, and then the old way is left
  if (navigator.clipboard) return navigator.clipboard.writeText(text).then(() => true, () => false);
  const box = h("textarea", {class: "to-copy", "aria-hidden": "true"}), before = document.activeElement;
  box.value = text;
  document.body.append(box);
  box.select();
  const done = document.execCommand("copy");
  box.remove();
  before?.focus({preventScroll: true});
  return done;
}
