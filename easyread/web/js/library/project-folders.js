/* Disk-backed projects are library views, independent of a paper's categories. */
(function (PR) {
  "use strict";
  const L = PR.lib, side = PR.$("#side");
  const ordinaryViews = L.VIEWS;
  const viewId = p => "project-" + p.id;

  L.useProjects = function (projects) {
    L.projects = projects;
    L.VIEWS = ordinaryViews.concat(projects.map(p => {
      const members = new Set(p.papers);
      return [viewId(p), p.name, "folder", paper => members.has(paper.id)];
    }));
    if (L.view.startsWith("project-") && !projects.some(p => viewId(p) === L.view)) L.view = "all";
  };

  L.projectSidebar = function () {
    const projects = L.projects || [];
    const rows = projects.map(p => {
      const name = projects.some(other => other.id !== p.id && other.name === p.name) ? p.path : p.name;
      return '<div class="project-row"><button class="srow' + (L.view === viewId(p) ? ' on' : '') +
        '" data-project="' + PR.esc(p.id) + '" title="' + PR.esc(p.path) + '">' + PR.icon("folder", "sm") +
        '<span class="t">' + PR.esc(name) + '</span></button><button class="project-more" data-project-more="' +
        PR.esc(p.id) + '" aria-label="' + PR.t("项目文件夹操作") + '">' + PR.icon("more", "sm") + '</button></div>';
    });
    return (rows.length ? '<h3>' + PR.t("项目文件夹") + '</h3>' : '') +
      '<div class="sgroup">' + rows.join("") + '<button class="srow" data-project-add>' +
      PR.icon("plus", "sm") + '<span class="t">' + PR.t("添加项目文件夹") + '</span></button></div>';
  };

  async function add() {
    const path = await PR.pickFolder({title:PR.t("添加项目文件夹")});
    if (!path) return;
    const project = await PR.api("/api/library/project-folder", {method:"POST", body:{path, enabled:true}});
    show(project.id);
  }

  async function disconnect(p) {
    if (!await PR.confirm({title:PR.t("停止同步此项目文件夹？"), body:p.path, ok:PR.t("停止同步")})) return;
    await PR.api("/api/library/project-folder", {method:"POST", body:{path:p.path, enabled:false}});
    await L.load();
  }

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
    if (e.target.closest("[data-project-add]")) add().catch(report);
    if (row || e.target.closest("[data-view], [data-cat], [data-project-add]")) toggleSidebar(false);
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
