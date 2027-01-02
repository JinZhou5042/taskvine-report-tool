// Colours and names from style.json, which the server and the export read too.  A chart asks for the meaning, never for a colour.

let style = null;

export async function load(base) {
  style = await (await fetch(`${base}/style.json`)).json();
}

// For SVG and HTML, follows the light or dark setting by itself.  on-success is the colour of words on success, and every other colour has one too
export const ink = name => `var(--${name})`;

const dark = () => matchMedia("(prefers-color-scheme: dark)");

// For a canvas, which has to be painted again when onTheme calls
export const paint = name => style.colour[name][dark().matches && !matchMedia("print").matches ? "dark" : "light"];
export function onTheme(fn) {
  const query = dark();
  query.addEventListener("change", fn);
  return () => query.removeEventListener("change", fn);
}

// The words and the colour name of a line, and whether its bars are hatched, which tells two kinds of one colour apart.  A word of the log that has no entry keeps its own word.
// Edged is for the paler steps of one colour, such as transfer-low, whose areas have a line in the full colour around them.
export function named(metric, series, fallback = "neutral") {
  const [label, colour, look] = style.names[metric]?.[series] || [series, fallback];
  return {label, colour, hatched: look === "hatched", edged: look === "edged"};
}

// The reasons of the end of a connection that belong to one way, lost, closed, stopped, planned or unknown
export const endsOf = way => style.ends[way];

// The words for some names of a metric, {name: words}, for buttons and lists
export const labels = (metric, names) => Object.fromEntries(names.map(name => [name, named(metric, name).label]));

