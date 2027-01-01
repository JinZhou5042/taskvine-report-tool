// How the pages look, as far as it can be measured.  Edges, sizes, words that lie on each other and words that are cut.
import {expect, test} from "@playwright/test";

const WIDTHS = [390, 1024, 1440, 1920], PAGES = ["overview", "tasks", "workers", "data", "explorer", "compare"];
const quiet = page => page.waitForFunction(() => document.documentElement.dataset.busy === "0");

async function open(page, request, name, which, rest = "") {
  const ids = Object.fromEntries((await (await request.get("/api/v2/runs")).json()).runs.map(r => [r.name, r.id])), other = which === "compare" ? `&other=${ids["恢复 one"]}` : "";
  await page.goto(`/?run=${ids[name]}&page=${which}${other}${rest}`);
  await page.locator("main").locator(":is(.card, .against):visible").first().waitFor();
  await quiet(page);
  // Cards far below are drawn when they come near
  await page.evaluate(async () => { for (let y = 0; y < document.documentElement.scrollHeight; y += 700) { scrollTo(0, y); await new Promise(done => setTimeout(done, 60)); } scrollTo(0, 0); });
  await quiet(page);
}

// Calls look(name) for every view in the menu of a page, one after the other in the same page as a reader goes through them
async function throughViews(page, request, which, look) {
  await open(page, request, which === "data" ? "恢复 one" : "troubled", which);           // no file moved in the other one
  if (which === "compare") { await look(which); return; }                 // its menu has the other runs
  if (which === "overview") await page.waitForFunction(() => document.querySelector("nav.views a[data-key^='view fact-']"));
  const keys = await page.locator("nav.views a").evaluateAll(all => all.map(a => a.dataset.key));
  expect(keys.length, which).toBeGreaterThan(3);
  for (const key of keys) {
    await page.evaluate(key => [...document.querySelectorAll("nav.views a")].find(a => a.dataset.key === key).click(), key);       // also where the picker has the place of the menu
    await quiet(page);
    await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))));
    await look(`${which}, ${key}`);
  }
}

// Each text that can be seen with the box of its letters.  What stays in sight while the rest is moved has a ground of its own, such as the
// header and the first and last column of a table, and may lie on words
const texts = page => page.evaluate(() => {
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), found = [];
  for (let node; (node = walk.nextNode());) {
    const owner = node.parentElement;
    if (!node.textContent.trim() || owner.closest("[hidden], option, script, style, .tip, .slim h2, :popover-open") || !owner.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const scroller = owner.closest(".scroll, .frame, [class*=matrix]")?.getBoundingClientRect();
    for (const box of range.getClientRects()) {
      if (box.width < 2 || scroller && (box.right > scroller.right + 1 || box.bottom > scroller.bottom + 1)) continue;
      found.push({text: node.textContent.trim().slice(0, 40), x: box.x, y: box.y + scrollY, right: box.right, bottom: box.bottom + scrollY, fixed: Boolean(owner.closest("body > header, .top, [popover]")) || [...document.querySelectorAll(".scroll th, .scroll td")].includes(owner.closest("th, td")) && getComputedStyle(owner.closest("th, td")).position === "sticky"});
    }
  }
  return found;
});

// Words that go over the edge of their picture, or over that of the card when the picture shows what is beside it
function cutWords() {
  return [...document.querySelectorAll("main svg text")].filter(t => t.checkVisibility()).filter(t => {
    const svg = t.ownerSVGElement, edge = getComputedStyle(svg).overflow === "visible" ? t.closest(".card") : svg, box = t.getBoundingClientRect(), all = edge.getBoundingClientRect();
    return box.left < all.left - 1 || box.right > all.right + 1 || box.bottom > all.bottom + 1;
  }).map(t => t.textContent);
}

function overlaps(all) {
  const found = [], sorted = all.filter(t => !t.fixed).sort((a, b) => a.y - b.y);
  sorted.forEach((a, n) => {
    for (let k = n + 1; k < sorted.length && sorted[k].y < a.bottom - 4; k++) {
      const b = sorted[k];
      if (Math.min(a.right, b.right) - Math.max(a.x, b.x) > 2) found.push(`${a.text} and ${b.text}`);
    }
  });
  return found;
}

