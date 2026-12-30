/* 分类进阶规则与弹层：新建分类（可选上级分类、关联本机目录、加入后自动翻译）、已有分类设置、顶栏状态胶囊。 */
(function (PR) {
  "use strict";
  const L = PR.lib, T = PR.catTree, side = PR.$("#side");
  const ordinaryViews = L.VIEWS;
  const viewId = (p) => "project-" + p.id;
  const statusBtn = PR.$("#folderStatusBtn");
  const binding = (p, category) => category ? { category } : p?.category ? { category: p.category } : p?.workspace ? { workspace: p.workspace } : {};
  const save = (body) => PR.api("/api/library/project-folder", { method: "POST", body });
  const report = (err) => PR.toast(PR.esc(err.message || String(err)));
  const leafOfPath = (raw) => String(raw || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || String(raw || "");
  function shortPath(raw) {
    const parts = String(raw || "").replace(/[\\/]+$/, "").split(/[\\/]/).filter(Boolean);
    if (parts.length <= 2) return String(raw || "");
    const sep = String(raw).includes("\\") ? "\\" : "/";
    return "…" + sep + parts.slice(-2).join(sep);
  }
  function compactPath(raw) {
    const s = String(raw || "").replace(/[\\/]+$/, "");
    const sep = s.includes("\\") ? "\\" : "/";
    const parts = s.split(/[\\/]/).filter(Boolean);
    if (parts.length <= 3) return s;
    const head = s.startsWith("/") ? sep + parts[0] : parts[0];
    return head + sep + "…" + sep + parts.slice(-2).join(sep);
  }

  L.folderInfo = (c) => (L.projects || []).find((p) => p.category === c) || null;
  L.folderAutoTranslate = (c) => Boolean(L.folderInfo(c)?.auto_translate || (T.parent(c) && L.folderInfo(T.parent(c))?.auto_translate));

  L.useProjects = function (projects) {
    L.projects = projects;
    L.VIEWS = ordinaryViews.concat(projects.filter((p) => !p.category).map((p) => {
      const members = new Set(p.papers);
      return [viewId(p), p.name, "folder", (paper) => members.has(paper.id)];
    }));
    if (L.view.startsWith("project-") && !projects.some((p) => viewId(p) === L.view)) L.view = "all";
  };

  L.projectSidebar = function () {
    const projects = (L.projects || []).filter((p) => !p.category);
    return projects.map((p) => {
      const name = projects.some((other) => other.id !== p.id && other.name === p.name) ? p.path : p.name;
      const badge = p.auto_translate ? '<span class="f-badge" title="' + PR.t("加入后自动翻译") + '">' + PR.icon("sparkle", "sm") + "</span>" : "";
      return '<div class="srow tree' + (L.view === viewId(p) ? " on" : "") + '" data-project="' + PR.esc(p.id) + '" title="' + PR.esc(p.path) + '">' +
        PR.foldSlot(false) + '<span class="f-linked">' + PR.icon("folder", "sm") + '</span><span class="t">' + PR.esc(name) + "</span>" +
        badge + '<span class="n">' + (p.papers || []).length + '</span><span class="more" data-project-more="' + PR.esc(p.id) + '" title="' + PR.t("更多") + '">' + PR.icon("more", "sm") + "</span></div>";
    }).join("");
  };

  async function disconnect(p) {
    if (!p?.path) return;
    const body = p.path + "\n" + PR.t("取消关联后，不再自动导入该本机目录里新增的 PDF；已导入的论文和笔记都会保留。");
    if (!(await PR.confirm({ title: PR.t("取消关联此本机文件夹？"), body, ok: PR.t("取消关联") }))) return false;
    await save({ ...binding(p), path: p.path, enabled: false, auto_translate: !!p.auto_translate });
    await L.load();
    return true;
  }

  L.toggleFolderTranslate = async function (category, project) {
    const p = project || L.folderInfo(category);
    const next = !p?.auto_translate;
    try {
      await save({ ...binding(p, category), path: p?.path || "", enabled: Boolean(p?.path), auto_translate: next });
      await L.load();
      PR.toast(next ? PR.t("已开启加入后自动翻译") : PR.t("已关闭自动翻译"));
    } catch (err) { report(err); }
  };

  L.hasFolderUnder = (c) => (L.projects || []).some((p) => p.category && T.under(p.category, c));
  L.moveFolderCategories = async function (source, target) {
    try {
      await PR.api("/api/library/project-category", { method: "POST", body: { source, target } });
      return true;
    } catch (error) { report(error); return false; }
  };

  /* 列表标题旁的状态胶囊：无关联目录且无自动翻译时完全隐藏，零干扰 */
  L.renderProjectOptions = function (p) {
    if (!statusBtn) return;
    if (!p && !L.tag) { statusBtn.hidden = true; return; }
    const info = p || (L.tag ? L.folderInfo(L.tag) : null);
    const hasPath = Boolean(info?.path);
    const hasAuto = Boolean(info?.auto_translate || (L.tag && L.folderAutoTranslate(L.tag)));
    if (!hasPath && !hasAuto) { statusBtn.hidden = true; return; }
    statusBtn.hidden = false;
    const parts = [];
    if (hasPath) parts.push(PR.icon("folder", "sm") + '<span class="fp-txt">' + PR.esc(shortPath(info.path)) + "</span>");
    if (hasAuto) parts.push((hasPath ? '<span class="fp-sep">·</span>' : "") + PR.icon("sparkle", "sm") + "<span>" + PR.t("自动翻译") + "</span>");
    statusBtn.innerHTML = parts.join("");
    const tip = [hasPath ? info.path : "", hasAuto ? PR.t("加入此分类的论文自动开始翻译") : "", PR.t("点击管理分类设置")].filter(Boolean);
    statusBtn.title = tip.join(" · ");
  };
  if (statusBtn) statusBtn.onclick = () => {
    const p = (L.projects || []).find((x) => L.tag ? x.category === L.tag : viewId(x) === L.view);
    L.openFolderDialog({ mode: "edit", category: L.tag, project: p, anchor: statusBtn });
  };

  /* ---------- 新建文件夹 / 文件夹设置 标准居中弹窗 ---------- */
  let dlg = null, box = null, dlgState = null;
  function ensureDlg() {
    if (!dlg) {
      dlg = PR.el("div", { id: "folderDlg", class: "dialog-backdrop" });
      box = PR.el("div", { class: "dialog", role: "dialog", "aria-modal": "true" });
      dlg.appendChild(box);
      document.body.appendChild(dlg);
      dlg.addEventListener("click", onDlgClick);
      dlg.addEventListener("change", onDlgChange);
      dlg.addEventListener("keydown", onDlgKey);
    }
    return dlg;
  }
  function closeDlg() {
    if (dlg) dlg.classList.remove("open");
    dlgState = null;
  }
  L.closeFolderDialog = closeDlg;

  function renderDlg() {
    if (!box || !dlgState) return;
    const s = dlgState, create = s.mode === "create";
    const title = create
      ? (s.parent ? PR.t("新建子分类") : PR.t("新建分类"))
      : PR.t("「{name}」设置", { name: PR.esc(T.label(s.category || s.project?.name || "")) });
    const topCats = create ? T.children(L.cats(), "") : [];
    const parentRow = create && topCats.length
      ? '<label class="field"><span>' + PR.t("上级分类") + '</span>' +
        '<select class="input" data-fp-parent' + (s.busy ? " disabled" : "") + '>' +
        '<option value="">' + PR.t("无（顶层分类）") + "</option>" +
        topCats.map((c) => '<option value="' + PR.esc(c) + '"' + (s.parent === c ? " selected" : "") + ">" + PR.esc(c) + "</option>").join("") +
        "</select></label>"
      : "";
    const isSub = create ? Boolean(s.parent) : Boolean(s.category && T.depth(s.category) > 0);
    const folderTitle = s.path
      ? PR.t("本机文件夹 · {name}", { name: PR.esc(leafOfPath(s.path)) })
      : PR.t("本机文件夹");
    const folderHint = isSub
      ? PR.t("目录内新增的 PDF 自动导入此分类")
      : PR.t("目录内新增的 PDF 与一级子目录自动同步");
    const folderRow = s.path
      ? '<div class="fp-row"><span><b>' + folderTitle + '</b><small class="fp-mono" dir="auto" title="' + PR.esc(s.path) + '">' + PR.esc(compactPath(s.path)) + '</small></span>' +
        '<div class="fp-row-acts">' +
        (create || s.category ? '<button type="button" class="btn sm line" data-fp="pick"' + (s.busy ? " disabled" : "") + ">" + PR.t("更换") + "</button>" : "") +
        '<button type="button" class="fp-unlink" data-fp="unlink"' + (s.busy ? " disabled" : "") + ' title="' + PR.t("取消关联不影响已导入的论文") + '">' + PR.t("取消关联") + "</button></div></div>"
      : '<div class="fp-row"><span><b>' + folderTitle + "</b><small>" + folderHint + "</small></span>" +
        '<div class="fp-row-acts"><button type="button" class="btn sm line" data-fp="pick"' + (s.busy ? " disabled" : "") + ">" + PR.t("关联文件夹…") + "</button></div></div>";
    box.innerHTML =
      "<header><h2>" + title + '</h2><button type="button" class="btn icon" data-fp="close"' + (s.busy ? " disabled" : "") + ' aria-label="' + PR.t("关闭") + '">' + PR.icon("x", "sm") + "</button></header>" +
      (create ? '<input id="folderNameInput" class="input fp-input" data-fp-name value="' + PR.esc(s.name) + '" placeholder="' + (s.parent ? PR.t("输入子分类名称") : PR.t("输入分类名称")) + '" aria-label="' + PR.t("输入分类名称") + '" maxlength="' + T.MAX_NAME + '">' : "") +
      parentRow +
      folderRow +
      '<label class="fp-row last"><span><b>' + PR.t("加入后自动翻译") + "</b><small>" + PR.t("新加入的未译论文自动开始翻译") + "</small></span>" +
      '<input type="checkbox" class="switch" data-fp-auto' + (s.auto ? " checked" : "") + (s.busy ? " disabled" : "") + "></label>" +
      '<footer><button type="button" class="btn" data-fp="close"' + (s.busy ? " disabled" : "") + ">" + PR.t("取消") + "</button>" +
      '<button type="button" class="btn accent" data-fp="submit"' + (s.busy ? " disabled" : "") + ">" + (create ? PR.t("创建") : PR.t("保存")) + "</button></footer>";
  }

  L.openFolderDialog = function (opts) {
    PR.closeMenu();
    ensureDlg();
    const c = opts.category || "";
    const p = opts.project || (c ? L.folderInfo(c) : null);
    dlgState = {
      mode: opts.mode || "create",
      paperId: opts.paperId || null,
      parent: opts.parent && T.depth(opts.parent) === 0 ? opts.parent : "",
      category: c,
      project: p,
      name: "",
      origPath: p?.path || "",
      path: p?.path || "",
      auto: Boolean(p?.auto_translate),
      busy: false,
    };
    renderDlg();
    dlg.classList.add("open");
    const inp = box.querySelector("[data-fp-name]");
    if (inp) inp.focus();
  };

  async function submitDialog() {
    const s = dlgState;
    if (!s || s.busy) return;
    if (s.mode === "create") {
      const inp = box.querySelector("[data-fp-name]");
      if (inp) s.name = inp.value;
      const full = s.parent ? T.make(s.parent, s.name) : T.clean(s.name || "");
      if (!full) { inp?.focus(); return; }
      if (L.cats().includes(full)) {
        PR.toast(PR.t("已经有叫“{name}”的分类", { name: PR.esc(T.label(full)) }));
        inp?.focus(); inp?.select();
        return;
      }
      s.busy = true; renderDlg();
      try {
        if (s.path || s.auto) {
          await save({ category: full, path: s.path, enabled: Boolean(s.path), auto_translate: s.auto });
        }
        const paperId = s.paperId, hadPath = Boolean(s.path);
        closeDlg();
        await L.addCat(full, paperId);
        if (!paperId) { L.tag = full; L.view = "all"; L.render(); }
        if (hadPath || s.auto) await L.load();
      } catch (err) {
        if (dlgState) { dlgState.busy = false; renderDlg(); }
        report(err);
      }
      return;
    }
    s.busy = true; renderDlg();
    try {
      const targetPath = s.path || s.origPath;
      const enabled = Boolean(s.path);
      if (targetPath || s.category) {
        await save({ ...binding(s.project, s.category), path: s.category ? s.path : targetPath, enabled, auto_translate: s.auto });
      }
      closeDlg();
      await L.load();
    } catch (err) {
      if (dlgState) { dlgState.busy = false; renderDlg(); }
      report(err);
    }
  }

  async function onDlgClick(e) {
    if (e.target === dlg) { if (!dlgState?.busy) closeDlg(); return; }
    const s = dlgState;
    if (!s) return;
    const inp = box.querySelector("[data-fp-name]");
    if (inp) s.name = inp.value;
    const btn = e.target.closest("[data-fp]");
    if (!btn || btn.disabled) return;
    const act = btn.dataset.fp;
    if (act === "close") return closeDlg();
    if (act === "submit") return submitDialog();
    if (act === "pick") {
      let chosen = "";
      try { chosen = await PR.pickFolder({ title: PR.t("关联本机文件夹") }); }
      catch (err) { report(err); }
      if (!chosen || !dlgState) return;
      s.path = chosen;
      if (s.mode === "create" && !s.name.trim()) s.name = leafOfPath(chosen);
      renderDlg();
      box.querySelector("[data-fp-name]")?.focus();
    }
    if (act === "unlink") {
      s.path = "";
      renderDlg();
      box.querySelector("[data-fp-name]")?.focus();
    }
  }

  function onDlgChange(e) {
    const s = dlgState;
    if (!s) return;
    const inp = box.querySelector("[data-fp-name]");
    if (inp) s.name = inp.value;
    if (e.target.matches("[data-fp-parent]")) {
      s.parent = e.target.value || "";
      renderDlg();
      box.querySelector("[data-fp-name]")?.focus();
      return;
    }
    if (e.target.matches("[data-fp-auto]")) s.auto = e.target.checked;
  }

  function onDlgKey(e) {
    if (!dlgState || e.isComposing || e.keyCode === 229) return;
    if (e.key === "Escape" && !dlgState.busy) { e.preventDefault(); e.stopPropagation(); closeDlg(); }
    if (e.key === "Enter" && e.target.matches("[data-fp-name]")) { e.preventDefault(); submitDialog(); }
  }

  function showProject(id) {
    L.view = "project-" + id;
    L.tag = null;
    L.q = PR.$("#q").value = "";
    L.select(null);
    L.render();
    L.load();
  }
  function projectMenu(p, where) {
    PR.menu(where, [
      { label: PR.t("分类设置…"), icon: "folder", fn: () => L.openFolderDialog({ mode: "edit", project: p, anchor: where }) },
      { label: PR.t("加入后自动翻译"), icon: "sparkle", kbd: p.auto_translate ? "✓" : "", fn: () => L.toggleFolderTranslate("", p) },
      "-",
      { label: PR.t("取消关联"), icon: "trash", danger: true, fn: () => disconnect(p).catch(report) },
    ]);
  }
  side.addEventListener("click", (e) => {
    const more = e.target.closest("[data-project-more]");
    if (more) {
      e.preventDefault(); e.stopPropagation();
      const p = (L.projects || []).find((x) => x.id === more.dataset.projectMore);
      if (p) projectMenu(p, more);
      return;
    }
    const row = e.target.closest("[data-project]");
    if (row) showProject(row.dataset.project);
    if (row || e.target.closest("[data-view], [data-cat]")) toggleSidebar(false);
  });
  side.addEventListener("contextmenu", (e) => {
    const row = e.target.closest(".srow[data-project]");
    if (!row) return;
    e.preventDefault();
    const p = (L.projects || []).find((x) => x.id === row.dataset.project);
    if (p) projectMenu(p, { x: e.clientX, y: e.clientY });
  });

  const narrow = matchMedia("(max-width: 760px)");
  const toggle = PR.$("#librarySidebarBtn"), backdrop = PR.$("#librarySideBackdrop");
  toggle.innerHTML = PR.icon("menu", "sm");
  function toggleSidebar(open) {
    side.classList.toggle("side-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    backdrop.hidden = !open;
  }
  toggle.onclick = () => toggleSidebar(backdrop.hidden);
  backdrop.onclick = () => { toggleSidebar(false); toggle.focus(); };
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !e.defaultPrevented && !backdrop.hidden &&
        !document.querySelector("dialog[open], .dialog-backdrop.open")) {
      toggleSidebar(false); toggle.focus();
    }
  });
  narrow.addEventListener("change", () => toggleSidebar(false));
})(window.PR);
