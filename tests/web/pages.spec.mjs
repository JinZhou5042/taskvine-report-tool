import {readFileSync} from "node:fs";
import {expect, test} from "@playwright/test";
import {rested} from "./rest.mjs";

let said;
test.beforeEach(({page, baseURL}) => {
  said = [];
  page.on("console", m => said.push(m.text()));
  page.on("pageerror", e => said.push(String(e)));
  page.on("request", r => { if (!r.url().startsWith(baseURL)) said.push(`a request that leaves the machine, ${r.url()}`); });
});
test.afterEach(() => expect(said).toEqual([]));

// Some cards ask for their numbers only in the frame after they came on the screen
const quiet = async page => {
  await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(done)))));
  await page.waitForFunction(() => document.documentElement.dataset.busy === "0");
};
const ids = async request => Object.fromEntries((await (await request.get("/api/v2/runs")).json()).runs.map(r => [r.name, r.id]));
async function open(page, request, name = "恢复 one", rest = "") {
  await page.goto(`/?run=${(await ids(request))[name]}${rest}`);
  await page.locator(".card").first().waitFor();
  await rested(page);
}
const window = page => page.evaluate(() => { const q = new URLSearchParams(location.search); return [q.get("from"), q.get("to")].map(t => t === null ? null : Number(t)); });
// The entries of the menu in the margin, and the one that is marked since its card is being read.  On a narrow screen they are in one select
const entry = (page, id) => page.locator(`nav.views a[data-key="view ${id}"]`);
const entries = page => page.locator("nav.views a:not(.fact-of, [data-key^=\"view list-\"])").evaluateAll(all => all.map(a => a.dataset.key.replace("view ", "")));
const marked = page => page.locator("nav.views a[aria-current=true]").evaluateAll(all => all.map(a => a.dataset.key.replace("view ", "")));
const cardsOf = page => page.locator("main .card").evaluateAll(all => all.map(c => c.id));
const conclusions = async (request, run) => (await (await request.get(`/api/v2/runs/${run}/metrics/conclusions`)).json()).tables;
// The facts come into the menu a moment after the page, and a run without one has no title for them
async function factsThere(page) {
  const {main} = await conclusions(page.request, new URL(page.url()).searchParams.get("run"));
  await expect(page.locator("a.fact-of")).toHaveCount(main.rows);
}
async function show(page, id) {
  if (await page.locator("nav.views").isVisible()) await entry(page, id).click();
  else await page.locator(".views-short").selectOption(id);
  await rested(page);
  await expect(page.locator(`#${id}`)).toBeInViewport();
}
const toPage = (page, name) => page.locator("nav.pages-of").getByRole("link", {name, exact: true}).click();
const button = (card, name) => card.locator(".actions").getByRole("button", {name, exact: true});
const PICTURE = "&card=run-overview";
const plot = page => page.locator("#run-overview svg.time").first();
// A drag on the axis or on a plot, with a key that is held
const drag = async (page, target, from, to, key = null) => {
  if (key) await page.keyboard.down(key);
  const box = await target.boundingBox(), y = box.y + box.height / 2;
  await page.mouse.move(box.x + box.width * from, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * (from + to) / 2, y);
  await page.mouse.move(box.x + box.width * to, y);
  await page.mouse.up();
  await page.keyboard.up("Shift");
  await quiet(page);
};

test("the list, a run, and the way back", async ({page}) => {
  await page.goto("/");
  await expect(page.getByRole("heading", {name: "Runs"})).toBeVisible();
  await expect.poll(() => page.locator(".run-of").count()).toBeGreaterThan(4);         // a log with two managers is one row until it was read
  await page.locator(".run-of").filter({has: page.getByText("恢复 one", {exact: true})}).click();
  await expect(page.getByRole("heading", {name: "Task Execution Details"})).toBeVisible();
  await expect(page.locator(".headline")).toContainText("tasks");
  await quiet(page);
  await toPage(page, "Tasks");
  await expect(page.getByRole("heading", {name: "Attempt Outcomes"})).toBeVisible();
  await quiet(page);
  await page.goBack();
  await expect(page.getByRole("heading", {name: "Task Execution Details"})).toBeVisible();
  await quiet(page);
  await page.goBack();
  await expect(page.getByRole("heading", {name: "Runs"})).toBeVisible();
});

test("a log that cannot be read says why", async ({page, request}) => {
  await page.goto(`/?run=${(await ids(request)).broken}`);
  await expect(page.locator("main")).toContainText("no line of a TaskVine manager");
  await expect(page.getByRole("button", {name: "Try again"})).toBeVisible();
  said = said.filter(line => !line.includes("422"));              // the browser writes this line by itself
});

test("a run that does not exist says so", async ({page}) => {
  await page.goto("/?run=nothing");
  await expect(page.locator("main")).toContainText("There is no run nothing here.");
  said = said.filter(line => !line.includes("404"));
});

test("names from a log stay text", async ({page, request}) => {
  await open(page, request, "<img src=x onerror=window.hacked=1>");
  expect(await page.evaluate(() => [window.hacked, document.querySelectorAll("img:not(.name img)").length])).toEqual([undefined, 0]);
  await expect(page).toHaveTitle(/<img src=x/);
});

test("a log without an end is marked", async ({page, request}) => {
  await open(page, request, "stopped");
  await expect(page.locator(".notes .alert").first()).toContainText("stops without an end of the manager");
});

