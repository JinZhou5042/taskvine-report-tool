// The axis at the top of the pages.
import {expect, test} from "@playwright/test";

let said;
test.beforeEach(({page}) => { said = []; page.on("console", m => said.push(m.text())); page.on("pageerror", e => said.push(String(e))); });
test.afterEach(() => expect(said).toEqual([]));

const ONE = "恢复 one";
const quiet = page => page.waitForFunction(() => document.documentElement.dataset.busy === "0");
const runOf = async (request, name) => (await (await request.get("/api/v2/runs")).json()).runs.find(r => r.name === name);
async function open(page, request, rest = "", name = ONE) {
  const run = await runOf(request, name);
  await page.goto(`/?run=${run.id}${rest}`);
  await page.locator(".card").first().waitFor();
  await quiet(page);
  return (await runOf(request, name)).duration_s;
}
const window_ = page => page.evaluate(() => { const q = new URLSearchParams(location.search); return [q.get("from"), q.get("to")].map(t => t === null ? null : Number(t)); });
const metric = async (request, name, query = "") => (await (await request.get(`/api/v2/runs/${(await runOf(request, ONE)).id}/metrics/${name}?${query}`)).json()).tables;
const words = page => page.locator(".strip .window"), lanes = page => page.locator(".strip svg");
const grip = (page, side) => page.getByRole("slider", {name: `${side} of the time range`});
// The place of a part of the run on the screen
async function at(page, part, y = 20) {
  const {left, width, top} = await page.locator(".strip .ground").first().evaluate(e => { const {left, width} = e.getBoundingClientRect(); return {left, width, top: e.ownerSVGElement.getBoundingClientRect().top}; });
  return [left + part * width, top + y];
}
async function drag(page, from, to, {drop = true, steps = 4} = {}) {
  await page.mouse.move(...await at(page, from));
  await page.mouse.down();
  await page.mouse.move(...await at(page, to), {steps});
  if (!drop) return;
  await page.mouse.up();
  await quiet(page);
}
const near = (value, right, length) => expect(Math.abs(value - right) / length).toBeLessThan(0.01);

test("it stands on every page that follows the window, in little height, and not on Compare", async ({page, request}) => {
  for (const name of ["overview", "tasks", "workers", "data", "explorer"]) {
    await open(page, request, `&page=${name}`);
    await expect(lanes(page)).toBeVisible();
    await expect(page.locator(".lane-name")).toHaveText(["Cores in use", "No success", "Unplanned ends"]);
    expect((await page.locator(".top").boundingBox()).height).toBeLessThanOrEqual(170);
  }
  await open(page, request, "&page=compare");
  await expect(page.locator(".strip")).toHaveCount(0);
});

test("it asks three questions, and the window asks none of them again", async ({page, request}) => {
  await open(page, request, "&page=explorer");
  const asked = [];
  page.on("request", r => { if (r.url().includes("/metrics/")) asked.push(new URL(r.url()).pathname.split("/").at(-1)); });
  await page.reload();
  await page.locator(".share").first().waitFor();
  await quiet(page);
  expect(asked.filter(name => !["choices", "conclusions"].includes(name)).sort())         // the values of the filter and the facts of the menu are not of the axis
    .toEqual(["attempts_ended", "core_use", "joins_leaves"]);
  asked.length = 0;
  await drag(page, 0.2, 0.5);
  expect(asked).toEqual([]);
});

