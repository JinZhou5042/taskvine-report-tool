// What the lists find, how it says it, and the ways from a number to its rows.
import {expect, test} from "@playwright/test";
import {rested} from "./rest.mjs";

let said;
test.beforeEach(({page}) => { said = []; page.on("pageerror", e => said.push(String(e))); });
test.afterEach(() => expect(said).toEqual([]));

const quiet = page => page.waitForFunction(() => document.documentElement.dataset.busy === "0");
const ids = async request => Object.fromEntries((await (await request.get("/api/v2/runs")).json()).runs.map(r => [r.name, r.id]));
async function open(page, request, rest = "", name = "恢复 one") {
  await page.goto(`/?run=${(await ids(request))[name]}${rest}`);
  await page.locator("main").locator(":is(.card, .against):visible").first().waitFor();
  await rested(page);
}
const find = what => `&find=${encodeURIComponent(JSON.stringify(what))}`;
const told = page => page.locator(".explorer .rows-told"), rows = page => page.locator(".explorer tbody tr:not(.under)");
const column = async (page, name) => { const n = (await page.locator(".explorer thead th").allInnerTexts()).findIndex(text => text.startsWith(name)); return rows(page).locator(`td:nth-child(${n + 1})`).allInnerTexts(); };

test("a number in the search says what it means, and what else has its digits", async ({page, request}) => {
  await open(page, request, find({list: "workers", search: "1"}), "troubled");
  await expect(told(page)).toContainText("those of worker 1");
  await expect(rows(page)).toHaveCount(1);
  await expect(page.locator(".ways").first()).toContainText(/ha(s|ve) 1 in a name or another word/);
  await page.getByRole("button", {name: "Show them"}).click();
  await quiet(page);
  await expect(told(page)).toContainText("with \"1\".");
  await open(page, request, find({list: "workers", search: "009"}), "troubled");
  await expect(rows(page)).toHaveCount(1);
  await expect(page.locator(".explorer tbody")).toContainText("node009.example.test");
});

test("a number in Transfers is a file, and a task finds the transfers of its files", async ({page, request}) => {
  await open(page, request);                     // the server has read the run by then
  const run = (await ids(request))["恢复 one"], {data} = await (await request.get(`/api/v2/runs/${run}/tables/task_files?size=1000`)).json(), moved = (await (await request.get(`/api/v2/runs/${run}/tables/transfers?size=1000`)).json()).data.file;
  const task = data.task[data.file.findIndex(file => moved.includes(file))], files = data.file.filter((_, n) => data.task[n] === task);
  await open(page, request, find({list: "transfers", search: String(task)}));
  await expect(page.locator(".ways").first()).toContainText("A number is a file here.");
  await page.getByRole("button", {name: `Look for task ${task}`}).click();
  await quiet(page);
  await expect(told(page)).toContainText(`those of the files of task ${task}`);
  const n = Number((await told(page).innerText()).split(" ")[0]);
  expect(n).toBeGreaterThanOrEqual(moved.filter(file => files.includes(file)).length);
});

test("rows outside of the time range are named, and one click searches the whole run", async ({page, request}) => {
  await open(page, request, `${find({list: "tasks", search: "task 1"})}&from=0&to=0.000001`);
  await expect(page.locator(".explorer")).toContainText("No row fits.");
  await expect(page.locator(".ways").nth(1)).toContainText("1 row of the whole run fits the search, outside of the time range or the filter.");
  await page.getByRole("button", {name: "Search the whole run"}).click();
  await quiet(page);
  await expect(rows(page)).toHaveCount(1);
  expect(new URL(page.url()).searchParams.get("from")).toBe(null);
});

test("the lines of a task have the reasons of its attempts, and a button copies them", async ({page, request, context}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await open(page, request, find({list: "tasks", sort: "-failed_attempts"}));
  await rows(page).first().getByRole("button", {name: "lines"}).click();
  await quiet(page);
  const under = page.locator(".explorer .under");
  await expect(under).toContainText("attempt 1 failed, ");
  await expect(under.locator("code").first()).toBeVisible();
  await expect(under.locator(".lines").first().locator("code").first()).toBeVisible();   // each place of the log loads on its own
  const first = await under.locator(".lines").first().locator("code").allInnerTexts();
  await under.getByRole("button", {name: "Copy these lines"}).first().click();
  await expect(under.getByRole("button", {name: "Copied"})).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(first.join("\n"));
});

test("the longest run is two clicks away, and is named where the times are", async ({page, request}) => {
  await open(page, request);
  await page.getByRole("navigation", {name: "Pages"}).getByRole("link", {name: "Tasks"}).click();
  await page.getByRole("link", {name: "All Tasks", exact: true}).click();
  await page.getByRole("button", {name: "Longest run"}).click();
  await quiet(page);
  const [longest] = await column(page, "Longest run"), [task] = await column(page, "Task");
  await open(page, request, find({list: "attempts", sort: "-ran_s"}));
  expect((await column(page, "Running time"))[0]).toBe(longest);
  expect((await column(page, "Task"))[0]).toBe(task);
  await open(page, request, "&page=tasks&card=times");
  const sentence = page.locator("#times [data-what=execution] .longest");
  await expect(sentence).toContainText(/The longest one is .*, attempt \d+ of task \d+\./);
  await sentence.getByRole("link").first().click();
  await expect(page.locator(".side h2")).toContainText(/^Task \d+, attempt/);
});