test("the window is chosen by dragging, and everything follows it", async ({page, request}) => {
  await open(page, request, "恢复 one", PICTURE);
  const words = page.locator("#run-overview figcaption").first(), first = await words.innerText();
  await expect(page.getByRole("button", {name: "Whole run", exact: true})).toBeDisabled();
  await drag(page, plot(page), 0.3, 0.6, "Shift");
  const [a, b] = await window(page);
  expect(b - a).toBeGreaterThan(0);
  expect(await words.innerText()).not.toBe(first);
  await expect(page.locator(".strip .window")).toContainText(" of ");       // how long the part is, and the run
  await page.reload();
  await quiet(page);
  expect(await window(page)).toEqual([a, b]);
  await toPage(page, "Tasks");
  await quiet(page);
  expect(await window(page)).toEqual([a, b]);                     // it stays on the next page
  await drag(page, page.locator(".strip svg"), 0.1, 0.2);         // beside the window, so a new one
  const [c, d] = await window(page);
  expect(d).toBeLessThan(a);
  const frame = page.locator(".strip .frame");
  await drag(page, frame, 0.5, 2.5);                              // inside the window, so it moves
  const [e, f] = await window(page);
  expect(e).toBeGreaterThan(c);
  expect(Math.abs((f - e) - (d - c))).toBeLessThan(0.02 * (d - c));
  await page.goBack();
  await quiet(page);
  expect(await window(page)).toEqual([c, d]);
  await page.getByRole("button", {name: "Whole run", exact: true}).click();
  await quiet(page);
  expect(await window(page)).toEqual([null, null]);
  await toPage(page, "Overview");
  await show(page, "run-overview");
  expect(await words.innerText()).toBe(first);
});

test("while the window is dragged the server is not asked at every step, and in the end it is asked for the last window", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=tasks");
  const frame = page.locator(".strip svg"), box = await frame.boundingBox(), y = box.y + box.height / 2, asked = new Set();
  page.on("request", r => { const q = new URL(r.url()).searchParams; if (r.url().includes("/metrics/") && q.has("from")) asked.add(`${q.get("from")} ${q.get("to")}`); });
  await page.mouse.move(box.x + box.width * 0.3, y);
  await page.mouse.down();
  for (let n = 1; n <= 40; n++) await page.mouse.move(box.x + box.width * (0.3 + 0.01 * n), y);
  await page.mouse.up();
  await quiet(page);
  const [a, b] = await window(page), last = [...asked].at(-1).split(" ").map(Number);
  expect(asked.size).toBeLessThan(10);
  expect(Math.abs(last[0] - a) + Math.abs(last[1] - b)).toBeLessThan(0.01 * (b - a));
  await expect(page.locator(".card.old")).toHaveCount(0);
});

test("a drag moves what a chart shows by as much as the pointer, and is one step back", async ({page, request}) => {
  await open(page, request, "恢复 one", PICTURE);
  await drag(page, plot(page), 0.4, 0.6);
  expect(await window(page)).toEqual([null, null]);               // the whole run has no place to go
  await drag(page, plot(page), 0.3, 0.6, "Shift");
  const [a, b] = await window(page), inner = await plot(page).evaluate(svg => svg.querySelector("clipPath rect").getBoundingClientRect().width || Number(svg.querySelector("clipPath rect").getAttribute("width"))), box = await plot(page).boundingBox();
  await drag(page, plot(page), 0.5, 0.6);
  const [c, d] = await window(page);
  expect(Math.abs((a - c) / (b - a) - 0.1 * box.width / inner)).toBeLessThan(0.01);
  expect(Math.abs((d - c) - (b - a))).toBeLessThan(0.01 * (b - a));
  expect(new URL(page.url()).searchParams.get("open")).toBeNull();
  await page.goBack();
  await quiet(page);
  expect(await window(page)).toEqual([a, b]);
});

test("the timeline grows in time and rows around the pointer, moves with a drag, and goes back with a double click", async ({page, request}) => {
  await open(page, request, "troubled");
  const lanes = () => new URL(page.url()).searchParams.get("lanes")?.split(",").map(Number) ?? null, canvas = page.locator(".timeline canvas"), wheel = async (x, y, by, key = "Control") => { await page.mouse.move(x, y); if (key) await page.keyboard.down(key); await page.mouse.wheel(0, by); if (key) await page.keyboard.up(key); await quiet(page); };
  const box = await canvas.boundingBox(), [x, y] = [box.x + box.width * 0.4, box.y + box.height * 0.4];
  for (let n = 0; n < 12 && !lanes(); n++) await wheel(x, y, -100);
  const [l, h] = lanes(), [a, b] = await window(page), now = await canvas.boundingBox();
  expect(a).toBeGreaterThan(0);
  await page.mouse.move(x, now.y + now.height / 2);
  await page.mouse.down();
  await page.mouse.move(x + 60, now.y + now.height / 2 - 30, {steps: 5});
  await page.mouse.up();
  await quiet(page);
  const [c, d] = await window(page), moved = lanes(), up = Math.min(30 / now.height * (h - l), moved[0] - l + 1e9);
  expect(Math.abs((a - c) / (b - a) - 60 / now.width)).toBeLessThan(0.01);
  expect(Math.abs((d - c) - (b - a))).toBeLessThan(0.01 * (b - a));
  expect(moved[1] - moved[0]).toBeCloseTo(h - l, 1);
  expect(moved[0]).toBeGreaterThanOrEqual(l);
  expect(moved[0] - l).toBeLessThan(up + 0.02);
  await wheel(box.x - 20, now.y + now.height / 2, -100);             // over the numbers at the left only the rows
  expect(await window(page)).toEqual([c, d]);
  await page.reload();
  await quiet(page);
  expect(lanes()).not.toBeNull();
  await page.getByRole("button", {name: "Whole run", exact: true}).click();
  await quiet(page);
  expect([lanes(), ...await window(page)]).toEqual([null, null, null]);
});

