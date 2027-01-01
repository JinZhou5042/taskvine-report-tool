// How the pages are used with the mouse and the keys, and what they say while numbers are on their way or do not come.
import {expect, test} from "@playwright/test";

let said;
test.beforeEach(({page}) => { said = []; page.on("pageerror", e => said.push(String(e))); });
test.afterEach(() => expect(said).toEqual([]));

const quiet = page => page.waitForFunction(() => document.documentElement.dataset.busy === "0");
const ids = async request => Object.fromEntries((await (await request.get("/api/v2/runs")).json()).runs.map(r => [r.name, r.id]));
async function open(page, request, rest = "", name = "恢复 one") {
  await page.goto(`/?run=${(await ids(request))[name]}${rest}`);
  await page.locator("main").locator(":is(.card, .against):visible").first().waitFor();
  await quiet(page);
}
const state = page => page.evaluate(() => Object.fromEntries(new URLSearchParams(location.search)));
const focused = page => page.evaluate(() => { const e = document.activeElement; return e.id || e.dataset.key || e.getAttribute("aria-label") || e.textContent; });
const middle = async plot => { await plot.scrollIntoViewIfNeeded(); const box = await plot.boundingBox(); return [box.x + box.width / 2, box.y + box.height / 2]; };
const plot = page => page.locator("#what-happened svg.time").first();
const PICTURE = "&card=what-happened";
const pages = page => page.getByRole("navigation", {name: "Pages"}), entry = (page, id) => page.locator(`nav.views a[data-key="view ${id}"]`);
const side = page => page.locator(".side"), tip = page => page.locator(".tooltip");
// Answers of the server that wait until go() is called
async function held(page, pattern) {
  let go;
  const gate = new Promise(resolve => { go = resolve; });
  await page.route(pattern, async route => { await gate; await route.continue().catch(() => {}); });
  return go;
}

// --------------------------------------------------------------------------------------------------------- the pointer

for (const scale of [1, 1.25, 1.5]) test(`a click in the timeline opens the attempt of the tooltip on a display of ${scale * 100} percent`, async ({browser, request, baseURL}) => {
  const context = await browser.newContext({baseURL, viewport: {width: Math.round(1440 / scale), height: Math.round(900 / scale)}, deviceScaleFactor: scale}), page = await context.newPage();
  await open(page, request, "", "troubled");
  await page.locator(".timeline svg").scrollIntoViewIfNeeded();
  // The first pixels of attempts, where a place that is a part of a pixel further to the left belongs to something else
  const starts = await page.locator(".timeline canvas").evaluate((canvas, scale) => {
    const copy = new OffscreenCanvas(canvas.width, canvas.height).getContext("2d"), box = canvas.getBoundingClientRect(), out = [];
    copy.drawImage(canvas, 0, 0);
    const {data, width} = copy.getImageData(0, 0, canvas.width, canvas.height), at = n => data.slice(n * 4, n * 4 + 3).join();
    for (let n = 1; n < data.length / 4; n++) if (n % width && at(n) !== at(n - 1)) {
      const x = box.x + (n % width + 0.5) / scale, y = box.y + (Math.floor(n / width) + 0.5) / scale;
      if (scale === 1 || Math.floor(x) <= x - 0.5 / scale - 0.1) out.push([x, y]);
    }
    return out.filter((_, n) => n % Math.ceil(out.length / 12) === 0);
  }, scale);
  let looked = 0;
  for (const [x, y] of starts) {
    await open(page, request, "", "troubled");                     // each time anew, since the panel can move the page
    await page.locator(".timeline svg").scrollIntoViewIfNeeded();
    await page.mouse.move(x, y);
    await expect(tip(page)).toBeVisible();
    const task = (await tip(page).innerText()).match(/Task\s+([\d,]+), attempt (\d+)/);
    if (!task) continue;
    looked++;
    await page.mouse.click(x, y);
    await expect(side(page).locator("h2")).toHaveText(new RegExp(`^Task ${task[1]}, attempt ${task[2]} of`));
  }
  expect(looked).toBeGreaterThan(3);
  await context.close();
});

test("a double click in the timeline goes back to the whole run and opens nothing", async ({page, request}) => {
  await open(page, request, "&from=2&to=9");
  await page.locator(".timeline svg").scrollIntoViewIfNeeded();
  await page.mouse.dblclick(...await middle(page.locator(".timeline svg")));
  await page.waitForTimeout(500);
  const {from, open: opened} = await state(page);
  expect([from, opened]).toEqual([undefined, undefined]);
});

