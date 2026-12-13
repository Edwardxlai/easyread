/* Dock panel for managing manual translated figures side by side with the paper. */
(function (PR) {
  "use strict";
  const MAX_BYTES = 20 * 1024 * 1024;
  const ACCEPT = "image/png,image/jpeg,image/webp,image/gif,image/bmp";
  const MIME_BY_EXT = {
    png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg",
    webp: "image/webp", gif: "image/gif", bmp: "image/bmp",
  };
  const ALLOWED_MIMES = new Set(Object.values(MIME_BY_EXT));

  const jobBusy = () => ["queued", "running"].includes((PR.state.job || {}).state);
  const figureBlocks = () => (PR.state.paper.blocks || []).filter((b) => b && b.type === "figure");

  let panelNode = null;
  let filter = "all";
  let selectedId = null;
  let busyId = null;
  let statusText = "";
  let statusErr = false;
  const drafts = new Map(); // blockId -> { data, name, size }

  function figureTitle(b, index) {
    const label = b.num ? PR.t("图 {n}", { n: b.num }) : PR.t("图 {n}", { n: index + 1 });
    return b.page ? label + " · " + PR.t("第 {page} 页", { page: b.page }) : label;
  }

  function figureCaption(b) {
    return PR.plain(PR.textFor(b.id + "#caption") || b.caption_zh || b.caption_en || "").trim();
  }

  function statusOf(b) {
    const t = b?.translated_image;
    if (!t?.src) return { kind: "none", label: PR.t("未添加译图") };
    if (t.manual === true && PR.hasTranslatedFigure(b)) return { kind: "manual", label: PR.t("手动译图") };
    if (PR.hasTranslatedFigure(b)) return { kind: "auto", label: PR.t("自动译图") };
    return { kind: "stale", label: PR.t("译图已过期") };
  }

  function formatSize(bytes) {
    if (!bytes) return "";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  }

  function readImageFile(file) {
    return new Promise((resolve, reject) => {
      if (!file) return reject(new Error(PR.t("请选择要上传的图片")));
      const ext = (file.name || "").split(".").pop().toLowerCase();
      const mime = ALLOWED_MIMES.has(file.type) ? file.type : MIME_BY_EXT[ext];
      if (!mime) return reject(new Error(PR.t("仅支持 PNG、JPEG、WebP、GIF 或 BMP 图片")));
      if (file.size > MAX_BYTES) return reject(new Error(PR.t("图片过大，单张最多 20 MB")));
      const reader = new FileReader();
      reader.onload = () => {
        const result = String(reader.result || "").replace(/^data:[^;,]*;/, "data:" + mime + ";");
        resolve({ data: result, name: file.name || PR.t("剪贴板图片"), size: file.size });
      };
      reader.onerror = () => reject(new Error(PR.t("图片读取失败")));
      reader.readAsDataURL(file);
    });
  }

  async function uploadImage(id, dataUrl) {
    const res = await PR.api("/api/p/" + PR.pid + "/figure-translated-image", {
      method: "POST",
      body: { id, data: dataUrl },
    });
    if (res?.block?.translated_image?.src) PR.clearFailedFigureImage?.(PR.imageUrl(res.block.translated_image.src));
    await PR.poll();
    return res;
  }

  async function removeImage(id) {
    const res = await PR.api("/api/p/" + PR.pid + "/figure-translated-image", {
      method: "POST",
      body: { id, remove: true },
    });
    await PR.poll();
    return res;
  }

  function setStatus(text, isErr) {
    statusText = text || "";
    statusErr = !!isErr;
    if (!panelNode) return;
    const el = panelNode.querySelector("[data-figtr-status]");
    if (!el) return;
    el.textContent = statusText;
    el.hidden = !statusText;
    el.classList.toggle("err", statusErr);
  }

  async function stageFile(id, file) {
    if (busyId || !id || !file) return;
    selectedId = id;
    try {
      const loaded = await readImageFile(file);
      drafts.set(id, loaded);
      setStatus(PR.t("已加载：{name}（{size}），确认无误后点击“保存译图”", { name: loaded.name, size: formatSize(loaded.size) }), false);
      render();
    } catch (err) {
      setStatus(err.message, true);
    }
  }

  async function saveDraft(id) {
    const draft = drafts.get(id);
    if (!draft || busyId) return;
    if (jobBusy()) return setStatus(PR.t("请等当前任务完成后再修改译图"), true);
    busyId = id;
    setStatus(PR.t("正在保存译图…"), false);
    render();
    try {
      await uploadImage(id, draft.data);
      drafts.delete(id);
      busyId = null;
      setStatus(PR.t("译图已保存"), false);
      PR.toast(PR.t("译图已保存"));
      render();
    } catch (err) {
      busyId = null;
      setStatus(err.message, true);
      render();
    }
  }

  async function clearTranslated(id) {
    if (busyId) return;
    if (jobBusy()) return setStatus(PR.t("请等当前任务完成后再修改译图"), true);
    busyId = id;
    setStatus(PR.t("正在移除译图…"), false);
    render();
    try {
      await removeImage(id);
      drafts.delete(id);
      busyId = null;
      setStatus(PR.t("译图已删除，已恢复显示原图"), false);
      PR.toast(PR.t("译图已删除，已恢复显示原图"));
      render();
    } catch (err) {
      busyId = null;
      setStatus(err.message, true);
      render();
    }
  }

  function cardHtml(b, idx) {
    const st = statusOf(b);
    const cap = figureCaption(b);
    const trSrc = b.translated_image?.src || "";
    const trUrl = trSrc ? PR.imageUrl(trSrc) : "";
    const draft = drafts.get(b.id);
    const isBusy = busyId === b.id;
    const isSelected = selectedId === b.id;
    const rightUrl = draft ? draft.data : trUrl;
    const rightLabel = draft ? PR.t("待保存译图") : (trUrl ? PR.t("当前译图") : PR.t("翻译后图片"));

    return '<article class="figtr-card' + (isSelected ? ' selected' : '') + '" data-fig-id="' + PR.esc(b.id) + '">' +
      '<div class="figtr-card-hd">' +
        '<div class="figtr-card-title">' +
          '<span>' + PR.esc(figureTitle(b, idx)) + '</span>' +
          '<span class="figtr-badge ' + st.kind + '">' + PR.esc(st.label) + '</span>' +
        '</div>' +
        '<button type="button" class="btn sm" data-fig-act="jump">' + PR.t("定位正文") + '</button>' +
      '</div>' +
      (cap ? '<p class="figtr-card-cap">' + PR.esc(cap) + '</p>' : '') +
      '<div class="figtr-pair">' +
        '<div class="figtr-slot">' +
          '<span class="figtr-slot-lbl">' + PR.t("原始图片") + '</span>' +
          '<div class="figtr-box">' +
            (b.src
              ? '<img src="' + PR.esc(PR.imageUrl(b.src)) + '" alt="' + PR.t("原图") + '" loading="lazy">'
              : '<span class="figtr-box-empty">' + PR.t("暂无原图截图") + '</span>') +
          '</div>' +
        '</div>' +
        '<div class="figtr-slot">' +
          '<span class="figtr-slot-lbl">' + PR.esc(rightLabel) + '</span>' +
          '<div class="figtr-box figtr-drop' + (draft ? ' draft' : '') + '" data-fig-act="pick" role="button" tabindex="0" title="' + PR.t("点击选择图片或拖放到这里") + '">' +
            (rightUrl
              ? '<img src="' + PR.esc(rightUrl) + '" alt="' + PR.t("译图") + '" loading="lazy">'
              : '<span class="figtr-box-empty">' + PR.t("点击选图、拖放或粘贴") + '</span>') +
          '</div>' +
        '</div>' +
      '</div>' +
      (draft
        ? '<div class="figtr-draft-bar">' +
            '<span class="figtr-draft-info">' + PR.esc(draft.name) + '（' + PR.esc(formatSize(draft.size)) + '）</span>' +
            '<div class="figtr-draft-acts">' +
              '<button type="button" class="btn sm" data-fig-act="cancel-draft"' + (isBusy ? ' disabled' : '') + '>' + PR.t("取消") + '</button>' +
              '<button type="button" class="btn sm primary" data-fig-act="save"' + (isBusy ? ' disabled' : '') + '>' + PR.t("保存译图") + '</button>' +
            '</div>' +
          '</div>'
        : '') +
      '<div class="figtr-card-ft">' +
        '<button type="button" class="btn sm line" data-fig-act="pick"' + (isBusy ? ' disabled' : '') + '>' + (trUrl || draft ? PR.t("替换图片") : PR.t("选择图片")) + '</button>' +
        (trSrc ? '<button type="button" class="btn sm danger" data-fig-act="remove"' + (isBusy ? ' disabled' : '') + '>' + PR.t("删除译图") + '</button>' : '') +
        '<span class="grow"></span>' +
        (b.translated_image?.updated ? '<span class="figtr-card-meta">' + PR.t("更新于 {time}", { time: PR.shortTime(b.translated_image.updated) }) + '</span>' : '') +
      '</div>' +
    '</article>';
  }

  function render() {
    if (!panelNode) return;
    const blocks = figureBlocks();
    if (selectedId && !blocks.some((b) => b.id === selectedId)) selectedId = null;
    if (!selectedId && blocks.length) selectedId = blocks[0].id;

    const total = blocks.length;
    const translatedCount = blocks.filter((b) => PR.hasTranslatedFigure(b)).length;
    const manualCount = blocks.filter((b) => b.translated_image?.manual === true && PR.hasTranslatedFigure(b)).length;

    const visible = blocks.filter((b) => {
      const has = PR.hasTranslatedFigure(b);
      if (filter === "has") return has;
      if (filter === "missing") return !has;
      return true;
    });

    const listScroll = panelNode.querySelector(".figtr-list")?.scrollTop || 0;
    const summary = panelNode.querySelector("[data-figtr-summary]");
    const listEl = panelNode.querySelector(".figtr-list");
    const statusEl = panelNode.querySelector("[data-figtr-status]");
    if (!summary || !listEl || !statusEl) return;

    summary.textContent = PR.t("共 {total} 张图，已有译图 {done} 张（手动 {manual} 张）", {
      total, done: translatedCount, manual: manualCount,
    });
    panelNode.querySelectorAll("[data-fig-filter]").forEach((btn) => {
      btn.classList.toggle("on", btn.dataset.figFilter === filter);
    });
    statusEl.textContent = statusText;
    statusEl.hidden = !statusText;
    statusEl.classList.toggle("err", statusErr);

    if (!total) {
      listEl.innerHTML = '<p class="figtr-empty">' + PR.t("这篇论文还没有识别到图片") + '</p>';
    } else if (!visible.length) {
      listEl.innerHTML = '<p class="figtr-empty">' + PR.t("当前筛选下没有图片") + '</p>';
    } else {
      listEl.innerHTML = visible.map((b) => cardHtml(b, blocks.indexOf(b))).join("");
      listEl.scrollTop = listScroll;
    }
  }

  function scrollToCard(id) {
    if (!panelNode || !id) return;
    const card = panelNode.querySelector('.figtr-card[data-fig-id="' + CSS.escape(id) + '"]');
    if (card) card.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  function mount(node) {
    panelNode = node;
    if (node.dataset.figtrReady) return;
    node.dataset.figtrReady = "1";
    node.innerHTML =
      '<div class="figtr-panel">' +
        '<div class="figtr-sticky">' +
          '<div class="figtr-summary-row">' +
            '<span class="figtr-summary" data-figtr-summary></span>' +
            '<div class="seg" role="group" aria-label="' + PR.t("筛选译图状态") + '">' +
              '<button type="button" data-fig-filter="all" class="on">' + PR.t("全部") + '</button>' +
              '<button type="button" data-fig-filter="has">' + PR.t("已有译图") + '</button>' +
              '<button type="button" data-fig-filter="missing">' + PR.t("未添加") + '</button>' +
            '</div>' +
          '</div>' +
          '<p class="figtr-tip">' + PR.t("点选下方图片卡片后可直接 Ctrl+V / Cmd+V 粘贴译图，或拖图到卡片上；单张最大 20 MB。") + '</p>' +
          '<p class="figtr-status" role="status" data-figtr-status hidden></p>' +
        '</div>' +
        '<div class="figtr-list"></div>' +
        '<input type="file" accept="' + ACCEPT + '" hidden data-figtr-file>' +
      '</div>';

    const fileInput = node.querySelector("[data-figtr-file]");
    let pickTargetId = null;

    fileInput.addEventListener("change", () => {
      const file = fileInput.files && fileInput.files[0];
      const target = pickTargetId;
      fileInput.value = "";
      pickTargetId = null;
      if (file && target) stageFile(target, file);
    });

    node.addEventListener("click", (e) => {
      const filterBtn = e.target.closest("[data-fig-filter]");
      if (filterBtn) {
        filter = filterBtn.dataset.figFilter;
        render();
        return;
      }
      const card = e.target.closest(".figtr-card[data-fig-id]");
      if (!card) return;
      const id = card.dataset.figId;
      if (selectedId !== id) {
        selectedId = id;
        node.querySelectorAll(".figtr-card.selected").forEach((el) => el.classList.remove("selected"));
        card.classList.add("selected");
      }
      const actEl = e.target.closest("[data-fig-act]");
      if (!actEl) return;
      const act = actEl.dataset.figAct;
      if (act === "jump") {
        PR.jumpTo("b-" + id);
      } else if (act === "pick") {
        if (busyId) return;
        pickTargetId = id;
        fileInput.click();
      } else if (act === "cancel-draft") {
        drafts.delete(id);
        setStatus("", false);
        render();
      } else if (act === "save") {
        saveDraft(id);
      } else if (act === "remove") {
        clearTranslated(id);
      }
    });

    node.addEventListener("keydown", (e) => {
      const drop = e.target.closest('.figtr-drop[data-fig-act="pick"]');
      if (!drop || (e.key !== "Enter" && e.key !== " ")) return;
      e.preventDefault();
      drop.click();
    });

    node.addEventListener("dragover", (e) => {
      const card = e.target.closest(".figtr-card[data-fig-id]");
      if (!card || busyId) return;
      if (!Array.from(e.dataTransfer?.types || []).includes("Files")) return;
      e.preventDefault();
      card.classList.add("over");
    });

    node.addEventListener("dragleave", (e) => {
      const card = e.target.closest(".figtr-card[data-fig-id]");
      if (card && !card.contains(e.relatedTarget)) card.classList.remove("over");
    });

    node.addEventListener("drop", (e) => {
      const card = e.target.closest(".figtr-card[data-fig-id]");
      if (!card || busyId) return;
      const file = e.dataTransfer?.files?.[0];
      card.classList.remove("over");
      if (!file) return;
      e.preventDefault();
      stageFile(card.dataset.figId, file);
    });
  }

  // 侧栏「译图」可见且焦点不在文本输入框内时，支持直接 Ctrl+V / Cmd+V 粘贴到当前选中卡片。
  document.addEventListener("paste", (e) => {
    if (PR.store.mode !== "server" || !PR.dockVisible?.("figures") || busyId) return;
    const active = document.activeElement;
    if (active && active.closest('input, textarea, [contenteditable="true"], .ProseMirror')) return;
    const item = Array.from(e.clipboardData?.items || []).find((it) => it.kind === "file" && it.type.startsWith("image/"));
    if (!item) return;
    const file = item.getAsFile();
    if (!file) return;
    const blocks = figureBlocks();
    const targetId = selectedId && blocks.some((b) => b.id === selectedId) ? selectedId : blocks[0]?.id;
    if (!targetId) return;
    e.preventDefault();
    stageFile(targetId, file);
    scrollToCard(targetId);
  });

  PR.renderFiguresPanel = function (node) {
    mount(node);
    render();
  };

  PR.manageFigureImage = function (id) {
    if (PR.store.mode !== "server") return;
    selectedId = id || selectedId;
    if (id && filter !== "all") {
      const b = PR.blockById[id];
      const has = PR.hasTranslatedFigure(b);
      if ((filter === "has" && !has) || (filter === "missing" && has)) filter = "all";
    }
    PR.openSide("figures");
    requestAnimationFrame(() => scrollToCard(selectedId));
  };

  PR.manageAllFigureImages = function () {
    if (PR.store.mode !== "server") return;
    PR.openSide("figures");
  };
})(window.PR);
