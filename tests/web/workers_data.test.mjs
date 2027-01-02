import assert from "node:assert/strict";
import {createRequire} from "node:module";
import test from "node:test";

const web = "../../taskvine_report/web/";
globalThis.d3 = createRequire(import.meta.url)(`${web}vendor/d3.min.js`);
const {domain, families, shorten, tail} = await import(`${web}core/names.js`);
const {bytes, seconds, share, speed} = await import(`${web}core/units.js`);
const {outlines, starts, stepOf} = await import(`${web}marks/heatmap.js`);
const {nearest, ratioScale} = await import(`${web}marks/dots.js`);
const {fromSearch, picked, toSearch} = await import(`${web}core/state.js`);

test("names of machines are short and still tell them apart", () => {
  const names = ["a12node166.one.example.org", "b64clust033.one.example.org", "my-box-001.one.example.org"], end = domain(names);
  assert.equal(end, ".one.example.org");
  assert.deepEqual(names.map(n => shorten(n, end)), ["a12node166", "b64clust033", "my-box-001"]);
  assert.deepEqual([domain([]), domain(["a.b"]), domain(["a.b", "c"]), domain(["x1", "y1"])], ["", "", "", ""]);
  assert.equal(shorten(".one.example.org", end), ".one.example.org");
  assert.equal(tail("b64clust033", 7), "…ust033");
  assert.equal(tail("a", 7), "a");
  assert.deepEqual(families(["a1", "a2", "b-1", "c"]), [{name: "a", from: 0, to: 2}, {name: "b-", from: 2, to: 3}, {name: "c", from: 3, to: 4}]);
});

test("neighbours of one step are one shape, and a gap stays a gap", () => {
  const cells = {row: [0, 0, 0, 1, 1], bucket: [0, 1, 3, 3, 4]}, steps = [2, 2, 2, 1, null];
  const found = outlines(cells, n => steps[n], [0, 10, 20, 30, 40, 50], 5);
  assert.deepEqual([...found], [[2, "M0,0H20v5H0ZM30,0H40v5H30Z"], [1, "M30,5H40v5H30Z"]]);
  assert.deepEqual([...starts([0, 0, 2], 4)], [0, 2, 2, 3, 3]);
});

test("nothing and everything have steps of their own", () => {
  assert.deepEqual([null, 0, 1e-9, 0.25, 0.5, 0.75, 0.99, 0.995, 1].map(v => stepOf(v, 5)), [0, 0, 1, 2, 3, 4, 4, 5, 5]);
});

test("the axes of sizes, speeds, times and shares have marks that can be read", () => {
  for (const [unit, up] of [[bytes, 3e9], [speed, 6.5e8], [seconds, 31000], [seconds, 0.04], [seconds, 0.7], [share, 0.35], [share, 1], [share, 0.0002], [bytes, 5], [bytes, 1.2 * 1024 ** 4]]) {
    const {scale, ticks} = unit.scale(up, 0, 150), texts = ticks.map(unit.tick);
    assert.ok(ticks.length >= 2 && ticks.length <= 8, `${up} ${ticks}`);
    assert.equal(new Set(texts).size, texts.length, `${up} ${texts}`);
    assert.ok(scale(0) > scale(up) && scale(0) <= 150 && scale(up) >= 0, `${up}`);
    for (const text of texts) assert.doesNotMatch(text, /NaN|undefined|null/);
  }
});

test("a scale of ratios holds all lengths, and the pointer finds the nearest dot", () => {
  const {scale, ticks} = ratioScale(0.1, 32000, 260);
  assert.ok(ticks.length >= 3 && ticks.every(t => scale(t) >= -1 && scale(t) <= 261));
  assert.ok(scale(1) > scale(10));
  assert.equal(nearest([[10, 10], [20, 20], [21, 21]], 20.8, 20.8, 14), 2);
  assert.equal(nearest([[10, 10]], 40, 40, 14), -1);
});

test("a choice that a card does not know is the first one", () => {
  assert.equal(picked("nothing.there", {a: "A", b: "B"}), "a");
  assert.deepEqual(fromSearch("?pick=broken").pick, {});
  assert.deepEqual(fromSearch(toSearch({...fromSearch(""), pick: {"x.y": "z"}})).pick, {"x.y": "z"});
});

test("a machine that the log does not name is unknown, and breaks no list of names", () => {
  const names = ["a1.x.org", null, "b2.x.org"], end = domain(names);
  assert.equal(end, ".x.org");
  assert.deepEqual(names.map(name => shorten(name, end)), ["a1", "unknown", "b2"]);
  assert.equal(tail(null, 5), "unknown");
  assert.equal(families(names).length, 3);
});