test("the tooltip goes with the window that a drag has left", async ({page, request}) => {
  await open(page, request, `${PICTURE}&from=2&to=9`);
  const [x, y] = await middle(plot(page));
  await page.mouse.move(x - 200, y);
  await expect(tip(page)).toBeVisible();
  await page.mouse.down();
  await page.mouse.move(x, y, {steps: 4});
  await page.mouse.up();
  await expect(tip(page)).toBeHidden();
});

for (const key of [null, "Shift"]) test(`Escape stops a drag${key ? " that chooses a range" : ""}, and only the next one closes the panel`, async ({page, request}) => {
  await open(page, request, `${PICTURE}&from=2&to=9&open=task-1`);
  if (key) await page.keyboard.down(key);
  const [x, y] = await middle(plot(page));
  await page.mouse.move(x - 100, y);
  await page.mouse.down();
  await page.mouse.move(x, y, {steps: 4});
  await page.keyboard.press("Escape");
  await page.mouse.up();
  if (key) await page.keyboard.up(key);
  await page.waitForTimeout(400);
  const {from, open: opened} = await state(page);
  expect([from, opened]).toEqual(["2", "task-1"]);
  await page.keyboard.press("Escape");
  await expect(side(page)).toBeHidden();
});

// ------------------------------------------------------------------------------------------------- links, focus, places

test("pages and things are links that open in a new tab, and a plain click stays here", async ({page, context, request}) => {
  await open(page, request, "&page=explorer&from=1&to=9");
  const workers = pages(page).getByRole("link", {name: "Workers"});
  // The browser of the tests sometimes opens no tab for the middle button, also on a page that has nothing but a link.  So the click only
  // has to reach the browser, and the address is opened in a tab by hand
  await page.evaluate(() => { window.middle = []; addEventListener("auxclick", event => { window.middle.push(event.defaultPrevented); event.preventDefault(); }); });
  await workers.click({button: "middle"});
  expect(await page.evaluate(() => window.middle)).toEqual([false]);
  const other = await context.newPage();
  await other.goto(await workers.evaluate(a => a.href));
  expect(new URL(other.url()).search).toMatch(/page=workers.*from=1/);
  await expect(pages(other).getByRole("link", {name: "Workers"})).toHaveAttribute("aria-current", "page");
  await other.close();
  // With a key the browser does what it does with every link, when nothing here stops it
  await page.evaluate(() => { window.left = []; addEventListener("click", event => { window.left.push(event.defaultPrevented); event.preventDefault(); }); });
  const thing = page.locator("main a[title^='Open']:visible").first(), before = page.url();
  for (const link of [workers, thing]) for (const key of ["Control", "Shift", "Meta"]) await link.click({modifiers: [key]});
  expect(await page.evaluate(() => window.left)).toEqual(Array(6).fill(false));
  expect(page.url()).toBe(before);
  const again = await context.newPage();
  await again.goto(new URL(await thing.getAttribute("href"), before).href);
  await expect(side(again)).toBeVisible();
  await again.close();
  await pages(page).getByRole("link", {name: "Workers"}).click();
  expect((await state(page)).page).toBe("workers");
});

test("another page and another view begin at the top, and the way back leads to the old place", async ({page, request}) => {
  await page.setViewportSize({width: 1440, height: 600});
  for (const next of [pages(page).getByRole("link", {name: "Tasks"}), entry(page, "what-happened")]) {
    await open(page, request, "&card=main-numbers");
    await page.mouse.move(700, 400);
    await page.mouse.wheel(0, 400);
    await expect.poll(() => page.evaluate(() => scrollY)).toBe(400);
    await next.click();
    await quiet(page);
    expect(await page.evaluate(() => scrollY)).toBe(0);
    await page.goBack();
    await expect(page.locator("#main-numbers")).toBeVisible();
    await expect.poll(() => page.evaluate(() => scrollY)).toBe(400);
  }
});

