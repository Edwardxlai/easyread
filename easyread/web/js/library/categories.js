/* 文件夹的数据操作：新建、重命名、删除、拖拽排序、放进 / 拿出论文，以及侧栏设置（顺序、隐藏、置顶、展开）。
   单层扁平结构，不支持子文件夹。侧栏设置存在 prefs.json 的 library 里，本机再存一份，打开时先用本机的不闪。 */
(function (PR) {
  "use strict";
  const L = PR.lib, T = PR.catTree;

  L.side = Object.assign({ cats: [], hidden: [], pinned: [], collapsed: [], expanded: [] }, PR.ls.get("easyread-lib-side", {}));
  const fixLists = () => ["collapsed", "expanded"].forEach((k) => { if (!Array.isArray(L.side[k])) L.side[k] = []; });
  fixLists();
  L.saveSide = function () {
    PR.ls.set("easyread-lib-side", L.side);
    PR.savePrefs("library", { cats: L.side.cats, hidden: L.side.hidden, pinned: L.side.pinned, collapsed: L.side.collapsed, expanded: L.side.expanded });
  };
  L.useServerSide = (p) => { if (p && p.library) { Object.assign(L.side, p.library); fixLists(); PR.ls.set("easyread-lib-side", L.side); L.render(); } };

  L.cats = function () {
    const out = L.side.cats.slice();
    (L.projects || []).forEach((p) => { if (p.category && !out.includes(p.category)) out.push(p.category); });
    L.items.forEach((i) => (i.tags || []).forEach((t) => { if (!out.includes(t)) out.push(t); }));
    return T.ordered(out);
  };
  L.inCat = (i, c) => (i.tags || []).includes(c);
  L.isPinned = (key) => L.side.pinned.includes(key);
  L.togglePin = (key) => {
    L.side.pinned = L.isPinned(key) ? L.side.pinned.filter((k) => k !== key) : [key].concat(L.side.pinned);
    L.saveSide(); L.render();
  };

  async function patchMany(changes) {
    changes.forEach(([id, f]) => Object.assign(L.byId(id) || {}, f));
    L.render();
    for (const [id, f] of changes) await PR.api("/api/p/" + id + "/item", { method: "POST", body: f }).catch((e) => PR.toast(PR.t("保存失败：{msg}", { msg: PR.esc(e.message) })));
    L.load();
  }
  L.patchMany = patchMany;

  L.addCat = function (name, paperId) {
    name = T.clean(name);
    if (!name) return L.render();
    if (!L.cats().includes(name)) L.side.cats = L.cats().concat(name);
    L.saveSide();
    const add = [].concat(paperId || []).map(L.byId).filter((it) => it && !(it.tags || []).includes(name));
    if (add.length) return patchMany(add.map((it) => [it.id, { tags: (it.tags || []).concat(name) }]));
    L.render();
  };

  L.renameCat = async function (from, to) {
    to = T.clean(to);
    if (!to || to === from) return L.render();
    if (L.cats().includes(to)) { PR.toast(PR.t("已经有叫“{name}”的文件夹", { name: PR.esc(to) })); return L.render(); }
    if (L.hasFolderUnder?.(from) && !(await L.moveFolderCategories(from, to))) return;
    const mv = (c) => (c === from ? to : c);
    const mvKey = (k) => (k === "c:" + from ? "c:" + to : k);
    L.side.cats = L.cats().map(mv);
    L.side.pinned = L.side.pinned.map(mvKey);
    L.side.hidden = L.side.hidden.map(mvKey);
    L.side.collapsed = L.side.collapsed.map(mv);
    L.side.expanded = L.side.expanded.map(mv);
    if (L.tag === from) L.tag = to;
    L.saveSide();
    patchMany(L.items.filter((i) => L.inCat(i, from)).map((i) => [i.id, { tags: Array.from(new Set(i.tags.map(mv))) }]));
  };

  L.deleteCat = async function (name, at) {
    const n = L.items.filter((i) => L.inCat(i, name)).length;
    const body = n ? PR.t("里面的 {n} 篇论文不会删，只是不再属于这个文件夹。", { n }) : "";
    if (!(await PR.confirm({ title: PR.t("删除文件夹“{name}”？", { name }), body, ok: PR.t("删除"), danger: true, at }))) return;
    if (L.hasFolderUnder?.(name) && !(await L.moveFolderCategories(name, null))) return;
    L.side.cats = L.cats().filter((c) => c !== name);
    L.side.pinned = L.side.pinned.filter((k) => k !== "c:" + name);
    L.side.hidden = L.side.hidden.filter((k) => k !== "c:" + name);
    L.side.collapsed = L.side.collapsed.filter((c) => c !== name);
    L.side.expanded = L.side.expanded.filter((c) => c !== name);
    if (L.tag === name) L.tag = null;
    L.saveSide();
    patchMany(L.items.filter((i) => L.inCat(i, name)).map((i) => [i.id, { tags: i.tags.filter((t) => t !== name) }]));
  };

  L.toggleInCat = function (id, name) {
    const it = L.byId(id);
    if (!it) return;
    const has = (it.tags || []).includes(name);
    patchMany([[id, { tags: has ? it.tags.filter((t) => t !== name) : (it.tags || []).concat(name) }]]);
  };
  L.setHidden = function (view, hide) {
    L.side.hidden = hide ? Array.from(new Set(L.side.hidden.concat(view))) : L.side.hidden.filter((v) => v !== view);
    if (hide && L.view === view) L.view = "all";
    L.saveSide(); L.render();
  };
  L.moveCat = function (name, d) {
    L.side.cats = T.shift(L.cats(), name, d);
    L.saveSide(); L.render();
  };
  L.placeCat = function (c, target, where) {
    if (!c || !target || c === target || !["before", "after"].includes(where)) return;
    L.side.cats = T.place(L.cats(), c, target, where);
    L.saveSide();
    L.render();
  };
  L.isOpen = (c) => L.side.expanded.includes(c);
  const setOpen = (c, open) => {
    L.side.expanded = L.side.expanded.filter((x) => x !== c).concat(open ? c : []);
    L.side.collapsed = L.side.collapsed.filter((x) => x !== c).concat(open ? [] : c);
  };
  L.toggleFold = function (c) {
    setOpen(c, !L.isOpen(c));
    L.saveSide(); L.render();
  };
})(window.PR);
