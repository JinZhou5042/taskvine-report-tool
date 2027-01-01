// The moment panel, the details of single things, the facts, the lists and Compare, in a real browser.
import {expect, test} from "@playwright/test";

let said;
test.beforeEach(({page, baseURL}) => {
  said = [];
  page.on("console", m => said.push(m.text()));
  page.on("pageerror", e => said.push(String(e)));
  page.on("request", r => { if (!r.url().startsWith(baseURL)) said.push(`a request that leaves the machine, ${r.url()}`); });
});
test.afterEach(() => expect(said).toEqual([]));

const quiet = page => page.waitForFunction(() => document.documentElement.dataset.busy === "0");
const ids = async request => Object.fromEntries((await (await request.get("/api/v2/runs")).json()).runs.map(r => [r.name, r.id]));
async function open(page, request, rest = "", name = "恢复 one") {
  await page.goto(`/?run=${(await ids(request))[name]}${rest}`);
  await page.locator("main .card").first().waitFor();
  await quiet(page);
}
const entry = (page, name) => page.getByRole("navigation", {name: "Views of this page"}).getByRole("link", {name, exact: true});
const views = page => page.locator("nav.views a").evaluateAll(all => all.map(e => e.dataset.key.slice("view ".length)));
const conclusions = async (request, name) => (await (await request.get(`/api/v2/runs/${(await ids(request))[name]}/metrics/conclusions`)).json()).tables.main.data;
// The facts come into the menu a moment after the page
async function factsOf(page, request, name) {
  const facts = (await conclusions(request, name)).rule.map(rule => `fact-${rule}`);
  await expect.poll(async () => (await views(page)).filter(id => id.startsWith("fact-"))).toEqual(facts);
  return facts;
}
const PICTURE = "&card=what-happened";
const state = page => page.evaluate(() => Object.fromEntries(new URLSearchParams(location.search)));
const side = page => page.locator(".side");
async function clickAt(page, part, how = "click") {
  const box = await page.locator("#what-happened svg.time").first().boundingBox();
  await page.mouse[how](box.x + 60 + (box.width - 76) * part, box.y + 60);
}

test("a click on a time axis opens the moment, keeps it in the address, and a second look shows the same", async ({page, request}) => {
  await open(page, request, PICTURE);
  await expect(side(page)).toBeHidden();
  await clickAt(page, 0.5);
  await expect(side(page)).toBeVisible();
  await quiet(page);
  for (const title of ["Cores", "Attempts", "Tasks in the queue", "Transfers under way", "What happened around it"]) await expect(side(page).getByRole("heading", {name: title, exact: true})).toBeVisible();
  expect((await state(page)).open).toMatch(/^moment-/);
  const text = await side(page).innerText();
  await page.reload();
  await quiet(page);
  expect(await side(page).innerText()).toBe(text);
  expect(await page.locator(".now-at[visibility=visible]").count()).toBeGreaterThan(1);
  await side(page).getByRole("button", {name: "10 s", exact: true}).click();
  await quiet(page);
  expect((await state(page)).around).toBe("10");
  await side(page).getByRole("button", {name: "Close"}).click();
  await expect(side(page)).toBeHidden();
  expect((await state(page)).open).toBeUndefined();
});

test("a double click shows the whole run again and opens no moment", async ({page, request}) => {
  await open(page, request, `${PICTURE}&from=2&to=7`);
  await clickAt(page, 0.5, "dblclick");
  await page.waitForTimeout(400);
  await quiet(page);
  expect((await state(page)).from).toBeUndefined();
  await expect(side(page)).toBeHidden();
});

