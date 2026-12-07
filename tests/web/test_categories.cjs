const assert = require("node:assert/strict");
const { test } = require("node:test");
const { page } = require("../helpers/library_page.cjs");

const papers = () => [
  { id: "p1", title_zh: "甲", tags: ["水温观测"], added: "2026-01-01", status: "unread" },
  { id: "p2", title_zh: "乙", tags: ["ML/2026-10"], added: "2026-01-02", status: "unread" },
  { id: "p3", title_zh: "丙", tags: ["MLOps"], added: "2026-01-03", status: "unread" },
];
const boot = async () => { const p = page().library(papers(), ["水温观测", "ML", "ML/2026-10", "ML/2026-11", "MLOps"]); await p.boot(); return p; };
const tags = (p, id) => Array.from(p.PR.lib.byId(id).tags);

test("parent folder filters papers in itself and its subfolders", async () => {
  const p = await boot(), L = p.PR.lib;
  assert.deepEqual(Array.from(L.cats()), ["水温观测", "ML", "ML/2026-10", "ML/2026-11", "MLOps"]);
  L.tag = "ML";
  assert.deepEqual(L.filtered().map((i) => i.id), ["p2"]);
  L.tag = "ML/2026-10";
  assert.deepEqual(L.filtered().map((i) => i.id), ["p2"]);
  L.tag = "ML/2026-11";
  assert.deepEqual(L.filtered().map((i) => i.id), []);
});

test("renaming a parent folder cascades to subfolders, pinned state, selection, and paper tags", async () => {
  const p = await boot(), L = p.PR.lib;
  L.side.pinned = ["c:ML/2026-10"];
  L.tag = "ML/2026-10";
  await L.renameCat("ML", "Deep");
  assert.deepEqual(tags(p, "p2"), ["Deep/2026-10"]);
  assert.deepEqual(tags(p, "p3"), ["MLOps"]);
  assert.deepEqual(Array.from(L.side.pinned), ["c:Deep/2026-10"]);
  assert.equal(L.tag, "Deep/2026-10");
  assert.ok(L.cats().includes("Deep/2026-11"));
});

test("adding a subfolder creates and expands its parent folder while capping at 2 levels", async () => {
  const p = await boot(), L = p.PR.lib;
  await L.addCat(" NLP / BERT / Extra ", "p2");
  assert.ok(L.cats().includes("NLP"));
  assert.ok(L.cats().includes("NLP/BERT／Extra"));
  assert.ok(L.isOpen("NLP"));
  assert.deepEqual(tags(p, "p2"), ["ML/2026-10", "NLP/BERT／Extra"]);
});

test("placeCat reorders siblings and nests childless folders into top-level folders", async () => {
  const p = await boot(), L = p.PR.lib;
  p.PR.toast = () => {};
  await L.placeCat("MLOps", "水温观测", "before");
  assert.deepEqual(Array.from(L.cats()), ["MLOps", "水温观测", "ML", "ML/2026-10", "ML/2026-11"]);
  await L.placeCat("MLOps", "ML", "inside");
  assert.ok(L.cats().includes("ML/MLOps"));
  assert.deepEqual(tags(p, "p3"), ["ML/MLOps"]);
  // Folder that already has subfolders cannot be nested inside another folder
  await L.placeCat("ML", "水温观测", "inside");
  assert.ok(L.cats().includes("ML") && !L.cats().includes("水温观测/ML"));
});

