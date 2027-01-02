// A page on paper.  Every card is drawn for the width of the paper before the print, and also the cards that nobody has scrolled to.

const WAIT = 200;        // milliseconds without any work before a card far below asks for its numbers
const paints = new Set(), rest = new Set();

// paint is called when the width has changed for the paper, and once more afterwards
export const printing = paint => { paints.add(paint); return () => paints.delete(paint); };

// Gives the page something to do when it rests.  ask gives a promise, or null when there is nothing to ask
export const quietly = ask => { rest.add(ask); return () => rest.delete(ask); };

// What cannot be drawn as narrow as the paper gets smaller as a whole, else the browser would make every page smaller.
// The timeline gets smaller together with its canvas, so that its bars stay on its axis
function fit(on) {
  const most = document.querySelector("main").clientWidth - 10;
  for (const wide of document.querySelectorAll("main svg, main .scroll > table")) {
    const whole = wide.closest(".layers") ?? wide;
    whole.style.zoom = "";
    const {width} = wide.getBoundingClientRect();
    if (on && width > most) whole.style.zoom = String(Math.floor(1000 * most / width) / 1000);
    if (!whole.getAttribute("style")) whole.removeAttribute("style");
  }
}

export function watchPrint(describe) {
  const page = document.documentElement, paper = on => { page.classList.toggle("on-paper", on); if (on) describe(); for (const paint of [...paints]) paint(); fit(on); };
  // The print of the menu of the browser waits for nothing.  Cards that have no numbers yet get them now, for the next print
  addEventListener("beforeprint", () => { paper(true); for (const ask of [...rest]) ask(); });
  addEventListener("afterprint", () => paper(false));
  // Who is faster than the cards below waits for them here
  addEventListener("keydown", async event => {
    if (!(event.ctrlKey || event.metaKey) || event.shiftKey || event.altKey || event.key.toLowerCase() !== "p") return;
    event.preventDefault();
    for (const ask of [...rest]) await ask();
    while (page.dataset.busy !== "0") await new Promise(done => setTimeout(done, 30));
    print();
  });
  // The print of the menu begins at once, so the numbers have to be there before.  One card after the other, and only while nothing else
  // is asked, so the first screen is never later and the server has one question at a time
  let since = Date.now(), going = false;
  setInterval(async () => {
    if (going || page.dataset.busy !== "0") { since = Date.now(); return; }
    if (Date.now() - since < WAIT || document.hidden) return;
    going = true;
    try { for (const ask of [...rest]) { if (page.dataset.busy !== "0") break; if (rest.has(ask)) await ask(); } } finally { going = false; }
  }, 50);
}