test("an event opens its line of the log and leads to the task, its worker and a file", async ({page, request}) => {
  await open(page, request, "&open=moment-3&around=60");
  const event = side(page).locator(".events li").filter({hasText: "without success"}).first();
  await event.getByRole("button", {name: /^line/}).click();
  await quiet(page);
  await expect(side(page).locator(".under pre, .under .evidence").first()).toContainText("vine_manager");
  await event.locator("a.link").filter({hasText: /^\d+$/}).first().click();
  await quiet(page);
  await expect(side(page).getByRole("heading", {name: /^(Recovery task|Task) \d+$/})).toBeVisible();
  await side(page).locator("table").first().getByRole("link", {name: /^\d+$/}).first().click();
  await quiet(page);
  await expect(side(page).getByRole("heading", {name: /^Worker \d+$/})).toBeVisible();
  await expect(side(page).getByRole("heading", {name: "Its cores over time"})).toBeVisible();
  await side(page).locator("a.link").filter({hasText: /^temp-|^file-/}).first().click();
  await quiet(page);
  await expect(side(page).getByRole("heading", {name: /^File \d+$/})).toBeVisible();
  await page.goBack();
  await quiet(page);
  await expect(side(page).getByRole("heading", {name: /^Worker \d+$/})).toBeVisible();
});

test("the moment says how many lines the log has and shows them", async ({page, request}) => {
  await open(page, request, "&open=moment-3&around=60");
  await expect(side(page)).toContainText(/The log has [\d,]+ lines in these seconds\./);
  await side(page).getByRole("button", {name: "Show them", exact: true}).click();
  await quiet(page);
  await expect(side(page).locator(".lines li").first()).toContainText("vine_manager");
  const shown = await side(page).locator(".lines li").count();
  await side(page).getByRole("button", {name: "Show more lines", exact: true}).click();
  await expect.poll(() => side(page).locator(".lines li").count()).toBeGreaterThan(shown);
});

test("a thing that does not exist says so", async ({page, request}) => {
  await open(page, request, "&open=task-99999");
  await expect(side(page)).toContainText("no task 99999");
  said = said.filter(line => !line.includes("404"));
});

test("a fact is an entry of the menu and leads to its lines", async ({page, request}) => {
  await open(page, request, "", "stopped");
  await expect(page.locator(".headline")).not.toContainText("No rule");
  await factsOf(page, request, "stopped");
  await page.locator("nav.views a[data-key^='view fact-']").first().click();
  const fact = page.locator("main .fact");
  await expect(fact.getByRole("heading").first()).toContainText("The log has no end of the manager");
  await quiet(page);
  await fact.getByRole("button", {name: /^Lines? /}).click();
  await quiet(page);
  await expect(fact.locator(".evidence, .lines").first()).toContainText("vine_manager");
  await page.reload();
  await expect(fact.getByRole("heading").first()).toContainText("The log has no end of the manager");
  await quiet(page);
});

test("all numbers of the run are one table, each with what it is", async ({page, request}) => {
  await open(page, request);
  await entry(page, "All numbers").click();
  await quiet(page);
  const run = (await ids(request))["恢复 one"], {data} = (await (await request.get(`/api/v2/runs/${run}/metrics/numbers`)).json()).tables.main, rows = page.locator("#main-numbers tbody tr");
  await expect(rows).toHaveCount(data.name.length);
  for (const text of await rows.locator("td:last-child").allInnerTexts()) expect(text).not.toBe("");
});

test("the help of a card says what it counts and how long a step is", async ({page, request}) => {
  await open(page, request, PICTURE);
  const help = page.locator("#what-happened .help"), button = page.getByRole("button", {name: "Explain Cores, attempts and workers", exact: true});
  await expect(help).toBeHidden();
  await button.click();
  await quiet(page);
  await expect(help).toBeVisible();
  await expect(help).toContainText(/Cores in each use.*Each step of the charts is .* long/s);
  await page.keyboard.press("Escape");
  await expect(help).toBeHidden();
  await expect(button).toBeFocused();
});

