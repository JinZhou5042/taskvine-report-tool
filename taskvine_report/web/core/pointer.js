// The moment under the pointer.  All charts of the page draw their line at the same moment.  It stays at its place on the screen while the
// chart below it is drawn anew for another window.

const listeners = new Set();
let at = null, asked = false;

export const pointsAt = svg => !!at && at.source === svg;
// The pointer stays over a plot that was drawn again with the scale x.  svg can be a new element, or null when the plot is gone
export const pointAgain = (svg, x) => point(svg ? {...at, source: svg, time: x.invert(at.x - svg.getBoundingClientRect().left)} : null);

export const onPointer = fn => { listeners.add(fn); return () => listeners.delete(fn); };

// where is {time, x, y, source}, or null when the pointer has left
export function point(where) {
  at = where;
  if (asked) return;
  asked = true;
  requestAnimationFrame(() => {
    asked = false;
    for (const fn of listeners) fn(at);
  });
}
