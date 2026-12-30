/* 文献库左侧栏：
   - 置顶：单篇论文和分类（含内置分类与自建分类）都能置顶，放最上面。
   - 分类：“全部”固定；在读 / 未读 / 已读 / 星标是内置分类（可在设置或右键控制显隐，悬停不堆“⋯”）；
     自建分类支持 2 级结构（顶层 / 二级子分类），统一承载标签归类与可选本机同步目录 / 自动翻译，支持鼠标直接拖拽排序与拖入建成子分类；
     点“＋”打开新建弹窗（可选上级分类、关联本机文件夹、加入后自动翻译）；把论文拖到分类上即归入。
   - 最近阅读：默认 5 篇，展开最多 10 篇。 */
(function (PR) {
  "use strict";
  const L = PR.lib;
  const BUILTIN = [
    ["all", PR.t("全部"), "book", () => true],
    ["reading", PR.t("在读"), "book", (i) => i.status === "reading"],
    ["unread", PR.t("未读"), "book", (i) => (i.status || "unread") === "unread"],
    ["done", PR.t("已读"), "check", (i) => i.status === "done"],
    ["starred", PR.t("星标"), "star", (i) => i.starred],
  ];
  const AUTO = [
    ["questions", PR.t("有待回答的问题"), "question", (i) => i.open_questions > 0],
    ["translating", PR.t("翻译中"), "sparkle", (i) => i.job && ["queued", "running"].includes(i.job.state) && i.job.type !== "prepare"],
  ];
  L.VIEWS = BUILTIN.concat(AUTO);
  const RECENT_SHORT = 5, RECENT_MAX = 10;
  const ui = { adding: false, renaming: null, recentOpen: false };
  const T = PR.catTree;
  const isPinned = L.isPinned;

  /* ---------- 画面 ---------- */
  const count = (fn) => L.items.filter(fn).length;
  const more = '<span class="more" data-more title="' + PR.t("更多") + '">' + PR.icon("more", "sm") + "</span>";
  /* “分类”这一组的行（内置分类和自建分类树）左边都留箭头槽，使图标对齐；内置分类悬停不出“⋯”保持清爽（右键可置顶/隐藏），置顶区保留“⋯”方便取消置顶 */
  function viewRow(v, pinnedRow) {
    const [k, label, icon, fn] = v;
    return '<div class="srow' + (pinnedRow ? "" : " tree") + (L.view === k && !L.tag ? " on" : "") + '" data-view="' + k + '"' + (pinnedRow ? " data-pinrow" : "") + ">" +
      (pinnedRow ? "" : PR.foldSlot(false)) + PR.icon(icon, "sm") + '<span class="t">' + label + '</span><span class="n">' + count(fn) + "</span>" + (pinnedRow ? more : "") + "</div>";
  }
  function catRow(c, pinnedRow, kids, open, depth) {
    const d = pinnedRow ? 0 : (depth || T.depth(c));
    const lvl = d ? ' style="--lvl:' + d + '"' : "";
    const slot = pinnedRow ? "" : PR.foldSlot(kids, open), tree = pinnedRow ? "" : " tree";
    if (ui.renaming === c && !pinnedRow) return '<div class="srow tree editing"' + lvl + ">" + slot + PR.icon(L.catIcon ? L.catIcon(c) : "tag", "sm") + '<input class="side-input" data-rename="' + PR.esc(c) + '" value="' + PR.esc(T.leaf(c)) + '" maxlength="' + T.MAX_NAME + '"></div>';
    const info = L.folderInfo?.(c);
    const hasPath = L.catHasFolder ? L.catHasFolder(c) : Boolean(info?.path);
    const hasAuto = Boolean(L.folderAutoTranslate ? L.folderAutoTranslate(c) : info?.auto_translate);
    const fIcon = hasPath ? '<span class="f-linked">' + PR.icon("folder", "sm") + "</span>" : PR.icon("tag", "sm");
    const badge = hasAuto ? '<span class="f-badge">' + PR.icon("sparkle", "sm") + "</span>" : "";
    const display = pinnedRow ? T.label(c) : T.leaf(c);
    const pathTip = info?.path || (hasPath && T.parent(c) ? L.folderInfo?.(T.parent(c))?.path : "");
    const tip = [T.label(c), pathTip || "", hasAuto ? PR.t("加入后自动翻译") : ""].filter(Boolean).join(" · ");
    return '<div class="srow' + tree + (L.tag === c ? " on" : "") + '" data-cat="' + PR.esc(c) + '"' + (pinnedRow ? " data-pinrow" : ' draggable="true"') + lvl + ' title="' + PR.esc(tip) + '">' +
      slot + fIcon + '<span class="t">' + PR.esc(display) + "</span>" + badge + '<span class="n">' + count((i) => L.inCat(i, c)) + "</span>" + more + "</div>";
  }
  const addRow = () => '<div class="srow tree editing">' + PR.foldSlot(false) + PR.icon("tag", "sm") + '<input class="side-input" data-new placeholder="' + PR.t("分类名，回车") + '" maxlength="' + T.MAX_NAME + '"></div>';
  const catTree = (cats) => PR.sideTreeHtml(cats, {
    catRow: (c, kids, open, depth) => catRow(c, false, kids, open, depth),
    skip: (c) => isPinned("c:" + c) || L.side.hidden.includes("c:" + c),
  });
  const shortTitle = (i) => PR.titles(i).short;
  function paperRow(i, pinnedRow) {
    const title = PR.titles(i).main;
    return '<a class="srow paper" href="/read/' + i.id + '" data-paper="' + i.id + '"' + (pinnedRow ? " data-pinrow" : "") + ' title="' + PR.esc(title) + (i.last_opened ? PR.t("（{time}打开）", { time: PR.esc(PR.relTime(i.last_opened)) }) : "") + '">' +
      (pinnedRow ? PR.icon("pin", "sm") : "") + '<span class="t">' + PR.esc(shortTitle(i)) + "</span>" + (i.progress > 0.02 ? "<em>" + Math.round(i.progress * 100) + "%</em>" : "") + more + "</a>";
  }

  PR.renderSide = function () {
    const box = PR.$("#side");
    if (box.contains(document.activeElement) && document.activeElement.matches(".side-input")) return;
    const cats = L.cats();
    const extraProjects = L.projectSidebar?.() || "";
    const hasFolders = Boolean(cats.length || extraProjects);
    const pinned = L.side.pinned.map((key) => {
      const [t, v] = [key.slice(0, 1), key.slice(2)];
      if (t === "p") { const it = L.byId(v); return it ? paperRow(it, true) : ""; }
      if (t === "c") return cats.includes(v) ? catRow(v, true) : "";
      const view = L.VIEWS.find((x) => x[0] === v);
      return view ? viewRow(view, true) : "";
    }).join("");
    let h = pinned ? "<h3>" + PR.t("置顶") + '</h3><div class="sgroup">' + pinned + "</div>" : "";
    h += "<h3>" + PR.t("分类") + '<button class="h-add" data-add title="' + PR.t("新建分类") + '">' + PR.icon("plus", "sm") + '</button></h3><div class="sgroup" data-drop-zone>' +
      BUILTIN.filter(([k]) => k === "all" || (!L.side.hidden.includes(k) && !isPinned("v:" + k))).map((v) => viewRow(v)).join("") +
      AUTO.filter(([k, , , fn]) => count(fn) && !L.side.hidden.includes(k)).map((v) => viewRow(v)).join("") +
      catTree(cats) + extraProjects +
      (ui.adding ? addRow() : "") +
      (!ui.adding ? '<button class="srow tree hint-row' + (hasFolders ? " new-drop-row" : "") + '" data-add>' + PR.foldSlot(false) + PR.icon("plus", "sm") + '<span class="t">' + (hasFolders ? PR.t("拖到这里新建分类") : PR.t("新建分类，把论文拖进来")) + "</span></button>" : "") + "</div>";
    const recent = L.items.filter((i) => i.last_opened && !isPinned("p:" + i.id)).sort((a, b) => String(b.last_opened).localeCompare(String(a.last_opened)));
    if (recent.length) {
      const shown = recent.slice(0, ui.recentOpen ? RECENT_MAX : RECENT_SHORT);
      h += "<h3>" + PR.t("最近阅读") + '</h3><div class="sgroup">' + shown.map((i) => paperRow(i)).join("") +
        (recent.length > RECENT_SHORT ? '<button class="srow toggle-more" data-recent>' + (ui.recentOpen ? PR.t("收起") : PR.t("展开更多（{n}）", { n: Math.min(recent.length, RECENT_MAX) - RECENT_SHORT })) + "</button>" : "") + "</div>";
    }
    if (L.trashCount) h += '<div class="sgroup side-trash"><button class="srow" data-trash>' + PR.icon("trash", "sm") + '<span class="t">' + PR.t("回收站") + '</span><span class="n">' + L.trashCount + "</span></button></div>";
    box.innerHTML = h;
    const inp = PR.$(".side-input", box);
    if (inp) { inp.focus?.(); inp.select?.(); }
  };

  /* ---------- 菜单 ---------- */
  function startAdd(paper, anchor, parent) {
    if (L.openFolderDialog) return L.openFolderDialog({ mode: "create", paperId: paper || null, parent: parent || "", anchor });
    ui.adding = paper || true; L.render();
  }
  function rowMenu(row, where) {
    if (row.dataset.view) {
      const k = row.dataset.view, key = "v:" + k;
      if (k === "all" && !row.hasAttribute("data-pinrow")) return;
      const items = [{ label: isPinned(key) ? PR.t("取消置顶") : PR.t("置顶"), icon: "pin", fn: () => L.togglePin(key) }];
      if (k !== "all") {
        const v = L.VIEWS.find((x) => x[0] === k);
        items.push({ label: PR.t("在侧栏隐藏"), icon: "x", fn: () => { L.setHidden(k, true); PR.toast(PR.t("已隐藏“{name}”，可以在 设置 → 侧边栏 里再打开", { name: PR.esc(v ? v[1] : k) })); } });
      }
      if (k !== "all" && PR.openSettings) items.push({ label: PR.t("侧边栏设置…"), icon: "gear", fn: () => PR.openSettings("library") });
      return PR.menu(where, items);
    }
    if (row.dataset.cat) {
      const c = row.dataset.cat, key = "c:" + c;
      const info = L.folderInfo?.(c);
      const hasPapers = L.items.some((paper) => L.inCat(paper, c));
      const items = [
        { label: isPinned(key) ? PR.t("取消置顶") : PR.t("置顶"), icon: "pin", fn: () => L.togglePin(key) },
      ];
      if (T.depth(c) === 0 && L.openFolderDialog) {
        items.push({ label: PR.t("新建子分类…"), icon: "plus", fn: () => startAdd(null, row, c) });
      }
      if (L.openFolderDialog) {
        items.push(
          { label: info?.path ? PR.t("分类设置…") : PR.t("关联本机文件夹…"), icon: "folder", fn: () => L.openFolderDialog({ mode: "edit", category: c, anchor: row }) },
          { label: PR.t("加入后自动翻译"), icon: "sparkle", kbd: info?.auto_translate ? "✓" : "", fn: () => L.toggleFolderTranslate(c) }
        );
      }
      items.push(
        { label: PR.t("重命名"), icon: "edit", fn: () => { ui.renaming = c; L.render(); } },
        "-",
        { label: PR.t("导出引用"), icon: "copy", disabled: !hasPapers, fn: () => PR.openCiteExport(L.items.filter((paper) => L.inCat(paper, c)), T.label(c)) },
        { label: PR.t("删除分类"), icon: "trash", danger: true, fn: () => L.deleteCat(c) }
      );
      return PR.menu(where, items);
    }
    if (row.dataset.paper) {
      const id = row.dataset.paper, key = "p:" + id;
      return PR.menu(where, [
        { label: isPinned(key) ? PR.t("取消置顶") : PR.t("置顶"), icon: "pin", fn: () => L.togglePin(key) },
        { label: PR.t("查看详情"), icon: "note", fn: () => L.select(id) },
      ]);
    }
  }
  L.catMenuItems = function (id, where) {
    const it = L.byId(id), cats = L.cats();
    const rows = cats.map((c) => ({ label: c, icon: L.catIcon ? L.catIcon(c) : "tag", kbd: (it.tags || []).includes(c) ? "✓" : "", fn: () => L.toggleInCat(id, c) }));
    return rows.concat(rows.length ? ["-"] : [], [{ label: PR.t("新建分类并放进去…"), icon: "plus", fn: () => startAdd(id, where) }]);
  };

  /* ---------- 事件 ---------- */
  const side = PR.$("#side");
  side.addEventListener("click", (e) => {
    if (e.target.closest(".side-input")) return;
    const m = e.target.closest("[data-more]");
    const row = e.target.closest(".srow");
    if (row && (row.dataset.leaf || row.dataset.allIn)) return;
    if (m && row) { e.preventDefault(); e.stopPropagation(); return rowMenu(row, m); }
    if (e.target.closest("[data-fold]") && row) return L.toggleFold(row.dataset.cat);
    const addBtn = e.target.closest("[data-add]");
    if (addBtn) return startAdd(null, addBtn);
    if (e.target.closest("[data-recent]")) { ui.recentOpen = !ui.recentOpen; return L.render(); }
    if (!row) return;
    if (row.dataset.view) { L.view = row.dataset.view; L.tag = null; L.render(); }
    else if (row.dataset.cat) {
      L.tag = L.tag === row.dataset.cat ? null : row.dataset.cat; L.view = "all";
      if (e.detail === 2 && row.querySelector("[data-fold]")) return L.toggleFold(row.dataset.cat);
      L.render();
    }
  });
  side.addEventListener("contextmenu", (e) => {
    const row = e.target.closest(".srow[data-view], .srow[data-cat], .srow[data-paper]");
    if (!row) return;
    if (row.dataset.view === "all" && !row.hasAttribute("data-pinrow")) return;
    e.preventDefault();
    rowMenu(row, { x: e.clientX, y: e.clientY });
  });
  function commitInput(inp, cancel) {
    if (inp.dataset.done) return;
    inp.dataset.done = "1";
    inp.blur();
    const val = inp.value;
    const forPaper = ui.adding === true ? null : ui.adding;
    if (inp.dataset.new !== undefined) { ui.adding = false; if (!cancel) L.addCat(val, forPaper); else L.render(); }
    else {
      const from = inp.dataset.rename;
      ui.renaming = null;
      if (!cancel && val.trim()) {
        const par = T.parent(from);
        L.renameCat(from, par ? T.make(par, val) : val);
      } else L.render();
    }
  }
  side.addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    const inp = e.target.closest(".side-input");
    if (!inp) return;
    if (e.key === "Enter") { e.preventDefault(); commitInput(inp); }
    if (e.key === "Escape") { e.preventDefault(); commitInput(inp, true); }
    e.stopPropagation();
  });
  side.addEventListener("focusout", (e) => { const inp = e.target.closest(".side-input"); if (inp && inp.isConnected) setTimeout(() => inp.isConnected && commitInput(inp), 0); });

  /* 侧栏宽度：右边缘拖动，记在本机 */
  const lib = PR.$(".lib");
  const setW = (w) => lib.style.setProperty("--side-w", Math.max(180, Math.min(420, w)) + "px");
  setW(PR.ls.get("easyread-side-w", 248));
  const grip = PR.el("div", { class: "side-grip", title: PR.t("拖动调整侧栏宽度（双击恢复）") });
  lib.appendChild(grip);
  grip.addEventListener("mousedown", (e) => {
    e.preventDefault();
    document.body.classList.add("resizing");
    const move = (ev) => setW(document.documentElement.dir === "rtl" ? innerWidth - ev.clientX : ev.clientX);
    const up = () => { document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); document.body.classList.remove("resizing"); PR.ls.set("easyread-side-w", parseInt(lib.style.getPropertyValue("--side-w"), 10)); };
    document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
  });
  grip.addEventListener("dblclick", () => { setW(248); PR.ls.set("easyread-side-w", 248); });

  /* 拖拽：支持（1）鼠标上下拖动文件夹排序及拖入顶层文件夹成为二级子文件夹；（2）把论文拖进文件夹或状态 */
  let dragId = null, dragCat = null;
  function clearDropClasses() {
    PR.$$(".srow.drop, .srow.drop-before, .srow.drop-after", side).forEach((x) => {
      x.classList.remove("drop", "drop-before", "drop-after");
      delete x.dataset.dropWhere;
    });
  }
  document.addEventListener("dragstart", (e) => {
    const catEl = e.target.closest && e.target.closest(".srow[data-cat]:not([data-pinrow]):not(.editing)");
    if (catEl) {
      dragCat = catEl.dataset.cat; dragId = null;
      e.dataTransfer.setData("text/plain", "cat:" + dragCat);
      e.dataTransfer.effectAllowed = "move";
      side.classList.add("dragging-cat");
      catEl.classList.add("is-dragging");
      return;
    }
    const r = e.target.closest && e.target.closest(".row[data-id], .srow[data-leaf]");
    if (r) {
      dragId = r.dataset.id || r.dataset.leaf; dragCat = null;
      e.dataTransfer.setData("text/plain", dragId);
      e.dataTransfer.effectAllowed = "copy";
      side.classList.add("dragging");
    }
  });
  document.addEventListener("dragend", () => {
    dragId = null; dragCat = null;
    side.classList.remove("dragging", "dragging-cat");
    PR.$$(".srow.is-dragging", side).forEach((x) => x.classList.remove("is-dragging"));
    clearDropClasses();
  });

  const STATUS = { reading: PR.t("在读"), unread: PR.t("未读"), done: PR.t("已读") };
  const paperDropTarget = (e) => dragId && e.target.closest(".srow[data-cat], .srow[data-view='starred'], .srow[data-view='reading'], .srow[data-view='unread'], .srow[data-view='done'], [data-add]");
  function catDropWhere(e, row, moving) {
    const target = row.dataset.cat;
    const rect = row.getBoundingClientRect();
    const ratio = (e.clientY - rect.top) / Math.max(rect.height, 1);
    const canNest = T.depth(target) === 0 && !T.hasChildren(L.cats(), moving) && T.parent(moving) !== target;
    if (canNest && ratio >= 0.25 && ratio <= 0.75) return "inside";
    return ratio < 0.5 ? "before" : "after";
  }
  side.addEventListener("dragover", (e) => {
    if (dragCat) {
      const row = e.target.closest(".srow[data-cat]:not([data-pinrow])");
      clearDropClasses();
      if (!row || row.dataset.cat === dragCat) return;
      const target = row.dataset.cat;
      if (T.under(target, dragCat)) return;
      const where = catDropWhere(e, row, dragCat);
      if (where !== "inside" && T.hasChildren(L.cats(), dragCat) && T.depth(target) > 0) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      row.dataset.dropWhere = where;
      row.classList.add(where === "inside" ? "drop" : where === "before" ? "drop-before" : "drop-after");
      return;
    }
    const row = paperDropTarget(e);
    PR.$$(".srow.drop, .h-add.drop", side).forEach((x) => x !== row && x.classList.remove("drop"));
    if (!row) return;
    e.preventDefault();
    row.classList.add("drop");
  });
  side.addEventListener("drop", (e) => {
    if (dragCat) {
      const row = e.target.closest(".srow[data-cat]:not([data-pinrow])");
      const moving = dragCat;
      const where = row && (row.dataset.dropWhere || catDropWhere(e, row, moving));
      dragCat = null;
      side.classList.remove("dragging-cat");
      clearDropClasses();
      if (!row || !where || row.dataset.cat === moving || T.under(row.dataset.cat, moving)) return;
      if (where !== "inside" && T.hasChildren(L.cats(), moving) && T.depth(row.dataset.cat) > 0) return;
      e.preventDefault();
      L.placeCat(moving, row.dataset.cat, where);
      return;
    }
    const row = paperDropTarget(e);
    if (!row) return;
    e.preventDefault();
    const pickedIds = L.picking && L.picked.has(dragId) ? Array.from(L.picked) : [dragId];
    side.classList.remove("dragging");
    row.classList.remove("drop");
    if (row.dataset.add !== undefined) return startAdd(pickedIds.length > 1 ? pickedIds : dragId, row);
    const its = pickedIds.map(L.byId).filter(Boolean);
    const v = row.dataset.view, c = row.dataset.cat, n = its.length;
    if (v === "starred") { L.patchMany(its.filter((i) => !i.starred).map((i) => [i.id, { starred: true }])); PR.toast(n > 1 ? PR.t("{n} 篇已加星标", { n }) : PR.t("已加星标")); }
    else if (STATUS[v]) { L.patchMany(its.filter((i) => i.status !== v).map((i) => [i.id, { status: v }])); PR.toast(n > 1 ? PR.t("{n} 篇已标为{status}", { n, status: STATUS[v] }) : PR.t("已标为{status}", { status: STATUS[v] })); }
    else {
      const add = its.filter((i) => !(i.tags || []).includes(c));
      const name = PR.esc(T.label(c));
      if (add.length) { L.patchMany(add.map((i) => [i.id, { tags: (i.tags || []).concat(c) }])); PR.toast(n > 1 ? PR.t("已把 {n} 篇放进“{name}”", { n, name }) : PR.t("已放进“{name}”", { name })); }
      else PR.toast(PR.t("已经在“{name}”里了", { name }));
    }
  });
})(window.PR);