test("a list sorts, searches and filters, and keeps all of it in the address", async ({page, request}) => {
  await open(page, request, "&page=explorer");
  const rows = page.locator(".explorer tbody tr:not(.under)"), told = page.locator(".explorer .rows-told");
  const n = await rows.count();
  expect(n).toBeGreaterThan(3);
  await expect(told).toContainText(`${n} rows`);
  await page.getByRole("button", {name: "Submitted"}).click();
  await quiet(page);
  await expect(page.locator("th[aria-sort=descending]")).toContainText("Submitted");
  const first = await rows.first().innerText();
  await page.getByRole("button", {name: "Submitted"}).click();
  await quiet(page);
  expect(await rows.first().innerText()).not.toBe(first);
  await page.getByRole("searchbox").fill("no such words");
  await expect(page.locator(".explorer")).toContainText("No row fits.");
  await page.getByRole("searchbox").fill("");
  await expect(rows).toHaveCount(n);
  await entry(page, "Attempts").click();
  await quiet(page);
  await page.getByRole("combobox", {name: "result", exact: true}).selectOption({index: 1});
  await quiet(page);
  const less = await told.innerText();
  expect(less).toMatch(/^\d+ of \d+ rows/);
  await page.reload();
  await quiet(page);
  expect(await told.innerText()).toBe(less);
  await rows.first().getByRole("button", {name: "lines"}).click();
  await quiet(page);
  await expect(page.locator(".explorer .under")).toContainText("debug log");
  await rows.first().getByRole("button", {name: "lines"}).click();
  await expect(page.locator(".explorer .under")).toHaveCount(0);
});

test("a long list gets its next rows while it is scrolled, until all of them are there, each once", async ({page, request}) => {
  await open(page, request, `&page=explorer&find=${encodeURIComponent('{"list":"attempts"}')}`, "troubled");
  const rows = page.locator(".explorer tbody tr"), box = page.locator(".explorer .scroll"), many = Number((await page.locator(".explorer .rows-told").innerText()).split(" ")[0].replace(",", ""));
  const begin = await rows.count();
  expect(begin).toBeGreaterThan(20);
  expect(many).toBeGreaterThan(begin);
  await expect.poll(async () => { await box.evaluate(e => { e.scrollTop = e.scrollHeight; }); await quiet(page); return rows.count(); }, {intervals: [50], timeout: 25000}).toBe(many);
  const each = await rows.evaluateAll(all => all.map(row => [...row.cells].slice(0, 2).map(cell => cell.textContent).join(" ")));
  expect(new Set(each).size).toBe(many);
});

