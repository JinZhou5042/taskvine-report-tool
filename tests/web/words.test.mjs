// What the pages say for none, one and all, and with the same names everywhere.

import assert from "node:assert/strict";
import {readdirSync, readFileSync} from "node:fs";
import {createRequire} from "node:module";
import test from "node:test";

const web = "../../taskvine_report/web/";
globalThis.d3 = createRequire(import.meta.url)(`${web}vendor/d3.min.js`);
const read = path => readFileSync(new URL(`${web}${path}`, import.meta.url), "utf8");
globalThis.fetch = async url => ({json: async () => JSON.parse(readFileSync(new URL(`../../taskvine_report/${String(url).split("/").at(-1)}`, import.meta.url)))});
const style = await import(`${web}core/style.js`);
await style.load("");
const {detailOf, howEnded, unplanned, taskBecame, became} = await import(`${web}views/words.js`);
const {one} = await import(`${web}marks/histogram.js`);
const {shownColumns, LISTS} = await import(`${web}views/explorer.js`);
const {told, otherWays} = await import(`${web}views/found.js`);
const {errorOf} = await import(`${web}core/names.js`);
const {came} = await import(`${web}views/workers.js`);

test("how attempts ended, for none, one and all", () => {
  assert.equal(howEnded({}, 8), "All 8 attempts succeeded");
  assert.equal(howEnded({}, 1), "The only attempt succeeded");
  assert.equal(howEnded({failed: 2}, 8), "2 of 8 attempts failed, 25%");
  assert.equal(howEnded({failed: 8}, 8), "All 8 attempts failed");
  assert.equal(howEnded({failed: 689, cancelled: 474}, 3895434), "689 of 3,895,434 attempts failed, 0.018%, and 474 with the result not retrieved");
  assert.equal(howEnded({cancelled: 3}, 9), "3 of 9 attempts ended with the result not retrieved, and the others succeeded");
});

test("a task and an attempt whose result was not retrieved have the same words", () => {
  assert.equal(taskBecame({result: "cancelled", kind: "workflow"}), "result not retrieved");
  assert.equal(became({result: "cancelled", kind: "workflow"}), "result not retrieved");
  assert.equal(taskBecame({result: "failed", reason: null}), "failed");
  assert.equal(became({result: "failed", reason: null}), "failed");
});

test("every way in which a connection ends is in one group", () => {
  const ends = JSON.parse(readFileSync(new URL("../../taskvine_report/style.json", import.meta.url))).ends, all = Object.values(ends).flat();
  assert.equal(new Set(all).size, all.length);
  assert.equal(style.endsOf("stopped").includes("disk full"), true);
  assert.equal(unplanned({lost: 8, closed: 0, stopped: 481}), "8 lost and 481 ended by the worker");
  assert.equal(unplanned({lost: 0, closed: 0, stopped: 0}), "no unplanned end");
});

test("workers and their connections are two numbers", () => {
  assert.equal(came(920, 920), "920 workers connected once each");
  assert.equal(came(10, 1219), "10 workers connected 1,219 times");
  assert.equal(came(1, 1), "1 worker connected once");
});

test("values that lie in one bar are said with the smallest and the largest of them, and not with its edges", () => {
  const text = v => `${v} s`;
  assert.equal(one(1, text, {min: 3, max: 3}), "The only value is 3 s.");
  assert.equal(one(4, text, {min: 3, max: 3}), "All 4 values are 3 s.");
  assert.equal(one(4, text, {min: 3, max: 4}), "All 4 values are between 3 s and 4 s.");
});

test("the Explorer keeps the result and the status also when all rows have the same", () => {
  const columns = [["Task", "task"], ["Category", "category"], ["Result", "result"], ["Status", "exit_code"], ["In the log", null]], seen = (same, sorted = "task") => shownColumns(columns, same, sorted).map(([title]) => title);
  assert.deepEqual(seen({category: "a", result: "failed", exit_code: 1}), ["Task", "Result", "Status", "In the log"]);
  assert.deepEqual(seen({category: "a"}, "category"), ["Task", "Category", "Result", "Status", "In the log"]);
  // The cell of From names the worker too, so the column goes only when this is the same in every row
  const from = same => shownColumns([["File", "file"], ["From", "source_host"]], same, "file").length;
  assert.deepEqual([from({source_host: "a", route: "peer"}), from({source_host: "a", route: "peer", source_worker: 1})], [2, 1]);
});

