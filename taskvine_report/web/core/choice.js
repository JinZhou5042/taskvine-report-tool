// Buttons of which exactly one is chosen.

import {h} from "./dom.js";

export function choice(label, titles, now, pick) {
  const buttons = Object.entries(titles).map(([name, title]) => [name, h("button", {type: "button", "data-key": `${label} ${name}`, onclick: () => pick(name)}, title)]);
  const show = () => { for (const [name, button] of buttons) button.setAttribute("aria-pressed", String(name === now())); };
  show();
  return {node: h("div", {class: "choice", role: "group", "aria-label": label}, h("span", {class: "quiet"}, label), buttons.map(([, button]) => button)), show};
}