test("wheel, double click and keys", async ({page, request}) => {
  await open(page, request, "恢复 one", PICTURE);
  const box = await plot(page).boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + 40);
  await page.mouse.wheel(0, -200);
  await quiet(page);
  expect(await window(page)).toEqual([null, null]);               // a plain wheel belongs to the page
  await page.mouse.wheel(0, 200);
  await expect.poll(async () => (await plot(page).boundingBox()).y).toBe(box.y);
  await page.keyboard.down("Control");
  await page.mouse.wheel(0, -200);
  await page.keyboard.up("Control");
  await quiet(page);
  const [a, b] = await window(page);
  expect(a).toBeGreaterThan(0);
  await expect.poll(async () => Math.abs((await plot(page).boundingBox()).y - box.y), {timeout: 2000}).toBeLessThan(3);           // the plot stays under the pointer
  await page.mouse.dblclick(box.x + box.width / 2, box.y + 40);
  await quiet(page);
  const [near, far] = await window(page);
  expect((far - near) / (b - a)).toBeCloseTo(0.5, 1);
  await page.getByRole("button", {name: "Whole run", exact: true}).click();
  await quiet(page);
  expect(await window(page)).toEqual([null, null]);
  await plot(page).focus();
  await page.keyboard.press("+");
  await quiet(page);
  await page.keyboard.press("Shift+ArrowRight");
  await quiet(page);
  const [c, d] = await window(page);
  expect(c).toBeGreaterThan(0);
  expect(await page.evaluate(() => document.activeElement.classList.contains("time"))).toBe(true);
  await page.keyboard.press("ArrowRight");
  await expect(page.locator(".tooltip")).toBeVisible();
  await page.keyboard.press("0");
  await quiet(page);
  expect([d > c, ...await window(page)]).toEqual([true, null, null]);
  await toPage(page, "Tasks");
  await quiet(page);
  const grip = page.getByRole("slider", {name: "Start of the time range"});
  await grip.focus();
  await page.keyboard.press("Shift+ArrowRight");
  await quiet(page);
  expect((await window(page))[0]).toBeGreaterThan(0);
});

test("the pointer shows the values of its bucket in all rows", async ({page, request}) => {
  await open(page, request, "恢复 one", PICTURE);
  const box = await plot(page).boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + 40);
  const tip = page.locator(".tooltip");
  await expect(tip).toBeVisible();
  await expect(tip.locator("th")).toHaveText(["Cores", "Attempts that ended", "Workers"]);
  await expect(page.locator("#run-overview .cursor[visibility=visible]")).toHaveCount(3);
  await expect(page.locator(".strip .cursor")).toHaveAttribute("visibility", "visible");
  const title = await tip.locator(".tooltip-title").innerText();
  await page.mouse.move(box.x + box.width / 4, box.y + 40);
  await expect(tip.locator(".tooltip-title")).not.toHaveText(title);
  await page.mouse.move(box.x + box.width / 2, box.y - 60);
  await expect(tip).toBeHidden();
});

test("lines are switched off and shown alone", async ({page, request}) => {
  await open(page, request, "恢复 one", PICTURE);
  const buttons = page.locator("#run-overview .legend").first().getByRole("button"), n = await buttons.count(), pressed = () => buttons.evaluateAll(all => all.filter(b => b.getAttribute("aria-pressed") === "true").length);
  await buttons.first().click();
  expect(await pressed()).toBe(1);
  await expect(buttons.first()).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await quiet(page);
  expect(await pressed()).toBe(1);
  await buttons.first().click();
  expect(await pressed()).toBe(n);
  await buttons.first().click({modifiers: ["Control"]});
  expect(await pressed()).toBe(n - 1);
  await buttons.first().click({modifiers: ["Control"]});
  expect(await pressed()).toBe(n);
  await buttons.first().click();
  await buttons.first().click({modifiers: ["Control"]});          // the last one brings all of them back
  expect(await pressed()).toBe(n);
});

test("the help of a card says where its numbers come from", async ({page, request}) => {
  await open(page, request, "恢复 one", PICTURE);
  const card = page.locator("#run-overview");
  await button(card, "Explain Cores, Attempts and Workers over Time").click();
  await expect(card.locator(".help")).toContainText("Cores in each state of the timeline");
  await expect(card.locator(".help code").first()).toBeVisible();
});

test("a chart that cannot get its numbers says so and can try again", async ({page, request}) => {
  await page.route("**/metrics/load?**", route => route.fulfill({status: 500, contentType: "application/json", body: JSON.stringify({error: {code: "broken", message: "The server made a mistake"}})}));
  await open(page, request, "恢复 one", "&page=tasks&card=attempts-over-time");
  const wrong = page.locator("#attempts-over-time > .wrong");
  await expect(wrong).toContainText("could not be loaded");
  const trouble = page.getByRole("alert");
  await expect(trouble).toContainText("The report server had an error (500)");
  await expect(trouble).toContainText("The server made a mistake");
  await page.unroute("**/metrics/load?**");
  await trouble.getByRole("button", {name: "Try again"}).click();
  await expect(wrong).toBeHidden();
  await expect(trouble).toBeHidden();
  await expect(page.locator("#attempts-over-time svg.time").first()).toBeVisible();
  said = said.filter(line => !line.includes("500"));
});

