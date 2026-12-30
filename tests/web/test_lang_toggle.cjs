const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SRC = fs.readFileSync(path.join(__dirname, "..", "..", "easyread", "web", "js", "common", "lang-toggle.js"), "utf8");
const catalog = require("../../easyread/web/languages.json");
const CODES = catalog.ui;

const langButton = (lang, { protocol = "http:" } = {}) => {
  const posted = [];
  const attrs = {};
  const btn = { setAttribute: (k, v) => { attrs[k] = v; } };
  const menu = { items: null, open: false, closed: 0, rows: [] };
  const list = { dataset: {}, querySelectorAll: () => menu.rows };
  const PR = {
    applyLanguageChanges: commit => commit(),
    lang, uiLanguages: CODES.map(code => [code, catalog.languages[code][0]]), t: (s) => s, esc: (s) => s, toast() {}, icon: (name) => "<svg " + name + ">",
    $: (sel) => (sel === "#langBtn" ? btn : sel === "#ctxmenu .menu-list" ? list : menu.open ? list : null),
    menu(anchor, items) {
      assert.equal(anchor, btn);
      menu.items = [...items];  // 沙箱里建的数组换成这边的，deepEqual 才比得了
      menu.open = true;
      menu.rows = menu.items.map(() => { const row = { setAttribute: (k, v) => { row[k] = v; } }; return row; });
    },
    closeMenu() { menu.open = false; menu.closed += 1; },
    api: async (url, options) => { assert.equal(url, "/api/prefs"); posted.push(options.body.ui.lang); },
  };
  vm.runInNewContext(SRC, {
    window: { PR }, sessionStorage: { setItem() {} },
    location: { protocol, href: "http://127.0.0.1/", replace() {} },
  });
  return { btn, attrs, menu, list, posted };
};

test("按钮上写的是当前界面语言，带下拉箭头", () => {
  for (const [lang, label] of [["zh", "中"], ["zh-Hant", "繁"], ["en", "EN"], ["ko", "KO"]]) {
    const { btn, attrs } = langButton(lang);
    assert.equal(btn.innerHTML, "<span>" + label + "</span><svg chevron>", lang);
    assert.equal(btn.title, "界面语言", lang);
    assert.equal(attrs["aria-haspopup"], "menu", lang);
  }
});

test("点开列出全部界面语言，名字用各自的写法，当前这一项打勾", () => {
  for (const lang of CODES) {
    const { btn, menu, list } = langButton(lang);
    btn.onclick();
    assert.deepEqual(menu.items.map((it) => it.label), CODES.map(code => catalog.languages[code][0]), lang);
    assert.deepEqual(menu.rows.map((row) => row.lang), CODES.map(code => code === "zh" ? "zh-Hans" : code), lang);
    assert.deepEqual(menu.items.map((it) => it.kbd), CODES.map((code) => (code === lang ? "✓" : "")), lang);
    assert.deepEqual(menu.rows.map((row) => row["aria-current"]), CODES.map((code) => (code === lang ? "true" : undefined)), lang);
    assert.equal(list.dataset.owner, "lang", lang);
  }
});

test("选哪种就存哪种，各语言之间直接互相切换；选当前这种不动", async () => {
  for (const from of CODES) {
    for (const to of CODES) {
      const { btn, menu, posted } = langButton(from);
      btn.onclick();
      await menu.items[CODES.indexOf(to)].fn();
      assert.deepEqual(posted, from === to ? [] : [to], from + " → " + to);
    }
  }
});

test("菜单开着时再点按钮是收起，不重开", () => {
  const { btn, menu } = langButton("ko");
  let stopped = 0;
  const down = { stopPropagation: () => { stopped += 1; } };
  btn.onmousedown(down);
  assert.equal(stopped, 0);
  btn.onclick();
  assert.equal(menu.open, true);
  btn.onmousedown(down);
  assert.equal(stopped, 1);
  btn.onclick();
  assert.equal(menu.open, false);
  assert.equal(menu.closed, 1);
});

test("离线单文件版不显示这个按钮", () => {
  const { btn } = langButton("ko", { protocol: "file:" });
  assert.equal(btn.hidden, true);
  assert.equal(btn.onclick, undefined);
});