test("sidebar shows new-subfolder action only on top-level folders and detail panel hides unassigned subfolders", async () => {
  const p = page();
  p.library(papers(), ["水温观测", "ML", "ML/2026-10", "ML/2026-11"]);
  const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
  const webJs = (f) => fs.readFileSync(path.join(__dirname, "../../easyread/web/js/", f), "utf8");
  let capturedMenu = null;
  const orig$ = p.PR.$;
  p.PR.$ = (sel, root) => sel === ".side-input" ? null : orig$(sel, root);
  p.PR.menu = (where, items) => { capturedMenu = items; };
  p.PR.sideTreeHtml = (cats, o) => cats.map((c) => o.catRow(c, false, false, p.PR.catTree.depth(c))).join("");
  p.PR.foldSlot = () => '<span class="tw"></span>';
  p.PR.titles = (i) => ({ main: i.title_zh, short: i.title_zh });
  p.PR.relTime = () => "刚刚";
  p.PR.usageCard = () => "";
  p.PR.usageShort = () => "";
  const sideClicks = [];
  p.node("#side").addEventListener = (name, fn) => { if (name === "click") sideClicks.push(fn); };
  const ctx = { window: { PR: p.PR }, document: { body: p.node("body"), activeElement: p.node("active"), addEventListener() {}, querySelector() { return null; } }, matchMedia: () => ({ matches: false, addEventListener() {} }), setTimeout, clearTimeout };
  vm.runInNewContext(webJs("library/sidebar.js"), ctx);
  vm.runInNewContext(webJs("library/project-folders.js"), ctx);
  vm.runInNewContext(webJs("library/detail.js"), ctx);
  await p.boot();
  p.PR.lib.useProjects([{ id: "proj1", category: "水温观测", path: "C:\\review\\水温观测", auto_translate: true, papers: ["p1"], subcategories: [] }]);
  p.PR.renderSide();
  const sideHtml = p.node("#side").innerHTML;
  assert.match(sideHtml, /^<h3>分类[\s\S]*data-view="all"[\s\S]*data-view="reading"[\s\S]*data-cat="水温观测"/, "内置分类与自建分类统一在同一个「分类」组下");
  const readingRow = (sideHtml.match(/<div[^>]*data-view="reading"[^>]*>[\s\S]*?<\/div>/) || [""])[0];
  assert.ok(readingRow && !/data-more/.test(readingRow), "内置分类行悬停不显示 ⋯");
  assert.match(readingRow, /class="tw"/, "内置分类与自建分类共享折叠槽保证图标列对齐");
  assert.match(sideHtml, /draggable="true"/, "自建分类行支持鼠标直接拖拽");

  // Trigger folder ⋯ menu on top-level 水温观测
  const catRowNode = { dataset: { cat: "水温观测" }, hasAttribute: () => false, closest(sel) { return sel === ".srow" ? this : null; } };
  const moreNode = { dataset: {}, closest: (sel) => sel === "[data-more]" ? {} : sel === ".srow" ? catRowNode : null };
  sideClicks.forEach((fn) => fn({ target: moreNode, preventDefault() {}, stopPropagation() {} }));
  const folderLabels = Array.from(capturedMenu.filter((x) => x !== "-").map((x) => x.label));
  assert.deepEqual(folderLabels, ["置顶", "新建子分类…", "分类设置…", "加入后自动翻译", "重命名", "导出引用", "删除分类"]);

  // Trigger folder ⋯ menu on 2nd-level subfolder ML/2026-10 (should NOT allow 3rd level)
  const subRowNode = { dataset: { cat: "ML/2026-10" }, hasAttribute: () => false, closest(sel) { return sel === ".srow" ? this : null; } };
  const subMoreNode = { dataset: {}, closest: (sel) => sel === "[data-more]" ? {} : sel === ".srow" ? subRowNode : null };
  sideClicks.forEach((fn) => fn({ target: subMoreNode, preventDefault() {}, stopPropagation() {} }));
  const subLabels = Array.from(capturedMenu.filter((x) => x !== "-").map((x) => x.label));
  assert.ok(!subLabels.includes("新建子分类…"), "二级子分类不再提供新建子分类");

  // Right-side detail panel for p2 (in ML/2026-10): only shows assigned categories (not unassigned top-level or sibling categories)
  p.PR.lib.selected = "p2";
  p.PR.renderDetail();
  const detailHtml = p.node("#detail").innerHTML;
  assert.match(detailHtml, /data-cattoggle="ML\/2026-10"/);
  assert.ok(!/data-cattoggle="水温观测"/.test(detailHtml), "未归属的顶层分类不再平铺在右侧详情里");
  assert.ok(!/data-cattoggle="ML"/.test(detailHtml), "未直接归属的父分类不重复堆在右侧详情里");
  assert.ok(!/data-cattoggle="ML\/2026-11"/.test(detailHtml), "未归属的子分类不堆在右侧详情里");
  assert.match(detailHtml, /data-d="newcat"[\s\S]*?添加分类/);

  // Icon distinction & menu subcategory path label ("父/子")
  assert.equal(p.PR.lib.catIcon("水温观测"), "folder");
  assert.equal(p.PR.lib.catIcon("ML"), "tag");
  assert.equal(p.PR.lib.catIcon("ML/2026-10"), "tag");
  const menuLabels = p.PR.lib.catMenuItems("p2").filter((x) => x !== "-").map((x) => x.label);
  assert.ok(menuLabels.includes("ML/2026-10"), "菜单里子分类直接显示为 父/子（如 111/222）");

  p.PR.lib.tag = "水温观测";
  p.PR.lib.renderProjectOptions(p.PR.lib.folderInfo("水温观测"));
  assert.equal(p.node("#folderStatusBtn").hidden, false);
  assert.match(p.node("#folderStatusBtn").innerHTML, /自动翻译/);
  p.PR.lib.tag = "ML";
  p.PR.lib.renderProjectOptions(null);
  assert.equal(p.node("#folderStatusBtn").hidden, true, "普通无关联文件夹不显示多余横条或胶囊");

  p.PR.rowMenu("p1", { closest: (sel) => sel === "#detail" ? {} : null });
  const detailLabels = capturedMenu.filter((x) => x !== "-").map((x) => x.label);
  assert.ok(!detailLabels.includes("打开阅读") && !detailLabels.includes("更多"), "详情 ⋯ 不重复已有按钮，也不套娃更多");
  assert.ok(detailLabels.includes("移到回收站"));

  p.PR.rowMenu("p1", { x: 10, y: 10 });
  const rowLabels = capturedMenu.filter((x) => x !== "-").map((x) => x.label);
  assert.ok(!rowLabels.includes("更多") && rowLabels.includes("移到回收站"), "列表右键一层铺平，无套娃更多");
  const statusGroup = capturedMenu.find((x) => x && x.label === "切换状态…");
  assert.ok(Array.isArray(statusGroup.items) && statusGroup.items.length === 3, "带箭头的分组使用子菜单数组而不是替换主菜单");
});