test("a newer version of the log is opened by itself", async ({page, request}) => {
  await open(page, request, "恢复 one", PICTURE);
  let once = true;
  await page.route("**/metrics/**", route => {
    if (!once) return route.continue();
    once = false;
    return route.fulfill({status: 409, contentType: "application/json", body: JSON.stringify({error: {code: "changed", message: "changed"}})});
  });
  await drag(page, plot(page), 0.4, 0.8, "Shift");
  await quiet(page);
  await expect(plot(page)).toBeVisible();
  await expect(page.locator(".wrong:visible")).toHaveCount(0);
  said = said.filter(line => !line.includes("409"));
});

// ------------------------------------------------------------------------------------------------- the timeline of the tasks

const timeline = async (page, request, rest = "") => {
  await open(page, request, "恢复 one", rest);
  await page.locator(".timeline").evaluate(e => scrollTo(0, e.getBoundingClientRect().top + scrollY - 200));
};
const where = page => page.evaluate(() => JSON.parse(new URLSearchParams(location.search).get("where") || "{}"));

// The places of the picture that have the colour of a state, read from the canvas
const places = (page, name) => page.locator(".timeline canvas").evaluate((canvas, name) => {
  const probe = document.body.appendChild(document.createElement("i"));
  probe.style.color = `var(--${name})`;
  const colour = getComputedStyle(probe).color.match(/\d+/g).map(Number), copy = new OffscreenCanvas(canvas.width, canvas.height).getContext("2d", {willReadFrequently: true}), out = [], box = canvas.getBoundingClientRect();
  probe.remove();
  copy.drawImage(canvas, 0, 0);
  const {data} = copy.getImageData(0, 0, canvas.width, canvas.height);
  for (let n = 0; n < data.length; n += 4) if (colour.every((v, k) => data[n + k] === v)) out.push([box.x + (n / 4 % canvas.width + 0.5) * box.width / canvas.width, box.y + (Math.floor(n / 4 / canvas.width) + 0.5) * box.height / canvas.height]);
  return out;
}, name);

test("the timeline finds the attempt under the pointer, and a click leads to its lines in the log", async ({page, request}) => {
  await timeline(page, request);
  const failed = await places(page, "failed");
  expect(failed.length).toBeGreaterThan(20);
  const [x, y] = failed[failed.length >> 1], tip = page.locator(".tooltip");
  await page.mouse.move(x, y);
  await expect(tip).toBeVisible();
  await expect(tip.locator(".tooltip-title")).toContainText("Failed after");
  await expect(tip).toContainText("Machine");
  expect(await tip.innerText()).not.toMatch(/null|undefined|NaN/);
  const task = (await tip.innerText()).match(/Task\s+([\d,]+), attempt (\d+)/);
  await page.mouse.click(x, y);
  const details = page.locator(".side");
  await expect(details.locator("h2")).toContainText(`Task ${task[1]}, attempt ${task[2]} of`);
  await quiet(page);
  await expect(details.locator(".lines .this").first()).toContainText(`Task ${task[1].replaceAll(",", "")} state change: READY (1) to RUNNING (2)`);
  expect(await details.innerText()).not.toMatch(/null|undefined|NaN/);
  const n = new URL(page.url()).searchParams.get("open").replace("attempt-", "");
  const {columns, rows, data} = await (await request.get(`/api/v2/runs/${(await ids(request))["恢复 one"]}/tables/attempts?where=${encodeURIComponent(JSON.stringify({attempt: [Number(n)]}))}`)).json();
  expect([rows, data.task[0], data.try[0], data.result[0]]).toEqual([1, Number(task[1].replaceAll(",", "")), Number(task[2]), "failed"]);
  expect(columns).toBeTruthy();
  await details.getByRole("button", {name: "Show more lines around it"}).first().click();
  await expect(details.locator(".lines").first().locator("li")).not.toHaveCount(5);
  await page.reload();
  await quiet(page);
  await expect(details.locator("h2")).toContainText(`Task ${task[1]}, attempt ${task[2]} of`);
  await details.getByRole("button", {name: "Close"}).click();
  await expect(details).toBeHidden();
  expect(new URL(page.url()).searchParams.get("open")).toBe(null);
});

test("the rows of the timeline have three orders, and the keys reach every attempt", async ({page, request}) => {
  await timeline(page, request);
  const label = () => page.locator(".timeline svg.time").getAttribute("aria-label"), compact = await label();
  await page.getByRole("button", {name: "First connection", exact: true}).click();
  await quiet(page);
  expect(await label()).not.toBe(compact);
  expect(new URL(page.url()).searchParams.get("rows")).toBe("join");
  await page.getByRole("button", {name: "Machine", exact: true}).click();
  await quiet(page);
  expect((await places(page, "failed")).length).toBeGreaterThan(20);
  await page.getByRole("button", {name: "Compact"}).click();
  await quiet(page);
  expect(await label()).toBe(compact);
  await page.locator(".timeline svg").focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.locator(".tooltip")).toBeVisible();
  await page.keyboard.press("ArrowDown");
  await expect(page.locator(".tooltip")).toBeVisible();
});

