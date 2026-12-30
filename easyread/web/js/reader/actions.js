/* 段落操作：点一下段落出现操作条（在段落右上方），右键出完整菜单，键盘 J/K 移动当前段。
   还有：重译一段、展开原文、引用和交叉引用的悬停预览、跳转。 */
(function (PR) {
  "use strict";
  const S = PR.state;
  const blockHost = id => PR.webBlockHost?.(id) || document.getElementById("b-" + id);
  const rectOf = el => PR.webRect?.(el) || el.getBoundingClientRect();
  // In Windows Electron a native text drag can hit a block while Chromium
  // is unlocking its deferred layout. Keep selectable blocks laid out there.
  const ua = window.navigator?.userAgent || "";
  const stableLayout = ua.includes("Windows") && ua.includes("Electron/");
  if (stableLayout) document.documentElement.classList.add("stable-text-layout");
  let current = null;
  const bar = () => PR.$("#blockbar");

  PR.currentBlock = () => current;
  PR.toggleEn = function (id, force) {
    const host = blockHost(id);
    if (!host) return;
    host.classList.toggle("show-en", force);
    PR.layoutMargin();
    placeBar();
  };

  function actionsFor(id, field) {
    const b = PR.blockById[id];
    if (!b) return [];
    const keys = PR.blockKeys(b);
    const hasEn = PR.hasZh(b) && (b.en || b.caption_en || b.image_en || b.translated_image?.src || (b.items || []).some((i) => i.en));  // 只读原文、没译的块正文就是英文
    const list = [
      { k: "note", label: PR.t("笔记"), icon: "note", fn: () => PR.startNote({ anchor: id }) },
      { k: "question", label: PR.t("提问"), icon: "question", fn: () => PR.startNote({ anchor: id, kind: "question" }) },
    ];
    if (PR.canChat() && PR.feature("chat")) list.push({ k: "chat", label: PR.chatOpen && PR.chatOpen() ? PR.t("引用到对话") : PR.t("问 AI"), icon: "sparkle", fn: () => PR.chatAsk({ anchor: id }) });
    if (hasEn && PR.prefs.mode !== "bi" && PR.feature("en")) list.push({ k: "en", label: (PR.originalFirst() ? PR.t("译文") : PR.t("原文")), icon: "en", fn: () => PR.toggleEn(id) });
    const canEdit = keys.length && (S.paper.meta?.source_type !== "web" || b.web_runs?.length);
    if (canEdit && PR.feature("edit")) list.push({ k: "edit", label: PR.t("改译文"), icon: "edit", fn: () => {
      if (PR.originalFirst() && PR.prefs.mode !== "bi") PR.toggleEn(id, true);
      const selector = field ? '.zh[data-key="' + CSS.escape(id + "#" + field) + '"]' : ".zh[data-key]";
      const zh = PR.$("#b-" + CSS.escape(id) + " " + selector);
      if (zh) PR.editZh(zh);
    } });
    if (b.page && S.paper.meta?.source_type !== "web" && PR.feature("pages")) list.push({ k: "page", label: PR.t("查看 PDF 第 {page} 页", { page: b.page }), icon: "page", fn: () => PR.openPage(b.page, id) });
    // 重译花 token、容易误点：默认关，开了也只放在“⋯”菜单里
    if (canEdit && PR.canAsk() && PR.feature("retranslate")) list.push({ k: "redo", label: PR.t("让模型重译这段…"), icon: "redo", menuOnly: true, fn: () => retranslate(id) });
    list.forEach((a) => { a.kbd = PR.keyOf ? PR.keyOf(a.k) : ""; });
    return list;
  }

  PR.setCurrent = function (id, opts) {
    PR.webClearCurrent?.();
    PR.$$("#paper .blk.current").forEach((x) => x.classList.remove("current"));
    current = id && PR.blockById[id] ? id : null;
    if (!current) { PR.hideBlockbar(); return; }
    const el = blockHost(current);
    el.classList.add("current");
    if (opts && opts.scroll) PR.centerOn(el);  // J/K：放到屏幕中间
    if (!opts || opts.bar !== false) showBar();
    if (PR.syncPage && PR.$(".pv-follow input").checked) PR.syncPage(true, current);
  };

  function showBar() {
    const acts = actionsFor(current).filter((a) => !a.menuOnly);
    bar().innerHTML = acts.map((a, i) => '<button data-i="' + i + '" title="' + PR.esc(a.label) + (a.kbd ? PR.t("（{k}）", { k: a.kbd }) : "") + '">' + PR.icon(a.icon, "sm") + "<span>" + PR.esc(a.label) + "</span></button>").join("") +
      '<button data-i="more" title="' + PR.t("更多（右键段落也可以）") + '">⋯</button>';
    bar().onclick = (e) => {
      const b = e.target.closest("[data-i]");
      if (!b) return;
      if (b.dataset.i === "more") return blockMenu(current, b);
      PR.hideBlockbar();
      acts[+b.dataset.i].fn();
    };
    bar().classList.add("open");
    placeBar();
  }
  function placeBar() {
    if (!current || !bar().classList.contains("open")) return;
    const el = blockHost(current);
    if (!el) return PR.hideBlockbar();
    const r = rectOf(el), w = bar().offsetWidth;
    const top = r.top - bar().offsetHeight - 6;
    if (r.bottom < 60 || r.top > innerHeight) { bar().classList.remove("open"); return; }
    bar().style.left = Math.max(8, Math.min(innerWidth - w - 8, r.right - w + 8)) + "px";
    bar().style.top = Math.max(58, top) + "px";
  }
  PR.hideBlockbar = () => bar().classList.remove("open");
  window.addEventListener("scroll", PR.throttle(placeBar, 30), { passive: true });
  window.addEventListener("resize", placeBar);

  function blockMenu(id, where, target) {
    const b = PR.blockById[id];
    if (!b) return;
    const media = b.type === "figure" || b.type === "table";
    const field = target?.closest(".figure-translation") ? "image" :
      target?.closest(".caption:not(.table-note)") ? "caption" : null;
    const actions = Object.fromEntries(actionsFor(id, field).map(a => [a.k, a]));
    const notes = { label: PR.t("笔记"), icon: "note", items: [
      { ...actions.note, label: PR.t("写笔记") },
      { ...actions.question, label: PR.t("记下问题") },
    ] };
    // 右键图表只显示媒体操作。图注和图内文字分别使用自己的译文和原文。
    if (media && !field) {
      const items = PR.mediaExportItems(b, blockHost(id), target);
      if (b.type === "figure" && PR.store.mode === "server") {
        items.push({ label: PR.t("重新截取图片"), icon: "edit", fn: () => PR.cropFigure(id) });
        if (b.src && (S.figure_images_enabled || S.figure_text_enabled)) {
          const provider = S.figure_provider || "codex";
          items.push({ label: PR.t("翻译图片"), icon: "redo", kbd: provider === "api" ? PR.t("生图另计费") : "",
            fn: () => PR.generateFigureImages([id], true, provider) });
        }
      }
      if (actions.page) items.push(actions.page);
      if (items.length) items.push("-");
      items.push(notes);
      if (actions.chat) items.push(actions.chat);
      // 从段落操作条的 ⋯ 进入时仍能复制整块文字和链接。
      if (!target) items.push(copyMenu(b));
      PR.menu(where, items);
      return;
    }
    const items = [notes, actions.chat, actions.en, actions.edit, actions.page, actions.redo].filter(Boolean);
    items.push("-", copyMenu(b, field));
    const keys = field ? [id + "#" + field] : PR.blockKeys(b);
    if (keys.some(k => PR.editOf(k))) items.push({ label: PR.t("恢复译者稿"), icon: "redo", fn: () => {
      keys.forEach(k => PR.editOf(k) && PR.commit({ op: "edit", block: k, zh: null }));
      PR.renderBlock(id);
      PR.applyMarks(id);
    } });
    PR.menu(where, items);
  }
  PR.showBlockMenu = blockMenu;

  function copyMenu(b, field) {
    const id = b.id;
    return { label: PR.t("复制"), icon: "copy", items: [
      { label: PR.t("复制译文"), icon: "copy", kbd: field ? "" : PR.keyOf("copy"), fn: () => copyBlock(id, "zh", field) },
      { label: PR.t("复制原文"), icon: "copy", fn: () => copyBlock(id, "en", field) },
      { label: PR.t("复制段落链接"), icon: "link", fn: () => {
        const sec = PR.sectionOf ? PR.sectionOf(id) : "";
        const title = [S.paper.meta?.short_zh || S.paper.meta?.title_zh || PR.t("论文"), sec, b.page ? PR.t("第 {n} 页", {n:b.page}) : ""].filter(Boolean).join(" · ");
        navigator.clipboard.writeText("[" + title.replace(/[[\]]/g, "") + "](" + location.origin + location.pathname + "#b-" + id + ")").then(() => PR.toast(PR.t("已复制 Markdown 链接，贴进笔记里点开就回到这一段")));
      } },
    ] };
  }
  function copyBlock(id, lang, field) {
    const b = PR.blockById[id];
    const original = field ? [b[field + "_en"]] : [b.en, b.caption_en, b.image_en, ...(b.items || []).map(i => i.en)];
    const keys = field ? [id + "#" + field] : PR.blockKeys(b);
    const t = lang === "en" ? original.filter(Boolean).join("\n") : keys.map(PR.textFor).join("\n");
    navigator.clipboard.writeText(PR.unlink(t || (b.tex ? "$$" + b.tex + "$$" : ""))).then(() => PR.toast(PR.t("已复制")));
  }

  /* 点击段落 = 设为当前段并出操作条；再点一次收起 */
  document.addEventListener("click", (e) => {
    if (e.target.closest("#blockbar, #selbar, #popover, .menu")) return;
    const blk = e.target.closest("#paper .blk");
    if (!blk || e.target.closest("a, button, textarea, mark, .editor-wrap, input") || getSelection().toString()) {
      if (!blk && !e.target.closest("#margin, #notespanel, #pageview, .topbar")) PR.setCurrent(null);
      return;
    }
    if (current === blk.dataset.id && bar().classList.contains("open")) PR.hideBlockbar();
    else PR.setCurrent(blk.dataset.id);
  });
  document.addEventListener("contextmenu", (e) => {
    const blk = e.target.closest("#paper .blk");
    if (!blk || getSelection().toString() || e.target.closest("textarea")) return;
    e.preventDefault();
    PR.setCurrent(blk.dataset.id, { bar: false });
    blockMenu(blk.dataset.id, { x: e.clientX, y: e.clientY }, e.target);
  });

  /* 段落里的按钮：页码、角标、过期提示 */
  document.addEventListener("click", (e) => {
    const cap = e.target.closest("#paper [data-page-cap]");
    if (cap) return PR.handlePageCap(cap, PR.pid, S.job, () => PR.poll());
    const t = e.target.closest("[data-t]");
    if (!t || !t.closest("#paper")) return;
    const host = t.closest(".blk");
    const id = host && host.dataset.id;
    const b = PR.blockById[id];
    if (t.dataset.t === "figure-images") PR.generateFigureImages();
    if (t.dataset.t === "retry-figure-images") PR.generateFigureImages(Object.keys(S.job.image_failed || {}), true);
    if (t.dataset.t === "cancel-figure-images") PR.api("/api/p/" + PR.pid + "/cancel", {method: "POST", body: {}}).then(() => PR.poll()).catch(error => PR.toast(error.message));
    if (t.dataset.t === "page" && b) PR.openPage(b.page, id);
    if (t.dataset.t === "pin") host.classList.toggle("notes-open");
    if (t.dataset.t === "stale") PR.showStale(t.closest(".zh"));
    if (t.dataset.t === "retry-prepare") PR.api("/api/p/" + PR.pid + "/prepare", { method: "POST", body: {} }).then(() => PR.poll()).catch(error => PR.toast(PR.esc(error.message)));
    if (t.dataset.t === "retry-failed") PR.api("/api/p/" + PR.pid + "/translate", { method: "POST", body: { failed: true } }).then(() => { PR.toast(PR.t("正在重试，译好后自动替换")); PR.poll(); });
    if (t.dataset.t === "translate-en") PR.startTranslation(PR.pid, {en:true}).then(started => { if (started) { PR.toast(PR.t("已开始翻译，译好的页就地换成{lang}，笔记和划线都保留", { lang: PR.targetName((PR.state.paper.meta || {}).target || PR.target) })); PR.poll(); } }).catch(error => PR.toast(error.message));
    if (t.dataset.t === "model-settings") PR.openSettings("chat");
    if (t.dataset.t === "read-rest") PR.api("/api/p/" + PR.pid + "/translate", { method: "POST", body: { read: true, ...((S.job || {}).state === "error" ? { scope: S.job.scope || "all" } : {}) } }).then(() => { PR.toast(PR.t("已开始整理，整理好的页会自动出现")); PR.poll(); }).catch(error => PR.toast(PR.esc(error.message)));
    if (t.dataset.t === "translate-rest") PR.startTranslation(PR.pid).then(started => { if (started) { PR.toast(PR.t("已开始翻译，译好的页会自动出现")); PR.poll(); } }).catch(error => PR.toast(error.message));
  });

  /* ---------- 重译 ---------- */
  let submittingImages = false;
  PR.generateFigureImages = async function (ids, force = false, menuProvider) {
    const single = menuProvider && ids?.length === 1;
    const once = single && !S.figure_images_enabled && S.figure_text_enabled;
    if (PR.store.mode !== "server" || !(S.figure_images_enabled || once) || submittingImages) return;
    if (["queued", "running"].includes((S.job || {}).state)) return PR.toast(PR.t("这篇论文已有任务在排队或运行，请等它结束，或先取消再重试。"));
    submittingImages = true;
    try {
      const method = S.figure_provider || "codex";
      if (menuProvider && menuProvider !== method) return PR.toast(PR.t("译图服务已变化，请刷新后重试"));
      if (method === "api" && !single && !await PR.confirm({
        title: PR.t("AI 生图"),
        body: PR.t("优先在原图中翻译文字。需要 AI 生图时，图片 API 会单独计费。"),
        ok: PR.t("生成译图"),
      })) return;
      if (!S.figure_images_enabled && !once) return;
      if (PR.flushPending && !await PR.flushPending()) throw new Error(PR.t("请先保存文字修改，再生成译图"));
      await PR.api("/api/p/" + PR.pid + "/figure-images", {method: "POST", body: {...(ids ? {ids} : {}), ...(once ? {once: true} : {}), force, method}});
      PR.toast(PR.t("已开始生成译图，正文和笔记保持不变"));
      await PR.poll();
    } catch (error) { PR.toast(error.message); }
    finally { submittingImages = false; }
  };

  function retranslate(id) {
    const el = blockHost(id);
    PR.popover(el.querySelector(".zh") || el, '<div class="hd">' + PR.t("让模型重译这段") + '</div>' +
      '<textarea class="input" id="rtHint" rows="3" placeholder="' + PR.esc(PR.t("哪里译得不好？比如“standard error 应译标准误差”“太生硬”（可留空）")) + '"></textarea>' +
      '<div style="display:flex;justify-content:flex-end;gap:6px;margin-top:8px"><button class="btn sm" data-rt="cancel">' + PR.t("取消") + '</button><button class="btn sm accent" data-rt="go">' + PR.t("重译") + '</button></div>', { sticky: true, wide: true });
    setTimeout(() => PR.$("#rtHint").focus(), 30);
    PR.$("#popover").onclick = async (ev) => {
      const b = ev.target.closest("[data-rt]");
      if (!b) return;
      const hint = PR.$("#rtHint").value.trim();
      PR.hidePopover();
      if (b.dataset.rt !== "go") return;
      el.classList.add("busy");
      try {
        for (const key of PR.blockKeys(PR.blockById[id])) await PR.ask("retranslate", { key, hint });
        PR.toast(PR.t("正在重译，好了会自动替换（你改过的段落会提示对比）"));
      } catch (err) { el.classList.remove("busy"); PR.toast(PR.t("没能提交：{msg}", { msg: PR.esc(err.message) })); }
    };
  }
  PR.on("job-finished", (j) => {
    if (j.kind !== "retranslate") return;
    const id = (j.key || "").split("#")[0];
    const el = blockHost(id);
    el && el.classList.remove("busy");
    if (j.state === "error") PR.toast(PR.t("重译失败：{msg}", { msg: PR.esc(j.message) }));
    else { PR.toast(PR.t("这段已重译")); setTimeout(() => { const n = blockHost(id); n && n.classList.add("flash"); }, 300); }
  });

  /* ---------- 引用、交叉引用悬停 ---------- */
  let hoverT = null;
  document.addEventListener("mouseover", (e) => {
    const a = e.target.closest && e.target.closest("a.cite, a.xref");
    if (!a) return;
    clearTimeout(hoverT);
    hoverT = setTimeout(() => {
      const b = a.classList.contains("xref") && PR.blockById[PR.xindex[a.dataset.kind]?.[a.dataset.key]];
      if (PR.media.isMedia(b)) PR.media.hover(a, b);
      else PR.popover(a, refCard(a));
    }, 180);
  });
  document.addEventListener("mouseout", (e) => { if (e.target.closest && e.target.closest("a.cite, a.xref")) { clearTimeout(hoverT); PR.hidePopoverSoon(); } });
  document.addEventListener("click", (e) => {
    const footnote = e.target.closest("a.footnote-ref");
    if (footnote) { e.preventDefault(); PR.jumpTo(footnote.dataset.footnote, { origin: footnote }); return; }
    const a = e.target.closest("a.cite, a.xref");
    if (!a) return;
    e.preventDefault();
    PR.hidePopover();
    // A paragraph can span several screens. Return to the link the reader used.
    const target = a.classList.contains("cite") ? "ref-" + a.dataset.ref : "b-" + PR.xindex[a.dataset.kind][a.dataset.key];
    PR.jumpTo(target, { origin: a });
  });
  function refCard(a) {
    if (a.classList.contains("cite")) {
      const r = PR.refById[a.dataset.ref];
      return r ? '<div class="ref">' + (PR.refLabel(String(r.id)) ? '<span class="n">' + PR.esc(PR.refLabel(String(r.id))) + "</span>" : "") + PR.esc(r.text) + "</div>" : "";
    }
    const b = PR.blockById[PR.xindex[a.dataset.kind][a.dataset.key]];
    if (!b) return "";
    if (b.type === "math") return '<div class="hd">' + PR.t("公式 ({tag}) · 第 {page} 页", { tag: PR.esc(b.tag), page: b.page }) + '</div><div class="eq">' + PR.tex(b.tex, true) + "</div>";
    if (b.type === "table" || b.type === "figure") return '<div class="hd">' + PR.t("第 {page} 页", { page: b.page }) + '</div><div class="cap">' + PR.md(PR.textFor(b.id + "#caption"), { xref: false }) + "</div>";
    return '<div class="hd">' + PR.t("跳到") + '</div><div class="cap">' + PR.esc((b.num ? b.num + "　" : "") + PR.plain(PR.textFor(b.id))) + "</div>";
  }

  /* 所有跳转都用这个：目标放在屏幕正中（比一屏还高的才顶到上面），不被顶栏挡住 */
  const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)");
  PR.jumpBehavior = instant => instant || reducedMotion?.matches ? "instant" : "smooth";
  let cancelCentering = null;
  PR.centerOn = function (el, instant, savedTop, range) {
    if (cancelCentering) cancelCentering();
    const behavior = PR.jumpBehavior(instant);
    // Deferred blocks change height during a long scroll. Keep the destination
    // laid out and measure again after scrolling and late image/layout changes.
    const host = stableLayout ? null : el.closest("#paper .blk") || el;
    const visibility = host?.style.contentVisibility;
    if (host) host.style.contentVisibility = "visible";
    let settled = behavior === "instant", stopped = false, idleTimer, inputTimer;
    const destination = () => {
      // A single paragraph can span several screens. Keep the actual search
      // hit in view, still observing the block when surrounding content loads.
      const target = range?.startContainer.isConnected && !range.collapsed && rectOf(range);
      const r = target?.height ? target : rectOf(el), bar = (PR.$("#bar") || {}).offsetHeight || 0;
      const room = innerHeight - bar;
      const delta = savedTop != null ? r.top - savedTop :
        r.height > room * 0.85 ? r.top - bar - 16 : r.top - bar - (room - r.height) / 2;
      return Math.max(0, Math.min(document.documentElement.scrollHeight - innerHeight, scrollY + delta));
    };
    function align() {
      if (stopped) return;
      if (!el.isConnected) return stop();
      const top = destination();
      if (Math.abs(top - scrollY) > 2) window.scrollTo({ top, behavior: "instant" });
    }
    function settle() { settled = true; align(); }
    function onScroll() {
      // Long native scrolls can exceed 1.4 s. Only use the startup fallback
      // when no scroll fired, otherwise let the animation finish first.
      clearTimeout(fallback);
      clearTimeout(idleTimer);
      idleTimer = setTimeout(settle, 120); // Fallback for webviews without scrollend.
    }
    const observer = new ResizeObserver(() => { if (settled) align(); });
    // Let Chromium finish native hit testing before changing the clicked block's layout.
    function stopAfterPointer() {
      clearTimeout(inputTimer);
      inputTimer = setTimeout(stop, 0);
    }
    function stop() {
      stopped = true;
      clearTimeout(idleTimer); clearTimeout(inputTimer); clearTimeout(fallback); clearTimeout(deadline);
      observer.disconnect();
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("scrollend", settle);
      ["wheel", "keydown"].forEach(type => window.removeEventListener(type, stop, true));
      ["pointerdown", "touchstart"].forEach(type => window.removeEventListener(type, stopAfterPointer, true));
      if (host) host.style.contentVisibility = visibility;
      cancelCentering = null;
    }
    const fallback = setTimeout(settle, 1400);
    const deadline = setTimeout(stop, 2500);
    observer.observe(el);
    const paper = PR.$("#paper");
    if (paper && paper !== el) observer.observe(paper);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("scrollend", settle, { passive: true });
    ["wheel", "keydown"].forEach(type => window.addEventListener(type, stop, { passive: true, capture: true }));
    ["pointerdown", "touchstart"].forEach(type => window.addEventListener(type, stopAfterPointer, { passive: true, capture: true }));
    cancelCentering = stop;
    window.scrollTo({ top: destination(), behavior });
  };

  /* opts：noBack 不记返回点；instant 不要动画；noFlash 不闪 */
  PR.jumpTo = function (domId, opts) {
    let el = domId.startsWith("b-") ? blockHost(domId.slice(2)) : document.getElementById(domId);
    if (!el && domId.startsWith("b-")) el = PR.ensurePaperBlock?.(domId.slice(2));
    if (!el) {
      PR.finishPaperChunks?.();
      el = document.getElementById(domId);
    }
    if (!el) return;
    opts = opts || {};
    if (!opts.noBack && PR.rememberSpot) PR.rememberSpot(el, opts.origin);  // 跳得远就记下原处，好回去
    PR.centerOn(el, opts.instant, null, opts.range);
    if (!opts.noFlash) { el.classList.remove("flash"); void el.offsetWidth; el.classList.add("flash"); }
    history.replaceState(history.state, "", "#" + domId);
  };

  /* 当前段的键盘操作 */
  PR.blockAction = function (name) {
    if (name === "next" || name === "prev") {
      const d = name === "next" ? 1 : -1;
      const from = blockHost(current || PR.readingBlock());
      const sibling = d > 0 ? from?.nextElementSibling : from?.previousElementSibling;
      if (sibling?.hasAttribute("data-paper-chunk")) {
        PR.mountPaperChunk(Number(sibling.dataset.paperChunk));
      }
      const ids = PR.$$("#paper > .blk").map((x) => x.dataset.id);
      let i = ids.indexOf(current);
      if (i < 0) i = ids.indexOf(PR.readingBlock()) - (d > 0 ? 1 : 0);
      const next = ids[Math.max(0, Math.min(ids.length - 1, i + d))];
      PR.setCurrent(next, { scroll: true });
      return true;
    }
    const id = current || PR.readingBlock();
    const act = actionsFor(id).find((a) => a.k === name);
    if (act) { PR.setCurrent(id, { bar: false }); act.fn(); return true; }
    if (name === "copy" && PR.blockById[id]) { copyBlock(id, "zh"); return true; }
    return false;
  };
})(window.PR);
