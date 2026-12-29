const assert = require("node:assert/strict");
const { test } = require("node:test");
const { page, deferred } = require("../helpers/library_page.cjs");

const item = (id, ...tags) => ({ id, title_en: id, tags });
const data = (revision, cats, items = [], moves = []) => ({
  items, library_revision: revision, library: { cats, category_moves: moves }, engine: "none",
});

async function setup(read) {
  const p = page().library([], []);
  p.setLibraryRead(read);
  p.messages = [];
  p.PR.toast = message => p.messages.push(message);
  await p.boot();
  return p;
}

test("polling refreshes empty categories, follows descendant moves once and clears deleted or vanished selections", async () => {
  let live = data("r1", ["A", "A/B"]);
  const p = await setup(() => live), L = p.PR.lib;
  L.tag = "A/B";
  const moves = [{ from: "A", to: "C" }, { from: "C/B", to: "D/B" }];
  live = data("r2", ["A/B", "D/B", "Empty"], [], moves);
  await p.advance(15000);
  assert.equal(L.tag, "D/B");
  assert.equal(p.node("#viewTitle").textContent, "D / B");
  assert.ok(L.cats().includes("Empty"));
  L.tag = "A/B";
  live = data("r3", ["A/B", "D/B"], [], moves);
  await p.advance(15000);
  assert.equal(L.tag, "A/B", "reusing the old name must not replay a previous move");
  live = data("r4", ["D/B"], [item("one", "Only")], [...moves, { from: "A", to: null }]);
  await p.advance(15000);
  assert.equal(L.tag, null);
  L.tag = "Only";
  live = { ...live, items: [item("one")] };
  await p.advance(15000);
  assert.equal(L.tag, null);
});

test("return from the reader replays only changes after that link was created", async () => {
  const moves = [{ from: "A", to: "Old" }];
  const p = await setup(() => data("r1", ["A"], [item("one", "A")], moves));
  p.PR.lib.tag = "A";
  p.PR.lib.openReader("one");
  const back = page("http://127.0.0.1:8765/" + p.location.search, p.storage).library([], []);
  back.setLibraryRead(() => data("r2", ["Old", "New"], [item("one", "New")], [...moves, { from: "A", to: "New" }]));
  await back.boot();
  assert.equal(back.PR.lib.tag, "New");
  assert.equal(back.PR.lib.selected, "one");
});

test("a stale sidebar refreshes without replaying queued edits or writing dependent paper tags", async () => {
  let live = data("r1", ["A"], [item("one")]);
  const p = await setup(() => live), L = p.PR.lib, posts = [];
  p.PR.api = async (url, { body }) => {
    posts.push({ url, body });
    live = data("r2", ["A", "Created elsewhere"], [item("one", "A")]);
    throw new Error("VERSION_CONFLICT");
  };
  await Promise.all([L.addCat("New", "one"), L.toggleFold("A")]);
  assert.equal(posts.length, 1);
  assert.equal(posts[0].url, "/api/prefs");
  assert.equal(posts[0].body.if_library_revision, "r1");
  assert.equal("category_moves" in posts[0].body.library, false);
  assert.deepEqual(Array.from(L.side.cats), ["A", "Created elsewhere"]);
  assert.deepEqual(L.byId("one").tags, ["A"]);
  assert.equal(p.messages.length, 1);
});

test("batch saves capture original tags before optimistic changes and stop at a conflict", async () => {
  let live = data("r1", ["A"], [item("one", "A"), item("two")]);
  const p = await setup(() => live), L = p.PR.lib, posts = [];
  p.PR.api = async (url, { body }) => {
    posts.push({ url, body });
    live = data("r1", ["A"], [item("one", "A", "Elsewhere"), item("two")]);
    throw new Error("VERSION_CONFLICT");
  };
  await L.patchMany([["one", { tags: [] }], ["two", { tags: ["A"] }]]);
  assert.deepEqual(structuredClone(posts), [{ url: "/api/p/one/item", body: { tags: [], if_tags: ["A"], if_library_revision: "r1" } }]);
  assert.deepEqual(L.byId("one").tags, ["A", "Elsewhere"]);
  assert.deepEqual(L.byId("two").tags, []);
  assert.equal(p.messages.length, 1);
});

test("a late poll cannot revert a successful sidebar write or the revision used for subsequent tags", async () => {
  const live = () => data("r1", ["A"], [item("one")]);
  const p = await setup(live), L = p.PR.lib, slow = deferred(), posts = [];
  p.setLibraryRead(() => slow.promise);
  const load = L.load();
  p.PR.api = async (url, { body }) => { posts.push(body); return { library_revision: "r" + (posts.length + 1) }; };
  await Promise.all([L.togglePin("c:A"), L.toggleFold("A")]);
  slow.resolve(live()); await load;
  assert.ok(L.isPinned("c:A") && L.isOpen("A"));
  await L.toggleInCat("one", "A");
  assert.deepEqual(posts.map(x => x.if_library_revision), ["r1", "r2", "r3"]);
  assert.deepEqual(posts[2].if_tags, []);
});

test("a poll while the user is deciding cannot turn an add into removal or extend a confirmed delete", async () => {
  let live = data("r1", ["A"], [item("one")]);
  const p = await setup(() => live), L = p.PR.lib, answer = deferred(), posts = [];
  p.PR.api = async url => posts.push(url);
  p.PR.confirm = () => answer.promise;
  const add = L.catMenuItems("one")[0].fn;
  const deletion = L.deleteCat("A");
  live = data("r1", ["A"], [item("one", "A")]);
  await p.advance(15000);
  answer.resolve(true);
  await deletion;
  await add();
  assert.deepEqual(posts, []);
  assert.deepEqual(L.byId("one").tags, ["A"]);
  assert.equal(p.messages.length, 2);
});