test("a state that is switched off by its name is empty in the timeline, and a click on another one shows only that", async ({page, request}) => {
  await timeline(page, request);
  const part = name => page.locator(`.timeline .legend [data-key="timeline.cores.${name}"]`), many = async () => Promise.all(["failed", "success"].map(async name => (await places(page, name)).length)), [failed, good] = await many();
  await part("failed").click({modifiers: ["Control"]});
  await quiet(page);
  await expect.poll(many).toEqual([0, good]);
  await part("failed").click({modifiers: ["Control"]});
  await expect.poll(many).toEqual([failed, good]);
  await part("failed").click();
  await expect.poll(many).toEqual([failed, 0]);
  await part("failed").click();
  await expect.poll(many).toEqual([failed, good]);
  // With the colours of the reasons the part of the failed attempts in the bar is all of them
  const bar = name => page.locator(`.timeline .core-time [data-part="${name}"]`), lost = part("worker lost");
  await page.getByRole("button", {name: "By reason"}).click();
  const hidden = () => page.evaluate(() => new URL(location.href).searchParams.getAll("hide").join());
  await part("success").click();
  await expect.poll(hidden).toContain("timeline.cores.worker lost");
  await expect(lost).toHaveAttribute("aria-pressed", "false");
  await part("success").click();
  await expect.poll(hidden).toBe("");
  await bar("failed").click();
  await expect(part("success")).toHaveAttribute("aria-pressed", "false");
  await expect(lost).toHaveAttribute("aria-pressed", "true");
});

test("the filter is chosen on the page, stays in the address, and everything follows it", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=tasks");
  const filter = page.getByRole("button", {name: "Filter", exact: true}), panel = page.getByRole("dialog", {name: "Filter"}), ended = page.locator("#attempts-ended .legend");
  const before = await ended.innerText();
  await filter.click();
  await quiet(page);
  await panel.getByRole("button", {name: /^Result/}).click();
  await panel.getByRole("button", {name: /failed/}).click();
  await quiet(page);
  expect(await where(page)).toEqual({result: ["failed"]});
  expect(await ended.innerText()).not.toBe(before);
  await expect(ended).toContainText("succeeded 0");
  const answer = await (await request.get(`/api/v2/runs/${(await ids(request))["恢复 one"]}/metrics/attempts_ended?where=${encodeURIComponent('{"result":["failed"]}')}`)).json();
  const shown = (await ended.locator("b").allInnerTexts()).reduce((sum, text) => sum + Number(text.replaceAll(",", "")), 0);
  expect(shown).toBe(answer.counted);
  await panel.getByRole("button", {name: /^Machine/}).click();
  await panel.locator(".values-of button").first().click();
  await quiet(page);
  expect(Object.keys(await where(page))).toEqual(["result", "host"]);
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
  await expect(filter).toBeFocused();
  await expect(page.locator(".chip")).toHaveCount(2);
  await page.reload();
  await quiet(page);
  await expect(page.locator(".chip")).toHaveCount(2);
  await show(page, "categories");
  await expect(page.locator("#categories .limits")).toContainText("cannot be limited to a result");
  await toPage(page, "Overview");                                      // the other page keeps it
  await quiet(page);
  await expect(page.locator(".chip")).toHaveCount(2);
  await page.getByRole("button", {name: "Remove the filter machine"}).click();
  await quiet(page);
  expect(await where(page)).toEqual({result: ["failed"]});
  expect((await places(page, "success")).length).toBe(0);         // the timeline has the others in grey
  expect((await places(page, "other")).length).toBeGreaterThan(20);
  await page.goBack();
  await quiet(page);
  expect(Object.keys(await where(page))).toEqual(["result", "host"]);
  await page.getByRole("button", {name: "Remove all"}).click();
  await quiet(page);
  expect(await where(page)).toEqual({});
});

test("a card gives its figure and its numbers as files, for what the page shows", async ({page, request}) => {
  await open(page, request, "恢复 one", "&hide=timeline.cores.idle");
  const asked = [];
  page.on("request", r => { if (r.url().includes("/figures/")) asked.push(new URL(r.url()).searchParams); });
  const card = page.locator("#timeline"), panel = card.locator(".export");
  await card.getByRole("button", {name: "Machine", exact: true}).click();
  await button(card, "Export").click();
  await panel.getByRole("button", {name: "Both columns, 7 inches"}).click();
  await panel.getByRole("button", {name: "Below the figure"}).click();
  for (const [name, start] of [["PDF", "%PDF"], ["CSV", "start_s"]]) {
    const [file] = await Promise.all([page.waitForEvent("download"), panel.getByRole("button", {name, exact: true}).click()]);
    expect(file.suggestedFilename()).toBe(`${(await ids(request))["恢复 one"]}-timeline${name === "PDF" ? "-wide-without-cores.idle" : ""}.${name.toLowerCase()}`);
    expect(readFileSync(await file.path(), "latin1").slice(0, start.length)).toBe(start);
    await expect(panel.getByRole("status")).toContainText("is saved");
  }
  expect([asked[0].get("width"), asked[0].get("choice"), asked[0].get("hide"), asked[0].get("title")]).toEqual(["two", "machine:state", "cores.idle", "1"]);
  await page.route("**/figures/timeline?**", route => route.fulfill({status: 504, json: {error: {code: "too_slow", message: "It took too long"}}}));
  await panel.getByRole("button", {name: "SVG"}).click();
  await expect(panel.getByRole("status")).toContainText("It took too long");
  said = said.filter(line => !line.includes("504"));
});

