/* Folder controls for collections and previously linked project folders. */
(function (PR) {
  "use strict";
  const L = PR.lib, side = PR.$("#side");
  const ordinaryViews = L.VIEWS;
  const viewId = p => "project-" + p.id;
  const options = PR.$("#projectOptions"), link = options.querySelector("[data-folder-link]");
  const translate = options.querySelector("[data-folder-translate]"), pending = new Map();
  const active = () => (L.projects || []).find(p => L.tag ? p.category === L.tag : viewId(p) === L.view);
  const binding = p => p.category ? {category:p.category} : p.workspace ? {workspace:p.workspace} : {};
  const save = body => PR.api("/api/library/project-folder", {method:"POST", body});

  L.useProjects = function (projects) {
    L.projects = projects;
    L.VIEWS = ordinaryViews.concat(projects.filter(p => !p.category).map(p => {
      const members = new Set(p.papers);
      return [viewId(p), p.name, "folder", paper => members.has(paper.id)];
    }));
    if (L.view.startsWith("project-") && !projects.some(p => viewId(p) === L.view)) L.view = "all";
  };

  L.projectSidebar = function () {
    const projects = (L.projects || []).filter(p => !p.category);
    return projects.map(p => {
      const name = projects.some(other => other.id !== p.id && other.name === p.name) ? p.path : p.name;
      return '<div class="project-row"><button class="srow tree' + (L.view === viewId(p) ? ' on' : '') +
        '" data-project="' + PR.esc(p.id) + '" title="' + PR.esc(p.path) + '">' + PR.foldSlot(false) + PR.icon("folder", "sm") +
        '<span class="t">' + PR.esc(name) + '</span></button><button class="project-more" data-project-more="' +
        PR.esc(p.id) + '" aria-label="' + PR.t("项目文件夹操作") + '">' + PR.icon("more", "sm") + '</button></div>';
    }).join("");
  };

  async function disconnect(p) {
    if (!await PR.confirm({title:PR.t("停止同步此项目文件夹？"), body:p.path, ok:PR.t("停止同步")})) return;
    await save({...binding(p), path:p.path, enabled:false});
    await L.load();
  }

  L.hasFolderUnder = c => (L.projects || []).some(p => p.category && PR.catTree.under(p.category, c));
  L.moveFolderCategories = async function (source, target) {
    try {
      await PR.api("/api/library/project-category", {method:"POST", body:{source, target}});
      return true;
    } catch (error) { report(error); return false; }
  };

  L.renderProjectOptions = function (p) {
    options.hidden = !p && !L.tag;
    if (options.hidden) return;
    link.textContent = p ? PR.t("管理文件夹") : PR.t("关联本机文件夹");
    const path = options.querySelector(".project-path");
    path.textContent = path.title = p?.path || "";
    translate.parentElement.querySelector("span").textContent = PR.t("新 PDF 自动翻译");
    translate.title = PR.t("开启后放入文件夹的 PDF 会自动翻译，已有文件只收录。");
    translate.disabled = !p || pending.has(p.id);
    translate.checked = !!p && (pending.has(p.id) ? pending.get(p.id) : !!p.auto_translate);
  };
  async function chooseForCategory(category, previous) {
    const path = await PR.pickFolder({title:PR.t("关联本机文件夹")});
    if (!path) return;
    await save({category, path, enabled:true, auto_translate:previous?.auto_translate || false});
    await L.load();
  }
  link.onclick = () => {
    const p = active(), category = L.tag;
    if (!p && category) return chooseForCategory(category).catch(report);
    if (!p) return;
    const items = [];
    if (category) items.push({label:PR.t("更换文件夹"), fn:() => chooseForCategory(category, p).catch(report)});
    items.push({label:PR.t("停止同步"), fn:() => disconnect(p).catch(report)});
    PR.menu(link, items);
  };
  translate.onchange = async () => {
    const p = active();
    if (!p) return;
    const enabled = translate.checked;
    pending.set(p.id, enabled); L.renderProjectOptions(p);
    try {
      await save({...binding(p), path:p.path, enabled:true, auto_translate:enabled});
      await L.load();
    } catch (error) { report(error); }
    finally { pending.delete(p.id); L.renderProjectOptions(active()); }
  };

  function show(id) {
    L.view = "project-" + id;
    L.tag = null;
    L.q = PR.$("#q").value = "";
    L.select(null);
    L.render();
    L.load();
  }
  const report = err => PR.toast(PR.esc(err.message));
  side.addEventListener("click", e => {
    const more = e.target.closest("[data-project-more]");
    if (more) {
      const p = L.projects.find(p => p.id === more.dataset.projectMore);
      return PR.menu(more, [{label:PR.t("停止同步"), fn:() => disconnect(p).catch(report)}]);
    }
    const row = e.target.closest("[data-project]");
    if (row) show(row.dataset.project);
    if (row || e.target.closest("[data-view], [data-cat]")) toggleSidebar(false);
  });

  const narrow = matchMedia("(max-width: 1100px)");
  const toggle = PR.$("#librarySidebarBtn"), backdrop = PR.$("#librarySideBackdrop");
  toggle.innerHTML = PR.icon("folder", "sm");
  function toggleSidebar(open) {
    side.classList.toggle("side-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    backdrop.hidden = !open;
  }
  toggle.onclick = () => toggleSidebar(backdrop.hidden);
  backdrop.onclick = () => { toggleSidebar(false); toggle.focus(); };
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && !e.defaultPrevented && !backdrop.hidden &&
        !document.querySelector("dialog[open], .dialog-backdrop.open")) {
      toggleSidebar(false); toggle.focus();
    }
  });
  narrow.addEventListener("change", () => toggleSidebar(false));
})(window.PR);
