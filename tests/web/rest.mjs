// Waits until the page rests, which is when the cards further down have their numbers too and nothing moves any more.  The page waits
// for 200 ms without work before it asks for the next of them, core/print.js, and a card that was gone to stays in place for 360 ms, core/place.js
export const rested = page => page.evaluate(() => new Promise(done => {
  let since = performance.now();
  const look = () => {
    if (document.documentElement.dataset.busy !== "0") since = performance.now();
    if (performance.now() - since > 450) done(); else setTimeout(look, 20);
  };
  look();
}));