test("the page knows the cards of every file with cards, so that each link has a title", () => {
  const main = read("main.js"), withCards = readdirSync(new URL(`${web}views/`, import.meta.url)).filter(name => /^export const \w+ = \{\n  (id: "|\.\.\.chart\()/m.test(read(`views/${name}`)));
  const named = `${main.match(/for \(const made of \[(.*?)\]/)[1]}, ${main.match(/cards\[(\w+)\.spec\.id\]/)[1]}`;
  assert.ok(withCards.length >= 4);
  for (const name of withCards) assert.ok(named.includes(`${name.replace(".js", "")}Cards`), name);
});

test("the Explorer says what it counted and what the search was taken for", () => {
  const rows = {matched: 4, total: 10, recovery: 0, search: null}, whole = {words: "", whole: true, ended: false};
  assert.equal(told("tasks", {...rows, matched: 10}, whole), "10 rows.");
  assert.equal(told("tasks", {...rows, matched: 10, recovery: 3}, whole), "10 rows, 3 of them recovery tasks.");
  assert.equal(told("attempts", {...rows, recovery: 4}, {...whole, whole: false}), "4 of 10 rows, only those that touch the time range, all of them attempts of recovery tasks.");
  assert.equal(told("transfers", {...rows, search: {by: "number", kind: "file", number: 7}}, {...whole, words: "7"}), "4 of 10 rows, those of file 7.");
  assert.equal(told("transfers", {...rows, search: {by: "number", kind: "task", number: 7}}, {...whole, words: "task 7"}), "4 of 10 rows, those of the files of task 7.");
  assert.equal(told("workers", {...rows, search: {by: "parts", text: "qa-06"}}, {...whole, words: "qa-06"}), "4 of 10 rows, with all parts of \"qa-06\" in one name.");
  assert.deepEqual(otherWays("workers", {matched: 1, search: {by: "number", kind: "worker", number: 128, in_text: 2, text: '"128"'}}, "128"), [["2 rows have 128 in a name or another word.", "Show them", '"128"']]);
  assert.deepEqual(otherWays("workers", {matched: 1, search: {by: "text", text: "77"}}, "77"), [["No worker here has the number 77."]]);
  assert.deepEqual(otherWays("transfers", {matched: 0, search: null}, "77"), [["A number is a file here.", "Look for task 77", "task 77"]]);
  assert.deepEqual(otherWays("tasks", {matched: 0, search: null}, "words"), []);
});

test("an error begins with what went wrong", () => {
  assert.deepEqual(errorOf("error transferring file: Could not establish connection with worker at: 10.0.0.1:1024 after 3 seconds: No route to host"), {end: "No route to host", before: "Could not establish connection with worker at: 10.0.0.1:1024 after 3 seconds"});
  assert.deepEqual(errorOf("broken"), {end: "broken", before: ""});
});

test("what went wrong with a transfer stands where a narrow browser shows it", () => {
  const titles = LISTS.transfers.columns.map(([title]) => title);
  assert.deepEqual(titles.slice(0, 4), ["Asked for", "File", "Result", "Error"]);
});

const {shortNames} = await import(`${web}core/names.js`), {brief} = await import(`${web}core/format.js`);

test("two names that differ never look alike when they are cut", () => {
  const long = "a_category_with_a_very_long_name_", names = [`${long}1_of_the_first_kind`, `${long}2_of_the_first_kind`, `${long}1_of_the_second_kind`, "short"];
  assert.equal(brief(names[0]), brief(names[1]), "the middle cut alone does not tell them apart");
  const short = shortNames(names, 28);
  assert.equal(new Set(short.values()).size, names.length);
  assert.equal(short.get("short"), "short");
  for (const name of names) assert.ok(short.get(name).length <= 34, short.get(name));
});

test("names that no cut of this length tells apart stay whole", () => {
  const ends = ["a", "b"].flatMap(x => ["c", "d"].map(y => `${x}${"-".repeat(60)}${y}${"-".repeat(60)}`)), short = shortNames(ends, 12);
  assert.equal(new Set(short.values()).size, 4);
});

test("a cut name keeps its beginning and its end", () => {
  assert.equal(brief("subgraph_callable-848aaaaaaaaaaaaaaaaaaaaa157d9a4bb1", 28), "subgraph_callable-…57d9a4bb1");
  assert.equal(brief("short", 28), "short");
});

test("a limit in the detail of an attempt is written in words, and any other detail stays as it is", () => {
  assert.equal(detailOf('{"memory":[100,"MB"]}'), "memory limit 100 MB");
  for (const text of [null, "no such file", "{not json"]) assert.equal(detailOf(text), text);
});