test("on a phone nothing in the header lies over something else", async ({page, request}) => {
  await page.setViewportSize({width: 390, height: 844});
  await open(page, request, "恢复 one", "&page=tasks&from=2&to=7");
  const [text, filter, reset, picture] = await Promise.all([".window", ".strip-text button:has-text('Filter')", ".strip-text button:has-text('Whole run')", ".strip-plot"].map(name => page.locator(name).first().boundingBox()));
  for (const button of [filter, reset]) {
    expect(button.y).toBeGreaterThanOrEqual(text.y + text.height);
    expect(button.y + button.height + 4).toBeLessThanOrEqual(picture.y);
  }
});

// ----------------------------------------------------------------------------------------- the pages about workers and data

test("a machine in the picture opens beside the page, with its connections and their lines", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=workers&card=host-use");
  const picture = page.locator("#host-use svg.time"), panel = page.locator(".side"), box = await (async () => { await picture.scrollIntoViewIfNeeded(); return picture.boundingBox(); })();
  await page.mouse.move(box.x + box.width / 2, box.y + 6);
  await expect(page.locator(".tooltip")).toContainText("connected cores");
  const first = (await (await request.get(`/api/v2/runs/${(await ids(request))["恢复 one"]}/metrics/machine_map`)).json()).tables.rows.data.first[0];
  await page.mouse.click(box.x + box.width / 2, box.y + 6);
  await quiet(page);
  await expect(panel).toBeVisible();
  const host = await page.evaluate(() => new URLSearchParams(location.search).get("open").slice("machine-".length));
  expect(host).toBe(first);
  await expect(panel.locator("h2")).toHaveText(host);
  await page.waitForTimeout(400);                                 // longer than a click waits for a second one
  await expect(panel.locator("h2")).toHaveText(host);
  await expect(panel).toContainText("Connections and how they ended");
  await panel.getByRole("button", {name: "lines", exact: true}).first().click();
  await quiet(page);
  await expect(panel.locator(".evidence")).toContainText("worker");
  await page.reload();
  await quiet(page);
  await expect(panel.locator("h2")).toHaveText(host);
  await panel.getByRole("button", {name: /^Show only this machine/}).click();
  await quiet(page);
  expect(await where(page)).toEqual({host: [host]});
  await panel.getByRole("button", {name: "Show all machines again"}).click();
  await quiet(page);
  expect(await where(page)).toEqual({});
  await panel.getByRole("button", {name: "Close"}).click();
  await expect(panel).toBeHidden();
});

test("every kind of thing that the pages about workers and data link to opens beside the page", async ({page, request}) => {
  test.slow();
  for (const name of ["workers", "data"]) {
    const kinds = new Set();
    await open(page, request, "恢复 one", `&page=${name}`);
    const titles = await page.locator(".card a.link[title^=Open]:visible").evaluateAll(list => list.map(e => e.title));
    for (const title of titles) {
      const [, kind, ...rest] = title.split(" "), thing = rest.join(" ");
      if (kinds.has(kind)) continue;
      kinds.add(kind);
      await page.locator(`.card a.link[title="${title}"]:visible`).first().click();
      await quiet(page);
      expect(await page.evaluate(() => new URLSearchParams(location.search).get("open"))).toBe(`${kind}-${thing}`);
      await expect(page.locator(".side h2")).toContainText(thing);
      await expect(page.locator(".side")).not.toContainText("Try again");
      await page.locator(".side").getByRole("button", {name: "Close"}).click();
      await quiet(page);
    }
    expect([...kinds].sort()).toEqual(expect.arrayContaining(name === "workers" ? ["machine"] : ["file", "machine"]));
  }
});

test("the choices of a card stay in the address, and the keys read the picture", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=workers&card=host-use");
  await page.getByRole("button", {name: "Cores in failed attempts", exact: true}).click();
  await page.getByRole("button", {name: "Most core time in failed attempts", exact: true}).click();
  await quiet(page);
  await expect(page.getByRole("button", {name: "Most core time in failed attempts", exact: true})).toHaveAttribute("aria-pressed", "true");
  expect(await page.evaluate(() => new URLSearchParams(location.search).getAll("pick").sort())).toEqual(["host-use.order:lost", "host-use.show:lost"]);
  const picture = page.locator("#host-use svg.time");
  await picture.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.locator(".tooltip")).toBeVisible();
});

test("a cell of the matrix leads to its transfers and their lines in the log", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=data&card=host-matrix");
  const card = page.locator("#host-matrix"), rows = (await (await request.get(`/api/v2/runs/${(await ids(request))["恢复 one"]}/metrics/host_matrix`)).json()).tables.main;
  expect(rows.rows).toBeGreaterThan(0);
  await card.locator("svg.matrix").focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await quiet(page);
  const list = page.locator("#explorer");
  await expect(list).toBeVisible();
  await expect(list.locator("tbody tr").first()).toBeVisible();
  await list.getByRole("button", {name: /^line/}).first().click();
  await quiet(page);
  await expect(list.locator(".evidence")).toContainText("url");
  await page.goBack();
  await quiet(page);
  await expect(card).toBeVisible();
});