test("the focus stays where it was, goes into the panel, and comes back", async ({page, request}) => {
  await open(page, request, PICTURE);
  const name = page.locator("#what-happened .legend button").first();
  await name.focus();
  const key = await focused(page);
  await page.keyboard.press("Enter");
  await quiet(page);
  expect(await focused(page)).toBe(key);
  await pages(page).getByRole("link", {name: "Lists"}).focus();
  await page.keyboard.press("Enter");
  await quiet(page);
  await expect(page.locator("main")).toBeFocused();                 // the keys go on in the page that was opened
  await page.locator(".explorer .sort").nth(2).focus();
  const sort = await focused(page);
  await page.keyboard.press("Enter");
  await quiet(page);
  expect(await focused(page)).toBe(sort);
  await page.locator(".explorer tbody a").first().focus();
  const row = await focused(page);
  await page.keyboard.press("Enter");
  await expect(page.locator("#side-title")).toBeFocused();
  await quiet(page);
  await page.keyboard.press("Escape");
  await expect(side(page)).toBeHidden();
  expect(await focused(page)).toBe(row);
});

for (const height of [400, 560]) test(`what has the focus is not behind the bar, ${height} high`, async ({page, request}) => {
  await page.setViewportSize({width: 1440, height});
  await open(page, request, "&page=tasks&card=times", "troubled");
  await page.evaluate(() => scrollTo(0, document.body.scrollHeight));
  await quiet(page);
  expect(await page.evaluate(() => scrollY)).toBeGreaterThan(100);
  await page.locator("main :is(button, a):visible").last().focus();
  let looked = 0;
  for (let n = 0; n < 25; n++) {
    await page.keyboard.press("Shift+Tab");
    // In a low window only the lanes of the axis stay
    const [top, bar, inside] = await page.evaluate(() => {
      const e = document.activeElement, stays = [".top", ".strip-plot"].map(name => document.querySelector(name)).find(node => getComputedStyle(node).position === "sticky");
      return [e.getBoundingClientRect().top, stays.getBoundingClientRect().bottom, !!e.closest("main")];
    });
    if (!inside) break;
    looked++;
    expect(top).toBeGreaterThanOrEqual(bar);
  }
  expect(looked).toBeGreaterThan(3);
});

test("the panel leaves a fact the room for its sentences", async ({page, request}) => {
  await page.setViewportSize({width: 1280, height: 900});
  await open(page, request, "", "troubled");
  await page.locator("nav.views a[data-key^='view fact-']").first().click();
  const text = page.locator(".facts p").first(), wide = (await text.boundingBox()).width;
  await page.goto(`${page.url()}&open=task-1`);
  await expect(side(page)).toBeVisible();
  await quiet(page);
  expect((await text.boundingBox()).width).toBeLessThan(wide);
  for (const sentence of await page.locator(".facts p:visible").all()) expect((await sentence.boundingBox()).width).toBeGreaterThan(360);
});

// ------------------------------------------------------------------------------------------------------ Lists and cards

test("the head of a list stays, and the next rows come while it is scrolled", async ({page, request}) => {
  await page.setViewportSize({width: 390, height: 700});
  const ALL = 120, asked = [];
  await page.route("**/tables/tasks?**", async route => {
    const query = new URL(route.request().url()).searchParams, size = Number(query.get("size")), start = Number(query.get("start") ?? 0), n = Math.min(size, ALL - start);
    asked.push(start);
    query.delete("start");
    const answer = await route.fetch({url: `${route.request().url().split("?")[0]}?${query}`}), body = await answer.json();
    for (const [name, list] of Object.entries(body.data)) body.data[name] = Array.from({length: n}, (_, k) => name === "task" ? 1000 + start + k : list[k % list.length]);
    await route.fulfill({json: {...body, start, rows: n, matched: ALL, total: ALL}});
  });
  await open(page, request, "&page=explorer");
  const rows = page.locator(".explorer tbody tr"), box = page.locator(".explorer .scroll");
  await expect(page.locator(".rows-told")).toContainText(`${ALL} rows`);
  expect(await rows.count()).toBeLessThan(ALL);
  await expect(async () => { await box.evaluate(e => e.scrollTo(0, e.scrollHeight)); expect(await rows.count()).toBe(ALL); }).toPass({timeout: 10000});
  expect(await rows.locator("td:first-child").allInnerTexts()).toEqual(Array.from({length: ALL}, (_, n) => String(1000 + n)));
  expect(asked).toEqual([0, 50, 100]);
  await rows.last().scrollIntoViewIfNeeded();
  await expect(rows.last()).toBeInViewport();
  const [top, head] = await page.evaluate(() => [".explorer .scroll", ".explorer thead"].map(s => document.querySelector(s).getBoundingClientRect().top));
  expect(Math.abs(top - head)).toBeLessThan(2);
});