test("every list opens, also in a run without such rows", async ({page, request}) => {
  for (const name of ["恢复 one", "stopped"]) {
    await open(page, request, "&page=explorer", name);
    for (const list of ["Tasks", "Attempts", "Workers", "Connections", "Files", "Transfers", "Libraries", "Waits", "Messages"]) {
      await entry(page, list).click();
      await quiet(page);
      await expect(page.locator(".explorer h2")).toHaveText(list);
      await expect(page.locator(".explorer tbody tr, .nothing-here").first()).toBeVisible();
      expect(await page.locator("main").innerText()).not.toMatch(/undefined|NaN|\[object|\bnull\b/);
    }
  }
});

test("a log with two managers says so, and both are in the list", async ({page, request}) => {
  const log = Object.entries(await ids(request)).find(([name]) => name.startsWith("twice"))[1].split(".")[0];
  await page.goto(`/?run=${log}`);
  await expect(page.locator("#app > .notes").first()).toContainText("This log has 2 managers");
  await expect(page.getByRole("combobox", {name: "Run"}).locator("option", {hasText: "twice, run"})).toHaveCount(2);
  await quiet(page);
});

test("two runs, and a run against itself", async ({page, request}) => {
  const all = await ids(request);
  await open(page, request, "&page=compare");
  await expect(page.locator("main")).toContainText("Choose the other run at the left");
  await entry(page, "stopped").click();
  expect((await state(page)).other).toBe(all.stopped);
  await expect(page.locator("#compare-numbers tbody tr").first()).toBeVisible();
  await quiet(page);
  await expect(page.locator(".doubts")).toContainText("stops without an end");
  const [first] = await page.locator("#compare-numbers tbody tr").first().locator("td").allInnerTexts();
  await page.getByRole("button", {name: "Swap"}).click();
  await expect(page.locator("nav.views h2")).toHaveText("stopped against");
  await expect(page.locator("nav.views a[aria-current]")).toHaveText("恢复 one");
  await expect(page.locator("#compare-numbers tbody tr").first()).toBeVisible();
  await quiet(page);
  expect((await page.locator("#compare-numbers tbody tr").first().locator("td").allInnerTexts())[0]).toBe(first);
  await entry(page, "stopped, the same run").click();
  await expect(page.locator(".compared").getByText("The two runs have the same numbers.", {exact: true})).toBeVisible();
  await quiet(page);
});

for (const [width, height] of [[390, 844], [1100, 800], [1920, 1080]]) {
  test(`nothing is wider than ${width} pixels`, async ({page, request}) => {
    await page.setViewportSize({width, height});
    const other = (await ids(request)).stopped;
    for (const rest of ["&open=moment-3", "&open=task-1", "&open=worker-0", "&open=file-0", "&page=explorer", "&page=explorer&find=%7B%22list%22%3A%22transfers%22%7D", `&page=compare&other=${other}`]) {
      await open(page, request, rest);
      expect.soft(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), rest).toBeLessThanOrEqual(0);
      expect(await page.evaluate(() => { const side = document.querySelector(".side-body"); return side ? side.scrollWidth - side.clientWidth : 0; }), rest).toBeLessThanOrEqual(0);
    }
  });
}

for (const width of [1280, 1440, 1920]) test(`a panel leaves the page the width beside the menu and the clicked row in its place, ${width}`, async ({page, request}) => {
  await page.setViewportSize({width, height: 800});
  await open(page, request, "&card=last-steps");
  await page.locator("#last-steps").getByRole("button", {name: "Table", exact: true}).click();
  const link = page.locator("#last-steps .table a[data-key^='task-']").last();
  await link.scrollIntoViewIfNeeded();
  await link.click();
  await expect(side(page).locator("table").first()).toBeVisible();
  await quiet(page);
  await page.waitForTimeout(600);                 // the page looks after the row until nothing moves any more
  const at = await page.evaluate(() => {
    const box = e => e.getBoundingClientRect(), panel = box(document.querySelector(".side"));
    const wide = [...document.querySelectorAll("main > .card, main > * > .card")].map(e => box(e)).filter(b => b.width);
    return {menu: box(document.querySelector(".left")).right, panel: panel.left, end: panel.right, first: Math.min(...wide.map(b => b.left)), last: Math.max(...wide.map(b => b.right)), top: box(document.querySelector(".top")).bottom,
      cut: [...document.querySelectorAll(".side table")].filter(t => t.getBoundingClientRect().right > panel.right + 1 || t.parentElement.scrollWidth > t.parentElement.clientWidth + 1).length};
  });
  expect(at.end).toBe(width);
  expect(at.first).toBeGreaterThanOrEqual(at.menu);
  expect(at.first).toBeLessThan(at.menu + 40);
  expect(at.last).toBeGreaterThan(at.panel - 40);
  expect(at.last).toBeLessThanOrEqual(at.panel);
  expect(at.cut).toBe(0);
  const row = await link.boundingBox();
  expect(row.y).toBeGreaterThanOrEqual(at.top - 1);
  expect(row.y + row.height).toBeLessThanOrEqual(801);
});