for (const what of ["execution", "waiting", "response", "time until lost", "retrieval"]) for (const part of ["", "&from=5&to=10"]) test(`a click on a bar of ${what} opens as many rows, ${part || "the whole run"}`, async ({page, request}) => {
  await page.setViewportSize({width: 1440, height: 2400});
  await open(page, request, `&page=tasks&card=times${part}`);
  const plot = page.locator(`#times [data-what="${what}"] svg.still`);
  if (!await plot.count()) return;
  for (const n of [0, await plot.locator("rect").count() - 1]) {
    const box = await plot.locator("rect").nth(n).boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height - 1);
    const count = await page.locator(".tooltip td.number").first().innerText();
    await page.mouse.click(box.x + box.width / 2, box.y + box.height - 1);
    await quiet(page);
    expect((await told(page).innerText()).split(" ")[0]).toBe(count);
    await expect(page.locator(".explorer .chip").first()).toContainText(" to ");
    await page.goBack();
    await rested(page);
  }
});

test("the clock time reaches the tables, the panel, the tooltips and the sentences", async ({page, request}) => {
  const clock = /^(\w{3} \d+ )?\d\d:\d\d:\d\d/;
  await open(page, request, find({list: "tasks"}));
  const before = (await column(page, "Submitted"))[0];
  expect(before).not.toMatch(clock);
  await page.getByRole("button", {name: "Clock time"}).click();
  await quiet(page);
  expect((await column(page, "Submitted"))[0]).toMatch(clock);
  expect((await column(page, "Longest run"))[0]).not.toMatch(clock);              // a length stays a length
  await open(page, request, "&card=run-overview&marks=clock&open=moment-5");
  await expect(page.locator(".side h2")).toHaveText(/^At (\w{3} \d+ )?\d\d:\d\d:\d\d/);
  await expect(page.locator(".side")).toContainText("5 s after the start");
  await page.locator("#run-overview svg.time").first().scrollIntoViewIfNeeded();
  const plot = await page.locator("#run-overview svg.time").first().boundingBox();
  await page.mouse.move(plot.x + plot.width / 2, plot.y + plot.height / 2);
  await expect(page.locator(".tooltip-title")).toHaveText(clock);
  await expect(page.locator(".tooltip")).toContainText("after the start");
});

test("a link of a fact that leaves the chosen time says which time it leads to", async ({page, request}) => {
  // The time in the address of each link, and the words that can be seen on it
  const links = async () => {
    const facts = page.locator("a.fact-of"), out = [];
    await facts.first().waitFor();
    for (let n = 0; n < await facts.count(); n++) {
      await facts.nth(n).click();
      await quiet(page);
      for (const a of await page.locator(".facts .links a").all()) { const to = new URL(await a.evaluate(a => a.href)).searchParams; out.push({text: await a.innerText(), from: to.get("from"), to: to.get("to")}); }
    }
    return out;
  };
  await open(page, request, "", "troubled");
  const all = await links();
  expect(all.length).toBeGreaterThan(0);
  for (const {text} of all) expect(text).not.toContain("whole run");
  await open(page, request, "&from=100&to=200", "troubled");
  const some = await links();
  expect(some.filter(({from}) => from === null).length).toBeGreaterThan(0);
  for (const {text, from, to} of some) {
    if (from === null) expect(text).toMatch(/, whole run$/);
    else if (from === "100" && to === "200") expect(text).not.toMatch(/whole run| from .* to /);
    else expect(text).toMatch(/^Show only .* to /);
  }
});

test("without the server a list keeps its rows, asks no more by itself, and goes on from where it was", async ({page, request}) => {
  const run = (await ids(request))["troubled"], real = await (await request.get(`/api/v2/runs/${run}/tables/tasks?size=1`)).json();
  let asked = 0, down = true;
  // The run is small, so its rows come many times
  await page.route(/\/tables\/tasks\?/, async route => {
    const start = Number(new URL(route.request().url()).searchParams.get("start") ?? 0);
    if (start && down) { asked++; await route.abort(); return; }
    await route.fulfill({json: {...real, rows: 200, matched: 600, total: 600, same: {}, data: Object.fromEntries(Object.entries(real.data).map(([name, [value]]) => [name, Array(200).fill(value)]))}});
  });
  await open(page, request, find({list: "tasks"}), "troubled");
  await page.locator(".explorer .scroll").evaluate(box => { box.scrollTop = box.scrollHeight; });
  await expect(page.locator(".trouble")).toBeVisible();
  await page.waitForTimeout(400);
  expect(asked).toBeLessThan(4);
  await expect(rows(page)).toHaveCount(200);
  down = false;
  await page.getByRole("button", {name: "Try again"}).first().click();
  await expect.poll(() => rows(page).count()).toBeGreaterThan(200);
});

test("Back brings the words of the search back, and the order keeps the heads where they are", async ({page, request}) => {
  await open(page, request, find({list: "tasks"}));
  const search = page.getByRole("searchbox", {name: "Search in this list"}), head = page.locator('.explorer [data-key="sort attempts"]');
  const before = (await head.boundingBox()).x;
  await head.click();
  await quiet(page);
  expect(Math.abs((await head.boundingBox()).x - before)).toBeLessThan(6);
  await page.goBack();
  await open(page, request, find({list: "tasks", search: "nothing like this"}));
  await search.focus();
  await page.getByRole("link", {name: "All Attempts", exact: true}).click();
  await search.focus();
  await page.goBack();
  await expect(search).toHaveValue("nothing like this");
});
