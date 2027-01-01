/* 分类的数据操作：新建、重命名、删除、拖拽排序与移入子分类、放进 / 拿出论文，以及侧栏设置（顺序、隐藏、置顶、展开）。
   支持 2 级分类（顶层 / 二级子分类），可按需关联本机目录与开启自动翻译。侧栏设置存在 prefs.json 的 library 里，本机再存一份，打开时先用本机的不闪。 */
(function (PR) {
  "use strict";
  const L = PR.lib, T = PR.catTree;

  const sideFields = ["cats", "hidden", "pinned", "collapsed", "expanded"];
  const sidebar = (data) => Object.fromEntries(sideFields.map(k => [k, Array.isArray(data?.[k]) ? data[k] : []]));
  L.side = sidebar(PR.ls.get("easyread-lib-side", {}));
  let revision = null, categoryRevision = null, moves = [], pending = 0, lastSave = Promise.resolve();
  L.sideEpoch = 0;
  L.categoryMoveCount = () => moves.length;
  L.currentCategory = function (tag, offset) {
    if (!tag) return null;
    if (Number.isInteger(offset) && offset >= 0) {
      for (const { from, to } of moves.slice(offset)) {
        if (T.under(tag, from)) tag = to ? T.move(tag, from, to) : null;
        if (!tag) return null;
      }
    }
    return L.cats().includes(tag) ? tag : null;
  };
  L.useServerSide = function (data, epoch) {
    // A poll started before a save must not restore its old sidebar or revision.
    if (pending || epoch !== L.sideEpoch || !data.library_revision) return false;
    const changed = revision !== data.library_revision, offset = moves.length;
    if (changed) {
      revision = data.library_revision;
      categoryRevision = data.category_revision;
      L.side = sidebar(data.library);
      moves = data.library.category_moves || [];
      PR.ls.set("easyread-lib-side", L.side);
    }
    const oldTag = L.tag;
    L.tag = L.currentCategory(oldTag, offset);
    return changed || oldTag !== L.tag;
  };

  function reportError(e) {
    PR.toast(e.message === "VERSION_CONFLICT" ? PR.t("分类已变化，正在刷新，请稍后重试") : PR.t("保存失败：{msg}", { msg: PR.esc(e.message) }));
  }
  // Sidebar saves change the revision that paper tag writes check, so both share one queue.
  // A failed write invalidates all snapshots based on it.
  function enqueue(write) {
    pending++;
    lastSave = lastSave.then(async () => {
      try {
        if (!revision) return false;
        await write();
        return true;
      } catch (e) {
        revision = null;
        reportError(e);
        return false;
      } finally {
        L.sideEpoch++;
        pending--;
        if (!pending && !revision) await L.load();
      }
    });
    return lastSave;
  }
  L.saveSide = function () {
    const library = sidebar(L.side);
    L.render();
    return enqueue(async () => {
      const saved = await PR.api("/api/prefs", { method: "POST", body: { library, if_library_revision: revision } });
      revision = saved.library_revision;
      categoryRevision = saved.category_revision;
      PR.ls.set("easyread-lib-side", library);
    });
  };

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
    return L.saveSide();
  };

  async function staleCategory() {
    reportError(new Error("VERSION_CONFLICT"));
    await L.load();
    return false;
  }
  L.staleCategory = staleCategory;

  async function patchMany(changes, saveSide = false, moveSelection) {
    // Capture every precondition before any optimistic change, poll or network wait.
    const writes = changes.map(([id, f]) => [id, f.tags ? { ...f, if_tags: L.byId(id)?.tags } : f]);
    if (saveSide && !await L.saveSide()) return false;
    const tagged = writes.some(([, f]) => f.tags);
    if (!revision && tagged) return staleCategory();
    if (moveSelection && L.tag) L.tag = moveSelection(L.tag);
    changes.forEach(([id, f]) => Object.assign(L.byId(id) || {}, f));
    L.render();
    const send = (id, body) => PR.api("/api/p/" + id + "/item", { method: "POST", body });
    if (tagged) {
      const saved = await enqueue(async () => {
        const condition = categoryRevision ? { if_category_revision: categoryRevision } : { if_library_revision: revision };
        for (const [id, f] of writes) await send(id, f.tags ? { ...f, ...condition } : f);
      });
      if (!saved) return false;
    } else {
      for (const [id, f] of writes) await send(id, f).catch(reportError);
    }
    if (writes.length) L.load();
    return true;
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
    const add = [].concat(paperId || []).map(L.byId).filter((it) => it && !(it.tags || []).includes(name));
    return patchMany(add.map((it) => [it.id, { tags: (it.tags || []).concat(name) }]), true);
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
      PR.toast(PR.t("已经有叫“{name}”的分类", { name: PR.esc(T.label(conflict)) }));
      return L.render();
    }
    const base = revision;
    if (!cats.includes(from)) return staleCategory();
    if (L.hasFolderUnder?.(from) && !(await L.moveFolderCategories(from, to))) return;
    if (base !== revision) return staleCategory();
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
    const changes = L.items.filter((i) => L.inCat(i, from)).map((i) => [i.id, { tags: Array.from(new Set(i.tags.map(mv))) }]);
    return patchMany(changes, true, mv);
  };

  L.deleteCat = async function (name, at) {
    const subCount = T.children(L.cats(), name).length;
    const members = () => L.items.filter((i) => L.inCat(i, name)).map(i => [i.id, i.tags]);
    const base = revision, original = members(), n = original.length;
    const stale = () => base !== revision || JSON.stringify(original) !== JSON.stringify(members());
    let body = "";
    if (subCount && n) body = PR.t("里面的 {sub} 个子分类会一起移除；{n} 篇论文不会删，只是不再属于这些分类。", { sub: subCount, n });
    else if (subCount) body = PR.t("里面的 {sub} 个子分类会一起移除，论文不会被删除。", { sub: subCount });
    else if (n) body = PR.t("里面的 {n} 篇论文不会删，只是不再属于这个分类。", { n });
    if (!(await PR.confirm({ title: PR.t("删除分类“{name}”？", { name: T.label(name) }), body, ok: PR.t("删除"), danger: true, at }))) return;
    if (stale()) return staleCategory();
    if (L.hasFolderUnder?.(name)) {
      if (!await L.moveFolderCategories(name, null)) return;
      if (stale()) return staleCategory();
    }
    L.side.cats = L.cats().filter((c) => !T.under(c, name));
    L.side.pinned = L.side.pinned.filter((k) => !(k.startsWith("c:") && T.under(k.slice(2), name)));
    L.side.hidden = L.side.hidden.filter((k) => !(k.startsWith("c:") && T.under(k.slice(2), name)));
    L.side.collapsed = L.side.collapsed.filter((c) => !T.under(c, name));
    L.side.expanded = L.side.expanded.filter((c) => !T.under(c, name));
    const changes = original.map(([id, tags]) => [id, { tags: tags.filter((t) => !T.under(t, name)) }]);
    return patchMany(changes, true, tag => T.under(tag, name) ? null : tag);
  };

  L.toggleInCat = function (id, name, menuTags) {
    const it = L.byId(id);
    if (!it) return;
    if (menuTags && (JSON.stringify(menuTags) !== JSON.stringify(it.tags) || !L.cats().includes(name))) return staleCategory();
    const has = (it.tags || []).includes(name);
    return patchMany([[id, { tags: has ? it.tags.filter((t) => t !== name) : (it.tags || []).concat(name) }]]);
  };
  L.setHidden = function (view, hide) {
    L.side.hidden = hide ? Array.from(new Set(L.side.hidden.concat(view))) : L.side.hidden.filter((v) => v !== view);
    if (hide && L.view === view) L.view = "all";
    return L.saveSide();
  };
  L.moveCat = function (name, d) {
    L.side.cats = T.shift(L.cats(), name, d);
    return L.saveSide();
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
      if (await L.renameCat(c, dest)) {
        L.side.cats = T.place(L.cats(), dest, target, where);
        return L.saveSide();
      }
      return;
    }
    L.side.cats = T.place(L.cats(), c, target, where);
    return L.saveSide();
  };
  L.isOpen = (c) => L.side.expanded.includes(c);
  const setOpen = (c, open) => {
    L.side.expanded = L.side.expanded.filter((x) => x !== c).concat(open ? c : []);
    L.side.collapsed = L.side.collapsed.filter((x) => x !== c).concat(open ? [] : c);
  };
  L.toggleFold = function (c) {
    setOpen(c, !L.isOpen(c));
    return L.saveSide();
  };
})(window.PR);
