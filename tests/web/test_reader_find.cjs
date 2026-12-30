const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");

function searchReader(guide) {
  let keydown, focused = null;
  const attributes = {
    setAttribute(name, value) { this[name] = value; },
    removeAttribute(name) { delete this[name]; },
  };
  const previous = { isConnected: true, focus() { focused = "previous"; } };
  const input = { ...attributes, value: "", focus() { focused = "search"; }, select() {}, blur() { focused = null; } };
  const nodes = { input, ".find-count": {...attributes,before() {}}, "[data-prev]": {...attributes},
    "[data-next]": {...attributes}, "[data-close]": {...attributes} };
  const panel = { ...attributes, hidden: true, querySelector: s => nodes[s], contains: n => n === input };
  const PR = { el: tag => tag === "button" ? {...attributes} : panel, t: s => s, $$: () => [], on() {},
    controlGuide: () => guide };
  const document = { body: { append() {}, classList: { contains() { return false; } } }, activeElement: previous,
    querySelector: () => null, addEventListener(type, fn) { if (type === "keydown") keydown = fn; } };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../easyread/web/js/reader/find.js"), "utf8"), { window: { PR }, document });
  return { panel, input, previous, focused: () => focused, press(key, modifiers = {}) {
    const event = { key, target: input, preventDefault() { this.prevented = true; }, stopImmediatePropagation() {}, ...modifiers };
    keydown(event); return event;
  } };
}

test("Ctrl+F and Command+F open reader search without a toolbar button", () => {
  for (const modifier of ["ctrlKey", "metaKey"]) {
    const r = searchReader();
    assert.equal(r.press("f", { [modifier]: true }).prevented, true);
    assert.equal(r.panel.hidden, false);
    assert.equal(r.input.placeholder, "搜索原文与译文");
    assert.equal(r.focused(), "search");
  }
});

test("the search guide provides accessible labels with no toolbar", () => {
  const {labels} = require("../../easyread/web/reading-help.json").eo;
  const r = searchReader({lang:"eo",labels});
  r.press("f", {ctrlKey:true});
  assert.equal(r.panel.lang,"eo");
  assert.equal(r.input["aria-label"],labels.search[1]);
  assert.equal(r.panel.querySelector("[data-prev]").title,labels.search[2]);
  assert.equal(r.panel.querySelector("[data-next]")["aria-label"],labels.search[3]);
  assert.equal(r.panel.querySelector("[data-close]").title,labels.source[8]);
});

test("Escape closes reader search and restores the previous focus", () => {
  const r = searchReader();
  r.press("f", { ctrlKey: true });
  r.press("f", { ctrlKey: true });
  r.press("Escape");
  assert.equal(r.panel.hidden, true);
  assert.equal(r.focused(), "previous");
});

test("closing search handles a removed focus target", () => {
  const r = searchReader();
  r.press("f", { metaKey: true });
  r.previous.isConnected = false;
  r.press("Escape");
  assert.equal(r.panel.hidden, true);
  assert.equal(r.focused(), null);
});
