// Windows, filters and paper that leave a chart with little or nothing to draw.
import {expect, test} from "@playwright/test";
import {rested} from "./rest.mjs";

let said;
test.beforeEach(({page}) => { said = []; page.on("console", m => said.push(m.text())); page.on("pageerror", e => said.push(String(e))); });
test.afterEach(() => expect(said).toEqual([]));
const quiet = page => page.waitForFunction(() => document.documentElement.dataset.busy === "0");
async function open(page, request, name, rest) {
  const run = (await (await request.get("/api/v2/runs")).json()).runs.find(r => r.name === name);
  await page.goto(`/?run=${run.id}${rest}`);
  await page.locator(".card").first().waitFor();
  await rested(page);
  return run;
}

test("a row that is gone in the new window takes the focus with it and nothing else", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=data&card=throughput");
  const rows = page.locator("#throughput svg.time"), before = await rows.count();
  expect(before).toBeGreaterThan(0);
  // The answers without the last row, as in a window in which nothing moved on that way
  await page.route(/metrics\/(throughput|transfers_open)/, async route => {
    const answer = await route.fetch(), found = await answer.json();
    for (const table of Object.values(found.tables)) for (const column of Object.keys(table.data)) if (Array.isArray(table.data[column])) table.data[column] = [];
    for (const table of Object.values(found.tables)) table.rows = 0;
    found.total = 0;
    await route.fulfill({response: answer, json: found});
  });
  await rows.last().focus();
  await page.keyboard.press("+");
  await quiet(page);
  await expect(page.locator("#throughput .wrong")).toBeHidden();
  await expect(page.locator("#throughput")).toContainText("No data moved in this time range.");
});

test("a filter that comes before the first drawing, and a pointer over a plot without a scale, do no harm", async ({page, request}) => {
  let free; const held = new Promise(resolve => { free = resolve; });
  await page.route(/metrics\/core_states/, async route => { await held; await route.continue(); });
  const run = (await (await request.get("/api/v2/runs")).json()).runs.find(r => r.name === "troubled");
  await page.goto(`/?run=${run.id}`);
  await page.locator("#timeline .layers svg").dispatchEvent("pointermove", {clientX: 300, clientY: 300});
  await page.getByRole("button", {name: /^Filter/}).click();
  await page.locator(".panel .values-of button").first().click();
  await page.keyboard.press("Escape");
  free();
  await quiet(page);
  await expect(page.locator("#timeline .wrong").first()).toBeHidden();
  expect(await page.locator("#timeline .wrong").allTextContents()).toEqual(["", ""]);
});

test("a row without a value is one line without axes, and counts have only whole marks", async ({page, request}) => {
  const empty = page.locator("figure:has(> figcaption > .nothing)");
  let found = 0;
  for (const name of ["overview", "tasks", "workers", "data"]) {
    await open(page, request, "恢复 one", `&page=${name}&from=0&to=0.01`);
    found += await empty.count();
    expect(await empty.locator("svg").count(), name).toBe(0);
    for (const box of await Promise.all((await empty.all()).map(e => e.boundingBox()))) expect(box.height, name).toBeLessThan(60);
  }
  expect(found).toBeGreaterThan(0);
  for (const view of ["overview&card=run-overview", "tasks&card=attempts-over-time", "workers&card=worker-arrivals", "workers&card=idle-cores"]) {
    await open(page, request, "恢复 one", `&page=${view}`);
    const marks = await page.locator(`#${view.split("=")[1]} svg .values text`).allTextContents();
    expect(marks.length, view).toBeGreaterThan(0);
    for (const mark of marks) expect(mark, view).toMatch(/^[\d,]+$/);
  }
});

test("every page can be printed as soon as it rests, with its names, its colours, no controls, and nothing over the edge", async ({page, request}) => {
  test.setTimeout(240000);
  // What the browser has at the moment of the print, since it waits for no answer after it
  await page.addInitScript(() => addEventListener("beforeprint", () => queueMicrotask(() => {
    const right = document.body.getBoundingClientRect().right + 1;
    window.atPrint = {
      empty: [...document.querySelectorAll(".card")].filter(c => ![...c.querySelectorAll("svg, table, p, li")].some(e => !e.closest("header, .notes, .limits") && !e.matches(".late") && e.getClientRects().length && e.textContent.trim())).map(c => c.id),
      over: [...document.querySelectorAll("main svg, main table")].filter(e => e.getClientRects().length && e.getBoundingClientRect().right > right).map(e => e.closest(".card")?.id),
    };
  })));
  for (const name of ["troubled", "恢复 one"]) for (const part of ["overview", "tasks", "workers", "data"]) {
    await open(page, request, name, `&page=${part}`);
    const pdf = (await page.pdf({format: "Letter"})).toString("latin1");
    expect.soft(await page.evaluate(() => window.atPrint), `${name} ${part}`).toEqual({empty: [], over: []});
    expect(pdf.match(/\/Type\s*\/Page\b/g)?.length ?? 0, `${name} ${part}`).toBeGreaterThan(0);
  }
  await open(page, request, "troubled", "&card=run-overview");
  await page.emulateMedia({media: "print"});
  await expect(page.locator("main .card h2").first()).toBeVisible();
  for (const hidden of [".top", ".margin", ".actions"]) await expect(page.locator(hidden).first()).toBeHidden();
  expect(await page.locator(".swatch").first().evaluate(e => getComputedStyle(e).printColorAdjust)).toBe("exact");
});

test("the plots of the panel follow the width of the browser", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=workers&open=worker-0");
  const plot = page.locator(".side svg").first(), wide = async () => (await plot.boundingBox())?.width ?? Infinity;  // while it is drawn anew there is none
  const before = await wide();
  await page.setViewportSize({width: 1900, height: 800});
  await expect.poll(async () => { const now = await wide(); return now > before && now < 640; }).toBe(true);
});

test("the way back to another run does not ask the run that is left", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=workers&open=worker-0");
  await page.locator(".side svg").first().waitFor();
  const other = (await (await request.get("/api/v2/runs")).json()).runs.find(r => r.name === "stopped").id;
  await page.getByRole("combobox", {name: "Run", exact: true}).selectOption(other);
  await expect(page.getByRole("heading", {name: "Machines", exact: true, level: 2})).toBeVisible();
  await expect(page).toHaveTitle(/stopped/);
  await expect(page.locator(".side")).toBeHidden();
  await page.locator(".card").first().waitFor();
  const asked = [];
  page.on("request", r => asked.push(r.url()));
  await page.goBack();
  await expect(page.locator(".side svg").first()).toBeVisible();
  expect(asked.filter(url => url.includes(`/runs/${other}/details/`))).toEqual([]);
});

test("the field for the task in the middle takes one number and never makes one out of something else", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=tasks&card=groups");
  await quiet(page);
  const box = page.locator("#groups input");
  for (const text of ["1 2", "1.5", "abc"]) {
    await box.fill(text);
    await box.press("Enter");
    expect(await box.evaluate(e => e.validity.valid), text).toBe(false);
    await expect(box).toHaveValue(text);
    expect(page.url()).not.toContain("groups.task");
  }
  await box.fill("1");
  await box.press("Enter");
  await expect(page).toHaveURL(/groups\.task%3A1/);
});