for (const width of WIDTHS) test(`no words lie on other words and nothing is wider than the page, ${width} wide`, async ({page, request}) => {
  test.setTimeout(240000);
  await page.setViewportSize({width, height: 900});
  for (const which of PAGES) await throughViews(page, request, which, async view => {
    expect.soft(overlaps(await texts(page)), view).toEqual([]);
    expect.soft(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), view).toBeLessThanOrEqual(0);
    expect.soft(await page.evaluate(cutWords), view).toEqual([]);
  });
});

test("all of a card begins at one edge, and no table is narrow in it or goes over its edge", async ({page, request}) => {
  test.setTimeout(120000);
  for (const which of PAGES) await throughViews(page, request, which, async view => {
    const wrong = await page.evaluate(() => [...document.querySelectorAll("main .card")].filter(c => c.checkVisibility() && c.querySelector("h2")).flatMap(card => {
      const style = getComputedStyle(card), left = card.getBoundingClientRect().left + parseFloat(style.borderLeftWidth) + parseFloat(style.paddingLeft), right = card.getBoundingClientRect().right - parseFloat(style.borderRightWidth) - parseFloat(style.paddingRight);
      const first = [...card.querySelectorAll(":scope > header h2, :scope > .told, h3, .legend:first-of-type .swatch, .scroll tr > :first-child")].filter(e => e.checkVisibility() && !e.closest(".two, .halves, .side"));
      const begins = e => { const range = document.createRange(); range.selectNodeContents(e); return e.matches(".swatch") ? e.getBoundingClientRect().left : e.getBoundingClientRect().left + parseFloat(getComputedStyle(e).paddingLeft); };
      // Halves that stand beside each other have an edge of their own each
      const edges = first.filter(e => e.matches(".swatch") ? begins(e) < left - 1 : Math.abs(begins(e) - left) > 1).map(e => `${card.id} ${e.className} ${e.textContent.slice(0, 20)} begins ${begins(e) - left}`);
      const tables = [...card.querySelectorAll(".scroll")].filter(e => e.checkVisibility()).filter(e => e.querySelector("table") && e.querySelector("table").getBoundingClientRect().width < Math.min(760, e.getBoundingClientRect().width) - 2).map(() => `${card.id} has a narrow table`);
      const over = [...card.querySelectorAll(".scroll")].filter(e => e.checkVisibility() && e.getBoundingClientRect().right > right + 1).map(() => `${card.id} has a table over its edge`);
      return [...edges, ...tables, ...over];
    }));
    expect.soft(wrong, view).toEqual([]);
  });
});

