/* 正文显示方式：原文 / 译文 / 双语，双语旁边的 ▾ 选原文在前还是译文在前。只改排列顺序和显隐，
   .zh 始终是译文、data-key 不变，笔记、高亮和改过的译文都还对应原来的内容。
   偏好：mode（zh 单语 / bi 双语），lead 单语看哪种，biOrder 双语哪种在前，两者互不影响。 */
(function (PR) {
  "use strict";
  const S = PR.state;
  const targetCode = () => PR.languageId(S.paper?.meta?.target || S.item?.target) || "zh";
  PR.readingView = () => (PR.prefs.mode === "bi" ? "both" : PR.prefs.lead === "original" ? "original" : "translation");
  PR.originalFirst = () => (PR.prefs.mode === "bi" ? PR.prefs.biOrder : PR.prefs.lead) === "original";
  PR.viewLabels = function () {
    const lang = PR.targetName(targetCode());
    const source = PR.sourceLanguage?.(S.paper?.meta, S.paper?.meta?.title_en);
    return {
      original: PR.t("原文"), translation: PR.t("译文"), both: PR.t("双语"),
      originalFull: source ? PR.t("{lang}原文", {lang:PR.targetName(source)}) : PR.t("原文"),
      translationFull: PR.t("{lang}译文", { lang }),
    };
  };
  /* 切换显示方式：mode 和 lead / biOrder 一起改，再走 setPref 保住阅读位置 */
  PR.setView = function (view, fromButton = false) {
    if (view !== "both") PR.prefs.lead = view;
    PR.setPref("mode", view === "both" ? "bi" : "zh");
    if (fromButton && view !== "original" && document.body.classList.contains("web-inline") &&
        !document.querySelector(".translation-dialog") && !["running","queued","confirm"].includes(S.job?.state) &&
        !S.paper.blocks.some(b => PR.hasZh(b) || b.web_runs?.some(run => run.zh))) {
      if (!PR.canAsk()) return PR.toast(PR.t("没有可用的翻译模型"));
      const options = S.job?.state === "partial" ? {failed:true} : S.job?.read || S.paper.translation?.en_pages?.length ? {en:true} : {};
      PR.startTranslation(PR.pid, options).then(started => { if (started) PR.poll(); }).catch(error => PR.toast(error.message));
    }
  };
  PR.setBiOrder = function (first) {
    PR.prefs.biOrder = first;
    PR.setPref("mode", "bi");
  };

  // Keep the layout preference when opening the dock. Each column needs at
  // least 18 em, plus the page gutters and the gap between the columns.
  function roomForColumns() {
    const dock = document.body.classList.contains("side-open") ? PR.$("#readerDock").offsetWidth + 24 : 0;
    const available = document.documentElement.clientWidth - dock;
    return available >= Math.max(900, 36 * PR.prefs.fs + 148);
  }
  PR.syncBiColumns = function () {
    const wanted = PR.prefs.mode === "bi" && PR.prefs.biLayout === "columns" &&
      !document.body.classList.contains("web-inline") && !document.body.classList.contains("en-only");
    document.body.classList.toggle("bi-columns", wanted && roomForColumns());
  };

  const CARET = '<svg class="i sm" viewBox="0 0 20 20" aria-hidden="true"><path d="M6 8l4 4 4-4"/></svg>';
  function viewTitle(k, L) {
    if (k !== "both") return L[k + "Full"];
    return PR.t("双语，{what}在前（B）", { what: PR.prefs.biOrder === "original" ? L.original : L.translation });
  }
  /* 顶栏和窄屏 Aa 共用一份按钮；窄屏没地方弹菜单，顺序直接排成第二行 */
  PR.viewSegHtml = function (narrow) {
    const L = PR.viewLabels(), v = PR.readingView();
    const b = (k) => '<button data-view="' + k + '" class="' + (v === k ? "on" : "") + '" title="' + PR.esc(viewTitle(k, L)) + '">' + PR.esc(L[k]) + "</button>";
    if (!narrow) return '<div class="seg view-seg">' + b("original") + b("translation") + b("both") + "</div>";
    const o = (k) => '<button data-order="' + k + '" class="' + (PR.prefs.biOrder === k ? "on" : "") + '">' + PR.esc(PR.t("{what}在前", { what: L[k] })) + "</button>";
    return '<div class="seg view-seg">' + b("original") + b("translation") + b("both") + "</div>" +
      '<div class="order-line"><span>' + PR.t("双语顺序") + '</span><div class="seg">' + o("original") + o("translation") + "</div></div>";
  };

  const menu = PR.el("div", { id: "orderMenu", class: "menu menu-list", role: "menu" });
  document.body.append(menu);
  function renderMenu() {
    const L = PR.viewLabels();
    const option = (key, value, label, on) =>
      '<button role="menuitemradio" aria-checked="' + on + '" data-' + key + '="' + value + '">' +
      '<span class="tick">' + (on ? PR.icon("check", "sm") : "") + "</span>" + PR.esc(label) + "</button>";
    const columns = PR.prefs.biLayout === "columns";
    const layouts = document.body.classList.contains("web-inline") ? "" :
      '<div role="group" aria-label="' + PR.t("双语排版") + '">' +
      option("layout", "stacked", PR.t("上下排列"), !columns) +
      option("layout", "columns", PR.t("左右排列"), columns) + "</div><hr>";
    menu.innerHTML = layouts + '<div role="group" aria-label="' + PR.t("双语顺序") + '">' +
      ["original", "translation"].map(k => option("order", k,
        PR.t("{what}在前", { what: L[k] }), PR.prefs.biOrder === k)).join("") + "</div>";
  }
  PR.toggleOrderMenu = function (force) {
    const caret = PR.$("#bar [data-order-menu]");
    const open = force != null ? force : !menu.classList.contains("open");
    if (open && caret) {
      renderMenu();
      const r = caret.getBoundingClientRect();
      menu.style.top = r.bottom + 6 + "px";
      menu.style.left = Math.max(8, Math.min(r.right - menu.offsetWidth, innerWidth - menu.offsetWidth - 8)) + "px";
    }
    menu.classList.toggle("open", open);
    if (caret) caret.setAttribute("aria-expanded", open);
  };
  menu.addEventListener("click", (e) => {
    const b = e.target.closest("[data-order], [data-layout]");
    if (!b) return;
    PR.toggleOrderMenu(false);
    if (b.dataset.layout) {
      PR.prefs.biLayout = b.dataset.layout;
      PR.setPref("mode", "bi");
      if (b.dataset.layout === "columns" && !roomForColumns()) PR.toast(PR.t("正文较窄，空间足够时会自动左右排列"));
      return;
    }
    PR.setBiOrder(b.dataset.order);
  });
  document.addEventListener("mousedown", (e) => { if (!e.target.closest("#orderMenu, [data-order-menu]")) PR.toggleOrderMenu(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && menu.classList.contains("open")) PR.toggleOrderMenu(false); });

  function syncBar() {
    const L = PR.viewLabels(), v = PR.readingView();
    PR.$$("#bar [data-view]").forEach((btn) => {
      const k = btn.dataset.view;
      btn.textContent = L[k];
      btn.classList.toggle("on", v === k);
      btn.title = viewTitle(k, L);
    });
    const caret = PR.$("#bar [data-order-menu]");
    if (caret) {
      caret.innerHTML = CARET;
      caret.classList.toggle("on", v === "both");
      caret.title = PR.t("双语排版");
      caret.setAttribute("aria-label", caret.title);
    }
    if (menu.classList.contains("open")) renderMenu();
  }

  PR.prepareReadingBlocks = function (root) {
    const first = PR.originalFirst();
    // 标题里的英文（.en-title）拆成和译文同级的一行，才能整体换先后
    root.querySelectorAll(".en-title").forEach((en) => {
      const zh = en.parentElement;
      const original = document.createElement(zh.tagName);
      original.className = "en heading-original";
      const num = zh.querySelector(".num");
      if (num) original.append(num.cloneNode(true));
      original.append(...en.childNodes);
      en.remove();
      zh.after(original);
    });
    const meta = S.paper?.meta || {}, target = targetCode();
    root.querySelectorAll(".zh:not(.en-main)").forEach(el => PR.setTextLanguage(el, target));
    root.querySelectorAll(".en, .zh.en-main").forEach(el => {
      const block = PR.blockById?.[el.closest?.("[data-id]")?.dataset.id];
      const source = PR.sourceLanguage(meta, el.textContent, block);
      PR.setTextLanguage(el, source, true);
    });
    root.querySelectorAll(".en").forEach((en) => {
      const zh = Array.from(en.parentElement.children).find((n) => n.classList.contains("zh"));
      if (!zh) return;
      zh.classList.add("paired-translation");
      if (first) { if (en.nextElementSibling !== zh) zh.before(en); }
      else if (zh.nextElementSibling !== en) zh.after(en);
    });
    root.querySelectorAll(".blk-list > :is(ul,ol), .blk.abstract").forEach(el => {
      const primary = el.querySelector(".en, .zh");
      if (primary) el.dir = primary.dir;
    });
    root.querySelectorAll(".tbl :is(td,th), .refs li, .table-note, .kicker, .byline").forEach(el => { el.dir = "auto"; });
    root.querySelectorAll(".scope, .pending, .figure-job, .figure-image-actions, .figure-translation-label, .stale-tag").forEach(el => PR.setTextLanguage(el, PR.lang));
  };

  PR.applyReadingLanguage = function () {
    const first = PR.originalFirst();
    PR.syncBiColumns();
    document.body.classList.toggle("original-first", first);
    syncBar();
    PR.refreshDockResource?.();
    PR.syncInlineWeb?.();
    if (!S.paper) return;
    PR.prepareReadingBlocks(PR.$("#paper"));
    const title = PR.$("#paper .paper-head h1"), meta = S.paper.meta;
    const secondary = PR.$("#paper .title-en");
    if (title && secondary && meta && meta.title_zh && meta.title_en) {
      title.innerHTML = PR.titleHtml(first ? meta.title_en : meta.title_zh);
      secondary.innerHTML = PR.titleHtml(first ? meta.title_zh : meta.title_en);
    }
    if (title && meta) {
      const source = PR.sourceLanguage(meta, meta.title_en);
      const showOriginal = !meta.title_zh || (first && !!secondary);
      PR.setTextLanguage(PR.$("#paper"), showOriginal ? source : targetCode(), showOriginal);
      PR.setTextLanguage(title, showOriginal ? source : targetCode(), showOriginal);
      PR.setTextLanguage(secondary, first ? targetCode() : source, !first);
    }
    const description = PR.$(".reading-language-description");
    if (description && !document.body.classList.contains("en-only") && !((S.paper.translation || {}).en_pages || []).length) {
      const v = PR.readingView();
      description.textContent = v === "both" ? PR.t("正文是原文和译文") : v === "original" ? PR.t("正文是原文") : PR.t("正文是译文");
    }
    PR.hideBlockbar && PR.hideBlockbar();
  };
  PR.on("rendered", () => PR.applyReadingLanguage());
  PR.on("block-rendered", () => PR.applyReadingLanguage());
})(window.PR);