test("the matrix shows the bytes too, with the pairs that moved the most", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=data&card=host-matrix");
  const card = page.locator("#host-matrix");
  await card.getByRole("button", {name: "Bytes", exact: true}).click();
  await quiet(page);
  await expect(card.getByRole("heading", {name: "Machine Pairs with Most Bytes"})).toBeVisible();
  await expect(card.getByRole("heading", {name: "Machine Pairs with Lowest Speed"})).toHaveCount(0);
  expect(await page.evaluate(() => new URLSearchParams(location.search).getAll("pick"))).toEqual(["host-matrix.show:bytes"]);
});

test("the cards of a page stand below each other in the order of the menu, and an entry leads to its card, which stays in the address", async ({page, request}) => {
  for (const [name, first, other] of [["overview", "timeline", "last-steps"], ["tasks", "attempts-ended", "waits"], ["workers", "machines", "lifetimes"], ["data", "routes", "losses"]]) {
    await open(page, request, "恢复 one", `&page=${name}`);
    const all = await entries(page);
    expect(all.length).toBeGreaterThan(4);
    expect([await cardsOf(page), all[0], await marked(page)]).toEqual([all, first, [first]]);
    for (const again of [() => show(page, other), () => page.reload()]) {
      await again();
      await rested(page);
      expect([await marked(page), new URL(page.url()).searchParams.get("card")]).toEqual([[other], other]);
      const [card, top] = await Promise.all([`#${other}`, ".top"].map(name => page.locator(name).boundingBox()));
      expect(Math.abs(card.y - top.y - top.height - 12), name).toBeLessThan(3);
    }
    await page.goBack();
    await rested(page);
    expect([await marked(page), await page.evaluate(() => scrollY)]).toEqual([[first], 0]);
  }
});

test("the menu marks the card that is being read", async ({page, request}) => {
  await open(page, request, "恢复 one", "&page=tasks");
  const all = await entries(page);
  await page.locator(`#${all[2]}`).evaluate(card => scrollBy(0, card.getBoundingClientRect().top - document.querySelector(".top").offsetHeight - 30));
  await expect.poll(() => marked(page)).toEqual([all[2]]);
  await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight));
  await expect.poll(() => marked(page)).toEqual([all.at(-1)]);
  expect(new URL(page.url()).searchParams.get("card")).toBeNull();          // only a click goes into the address
});

test("how the run went stands above its timeline, and is marked as the whole run while a part is chosen", async ({page, request}) => {
  await open(page, request);
  const [said, picture] = await Promise.all([".headline", "#timeline"].map(name => page.locator(name).first().boundingBox()));
  expect(said.y + said.height).toBeLessThanOrEqual(picture.y);
  const whole = page.locator(".headline .of-whole");
  await expect(whole).toBeHidden();
  await page.getByRole("button", {name: "Zoom in"}).click();
  await expect(whole).toBeVisible();
});

test("all facts stand on the page about the run with their links, and the entry of one leads to it", async ({page, request}) => {
  await open(page, request, "troubled");
  const {data, rows} = (await conclusions(request, (await ids(request)).troubled)).main;
  expect(rows).toBeGreaterThan(0);
  await factsThere(page);
  await expect(page.locator("#what-stands-out article h3")).toHaveText(data.title);
  for (const [n, rule] of data.rule.entries()) {
    await page.locator(`a[data-key="view fact-${rule}"]`).click();
    await rested(page);
    const fact = page.locator(`#fact-${rule}`);
    await expect(fact).toBeInViewport();
    if (data.rows[n]) await expect(fact.locator(".links").first()).toContainText("List ");
    if (data.lines[n].length) await expect(fact.locator(".links").first()).toContainText(" of the log");
  }
});

test("a run without a worker has one card on each page that says so, and the one about the run has the numbers too", async ({page, request}) => {
  for (const name of ["tasks", "workers", "data"]) {
    await open(page, request, "nobody", `&page=${name}`);
    await expect(page.locator('nav.views a:not([data-key^="view list-"])')).toHaveCount(1);
    expect(await cardsOf(page)).toEqual(["nothing-here"]);
    await expect(page.locator("#nothing-here")).toContainText("No worker connected in this run");
    await expect(page.locator("#nothing-here")).toContainText("3 tasks were submitted, and none was sent to a worker.");
  }
  await page.locator("#nothing-here").getByRole("link", {name: "List the 3 tasks"}).click();
  await quiet(page);
  await expect(page.locator("#explorer tbody tr")).toHaveCount(3);
  await open(page, request, "nobody", "");
  expect((await cardsOf(page))[0]).toBe("nothing-here");
  await expect(page.locator("#nothing-here")).toContainText("No worker connected in this run");
  await show(page, "main-numbers");
  await expect(page.locator("#main-numbers tbody tr").first()).toBeVisible();
});

test("the rules that found nothing have a view of their own, each with what it looked for and why it is silent", async ({page, request}) => {
  for (const name of ["nobody", "恢复 one"]) {
    await open(page, request, name, "");
    const {data, rows} = (await conclusions(request, (await ids(request))[name])).checked;
    await show(page, "checks");
    const lines = page.locator("#checks tbody tr");
    await expect(lines).toHaveCount(rows);
    expect((await lines.locator("td:first-child").allInnerTexts()).sort()).toEqual([...data.about].sort());
    for (const line of await lines.all()) {
      const [, found, limit] = await line.locator("td").allInnerTexts();
      expect(found).not.toBe("");
      expect(limit !== "", found).toBe(!/^nothing( to look at, .+)?$/.test(found));           // a rule that counted something says from where on it stands out
    }
  }
});