test("one moment stands at one place in the axis and in all charts", async ({page, request}) => {
  for (const width of [390, 800, 1440, 2400]) for (const view of ["overview&card=timeline&pick=timeline.small:on", "overview&card=what-happened", "workers&card=joins"]) {
    await page.setViewportSize({width, height: 900});
    await open(page, request, `&page=${view}`);
    const edges = await page.evaluate(() => [document.querySelector(".strip .ground"), ...document.querySelectorAll(".card svg.time clipPath rect")].filter(r => r.width.baseVal.value).map(r => { const left = r.ownerSVGElement.getBoundingClientRect().left + r.x.baseVal.value; return [left, left + r.width.baseVal.value]; }));
    expect(edges.length).toBeGreaterThan(1);
    for (const edge of edges) expect.soft(edge, `${width} ${view}`).toEqual(edges[0]);
    for (const {x, width: wide} of await Promise.all((await page.locator(".layers canvas").all()).map(e => e.boundingBox()))) {
      expect.soft(Math.abs(x - edges[0][0]), `${width} ${view}`).toBeLessThan(0.6);
      expect.soft(Math.abs(x + wide - edges[0][1]), `${width} ${view}`).toBeLessThan(0.6);
    }
    expect.soft(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${width} ${view}`).toBe(0);
  }
});

test("it stays in sight while the page scrolls, on a phone the lanes alone", async ({page, request}) => {
  for (const [width, most] of [[1440, 170], [390, 86]]) {
    await page.setViewportSize({width, height: 800});
    await open(page, request, "&page=overview&card=main-numbers");
    await page.evaluate(() => scrollTo(0, 900));
    await quiet(page);
    expect(await page.evaluate(() => scrollY)).toBeGreaterThan(200);
    const {y, height} = await lanes(page).boundingBox();
    expect(y).toBeGreaterThanOrEqual(0);
    expect(y + height).toBeLessThanOrEqual(most);
  }
});

test("the marks are the events of the run, and the blue is the share of the cores in use", async ({page, request}) => {
  await open(page, request);
  const ended = (await metric(request, "attempts_ended", "by=result&where=%7B%22kind%22%3A%5B%22workflow%22%5D%7D")).main.data, leaves = (await metric(request, "joins_leaves")).main.data;
  const many = (data, name) => data.count.filter((n, k) => data.series[k] === name && n).length;
  const bars = await page.locator(".strip .bars").evaluateAll(all => all.map(e => e.getAttribute("d").split("M").length - 1));
  expect(bars).toEqual([many(ended, "failed"), many(leaves, "lost")].filter(Boolean));
  expect(bars.length).toBe(2);
  const use = (await metric(request, "core_use")).main.data, values = (name, column) => use[column].filter((_, n) => use.series[n] === name);
  const empty = values("connected", "high").filter(v => !v).length;
  expect(empty).toBeGreaterThan(0);
  expect(await page.locator(".strip .no-core").count()).toBeGreaterThan(0);
  expect(await page.locator(".strip .no-core").count()).toBeLessThanOrEqual(empty);
  const most = Math.max(...values("in use", "mean").map((v, n) => v / (values("connected", "mean")[n] || Infinity)));
  const shares = await page.locator(".strip .share").evaluateAll(all => all.map(e => Number(e.getAttribute("fill").match(/(\d+)%/)?.[1] ?? (e.getAttribute("fill").includes("idle") ? 0 : 100))));
  expect(Math.max(...shares)).toBe(Math.round(100 * (0.12 + 0.88 * most)));
  await expect(lanes(page)).toHaveAttribute("aria-label", /\d+ attempts? without success and \d+ connections? that ended unplanned(, \d+ .*)?$/);
});

test("one event beside a million keeps a mark that can be seen", async ({page, request}) => {
  await page.route(/metrics\/attempts_ended/, async route => {
    const answer = await route.fetch(), found = await answer.json(), {data} = found.tables.main, first = data.series.indexOf("failed"), n = data.series.filter(name => name === "failed").length;
    data.count = data.count.map((v, k) => k === first ? 1 : k === first + n - 1 ? 1e6 : data.series[k] === "failed" ? 0 : v);
    await route.fulfill({response: answer, json: found});
  });
  await open(page, request, "&page=explorer");
  const box = await page.locator(".strip .bars").first().evaluate(e => [...e.getAttribute("d").matchAll(/M([\d.]+),([\d.]+)H([\d.]+)V([\d.]+)/g)].map(m => m.slice(1).map(Number)).map(([x0, y0, x1, y1]) => [x1 - x0, y1 - y0]));
  expect(box.length).toBe(2);
  expect(box[0][0]).toBeGreaterThanOrEqual(2.9);
  expect(box[0][1]).toBeGreaterThanOrEqual(3);
  expect(box[1][1]).toBeCloseTo(17, 1);
});

test("the mouse chooses a part, moves it, and moves its ends, and each drag is one step back", async ({page, request}) => {
  const length = await open(page, request, "&page=workers");
  await drag(page, 0.2, 0.4);
  const first = await window_(page);
  near(first[0], 0.2 * length, length);
  near(first[1], 0.4 * length, length);
  await expect(words(page)).toContainText(" of ");
  await drag(page, 0.3, 0.5, {steps: 15});
  const moved = await window_(page);
  near(moved[0], 0.4 * length, length);
  near(moved[1] - moved[0], first[1] - first[0], length);
  await drag(page, 0.6, 0.8, {steps: 15});                         // the right handle
  const wider = await window_(page);
  expect(wider[0]).toBe(moved[0]);
  near(wider[1], 0.8 * length, length);
  await drag(page, 0.4, 0.1);                                      // and the left one
  const widest = await window_(page);
  near(widest[0], 0.1 * length, length);
  expect(widest[1]).toBe(wider[1]);
  for (const before of [wider, moved, first, [null, null]]) { await page.goBack(); await quiet(page); expect(await window_(page)).toEqual(before); }
  await drag(page, 0, 0.3);                                        // the handle at the start of the whole run
  near((await window_(page))[0], 0.3 * length, length);
  const [from, to] = await window_(page);
  await page.mouse.dblclick(...await at(page, 0.5));             // closer, as on every chart
  await quiet(page);
  const closer = await window_(page);
  near(closer[1] - closer[0], (to - from) / 2, length);
  expect(closer[0]).toBeGreaterThan(from);
});

test("a handle that is moved over the other one changes places with it", async ({page, request}) => {
  const length = await open(page, request, "&page=explorer");
  await drag(page, 0.3, 0.5);
  const [, b] = await window_(page);
  await drag(page, 0.3, 0.7);
  const [c, d] = await window_(page);
  near(c, b, length);
  near(d, 0.7 * length, length);
});

test("Escape ends a drag without a trace", async ({page, request}) => {
  const length = await open(page, request, "&page=workers");
  await drag(page, 0.2, 0.4);
  const chosen = await window_(page);
  await drag(page, 0.6, 0.9, {drop: false});
  expect(await window_(page)).not.toEqual(chosen);
  await page.keyboard.press("Escape");
  await expect.poll(() => window_(page)).toEqual(chosen);
  await page.mouse.move(...await at(page, 0.7));
  await page.mouse.up();
  await quiet(page);
  expect(await window_(page)).toEqual(chosen);
  await page.goBack();
  await quiet(page);
  expect(await window_(page)).toEqual([null, null]);
  await drag(page, 0.5, 0.6);                                      // and the next drag works
  near((await window_(page))[0], 0.5 * length, length);
});

test("a click opens the moment, and a click on a handle does nothing", async ({page, request}) => {
  const length = await open(page, request, "&page=workers&from=2&to=7");
  await page.mouse.click(...await at(page, 0.5));
  await expect(page.locator(".side")).toBeVisible();
  const open_ = await page.evaluate(() => new URLSearchParams(location.search).get("open"));
  near(Number(open_.slice("moment-".length)), 0.5 * length, length);
  await expect(page.locator(".strip .now-at")).toHaveAttribute("visibility", "visible");
  await quiet(page);
  await page.getByRole("button", {name: "Close", exact: true}).click();
  await grip(page, "Start").click();
  await page.waitForTimeout(400);
  await expect(page.locator(".side")).toBeHidden();
  expect(await window_(page)).toEqual([2, 7]);
});

test("the handles are wide enough to grab, also when the part is very narrow", async ({page, request}) => {
  for (const width of [390, 1440]) {
    await page.setViewportSize({width, height: 900});
    const length = await open(page, request, "&page=explorer");
    for (const [from, to] of [[0, 1], [0.3, 0.6], [0.5, 0.501], [0.9989, 1], [0, 0.001]]) {
      await open(page, request, from || to < 1 ? `&page=explorer&from=${from * length}&to=${to * length}` : "&page=explorer");
      for (const side of ["Start", "End"]) expect((await grip(page, side).locator(".touch").boundingBox()).width).toBeGreaterThanOrEqual(24);
      // Each of them is hit at the middle of the part that the other one does not cover
      const places = await page.locator(".grip .touch").evaluateAll(all => { const [a, b] = all.map(e => e.getBoundingClientRect()); return [[(a.left + Math.min(a.right, b.left)) / 2, a.top + 20], [(Math.max(b.left, a.left) + b.right) / 2, b.top + 20]]; });
      const hit = await page.evaluate(places => places.map(([x, y]) => document.elementFromPoint(x, y)?.closest(".grip")?.getAttribute("aria-label") ?? null), places);
      expect(hit, `${width} ${from} ${to}`).toEqual(["Start of the time range", "End of the time range"]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
    }
  }
});

test("the keys move the handles, and steps that follow each other are one step back", async ({page, request}) => {
  const length = await open(page, request, "&page=explorer");
  await grip(page, "Start").focus();
  for (let n = 0; n < 3; n++) await page.keyboard.press("Shift+ArrowRight");
  const [a] = await window_(page);
  near(a, (1 - 0.9 ** 3) * length, length);
  await page.keyboard.press("ArrowLeft");
  const [b, c] = await window_(page);
  expect(b).toBeLessThan(a);
  expect(c).toBe(length);
  await expect(grip(page, "Start")).toHaveAttribute("aria-valuenow", String(b));
  await expect(grip(page, "Start")).toBeFocused();
  await page.goBack();
  await quiet(page);
  expect(await window_(page)).toEqual([null, null]);
  await grip(page, "End").focus();
  await page.keyboard.press("Shift+ArrowLeft");
  await page.keyboard.press("Shift+ArrowLeft");
  near((await window_(page))[1], 0.81 * length, length);
  await page.keyboard.press("End");
  expect(await window_(page)).toEqual([null, null]);
  await page.keyboard.press("Home");                               // as far as it goes, which leaves a short window
  const [d, e] = await window_(page);
  expect(d).toBe(0);
  expect(e).toBeGreaterThan(0);
  expect(e).toBeLessThan(0.002 * length);
  await page.keyboard.press("0");
  expect(await window_(page)).toEqual([null, null]);
  await grip(page, "Start").focus();
  await page.keyboard.press("End");
  const [f, g] = await window_(page);
  expect(g).toBe(length);
  expect(f).toBeGreaterThan(0.998 * length);
  await page.keyboard.press("Home");
  expect(await window_(page)).toEqual([null, null]);
});

test.describe("with a finger", () => {
  test.use({hasTouch: true, viewport: {width: 390, height: 844}});
  const touch = async (page, type, x, y) => {
    const client = page.touching ??= await page.context().newCDPSession(page);
    await client.send("Input.dispatchTouchEvent", {type, touchPoints: type === "touchEnd" ? [] : [{x, y}]});
  };
  async function swipe(page, [x0, y0], [x1, y1]) {
    await touch(page, "touchStart", x0, y0);
    for (let n = 1; n <= 8; n++) await touch(page, "touchMove", x0 + (x1 - x0) * n / 8, y0 + (y1 - y0) * n / 8);
    await touch(page, "touchEnd");
    await quiet(page);
  }
  test("it chooses a part and moves its ends, and a swipe down scrolls the page", async ({page, request}) => {
    const length = await open(page, request, "&card=main-numbers");             // a view that is longer than the screen
    await swipe(page, await at(page, 0.3), await at(page, 0.6));
    const [a, b] = await window_(page);
    near((b - a), 0.3 * length, 0.3 * length * 10);
    await swipe(page, await at(page, b / length), await at(page, 0.8));
    const [c, d] = await window_(page);
    expect(c).toBe(a);
    near(d, 0.8 * length, 5 * length);
    await page.goBack();
    await quiet(page);
    expect(await window_(page)).toEqual([a, b]);
    const [x, y] = await at(page, 0.1);
    await swipe(page, [x, y], [x, y - 150]);
    expect(await window_(page)).toEqual([a, b]);
    expect(await page.evaluate(() => scrollY)).toBeGreaterThan(50);
  });
});

test("the buttons zoom out and in and show the whole run, and nothing moves them", async ({page, request}) => {
  const length = await open(page, request, "&page=explorer"), names = ["Since the start", "Clock time", "Zoom out", "Zoom in", "Whole run", "Filter"];
  const button = name => page.locator(".strip").getByRole("button", {name, exact: true});
  const places = async () => Promise.all(names.map(async name => { const {x, y, width} = await button(name).boundingBox(); return [x, y, width].map(Math.round).join(); }));
  const before = await places();
  await expect(button("Zoom out")).toBeDisabled();
  await expect(button("Whole run")).toBeDisabled();
  await button("Zoom in").click();
  await quiet(page);
  const [a, b] = await window_(page);
  near(a, 0.25 * length, length);
  near(b, 0.75 * length, length);
  expect(await places()).toEqual(before);
  await button("Clock time").click();
  expect(await places()).toEqual(before);
  await page.evaluate(() => { const q = new URLSearchParams(location.search); q.set("where", JSON.stringify({kind: ["workflow"], category: ["x"]})); history.pushState(null, "", `?${q}`); dispatchEvent(new PopStateEvent("popstate")); });
  await quiet(page);
  await expect(page.locator(".chip")).toHaveCount(2);
  expect.soft(await places()).toEqual(before);
  await button("Zoom out").click();
  await quiet(page);
  expect(await window_(page)).toEqual([null, null]);
  await button("Zoom in").click();
  await button("Whole run").click();
  await quiet(page);
  expect(await window_(page)).toEqual([null, null]);
});

test("with a filter and a panel beside the page every button stays on the page", async ({page, request}) => {
  const where = encodeURIComponent(JSON.stringify({kind: ["workflow"], category: ["a long name of a category"], result: ["success"]}));
  for (const [width, rest] of [[1440, ""], [1440, "&open=moment-5"], [1110, "&open=moment-5"], [1024, ""], [740, ""], [390, ""]]) {
    await page.setViewportSize({width, height: 900});
    await open(page, request, `&page=workers&marks=clock&from=2&to=7&where=${where}${rest}`);
    const edge = await page.evaluate(() => document.querySelector("main").getBoundingClientRect().right), boxes = await page.locator(".strip-text button:visible, .unfiltered").evaluateAll(all => all.filter(e => !e.closest(".panel")).map(e => { const {left, right, top, bottom} = e.getBoundingClientRect(); return [left, right, top, bottom]; }));
    expect(boxes.length).toBeGreaterThan(10);
    boxes.forEach(([left, right, top, bottom], n) => {
      expect(left, String(width)).toBeGreaterThanOrEqual(0);
      expect(right, String(width)).toBeLessThanOrEqual(edge);
      for (const [l, r, t, b] of boxes.slice(n + 1)) expect(l >= right - 1.5 || r <= left + 1.5 || t >= bottom || b <= top, `${width} nothing lies over something else`).toBe(true);
    });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
  }
});

test("a start and an end can be typed, and a wrong one says what does not fit", async ({page, request}) => {
  const length = await open(page, request, "&page=explorer");
  const start = page.getByRole("textbox", {name: "Start of the time range"}), end = page.getByRole("textbox", {name: "End of the time range"}), wrong = page.locator(".typed-wrong");
  const type = async (a, b) => { if (await words(page).isVisible()) await words(page).click(); await start.fill(a); await end.fill(b); await end.press("Enter"); };
  await words(page).click();
  await expect(start).toBeFocused();
  await start.press("Enter");                                      // nothing was changed
  await expect(words(page)).toBeFocused();
  expect(await window_(page)).toEqual([null, null]);
  await type("2 s", "0:00:07");
  await expect(words(page)).toBeVisible();
  expect(await window_(page)).toEqual([2, 7]);
  await type("3", "3 h");                                          // a run that is shorter ends at its end
  expect(await window_(page)).toEqual([3, length]);
  await type("3.5", "");                                           // an empty field is the end of the run
  expect(await window_(page)).toEqual([3.5, length]);
  for (const [a, b, text, field] of [["soon", "7", /^Write a time such as/, start], ["3 h", "", /^The run ended after/, start], ["5", "4", /later than the start/, end], ["1:20", "", /hours or minutes/, start]]) {
    await type(a, b);
    await expect(wrong).toHaveText(text);
    await expect(field).toBeFocused();
    await expect(field).toHaveAttribute("aria-invalid", "true");
    expect(await window_(page)).toEqual([3.5, length]);
  }
  await page.keyboard.press("Escape");
  await expect(words(page)).toBeFocused();
  await expect(start).toBeHidden();
  await page.goBack();
  expect(await window_(page)).toEqual([3, length]);
});

test("the clock time holds for the words, the fields, and the marks of all charts, and stays in the address", async ({page, request}) => {
  await open(page, request, "&page=workers&card=joins&from=2&to=7");
  const run = await runOf(request, ONE), clock = t => new Date(Math.floor((run.start_epoch + run.utc_offset_s + t) * 1000)).toISOString(), marks = async () => [...new Set(await page.locator(".strip .times text, .card svg .times text").allTextContents())];
  await page.getByRole("button", {name: "Clock time"}).click();
  await quiet(page);
  await expect(page.getByRole("button", {name: "Clock time"})).toHaveAttribute("aria-pressed", "true");
  const all = await marks();
  expect(await page.locator(".card svg .times text").count()).toBeGreaterThan(2);
  for (const text of all) expect(text).toMatch(/^\d\d:\d\d(:\d\d(\.\d+)?)?$/);
  await expect(words(page)).toContainText(clock(2).slice(0, 19).replace("T", " "));
  await page.reload();
  await page.locator(".card").first().waitFor();
  await quiet(page);
  expect(await marks()).toEqual(all);
  await words(page).click();
  await page.getByRole("textbox", {name: "Start of the time range"}).fill(clock(4).slice(11, 21));
  await page.keyboard.press("Enter");
  await quiet(page);
  const [a, b] = await window_(page);
  expect(Math.abs(a - 4)).toBeLessThan(0.11);
  expect(b).toBe(7);
  await page.getByRole("button", {name: "Since the start"}).click();
  await quiet(page);
  for (const text of await marks()) expect(text).not.toContain(":");
  expect(page.url()).not.toContain("marks");
});

test("the tooltip has the numbers under the pointer with the lowest and the highest, and the charts show the same moment", async ({page, request}) => {
  const length = await open(page, request, "&page=workers&card=joins"), {data} = (await metric(request, "core_use")).main, tip = page.locator(".tooltip");
  const rows = data.series.map((series, n) => ({series, start: data.start[n], end: data.end[n], mean: data.mean[n], low: data.low[n], high: data.high[n]})).filter(r => r.series === "in use");
  const busy = rows.find(r => r.low !== r.high && r.low >= 0 && r.end - r.start > length / 400);
  await page.mouse.move(...await at(page, (busy.start + busy.end) / 2 / length));
  await expect(tip).toBeVisible();
  await expect(tip.locator("th").first()).toHaveText(/^Cores, .*% in use$/);
  const row = tip.locator("tr", {hasText: /^in use/});
  await expect(row).toContainText(`${busy.low} to ${busy.high}`);
  await expect(tip).toContainText("attempts without success");
  await expect(tip).toContainText(/unplanned ends of connections|connections (lost|closed|ended)/);
  expect((await tip.boundingBox()).y).toBeGreaterThan((await lanes(page).boundingBox()).y + 40);          // it does not lie over the lanes
  await expect(page.locator(".card .cursor[visibility=visible]").first()).toBeAttached();
  const before = rows.find(r => data.high[data.series.indexOf("connected") + rows.indexOf(r)] === 0);
  await page.mouse.move(...await at(page, (before.start + before.end) / 2 / length));
  await expect(tip).toContainText("No worker was connected");
  await page.mouse.move(5, 400);
  await expect(tip).toBeHidden();
  const chart = await page.locator(".card svg.time").first().boundingBox();
  await page.mouse.move(chart.x + chart.width / 2, chart.y + 30);
  await expect(page.locator(".strip .cursor")).toHaveAttribute("visibility", "visible");
});

test("the lanes follow the filter, and one that cannot says so", async ({page, request}) => {
  await open(page, request, "&from=2&to=7&marks=clock");           // with long words beside it
  const marks = () => page.locator(".strip .bars").evaluateAll(all => all.map(e => e.getAttribute("d"))), note = page.locator(".unfiltered"), before = await marks();
  await expect(note).toBeHidden();
  const filter = where => page.evaluate(text => { const q = new URLSearchParams(location.search); q.set("where", text); history.pushState(null, "", `?${q}`); dispatchEvent(new PopStateEvent("popstate")); }, JSON.stringify(where));
  await filter({result: ["success"], kind: ["workflow"]});
  await quiet(page);
  expect(await marks()).toEqual([before[1]]);                       // the ends of connections stay
  await expect(note).toHaveText("Unplanned ends of connections are not filtered");
  expect(await note.evaluate(e => e.scrollWidth - e.clientWidth)).toBe(0);
  await expect(note).toHaveAttribute("title", "Unplanned ends of connections cannot be limited to a result or a kind.");
  await filter({host: ["nothing has this"]});
  await quiet(page);
  expect(await marks()).toEqual([]);
  await expect(note).toBeHidden();
  await expect(page.locator(".lane-words")).toHaveText("no worker was connected");
  const again = (await metric(request, "attempts_ended", "by=result&where=%7B%22kind%22%3A%5B%22recovery%22%5D%7D")).main.data;
  await filter({kind: ["recovery"]});
  await quiet(page);
  expect((await marks()).length).toBe(1 + (again.series.includes("failed") ? 1 : 0));
});

test("when the numbers do not come it says so, and the window still works", async ({page, request}) => {
  await page.route(/metrics\/joins_leaves/, route => route.fulfill({status: 500, json: {error: {code: "broken", message: "The server made a mistake"}}}));
  await open(page, request, "&page=explorer");
  await expect(page.locator(".lane-words")).toHaveText("The server made a mistake");
  await drag(page, 0.2, 0.4);
  expect((await window_(page))[0]).toBeGreaterThan(0);
  said = said.filter(line => !line.includes("500"));
});

test("the axis is there before its numbers, and a drag goes on while they come", async ({page, request}) => {
  let free; const held = new Promise(resolve => { free = resolve; });
  await page.route(/metrics\/core_use/, async route => { await held; await route.continue(); });
  const run = await runOf(request, ONE);
  await page.goto(`/?run=${run.id}&page=explorer`);
  await expect(lanes(page)).toBeVisible();
  await drag(page, 0.2, 0.4, {drop: false});
  free();
  await page.locator(".share").first().waitFor();
  await page.mouse.move(...await at(page, 0.6));
  await page.mouse.up();
  await quiet(page);
  const length = (await runOf(request, ONE)).duration_s, [a, b] = await window_(page);
  near(a, 0.2 * length, length);
  near(b, 0.6 * length, length);
});

test("it has marks in the dark and for a print there is the chosen part in words", async ({page, request}) => {
  await page.emulateMedia({colorScheme: "dark"});
  await open(page, request, "&page=workers&from=2&to=7");
  const colours = await page.evaluate(() => [".strip .share", ".strip .no-core", ".strip .bars", ".strip .ground"].map(name => getComputedStyle(document.querySelector(name)).fill));
  expect(new Set(colours).size).toBe(4);
  await page.emulateMedia({media: "print"});
  await page.evaluate(() => dispatchEvent(new Event("beforeprint")));
  await expect(page.locator(".strip-plot")).toBeHidden();
  await expect(page.locator(".paper")).toContainText("from 2 s to 7 s");
});
