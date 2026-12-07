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

test("two-level folders: leaf, parent, depth, under, label", () => {
  const T = tree();
  assert.equal(T.leaf("水温观测"), "水温观测");
  assert.equal(T.parent("水温观测"), "");
  assert.equal(T.depth("水温观测"), 0);
  assert.equal(T.leaf("Weekly Papers/2026-10"), "2026-10");
  assert.equal(T.parent("Weekly Papers/2026-10"), "Weekly Papers");
  assert.equal(T.depth("Weekly Papers/2026-10"), 1);
  assert.ok(T.under("ML", "ML"));
  assert.ok(T.under("ML/Transformer", "ML"));
  assert.ok(!T.under("MLOps", "ML"));
  assert.equal(T.label("水温观测"), "水温观测");
  assert.equal(T.label("Weekly Papers/2026-10"), "Weekly Papers / 2026-10");
});

test("clean preserves two levels, flattens deeper slashes, and caps length", () => {
  const T = tree();
  assert.equal(T.clean(" Weekly Papers / 2026-10 "), "Weekly Papers/2026-10");
  assert.equal(T.clean(" A / B / C "), "A/B／C");
  assert.equal(T.clean("  水温观测  "), "水温观测");
  assert.equal(T.clean("x".repeat(40)), "x".repeat(30));
  assert.equal(T.make("Weekly Papers", " 2026 / 10 "), "Weekly Papers/2026／10");
});

test("ordered synthesizes missing parents and groups children under their parent", () => {
  const T = tree();
  assert.deepEqual(Array.from(T.ordered(["B", "A", "B", "C"])), ["B", "A", "C"]);
  assert.deepEqual(Array.from(T.ordered(["A/2026-10", "B", "A/2026-11"])), ["A", "A/2026-10", "A/2026-11", "B"]);
});

test("shift and place reorder siblings while keeping children attached to their parent", () => {
  const T = tree();
  assert.deepEqual(Array.from(T.shift(["A", "A/1", "B", "C"], "A", 1)), ["B", "A", "A/1", "C"]);
  assert.deepEqual(Array.from(T.shift(["A", "A/1", "A/2"], "A/2", -1)), ["A", "A/2", "A/1"]);
  assert.deepEqual(Array.from(T.place(["A", "A/1", "B", "C"], "C", "A", "before")), ["C", "A", "A/1", "B"]);
  assert.deepEqual(Array.from(T.place(["A", "A/1", "A/2", "B"], "A/2", "A/1", "before")), ["A", "A/2", "A/1", "B"]);
});

const ids = (rows) => rows.map((r) => (r.type === "cat" ? "c:" + r.c + "@" + r.depth : r.type === "paper" ? "p:" + r.item.id + "@" + r.cat + "@" + r.depth : "+" + r.n + "@" + r.cat + "@" + r.depth));

test("rows: open parent lists subfolders then direct papers; open subfolder lists its papers at depth 2", () => {
  const T = tree();
  const cats = T.ordered(["Weekly", "Weekly/2026-10", "Weekly/2026-11", "Empty"]);
  const items = [
    { id: 1, tags: ["Weekly"] },
    { id: 2, tags: ["Weekly/2026-10"] },
    { id: 3 },
  ];
  const rows = Array.from(T.rows(cats, items, { open: (c) => c === "Weekly" || c === "Weekly/2026-10" }));
  assert.deepEqual(ids(rows), [
    "c:Weekly@0",
    "c:Weekly/2026-10@1",
    "p:2@Weekly/2026-10@2",
    "c:Weekly/2026-11@1",
    "p:1@Weekly@1",
    "c:Empty@0",
  ]);
  assert.equal(rows[0].kids, true);
  assert.equal(rows[1].kids, true);
  assert.equal(rows[3].kids, false);
  assert.equal(rows[5].kids, false);
});

test("rows: long folders show the first `limit` papers and a 'more' row", () => {
  const T = tree();
  const items = Array.from({ length: 7 }, (_, k) => ({ id: k, tags: ["A"] }));
  const rows = Array.from(T.rows(["A"], items, { open: () => true, limit: 5 }));
  assert.equal(rows.length, 1 + 5 + 1);
  assert.deepEqual(ids(rows).slice(-1), ["+2@A@1"]);
  const all = Array.from(T.rows(["A"], items, { open: () => true, limit: 5, full: (c) => c === "A" }));
  assert.equal(all.length, 8);
  assert.equal(all[all.length - 1].type, "paper");
});
