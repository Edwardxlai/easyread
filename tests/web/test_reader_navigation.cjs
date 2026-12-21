const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");

function reader(reducedMotion = false) {
  const listeners = new Map(), timers = new Map(), scrolls = [], observers = [];
  let nextTimer = 0;
  const PR = { state: {}, $: () => ({ offsetHeight: 50 }), throttle: fn => fn, on() {} };
  const window = {
    PR,
    matchMedia: () => ({ matches: reducedMotion }),
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { listeners.get(type)?.delete(fn); },
    scrollTo(value) { scrolls.push(value); if (value.behavior === "instant") context.scrollY = value.top; },
  };
  const context = {
    window, innerHeight: 800, scrollY: 0,
    document: { body: {}, documentElement: { scrollHeight: 20000 }, addEventListener: window.addEventListener },
    setTimeout(fn) { timers.set(++nextTimer, fn); return nextTimer; },
    clearTimeout(id) { timers.delete(id); },
    ResizeObserver: class {
      constructor(fn) { this.fn = fn; observers.push(this); }
      observe() {} disconnect() { this.disconnected = true; }
    },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../easyread/web/js/reader/actions.js"), "utf8"), context);
  function block(top, height) {
    return {
      top, height, isConnected: true, style: { contentVisibility: "auto" }, closest() { return this; },
      getBoundingClientRect() { return { top: this.top - context.scrollY, height: this.height }; },
    };
  }
  return { PR, context, scrolls, observers, block, timers, fire(type, event) { [...(listeners.get(type) || [])].forEach(fn => fn(event)); } };
}

test("a long jump realigns after offscreen blocks and the target image change height", () => {
  const r = reader(), target = r.block(12000, 120);
  r.PR.centerOn(target);
  const initial = r.scrolls[0].top;
  r.context.scrollY = initial;
  target.top += 900;
  target.height = 400;
  r.fire("scrollend");
  assert.equal(r.context.scrollY, 12900 - 50 - (750 - 400) / 2);
  target.height = 600;
  r.observers[0].fn();
  assert.equal(r.context.scrollY, 12900 - 50 - (750 - 600) / 2);
  assert.equal(r.scrolls.at(-1).behavior, "instant");
});

test("a saved offset survives layout changes during and after a long jump", () => {
  const r = reader(), origin = r.block(3000, 100);
  r.PR.centerOn(r.block(18000, 120));
  r.context.scrollY = 7000;
  r.PR.centerOn(origin, false, 0);
  assert.equal(r.scrolls.at(-1).behavior, "smooth");
  assert.equal(r.scrolls.at(-1).top, 3000);
  origin.top += 200;
  r.fire("scrollend");
  assert.equal(r.context.scrollY, 3200);
  r.PR.centerOn(origin, true, 120);
  assert.equal(r.context.scrollY, 3080);
});

test("the startup timeout cannot interrupt a long native scroll", () => {
  const r = reader();
  r.PR.centerOn(r.block(18000, 120));
  const startup = [...r.timers.keys()][0];
  r.context.scrollY = 9000;
  r.fire("scroll");
  assert.equal(r.timers.has(startup), false);
  assert.equal(r.scrolls.length, 1);
  r.fire("scrollend");
  assert.equal(r.context.scrollY, r.scrolls[0].top);
});

function checkHistoryMotion(behavior) {
  const r = reader(behavior === "instant"), { PR, context } = r;
  function finishJump() {
    assert.equal(r.scrolls.at(-1).behavior, behavior);
    context.scrollY = r.scrolls.at(-1).top;
    r.fire("scrollend");
  }
  const origin = r.block(3000, 200), target = r.block(12000, 100);
  target.id = "b-s6";
  target.classList = { remove() {}, add() {} };
  context.scrollY = 2870;
  context.location = { hash: "#b-s4" };
  context.history = {
    pushState(state) { this.state = state; },
    replaceState(state, _, hash) { context.location.hash = hash; },
  };
  context.document.getElementById = id => ({ "b-s4": origin, "b-s6": target })[id];
  context.document.body.appendChild = () => {};
  Object.assign(PR, {
    debounce: fn => fn, readingBlock: () => "s4", blockById: {}, el: () => ({ append() {} }),
    icon: () => "", t: s => s, esc: s => s,
  });
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../easyread/web/js/reader/jumpback.js"), "utf8"), context);
  PR.jumpTo("b-s6");
  assert.equal(context.history.scrollRestoration, "manual");
  finishJump();
  origin.top += 250;
  context.location.hash = "#b-s4";
  r.fire("popstate", {state: null});
  finishJump();
  assert.equal(origin.getBoundingClientRect().top, 130);
  assert.equal(PR.snapshotJumpBack().length, 0);
  context.location.hash = "#b-s6";
  r.fire("popstate", {state: context.history.state});
  finishJump();
  assert.equal(target.getBoundingClientRect().top, 375);
  assert.equal(PR.snapshotJumpBack().length, 1);
}

test("outline, Back and Forward scroll smoothly and restore the reading offset", () => checkHistoryMotion("smooth"));
test("reduced motion applies to the outline, Back and Forward", () => checkHistoryMotion("instant"));

test("clicking a citation deep in a long paragraph records the link itself for Back", () => {
  const r = reader(), paragraph = r.block(1200, 1600), link = r.block(2324, 22);
  link.dataset = { ref: "21" };
  link.classList = { contains: name => name === "cite" };
  link.closest = selector => selector === "#paper .blk" ? paragraph :
    selector.startsWith("a,") || selector.includes("a.cite") ? link : null;
  r.PR.hidePopover = () => {};
  let jump;
  r.PR.jumpTo = (id, options) => { jump = {id, options}; };
  r.fire("click", { target: link, preventDefault() {} });
  assert.equal(jump.id, "ref-21");
  assert.equal(jump.options.origin, link);
});

test("manual input cancels corrections and restores normal deferred rendering", () => {
  const r = reader(), target = r.block(12000, 120);
  r.PR.centerOn(target);
  r.fire("wheel");
  target.top += 900;
  r.fire("scrollend"); r.observers[0].fn();
  assert.equal(r.scrolls.length, 1);
  assert.equal(target.style.contentVisibility, "auto");
  assert.equal(r.observers[0].disconnected, true);
  assert.equal(r.timers.size, 0);
});

test("a click after a find jump keeps the target laid out throughout pointerdown", () => {
  const r = reader(), target = r.block(12000, 120);
  r.PR.centerOn(target, true);
  r.fire("pointerdown");
  assert.equal(target.style.contentVisibility, "visible");
  const deferredStop = [...r.timers.values()].at(-1);
  deferredStop();
  assert.equal(target.style.contentVisibility, "auto");
  assert.equal(r.observers[0].disconnected, true);
});

test("a second jump cancels the first destination and clips tall targets to the document", () => {
  const r = reader(), first = r.block(12000, 120), second = r.block(19900, 1200);
  r.PR.centerOn(first);
  r.PR.centerOn(second, true);
  assert.equal(first.style.contentVisibility, "auto");
  assert.equal(r.observers[0].disconnected, true);
  assert.equal(r.context.scrollY, 19200);
  const count = r.scrolls.length;
  r.observers[0].fn();
  assert.equal(r.scrolls.length, count);
});