test("PR.menu expands submenu beside parent menu on hover and click without replacing parent menu", () => {
  const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
  const webJs = (f) => fs.readFileSync(path.join(__dirname, "../../easyread/web/js/", f), "utf8");
  const nodes = new Map();
  const makeEl = (tag, attrs = {}) => {
    const cls = new Set(String(attrs.class || "").split(/\s+/).filter(Boolean));
    const attrMap = new Map(Object.entries(attrs));
    const el = {
      tagName: tag.toUpperCase(),
      id: attrs.id || "",
      innerHTML: "",
      style: {},
      offsetWidth: 200,
      offsetHeight: 120,
      dataset: {},
      classList: {
        add: (...cs) => cs.forEach((c) => cls.add(c)),
        remove: (...cs) => cs.forEach((c) => cls.delete(c)),
        contains: (c) => cls.has(c),
      },
      setAttribute: (k, v) => { attrMap.set(k, String(v)); if (k === "id") { el.id = String(v); nodes.set("#" + v, el); } },
      getAttribute: (k) => attrMap.get(k) || null,
      hasAttribute: (k) => attrMap.has(k),
      getBoundingClientRect: () => ({ left: 100, right: 300, top: 80, bottom: 200 }),
      contains: () => true,
      querySelectorAll: () => [],
    };
    if (el.id) nodes.set("#" + el.id, el);
    return el;
  };
  const doc = {
    body: { appendChild(el) { if (el.id) nodes.set("#" + el.id, el); } },
    createElement: (tag) => makeEl(tag),
    querySelector: (sel) => {
      if (sel === "#ctxsubmenu.open") {
        const sm = nodes.get("#ctxsubmenu");
        return sm && sm.classList.contains("open") ? sm : null;
      }
      return nodes.get(sel) || null;
    },
    querySelectorAll: () => [],
    addEventListener() {},
  };
  const window = { PR: { t: (s) => s, lang: "zh" }, innerWidth: 1280, innerHeight: 800, addEventListener() {} };
  vm.runInNewContext(webJs("common/util.js"), { window, document: doc, innerWidth: 1280, innerHeight: 800, location: { protocol: "http:" }, localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, setTimeout, clearTimeout });

  let chosen = null;
  window.PR.menu({ x: 100, y: 80 }, [
    { label: "打开阅读", fn: () => { chosen = "read"; } },
    { label: "切换状态…", items: [{ label: "在读", fn: () => { chosen = "reading"; } }] },
  ]);
  const main = nodes.get("#ctxmenu");
  assert.ok(main.classList.contains("open"));
  const parentHtmlBefore = main.innerHTML;

  // Hovering (or clicking) the submenu row opens #ctxsubmenu while keeping #ctxmenu intact
  const subRowBtn = makeEl("button", { "aria-haspopup": "menu", "aria-expanded": "false" });
  subRowBtn.dataset = { i: "1" };
  subRowBtn.closest = (sel) => sel === "[data-i]" ? subRowBtn : null;
  main.onmouseover({ target: subRowBtn });
  const sub = nodes.get("#ctxsubmenu");
  assert.ok(sub && sub.classList.contains("open"), "悬停即在侧旁展开子菜单");
  assert.ok(main.classList.contains("open") && main.innerHTML === parentHtmlBefore, "主菜单保持打开且内容不被替换");

  main.onclick({ target: subRowBtn, stopPropagation() {} });
  assert.ok(sub.classList.contains("open") && main.classList.contains("open"), "点击子菜单项也不会关掉或替换主菜单");

  // Clicking a leaf inside #ctxsubmenu runs fn and closes both menus
  const leafBtn = { dataset: { i: "0" }, disabled: false, closest: (sel) => sel === "[data-i]" ? leafBtn : null };
  sub.onclick({ target: leafBtn });
  assert.equal(chosen, "reading");
  assert.ok(!main.classList.contains("open") && !sub.classList.contains("open"), "点击子菜单具体项后一起收起");
});