test("three sizes, two weights, and one height and one border for the controls of a page", async ({page, request}) => {
  test.setTimeout(120000);
  const sizes = new Set(), weights = new Set();
  for (const which of PAGES) await throughViews(page, request, which, async view => {
    const seen = await page.evaluate(() => {
      const all = [...document.querySelectorAll("body *")].filter(e => e.checkVisibility() && [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && !e.closest("option")).map(e => getComputedStyle(e));
      const controls = [...document.querySelectorAll("button, select, input")].filter(e => e.checkVisibility() && getComputedStyle(e).borderTopColor !== "rgba(0, 0, 0, 0)" && parseFloat(getComputedStyle(e).borderTopWidth) && !e.closest(".chip, .info, .which"));         // the round ones and the picker of the run are of their own size
      return {sizes: [...new Set(all.map(s => s.fontSize))], weights: [...new Set(all.map(s => s.fontWeight))], heights: [...new Set(controls.map(e => e.getBoundingClientRect().height))], borders: [...new Set(controls.map(e => getComputedStyle(e).borderTopColor))]};
    });
    seen.sizes.forEach(s => sizes.add(s));
    seen.weights.forEach(w => weights.add(w));
    expect.soft(seen.heights, view).toEqual([30]);
    expect.soft(seen.borders, view).toHaveLength(1);
  });
  expect([...sizes].sort()).toEqual(["13px", "15px", "22px"]);
  expect([...weights].sort()).toEqual(["400", "600"]);
});

for (const [width, height] of [[390, 900], [1024, 900], [1440, 900], [1440, 500]]) test(`the axis at the top has the same left and right edge as the chart below it, ${width} by ${height}`, async ({page, request}) => {
  await page.setViewportSize({width, height});
  await open(page, request, "troubled", "overview");
  const [lanes, chart] = await page.evaluate(() => [".strip .ground", ".timeline canvas"].map(name => { const {left, right} = document.querySelector(name).getBoundingClientRect(); return [left, right]; }));
  for (const n of [0, 1]) expect.soft(Math.abs(lanes[n] - chart[n]), `${lanes} and ${chart}`).toBeLessThanOrEqual(1);
});

test("the header with the axis is at most 170 pixels high", async ({page, request}) => {
  await open(page, request, "troubled", "overview");
  expect(await page.evaluate(() => document.querySelector("main").getBoundingClientRect().top + scrollY)).toBeLessThanOrEqual(170);
});

test("the steps of the last chain have words that can be read on them", async ({page, request}) => {
  await open(page, request, "troubled", "overview", "&card=last-steps");
  const words = page.locator(".step text.on").first();
  await expect(words).toBeVisible();
  const [fill, stroke] = await words.evaluate(e => [getComputedStyle(e).fill, getComputedStyle(e).stroke]);
  expect(fill).not.toBe(stroke);
});

test("a cut name shows all of itself", async ({page, request}) => {
  const long = `subgraph_callable_${"x".repeat(40)}_`;
  await open(page, request, "troubled", "explorer");
  const [one, two, whole] = await page.evaluate(async long => {
    const {shortNames, cutName} = await import(`${document.querySelector("link[rel=stylesheet]").href.replace(/style\.css.*/, "")}core/names.js`);
    const short = shortNames([`${long}one_end`, `${long}two_end`], 28);
    return [...short.values(), cutName(`${long}one`, 28).title];
  }, long);
  expect(one).not.toBe(two);
  expect(whole).toBe(`${long}one`);
});

test("the picture of the ways of the data has room for its words on a phone and with large numbers", async ({page, request}) => {
  await page.setViewportSize({width: 390, height: 900});
  await open(page, request, "troubled", "data");
  for (const [n, size] of [[17361, "3.2 TiB"], [123456789, "1,023.4 TiB"]]) for (const width of [356, 600]) {
    const wide = await page.evaluate(async ([n, size, width]) => {
      const {flow} = await import(`${document.querySelector("link[rel=stylesheet]").href.replace(/style\.css.*/, "")}marks/flow.js`);
      const way = {text: size, more: `${n.toLocaleString("en")} transfers`, bad: `${n.toLocaleString("en")} failed`, value: n}, svg = flow({width, label: "ways", ways: {down: {...way, bad: null}, up: {...way, bad: null}, loop: way}});
      const card = document.createElement("section");
      card.className = "card";
      card.append(svg);
      document.querySelector("main").replaceChildren(card);
      return svg.getBoundingClientRect().width;
    }, [n, size, width]);
    if (n < 1e6) expect(wide).toBeLessThanOrEqual(width);
    expect(overlaps(await texts(page)), `${n} ${width}`).toEqual([]);
    expect(await page.evaluate(cutWords)).toEqual([]);
  }
});

test("on a phone no page is cut in the navigation, and the numbers of two runs stand below their names", async ({page, request}) => {
  await page.setViewportSize({width: 390, height: 900});
  await open(page, request, "troubled", "compare");
  expect(await page.locator("nav.pages-of").evaluate(nav => nav.scrollWidth - nav.clientWidth)).toBeLessThanOrEqual(0);
  const shifted = await page.evaluate(() => [...document.querySelectorAll(".two-runs table")].flatMap(table => {
    const columns = row => [...row.cells].reduce((sum, cell) => sum + cell.colSpan, 0), head = columns(table.tHead.rows[0]);
    const seen = row => [...row.cells].every(cell => cell.checkVisibility());
    return [...table.tBodies[0].rows].filter(row => columns(row) !== head || !seen(row)).map(row => row.textContent);
  }));
  expect(shifted).toEqual([]);
});

test("millions have room beside the bars", async ({page, request}) => {
  await open(page, request, "troubled", "tasks");
  const cut = await page.evaluate(async () => {
    const {bars} = await import(`${document.querySelector("link[rel=stylesheet]").href.replace(/style\.css.*/, "")}marks/table.js`), card = document.createElement("section");
    card.className = "card";
    card.style.width = "705px";
    card.append(bars([{label: "a connected worker had a free core", value: 1, colour: "neutral", text: "less than 0.1%", more: "3,767,758 waits"}]));
    document.querySelector("main").replaceChildren(card);
    return [...card.querySelectorAll("td")].filter(cell => cell.scrollWidth > cell.clientWidth).map(cell => cell.textContent);
  });
  expect(cut).toEqual([]);
});

test("on paper the bars of the timeline stay on its axis", async ({page, request}) => {
  await page.setViewportSize({width: 718, height: 1046});
  await open(page, request, "troubled", "overview");
  const edges = () => page.evaluate(() => {
    const layers = document.querySelector(".layers"), box = name => layers.querySelector(name).getBoundingClientRect();
    return box("svg").height / box("canvas").height;
  });
  const before = await edges();
  await page.emulateMedia({media: "print"});
  await page.evaluate(() => dispatchEvent(new Event("beforeprint")));
  await expect.poll(async () => Math.abs(await edges() - before)).toBeLessThan(0.005);
});

test("cores in use do not have the colour of success", async ({page, request}) => {
  await open(page, request, "troubled", "workers");
  const fills = await page.locator(".strip .share").evaluateAll(all => all.map(e => e.getAttribute("fill")));
  expect(fills.length).toBeGreaterThan(0);
  expect(fills.filter(fill => fill.includes("--success"))).toEqual([]);
});

test("the tooltip holds all of its columns, and the focus is not cut off and not like a filter that is set", async ({page, request}) => {
  await page.setViewportSize({width: 720, height: 900});
  await open(page, request, "troubled", "overview");
  const over = await page.evaluate(async () => {
    const {show, hide} = await import(new URL("./core/tooltip.js", document.querySelector("script[type=module]").src));
    show({title: "4 h 30 min to 4 h 35 min", groups: [{label: "Idle cores by the state at that time, as part of all idle core time", rows: [{colour: "neutral", label: "not asked for, at a worker that never got a task, which is long", text: "less than 0.1", more: "1,068,000 to 1,182,000"}]}], x: 300, y: 300});
    const box = document.querySelector(".tooltip"), {right} = box.getBoundingClientRect(), out = [...box.querySelectorAll("td, th")].filter(e => e.getBoundingClientRect().right > right).map(e => e.textContent);
    hide();
    return out;
  });
  expect(over).toEqual([]);
  await open(page, request, "troubled", "explorer", `&find=${encodeURIComponent('{"list":"attempts","ended":true}')}`);
  const look = await page.evaluate(() => {
    const chip = document.createElement("span"), one = document.createElement("button"), ink = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    chip.className = "chip"; chip.append(one); document.querySelector("main").append(chip);
    const probe = document.createElement("i"); probe.style.color = ink("--focus"); document.body.append(probe);
    return {border: getComputedStyle(chip).borderColor, focus: getComputedStyle(probe).color, overflow: getComputedStyle(chip).overflow};
  });
  expect(look.border).not.toBe(look.focus);
  expect(look.overflow).toBe("visible");
  await page.locator("nav.pages-of a").first().focus();
  await page.keyboard.press("Tab");
  expect(await page.evaluate(() => getComputedStyle(document.activeElement).outlineOffset)).toBe("-2px");
});

test("a name that is cut is whole where there is room, and it is copied whole", async ({page, request}) => {
  await open(page, request, "troubled", "tasks");
  const whole = "a_category_with_a_really_long_name_01";
  const seen = await page.evaluate(async name => {
    const at = path => import(new URL(path, document.querySelector("script[type=module]").src)), {grid} = await at("./marks/table.js"), {words} = await at("./views/words.js");
    const made = ["wide", "low"].map(id => { const card = document.createElement("section"); card.id = id; card.style.width = id === "wide" ? "900px" : "230px"; card.append(grid({rows: [1, 2], columns: [{name: "Category", left: true, cell: () => words(name, 20)}, {name: "Tasks", cell: r => String(r)}]})); return card; });
    document.querySelector("main").replaceChildren(...made);
    await new Promise(done => setTimeout(done, 200));
    const texts = made.map(card => card.querySelector(".cut").textContent), heard = new Promise(done => addEventListener("copy", () => done(getSelection().toString())));
    getSelection().selectAllChildren(made[1]);
    document.execCommand("copy");
    const copied = await heard;
    await new Promise(done => setTimeout(done, 50));
    return {texts, copied, after: made[1].querySelector(".cut").textContent};
  }, whole);
  expect(seen.texts[0]).toBe(whole);
  expect(seen.texts[1]).toContain("…");
  expect(seen.copied.split(whole).length).toBe(3);
  expect(seen.after).toBe(seen.texts[1]);
});