test("lines of the log have their numbers, and the one that is meant is in sight", async ({page, request}) => {
  await open(page, request, "&page=explorer");
  await page.locator(".explorer tbody button").last().click();
  const lines = page.locator(".evidence .lines").first();
  await page.getByRole("button", {name: "Show more lines around it"}).first().click();
  await expect(lines.locator("li")).not.toHaveCount(5);
  const line = (await page.locator(".evidence p").first().innerText()).match(/line ([\d,]+)/)[1];
  await expect(lines.locator(".this .line-number")).toHaveText(line);
  const [top, bottom, from, to] = await lines.evaluate(list => { const a = list.getBoundingClientRect(), b = list.querySelector(".this").getBoundingClientRect(); return [a.top, a.bottom, b.top, b.bottom]; });
  expect(from >= top && to <= bottom).toBe(true);
});

test("the table takes the place of the chart, and its button brings the chart back", async ({page, request}) => {
  await open(page, request, PICTURE);
  const card = page.locator("#what-happened"), button = card.getByRole("button", {name: "Table", exact: true});
  await button.click();
  await expect(card.locator("> .table table")).toBeVisible();
  await expect(plot(page)).toBeHidden();
  await expect(button).toHaveAttribute("aria-pressed", "true");
  await button.click();
  await expect(card.locator("> .table")).toBeHidden();
  await expect(plot(page)).toBeVisible();
});

test("one of export and explanation is open, and Escape, its button and a click beside close it", async ({page, request}) => {
  await open(page, request, `${PICTURE}&open=task-1`);
  const card = page.locator("#what-happened"), panels = card.locator(":is(.export, .help):visible"), top = () => plot(page).evaluate(e => e.getBoundingClientRect().top), before = await top();
  const buttons = [card.getByRole("button", {name: "Export"}), card.getByRole("button", {name: "Explain Cores, attempts and workers"})];
  for (const button of [...buttons, ...buttons]) {
    await button.click();
    await expect(panels).toHaveCount(1);
    await expect(button).toHaveAttribute("aria-expanded", "true");
    expect(await top()).toBe(before);                                // it lies over the page
  }
  await buttons[1].click();
  await expect(panels).toHaveCount(0);
  for (const button of buttons) {
    for (const close of [() => button.click(), () => page.keyboard.press("Escape"), () => card.locator("h2").click()]) {
      await button.click();
      await expect(panels).toHaveCount(1);
      await close();
      await expect(panels).toHaveCount(0);
      await expect(button).toHaveAttribute("aria-expanded", "false");
    }
    await button.click();
    await page.keyboard.press("Escape");
    await expect(button).toBeFocused();
  }
  await expect(side(page)).toBeVisible();                            // the same Escape does not close the panel too
});

test("the gestures stand behind one button on every page", async ({page, request}) => {
  for (const name of ["overview", "tasks", "workers", "data", "explorer", "compare"]) {
    await open(page, request, `&page=${name}`);
    await page.getByRole("button", {name: "Words, mouse, fingers and keys"}).click();
    await expect(page.locator(".gestures")).toContainText("goes back to the whole run");
    await page.keyboard.press("Escape");
    await expect(page.locator(".gestures")).toBeHidden();
  }
});

// -------------------------------------------------------------------------------------------------- loading and errors

test("a card says after a second that its numbers are on their way", async ({page, request}) => {
  const go = await held(page, "**/metrics/core_use?**");
  await page.goto(`/?run=${(await ids(request))["恢复 one"]}${PICTURE}`);
  await expect(page.locator("#what-happened > .late")).toHaveText("Loading the numbers");
  go();
  await quiet(page);
  await expect(page.locator("#what-happened > .late")).toBeHidden();
});

test("a server that does not answer is one message with one button", async ({page, request}) => {
  await open(page, request, PICTURE);
  await page.route("**/metrics/**", route => route.abort());
  await page.evaluate(() => scrollTo(0, 0));
  const [x, y] = await middle(plot(page));
  await page.mouse.move(x - 200, y);
  await page.keyboard.down("Shift");
  await page.mouse.down();
  await page.mouse.move(x, y, {steps: 4});
  await page.mouse.up();
  await page.keyboard.up("Shift");
  await quiet(page);
  await expect(page.getByRole("alert").filter({visible: true})).toHaveText(/The report server does not answer/);
  await expect(page.getByRole("button", {name: "Try again"})).toHaveCount(1);
  await page.unroute("**/metrics/**");
  await page.getByRole("button", {name: "Try again"}).click();
  await quiet(page);
  await expect(page.getByRole("alert").filter({visible: true})).toHaveCount(0);
  await expect(page.locator(".wrong:visible")).toHaveCount(0);
});

