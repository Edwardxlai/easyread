const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const WEB = path.join(__dirname, "..", "..", "easyread", "web", "js");
const tree = () => {
  const window = { PR: {} };
  vm.runInNewContext(fs.readFileSync(path.join(WEB, "library", "cat-tree.js"), "utf8"), { window });
  return window.PR.catTree;
};

test("flat folders: leaf, parent, depth, under, label", () => {
  const T = tree();
  assert.equal(T.leaf("水温观测"), "水温观测");
  assert.equal(T.parent("水温观测"), "");
  assert.equal(T.depth("水温观测"), 0);
  assert.ok(T.under("ML", "ML"));
  assert.ok(!T.under("ML/Transformer", "ML"), "不支持子文件夹层级");
  assert.ok(!T.under("MLOps", "ML"));
  assert.equal(T.label("水温观测"), "水温观测");
});

test("clean trims whitespace, converts slashes into single-level names, and caps length", () => {
  const T = tree();
  assert.equal(T.clean(" A / B "), "A／B");
  assert.equal(T.clean("  水温观测  "), "水温观测");
  assert.equal(T.clean("x".repeat(40)), "x".repeat(30));
});

test("ordered deduplicates folders in order without synthesizing parent folders", () => {
  const T = tree();
  assert.deepEqual(Array.from(T.ordered(["B", "A", "B", "C"])), ["B", "A", "C"]);
  assert.deepEqual(Array.from(T.ordered(["A/B"])), ["A/B"]);
});

test("shift and place reorder flat folders without nesting", () => {
  const T = tree();
  assert.deepEqual(Array.from(T.shift(["A", "B", "C"], "B", -1)), ["B", "A", "C"]);
  assert.deepEqual(Array.from(T.shift(["A", "B", "C"], "A", 1)), ["B", "A", "C"]);
  assert.deepEqual(Array.from(T.shift(["A", "B", "C"], "A", -1)), ["A", "B", "C"]);
  assert.deepEqual(Array.from(T.place(["A", "B", "C"], "C", "A", "before")), ["C", "A", "B"]);
  assert.deepEqual(Array.from(T.place(["A", "B", "C"], "A", "B", "after")), ["B", "A", "C"]);
  assert.deepEqual(Array.from(T.place(["A", "B"], "B", "A", "inside")), ["A", "B"], "不支持拖入建成子文件夹");
});

const ids = (rows) => rows.map((r) => (r.type === "cat" ? "c:" + r.c : r.type === "paper" ? "p:" + r.item.id + "@" + r.cat : "+" + r.n + "@" + r.cat));

test("rows: open folders list only their direct papers at depth 1", () => {
  const T = tree();
  const cats = T.ordered(["A", "C", "Empty"]);
  const items = [{ id: 1, tags: ["A"] }, { id: 2, tags: ["A", "C"] }, { id: 3 }];
  const rows = Array.from(T.rows(cats, items, { open: (c) => c === "A" }));
  assert.deepEqual(ids(rows), ["c:A", "p:1@A", "p:2@A", "c:C", "c:Empty"]);
  assert.equal(rows[0].depth, 0);
  assert.equal(rows[1].depth, 1);
  assert.equal(rows[3].kids, true);
  assert.equal(rows[3].open, false);
  assert.equal(rows[4].kids, false);
});

test("rows: long folders show the first `limit` papers and a 'more' row", () => {
  const T = tree();
  const items = Array.from({ length: 7 }, (_, k) => ({ id: k, tags: ["A"] }));
  const rows = Array.from(T.rows(["A"], items, { open: () => true, limit: 5 }));
  assert.equal(rows.length, 1 + 5 + 1);
  assert.deepEqual(ids(rows).slice(-1), ["+2@A"]);
  const all = Array.from(T.rows(["A"], items, { open: () => true, limit: 5, full: (c) => c === "A" }));
  assert.equal(all.length, 8);
  assert.equal(all[all.length - 1].type, "paper");
});
