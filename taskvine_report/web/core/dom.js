// Elements made from plain values.  Strings always become text, so nothing from a log can turn into HTML.

const SVG = "http://www.w3.org/2000/svg";

function build(node, attributes, children) {
  for (const [name, value] of Object.entries(attributes || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "style") for (const [key, v] of Object.entries(value)) node.style.setProperty(key, v);
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat(9).filter(c => c !== null && c !== undefined && c !== false));
  return node;
}

// Like replaceChildren, but leaves out what is not there, and the focus stays.  It goes to the new element with the same data-key, and
// without one to the first of the same kind
export function put(node, ...children) {
  const old = document.activeElement, back = old && node.contains(old) ? old : null;
  node.replaceChildren();
  build(node, null, children);
  if (back) (keyed(node, back.dataset.key) ?? [...node.querySelectorAll(`${back.localName}[data-key]:not(:disabled)`)][0])?.focus({preventScroll: true});
  return node;
}
const keyed = (node, key) => key === undefined ? null : [...node.querySelectorAll("[data-key]:not(:disabled)")].find(e => e.dataset.key === key);

// Gives a function that takes the focus back to where it is now, also when that part of its card was drawn again
export function focusBack() {
  const at = document.activeElement, {key} = at.dataset, card = at.closest(".card[id]")?.id;
  return () => (at.isConnected ? at : keyed(document.getElementById(card) ?? document.querySelector("main"), key) ?? document.querySelector("main")).focus({preventScroll: true});
}

export const h = (tag, attributes, ...children) => build(document.createElement(tag), attributes, children);
export const s = (tag, attributes, ...children) => build(document.createElementNS(SVG, tag), attributes, children);
