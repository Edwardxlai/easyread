/* 分类的数据操作：新建、重命名、删除、拖拽排序与移入子分类、放进 / 拿出论文，以及侧栏设置（顺序、隐藏、置顶、展开）。
   支持 2 级分类（顶层 / 二级子分类），可按需关联本机目录与开启自动翻译。侧栏设置存在 prefs.json 的 library 里，本机再存一份，打开时先用本机的不闪。 */
(function (PR) {
  "use strict";
  const L = PR.lib, T = PR.catTree;
  // Keep the punctuation of the surrounding dialog in its own direction,
  // even when the category name mixes scripts. Never alter the stored name.
  const displayName = name => "\u2068" + T.label(name) + "\u2069";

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
    (L.projects || []).forEach((p) => {
      if (p.category && !out.includes(p.category)) out.push(p.category);
      (p.subcategories || []).forEach((sc) => { if (sc && !out.includes(sc)) out.push(sc); });
    });
    L.items.forEach((i) => (i.tags || []).forEach((t) => { if (!out.includes(t)) out.push(t); }));
    return T.ordered(out);
  };
  L.inCat = (i, c) => (i.tags || []).some((t) => T.under(t, c));
  L.catHasFolder = (c) => Boolean(L.folderInfo?.(c)?.path || (T.parent(c) && L.folderInfo?.(T.parent(c))?.path));
  L.catIcon = (c) => (L.catHasFolder(c) ? "folder" : "tag");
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
    const par = T.parent(name);
    const list = L.cats();
    if (!list.includes(name)) L.side.cats = T.ordered(list.concat(name));
    if (par && !L.side.expanded.includes(par)) {
      L.side.expanded = L.side.expanded.concat(par);
      L.side.collapsed = L.side.collapsed.filter((x) => x !== par);
    }
    L.saveSide();
    const add = [].concat(paperId || []).map(L.byId).filter((it) => it && !(it.tags || []).includes(name));
    if (add.length) return patchMany(add.map((it) => [it.id, { tags: (it.tags || []).concat(name) }]));
    L.render();
  };

  L.renameCat = async function (from, to) {
    to = T.clean(to);
    if (!to || to === from) return L.render();
    const cats = L.cats();
    if (T.hasChildren(cats, from) && T.depth(to) > 0) {
      PR.toast(PR.t("已有子分类，不能再放进其他分类里"));
      return L.render();
    }
    const moving = cats.filter((c) => T.under(c, from));
    const conflict = moving.map((c) => T.move(c, from, to)).find((next) => cats.includes(next) && !T.under(next, from));
    if (conflict) {
      PR.toast(PR.t("已经有叫“{name}”的分类", { name: PR.esc(displayName(conflict)) }));
      return L.render();
    }
    if (L.hasFolderUnder?.(from) && !(await L.moveFolderCategories(from, to))) return;
    const mv = (c) => T.move(c, from, to);
    const mvKey = (k) => (k.startsWith("c:") ? "c:" + mv(k.slice(2)) : k);
    L.side.cats = T.ordered(cats.map(mv));
    L.side.pinned = Array.from(new Set(L.side.pinned.map(mvKey)));
    L.side.hidden = Array.from(new Set(L.side.hidden.map(mvKey)));
    L.side.collapsed = Array.from(new Set(L.side.collapsed.map(mv)));
    L.side.expanded = Array.from(new Set(L.side.expanded.map(mv)));
    const newParent = T.parent(to);
    if (newParent && !L.side.expanded.includes(newParent)) {
      L.side.expanded = L.side.expanded.concat(newParent);
      L.side.collapsed = L.side.collapsed.filter((x) => x !== newParent);
    }
    if (L.tag && T.under(L.tag, from)) L.tag = mv(L.tag);
    L.saveSide();
    patchMany(L.items.filter((i) => L.inCat(i, from)).map((i) => [i.id, { tags: Array.from(new Set(i.tags.map(mv))) }]));
  };

  L.deleteCat = async function (name, at) {
    const subCount = T.children(L.cats(), name).length;
    const n = L.items.filter((i) => L.inCat(i, name)).length;
    let body = "";
    if (subCount && n) body = PR.t("里面的 {sub} 个子分类会一起移除；{n} 篇论文不会删，只是不再属于这些分类。", { sub: subCount, n });
    else if (subCount) body = PR.t("里面的 {sub} 个子分类会一起移除，论文不会被删除。", { sub: subCount });
    else if (n) body = PR.t("里面的 {n} 篇论文不会删，只是不再属于这个分类。", { n });
    if (!(await PR.confirm({ title: PR.t("删除分类“{name}”？", { name: displayName(name) }), body, ok: PR.t("删除"), danger: true, at }))) return;
    if (L.hasFolderUnder?.(name) && !(await L.moveFolderCategories(name, null))) return;
    L.side.cats = L.cats().filter((c) => !T.under(c, name));
    L.side.pinned = L.side.pinned.filter((k) => !(k.startsWith("c:") && T.under(k.slice(2), name)));
    L.side.hidden = L.side.hidden.filter((k) => !(k.startsWith("c:") && T.under(k.slice(2), name)));
    L.side.collapsed = L.side.collapsed.filter((c) => !T.under(c, name));
    L.side.expanded = L.side.expanded.filter((c) => !T.under(c, name));
    if (L.tag && T.under(L.tag, name)) L.tag = null;
    L.saveSide();
    patchMany(L.items.filter((i) => L.inCat(i, name)).map((i) => [i.id, { tags: i.tags.filter((t) => !T.under(t, name)) }]));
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
  L.placeCat = async function (c, target, where) {
    if (!c || !target || c === target || !["before", "after", "inside"].includes(where)) return;
    if (where === "inside") {
      if (T.depth(target) > 0 || T.parent(c) === target) return;
      const dest = T.make(target, T.leaf(c));
      if (dest && dest !== c) await L.renameCat(c, dest);
      return;
    }
    const targetParent = T.parent(target);
    if (T.parent(c) !== targetParent) {
      const dest = targetParent ? T.make(targetParent, T.leaf(c)) : T.clean(T.leaf(c));
      if (!dest || dest === c) return;
      await L.renameCat(c, dest);
      if (L.cats().includes(dest)) {
        L.side.cats = T.place(L.cats(), dest, target, where);
        L.saveSide();
        L.render();
      }
      return;
    }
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