test("the start says that it waits, that the server is gone, and what to do without a script", async ({page, request}) => {
  const address = `/?run=${(await ids(request))["恢复 one"]}`, go = await held(page, "**/api/v2/runs");
  await page.goto(address);
  await expect(page.locator("main h2")).toHaveText("Opening the report");
  go();
  await expect(page.getByRole("heading", {name: "Task Execution Details"})).toBeVisible();
  await page.unroute("**/api/v2/runs");
  await page.route("**/api/v2/runs", route => route.abort());
  await page.goto(address);
  await expect(page.locator("main h2")).toHaveText("The report server does not answer");
  await page.unroute("**/api/v2/runs");
  await page.getByRole("button", {name: "Try again"}).click();
  await expect(page.getByRole("heading", {name: "Task Execution Details"})).toBeVisible();
  await quiet(page);
  await page.route("**/main.js", route => route.abort());
  await page.goto(address);
  await expect(page.locator(".opening")).toHaveCSS("opacity", "1");
});

test("an address with a page, a time range or a filter that is not there says so", async ({page, request}) => {
  const alerts = page.locator(".notes .alert");
  await open(page, request, `&page=nothing&from=1e7&to=2e7&where=${encodeURIComponent('{"category":["not there"],"colour":["red"]}')}`);
  await expect(alerts).toHaveText([/no page "nothing"/, /time range in the address/, /has the category "not there"/, /no filter "colour"/]);
  await expect(pages(page).getByRole("link", {name: "Run"})).toHaveAttribute("aria-current", "page");
  await pages(page).getByRole("link", {name: "Tasks"}).click();
  await expect(alerts.filter({hasText: "no page"})).toHaveCount(0);
  await open(page, request, `&from=1&to=5&where=${encodeURIComponent('{"result":["failed"]}')}`);
  await expect(alerts).toHaveCount(0);
});

test("the numbers of another comparison go at once, and the other run stays", async ({page, request}) => {
  const all = await ids(request);
  await open(page, request, `&page=compare&other=${all.stopped}&from=1&to=5`);
  await expect(page.locator(".against")).toContainText("Whole runs are compared");
  const go = await held(page, "**/compare**");
  await page.getByRole("combobox", {name: "Run", exact: true}).selectOption(all.troubled);
  await expect(page.locator("main .loading")).toContainText("Loading the numbers of both runs");
  await expect(page.locator("main table")).toHaveCount(0);
  go();
  await quiet(page);
  expect([(await state(page)).run, (await state(page)).other]).toEqual([all.troubled, all.stopped]);
  await expect(page.locator("main table").first()).toBeVisible();
  await entry(page, all["恢复 one"]).click();
  await quiet(page);
  expect([(await state(page)).run, (await state(page)).other]).toEqual([all.troubled, all["恢复 one"]]);
  await expect(entry(page, all["恢复 one"])).toHaveAttribute("aria-current", "true");
  await expect(page.locator(".ends thead")).toContainText("恢复 one");
});

test("the main numbers say that the whole filter does not limit them", async ({page, request}) => {
  await open(page, request, `&card=main-numbers&where=${encodeURIComponent('{"host":["node1"]}')}`);
  await expect(page.locator("#main-numbers .notes")).toContainText("cannot be limited to a machine");
});

test("numbers of the whole run say so beside their title, and nothing moves when a time range is chosen", async ({page, request}) => {
  const top = () => page.locator("#main-numbers table").evaluate(e => e.getBoundingClientRect().top), mark = page.locator("#main-numbers .of-whole");
  await open(page, request, "&card=main-numbers");
  const before = await top();
  await expect(mark).toBeHidden();
  await open(page, request, "&card=main-numbers&from=1&to=9");
  await expect(mark).toHaveText("Whole run");
  await expect(mark).toBeVisible();
  expect(await top()).toBe(before);
});

// ------------------------------------------------------------------------------------------------------- the address

