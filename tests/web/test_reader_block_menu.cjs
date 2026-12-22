const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");

function menuFor(type, mode = "bi") {
  let items, copied;
  const block = { id: "b", type, page: 2, src: "fig.png", en: "Text", caption_en: "Caption", image_en: "Labels" };
  const PR = {
    blockById: { b: block }, prefs: { mode }, state: { paper: {} }, store: { mode: "server" },
    mediaExportItems: () => [{ label: "copy" }, { label: "save" }],
    blockKeys: () => ["b#caption", "b#image"], textFor: key => key, editOf: () => null,
    hasZh: () => true, originalFirst: () => false, canChat: () => true, canAsk: () => false,
    feature: () => true, keyOf: key => key, t: s => s, unlink: s => s, toast() {},
    throttle: fn => fn, on() {}, menu: (_, entries) => { items = entries; },
  };
  const context = {
    window: { PR, addEventListener() {} },
    document: { addEventListener() {}, getElementById: () => ({}) },
    navigator: { clipboard: { async writeText(value) { copied = value; } } },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../easyread/web/js/reader/actions.js"), "utf8"), context);
  return {
    PR, copied: () => copied,
    open(selector) {
      PR.showBlockMenu("b", {}, { closest: s => s === selector });
      return Array.from(items).filter(it => it !== "-");
    },
  };
}

test("media keeps copy and save on top, with optional figure actions and grouped notes", () => {
  const r = menuFor("figure");
  const items = r.open("img");
  assert.deepEqual(items.map(it => it.label), ["copy", "save", "重新截取图片", "查看 PDF 第 {page} 页", "笔记", "问 AI"]);
  assert.deepEqual(Array.from(items[4].items, it => it.kbd), ["note", "question"]);
  r.PR.state.figure_text_enabled = true;
  assert.equal(r.open("img").filter(it => it.label === "翻译图片").length, 1);
  r.PR.state.figure_images_enabled = true;
  const calls = [];
  r.PR.generateFigureImages = (ids, force) => calls.push([Array.from(ids), force]);
  r.open("img").find(it => it.label === "翻译图片").fn();
  assert.deepEqual(calls, [[["b"], true]]);
  r.PR.state.figure_provider = "api";
  const translate = r.open("img").filter(it => it.label === "翻译图片");
  assert.equal(translate.length, 1);
  assert.equal(translate[0].kbd, "生图另计费");
  assert.equal(translate[0].items, undefined);
  r.PR.store.mode = "offline";
  assert.equal(r.open("img").length, 5);
  assert.equal(menuFor("table").open("td").length, 5);
});

test("caption and figure label copying stays scoped to the clicked field", () => {
  const r = menuFor("figure");
  for (const [selector, key, original] of [[".caption:not(.table-note)", "b#caption", "Caption"], [".figure-translation", "b#image", "Labels"]]) {
    const items = r.open(selector);
    assert.deepEqual(items.map(it => it.label), ["笔记", "问 AI", "改译文", "查看 PDF 第 {page} 页", "复制"]);
    const copy = items.at(-1).items;
    copy[0].fn();
    assert.equal(r.copied(), key);
    copy[1].fn();
    assert.equal(r.copied(), original);
    assert.equal(copy[2].label, "复制段落链接");
  }
});

test("only single-language paragraphs need a show-original action", () => {
  const r = menuFor("para", "zh");
  assert.ok(r.open(".zh").some(it => it.k === "en"));
  r.PR.prefs.mode = "bi";
  assert.ok(!r.open(".zh").some(it => it.k === "en"));
});
