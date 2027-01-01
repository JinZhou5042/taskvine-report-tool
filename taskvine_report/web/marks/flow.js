// Where data goes between the manager, the workers and other places, with one band for each way.

import {s} from "../core/dom.js";
import {ink} from "../core/style.js";

const HIGH = 60, BOX = 96, LETTER = 7.4, BEND = 64;          // pixels, where LETTER is the width of a letter at most and BEND the room for the bow of a way back

// How wide the texts of a way are at most
const wideOf = way => !way ? 0 : LETTER * Math.max(way.text.length * 1.1, way.more.length, way.bad?.length ?? 0);

// Where the boxes stand.  With less room the texts of the way between workers stand below it, and then the boxes come as near to each other as
// they have to.  The other texts stand above and below the boxes, so they have room there, except those of the urls
function places(ways, width) {
  const between = Math.max(...[ways.down, ways.up, ways.url].map(wideOf), 90) + 24, beside = ways.loop ? BEND + wideOf(ways.loop) : 1, below = Boolean(ways.loop) && 2 * BOX + between + beside > width;
  const room = below ? BEND : beside, least = ways.url ? wideOf(ways.url) + 12 : 60, gap = below ? Math.max(least, Math.min(between, width - 2 * BOX - room - 1)) : between;
  // The texts below the way between workers begin lower when they would meet those of the way to the manager
  const meet = below && BOX + gap / 2 + wideOf(ways.up) / 2 > 2 * BOX + gap + room - wideOf(ways.loop);
  return {below, meet, right: BOX + gap + 1, full: 2 * BOX + gap + room + 1};
}

//   ways   {down, up, loop, url}, each {text, more, bad, value} or missing, for manager to workers, workers to manager, workers to workers, and urls to workers
export function flow({ways, width, label}) {
  const {below, meet, right, full} = places(ways, width), y0 = ways.down?.bad ? 50 : 34, y1 = ways.url ? y0 + HIGH + 56 : y0, high = ways.url ? y1 + HIGH - y0 : HIGH, middle = BOX + (right - BOX) / 2;
  const most = Math.max(...Object.values(ways).filter(Boolean).map(w => w.value), 1), thick = way => 2 + 14 * Math.sqrt(way.value / most), low = y0 + HIGH - 12, loop = y0 + high + (meet ? 54 : 20);
  const place = (x, y, title, tall = HIGH) => s("g", {transform: `translate(${x},${y})`}, s("rect", {class: "box", width: BOX, height: tall, rx: 6}), s("text", {class: "name-of", x: BOX / 2, y: tall / 2 + 4, "text-anchor": "middle"}, title));
  const texts = (way, x, y, anchor = "middle") => [s("text", {class: "over name-of", x, y, "text-anchor": anchor}, way.text), s("text", {class: "over", x, y: y + 15, "text-anchor": anchor}, way.more), way.bad ? s("text", {class: "over", x, y: y + 30, "text-anchor": anchor}, way.bad) : null];
  const tipOf = (x, y, to, tip) => s("path", {class: "tip-of", d: `M${x},${y}l${-to * tip},${-tip * 0.8}v${tip * 1.6}Z`, fill: ink("transfer")}), tipFor = wide => Math.max(9, wide * 0.9);
  // A band ends in a tip that shows where it goes
  const line = (way, ax, bx, y) => { const wide = thick(way), tip = tipFor(wide), to = bx > ax ? 1 : -1; return [s("path", {class: "band-of", d: `M${ax},${y}H${bx - to * tip}`, "stroke-width": wide}), tipOf(bx, y, to, tip)]; };
  const back = way => {
    const wide = thick(way), tip = tipFor(wide), x = right + BOX, a = y0 + high / 2 - 20, b = a + 40, far = x + 52;
    return [s("path", {class: "band-of", d: `M${x + 2},${a}C${far},${a - 6} ${far},${b + 6} ${x + tip + 2},${b}`, "stroke-width": wide}), tipOf(x + 2, b, -1, tip), below ? texts(way, full - 1, loop, "end") : texts(way, x + BEND - 4, a + 10, "start")];
  };
  const height = Math.max(y1 + HIGH + 26, ways.up ? low + 60 : 0, below ? loop + 36 : 0, 150);
  return s("svg", {width: full, height, class: "still", role: "img", "aria-label": label},
    ways.down ? line(ways.down, BOX + 2, right - 2, y0 + 14) : null, ways.up ? line(ways.up, right - 2, BOX + 2, low) : null, ways.url ? line(ways.url, BOX + 2, right - 2, y1 + HIGH / 2) : null, ways.loop ? back(ways.loop) : null,
    place(1, y0, "Manager"), ways.url ? place(1, y1, "URLs") : null, place(right, y0, "Workers", high),
    ways.down ? texts(ways.down, middle, 14) : null, ways.up ? texts(ways.up, middle, low + 24) : null, ways.url ? texts(ways.url, middle, y1 + HIGH / 2 + 24) : null);
}