test("each view is a step back, and a fact stays in the address", async ({page, request}) => {
  await page.setViewportSize({width: 1280, height: 700});
  await open(page, request, "", "troubled");
  const fact = page.locator("nav.views a[data-key^='view fact-']").first(), title = await fact.locator("span").first().innerText();
  await fact.click();
  await quiet(page);
  const {card} = await state(page);
  expect(card).toMatch(/^fact-/);
  await expect(page.locator(`#${card} h2`).first()).toHaveText(title);
  await page.reload();
  await expect(page.locator(`#${card} h2`).first()).toHaveText(title);
  await quiet(page);
  await expect(page.locator("nav.views [aria-current]")).toHaveText(new RegExp(`^${title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`));
  await entry(page, "checks").click();
  await expect(page.locator("#checks")).toBeVisible();
  await page.goBack();
  await expect(page.locator(`#${card}`)).toBeVisible();
  await page.goBack();
  await expect(page.locator("#timeline")).toBeVisible();
  expect((await state(page)).card).toBe(undefined);
});

test("an address that is cut or names another run says so", async ({page, request}) => {
  await open(page, request, "&page=explorer&find=%7B%22list%22%3A%22att");
  await expect(page.locator(".notes[role=status]")).toContainText("The list in the address cannot be read, so this is the list Tasks.");
  await open(page, request, `&page=explorer&open=worker-&find=${encodeURIComponent('{"list":"things"}')}`);
  await expect(page.locator(".notes[role=status]")).toContainText('There is no list "things"');
  await expect(page.locator(".notes[role=status]")).toContainText("nothing is open");
  await page.goto("/?run=nothing-like-this");
  await expect(page.locator("main")).toContainText("This run cannot be shown");
  await page.getByRole("link", {name: "TaskVine report"}).click();
  await expect(page.locator("#runs-title")).toBeVisible();
});

// ------------------------------------------------------------------------------------------- double clicks, words and keys

test("a double click on a fact in the menu or on a row does what one click does", async ({page, request}) => {
  await open(page, request, "", "troubled");
  const fact = page.locator("nav.views a[data-key^='view fact-']").first(), steps = await page.evaluate(() => history.length);
  await fact.dblclick();
  await quiet(page);
  await expect(page.locator(".fact")).toBeVisible();
  await expect(fact).toHaveAttribute("aria-current", "true");
  expect(await page.evaluate(() => history.length)).toBe(steps + 1);
  await open(page, request, "&page=explorer");
  await page.locator(".explorer tbody td:nth-child(2)").first().dblclick();
  await expect(side(page).locator("h2")).toHaveText(/^Task /);
});

test("a dotted word in a fact tells its meaning after a click and after Enter", async ({page, request}) => {
  await open(page, request, "", "troubled");
  const facts = page.locator("nav.views a[data-key^='view fact-']");
  await facts.first().waitFor();
  for (let n = 0; n < await facts.count() && !await page.locator("main abbr[tabindex]").count(); n++) { await facts.nth(n).click(); await quiet(page); }
  const word = page.locator("main abbr[tabindex]").first(), meaning = page.locator(".meaning"), before = page.url();
  await word.click();
  await expect(meaning).toContainText(await word.getAttribute("title"));
  await page.keyboard.press("Escape");
  await expect(meaning).toBeHidden();
  await word.focus();
  await page.keyboard.press("Enter");
  await expect(meaning).toBeVisible();
  expect(page.url()).toBe(before);
});

test("the values of a chart go with its focus, and a row is one stop for the keys", async ({page, request}) => {
  await open(page, request, PICTURE);
  await plot(page).focus();
  await page.keyboard.press("ArrowRight");
  await expect(tip(page)).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(tip(page)).toBeHidden();
  await page.setViewportSize({width: 720, height: 450});
  await open(page, request, "&page=explorer&find=%7B%22list%22%3A%22attempts%22%7D");
  const first = page.locator(".explorer tbody tr").first();
  expect(await first.locator("a[tabindex='0'], button[tabindex='0']").count()).toBe(1);
  await first.locator("a").first().focus();
  for (let n = 1; n < await first.locator("a, button").count(); n++) {
    await page.keyboard.press("ArrowRight");
    await page.waitForTimeout(50);
    expect(await page.evaluate(() => { const box = document.activeElement.getBoundingClientRect(), on = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2); return document.activeElement === on || document.activeElement.contains(on); }), `${n}`).toBe(true);
  }
  await page.keyboard.press("ArrowDown");
  expect(await page.evaluate(() => document.activeElement.closest("tr").rowIndex)).toBe(2);
});