for (const part of ["", "&from=5&to=10"]) test(`a link with a number opens as many rows, ${part || "the whole run"}`, async ({page, request}) => {
  test.setTimeout(120000);
  await page.setViewportSize({width: 1440, height: 9000});
  const links = page.locator("main a.link[title='Show these rows in Lists']:visible");
  let looked = 0;
  for (const name of ["overview", "tasks", "workers", "data"]) {
    await open(page, request, `&page=${name}${part}`);
    if (name === "overview") await factsOf(page, request, "恢复 one");
    for (const view of await views(page)) {
      await open(page, request, `&page=${name}&card=${view}${part}`);
      const texts = await links.allInnerTexts();
      for (let k = 0; k < texts.length; k++) {
        const n = /^(?:(?:Show|List) (?:the |all )?)?([\d,]*\d)(?: of [\d,]*\d)?(?!\d|[\d.,]*%)/.exec(texts[k])?.[1];
        if (!n) continue;
        await links.nth(k).click();
        await expect(page.locator(".explorer .rows-told")).not.toBeEmpty();
        await quiet(page);
        expect.soft((await page.locator(".explorer .rows-told").innerText()).split(" ")[0], `${view}, ${texts[k]}`).toBe(n);
        looked++;
        await open(page, request, `&page=${name}&card=${view}${part}`);
      }
    }
  }
  expect(looked).toBeGreaterThan(5);
});

test("a fact has the chart that it came from below it, and its machines and tasks are links", async ({page, request}) => {
  await open(page, request, "", "troubled");
  const data = await conclusions(request, "troubled"), facts = await factsOf(page, request, "troubled");
  let charts = 0;
  for (const [n, id] of facts.entries()) {
    await page.locator(`nav.views a[data-key='view ${id}']`).click();
    await quiet(page);
    await expect(page.locator("#fact-title")).toHaveText(data.title[n]);
    expect((await state(page)).card).toBe(id);
    if (!data.card[n]) continue;
    await expect(page.locator(`main .fact #${data.card[n]}`), id).toBeVisible();
    charts++;
  }
  expect(charts).toBeGreaterThan(0);
  const machine = page.locator(".fact .facts a.link").filter({hasText: "node009.example.test"});
  for (const id of facts) {
    await page.locator(`nav.views a[data-key='view ${id}']`).click();
    if (await machine.count()) break;
  }
  await machine.first().click();
  await expect(side(page).getByRole("heading").first()).toHaveText("node009.example.test");
  await quiet(page);
});

test("a card about the whole run says so only while a part is chosen", async ({page, request}) => {
  for (const id of ["last-steps", "main-numbers"]) {
    await open(page, request, `&card=${id}`);
    await expect(page.locator(".of-whole:visible")).toHaveCount(0);
    await open(page, request, `&card=${id}&from=5&to=10`);
    await expect(page.locator(`#${id} .of-whole`)).toBeVisible();
  }
});

test("a fact is about the whole run and says so while a part is chosen", async ({page, request}) => {
  await open(page, request, "&from=100&to=200", "troubled");
  const [id] = await factsOf(page, request, "troubled");
  await page.locator(`nav.views a[data-key='view ${id}']`).click();
  await quiet(page);
  await expect(page.locator("main .fact .of-whole").first()).toBeVisible();
});

test("what is the same in every row stands above the table, and the result stays a column", async ({page, request}) => {
  await open(page, request, `&page=explorer&find=${encodeURIComponent('{"list":"attempts","pick":{"result":["failed"]}}')}`);
  await expect(page.locator(".explorer thead")).toContainText("Result");
  const note = page.locator(".explorer .quiet", {hasText: "The same in every row"}), table = page.locator(".explorer table").first();
  await expect(note).toBeVisible();
  expect((await note.boundingBox()).y).toBeLessThan((await table.boundingBox()).y);
});

test("Compare begins with how the two runs ended", async ({page, request}) => {
  await open(page, request, `&page=compare&other=${(await ids(request))["troubled"]}`);
  const first = page.locator("main .compared table").first();
  await expect(first).toContainText("Tasks that succeeded");
  await expect(first.locator("thead th")).toHaveText(["恢复 one", "troubled"]);
  expect((await first.boundingBox()).y).toBeLessThan((await page.locator("#compare-cores").boundingBox()).y);
});