test("the button for the figure is there where there is one, and works on every page with charts", async ({page, request}) => {
  test.slow();                 // four drawings, and each starts a process of its own
  const there = await (await request.get("/api/v2/figures")).json();
  for (const [name, id] of [["overview", "run-overview"], ["tasks", "waits"], ["workers", "host-use"], ["data", "routes"]]) {
    await open(page, request, "恢复 one", `&page=${name}&pick=host-use.show:lost`);
    for (const id of await cardsOf(page)) await expect(page.locator(`#${id} .actions button:visible`).filter({hasText: /^Export$/}), id).toHaveCount(Object.hasOwn(there, id) ? 1 : 0);
    await show(page, id);
    const card = page.locator(`#${id}`);
    await button(card, "Export").click();
    const [asked, file] = await Promise.all([page.waitForRequest(r => r.url().includes("/figures/")), page.waitForEvent("download"), card.locator(".export").getByRole("button", {name: "SVG", exact: true}).click()]);
    expect(readFileSync(await file.path(), "utf8")).toContain("<svg");
    if (id === "host-use") expect(new URL(asked.url()).searchParams.get("choice")).toBe("lost:first");
  }
});

// --------------------------------------------------------------------------------------------- every page as a whole

const PAGES = {overview: "the run", tasks: "tasks", workers: "workers", data: "data"}, NOT_A_TEXT = /null|undefined|NaN|Infinity|\[object/;
for (const [name, title] of Object.entries(PAGES)) {
  for (const width of [390, 1440, 1920]) test(`the page about ${title} is not wider than ${width} pixels, and one moment stands at one place in all plots`, async ({page, request}) => {
    test.slow();
    await page.setViewportSize({width, height: 900});
    const edges = new Map();
    for (const run of name === "overview" ? ["恢复 one", "troubled"] : ["恢复 one"]) {           // the other one has facts
      await open(page, request, run, `&page=${name}`);
      expect.soft(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), run).toBeLessThanOrEqual(0);
      const here = await page.evaluate(() => [document.querySelector(".strip .ground"), ...document.querySelectorAll("main .card svg.time clipPath rect")].filter(r => r?.ownerSVGElement.getClientRects().length).map(r => { const s = r.ownerSVGElement.getBoundingClientRect(); return [[s.left + r.x.baseVal.value, r.width.baseVal.value].map(Math.round).join(), r.closest(".card")?.id]; }));
      for (const [edge, id] of here) edges.set(edge, [...edges.get(edge) ?? [], id]);
    }
    expect(edges.size, JSON.stringify([...edges])).toBe(1);
  });

  test(`the page about ${title} says nothing that is no text`, async ({page, request}) => {
    test.slow();
    const nothing = name === "tasks" ? {category: ["nothing has this"]} : {host: ["nothing has this"]};
    for (const [run, rest] of [["恢复 one", ""], ["stopped", ""], ...(name === "overview" ? [["troubled", ""]] : []), ["恢复 one", "&from=0.001&to=0.002"], ["恢复 one", `&where=${encodeURIComponent(JSON.stringify(nothing))}`]]) {
      await open(page, request, run, `&page=${name}${rest}`);
      const text = async id => expect(await page.locator("main").innerText(), id).not.toMatch(NOT_A_TEXT);
      await text(run);
      await expect(page.locator(".card > .wrong:visible")).toHaveCount(0);
    }
  });

  test(`the page about ${title} has the same numbers in a narrow and a wide browser`, async ({page, request}) => {
    test.slow();
    const read = async width => {
      await page.setViewportSize({width, height: 900});
      await open(page, request, "恢复 one", `&page=${name}&from=2&to=7`);
      return page.evaluate(() => [...document.querySelectorAll("main .card")].flatMap(card => [card.id, ...[...card.querySelectorAll(":is(.headline, .legend, .told, .grid-of td, .bars-of td, figcaption h3)")].map(e => e.textContent)]));
    };
    const wide = await read(1700), narrow = await read(420);
    expect(wide.length).toBeGreaterThan(40);
    expect(narrow).toEqual(wide);
  });
}

test("the time of the manager is there with a performance log, and its rows can be seen one by one", async ({page, request}) => {
  await open(page, request, "troubled", "&page=overview&card=manager-time");
  const card = page.locator("#manager-time"), run = (await ids(request)).troubled, {version} = await (await request.get(`/api/v2/runs/${run}`)).json();
  const answer = async (query = "") => (await request.get(`/api/v2/runs/${run}/metrics/manager_time?v=${version}${query}`)).json();
  const sending = ({tables: {time: {data}}}) => data.spent_s[data.series.indexOf("sending")];
  await expect(card.getByText("sending tasks and files").first()).toBeVisible();
  const box = await card.locator("svg.time").first().boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + 60);
  await expect(page.locator(".tooltip")).toContainText("scheduling");
  // TaskVine writes a row about every second, and a few seconds have steps that are shorter
  await open(page, request, "troubled", "&page=overview&card=manager-time&from=400&to=404");
  await expect(card.getByText("sending tasks and files").first()).toBeVisible();
  const part = await answer("&from=400&to=404");
  expect(part.bucket_s).toBeLessThan(0.5);
  expect(sending(part)).toBeGreaterThan(0);
  expect(sending(part)).toBeLessThan(sending(await answer()) / 50);
  await open(page, request, "恢复 one");
  await expect(page.locator("#run-overview")).toBeVisible();
  await expect(card).toHaveCount(0);
});
