/* Integrate manual translated figure management into the existing dock gallery & pinned figure views. */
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

  let filter = "all"; // all | missing | has
  let selectedId = null;
  let busyId = null;
  let statusText = "";
  let statusErr = false;
  let fileInput = null;
  let pickTargetId = null;
  const drafts = new Map(); // blockId -> { data, name, size }

  function statusOf(b) {
    const t = b?.translated_image;
    if (!t?.src) return { kind: "none", label: "" };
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

  function ensureFileInput() {
    if (fileInput) return fileInput;
    fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = ACCEPT;
    fileInput.hidden = true;
    fileInput.addEventListener("change", () => {
      const file = fileInput.files && fileInput.files[0];
      const target = pickTargetId;
      fileInput.value = "";
      pickTargetId = null;
      if (file && target) stageFile(target, file);
    });
    document.body.appendChild(fileInput);
    return fileInput;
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
    PR.refreshDockResource?.();
  }

  async function stageFile(id, file) {
    if (busyId || !id || !file) return;
    selectedId = id;
    try {
      const loaded = await readImageFile(file);
      drafts.set(id, loaded);
      setStatus(PR.t("已加载：{name}（{size}），确认无误后点击“保存译图”", { name: loaded.name, size: formatSize(loaded.size) }), false);
    } catch (err) {
      setStatus(err.message, true);
      PR.toast(err.message);
    }
  }

  async function saveDraft(id) {
    const draft = drafts.get(id);
    if (!draft || busyId) return;
    if (jobBusy()) {
      const msg = PR.t("请等当前任务完成后再修改译图");
      setStatus(msg, true);
      return PR.toast(msg);
    }
    busyId = id;
    setStatus(PR.t("正在保存译图…"), false);
    try {
      await uploadImage(id, draft.data);
      drafts.delete(id);
      busyId = null;
      setStatus(PR.t("译图已保存"), false);
      PR.toast(PR.t("译图已保存"));
    } catch (err) {
      busyId = null;
      setStatus(err.message, true);
      PR.toast(err.message);
    }
  }

  async function clearTranslated(id) {
    if (busyId) return;
    if (jobBusy()) {
      const msg = PR.t("请等当前任务完成后再修改译图");
      setStatus(msg, true);
      return PR.toast(msg);
    }
    busyId = id;
    setStatus(PR.t("正在移除译图…"), false);
    try {
      await removeImage(id);
      drafts.delete(id);
      busyId = null;
      setStatus(PR.t("译图已删除，已恢复显示原图"), false);
      PR.toast(PR.t("译图已删除，已恢复显示原图"));
    } catch (err) {
      busyId = null;
      setStatus(err.message, true);
      PR.toast(err.message);
    }
  }

  function scrollToGalleryEntry(id) {
    if (!id) return;
    const dock = PR.$("#readerDock");
    const entry = dock?.querySelector('.dock-gallery-entry[data-id="' + CSS.escape(id) + '"]');
    if (entry) entry.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  /* ---------- 提供给 dock-resources.js 的挂钩 ---------- */
  PR.syncGalleryToolbar = function (node) {
    const figures = figureBlocks();
    let bar = node.querySelector(":scope > .figtr-toolbar");
    if (!figures.length) {
      bar?.remove();
      return null;
    }
    if (!bar) {
      bar = document.createElement("div");
      bar.className = "figtr-toolbar";
      bar.innerHTML =
        '<div class="figtr-toolbar-row">' +
          '<span class="figtr-summary" data-figtr-summary></span>' +
          '<div class="seg" role="group" aria-label="' + PR.t("筛选译图状态") + '">' +
            '<button type="button" data-fig-filter="all">' + PR.t("全部") + '</button>' +
            '<button type="button" data-fig-filter="missing">' + PR.t("未添加") + '</button>' +
            '<button type="button" data-fig-filter="has">' + PR.t("已有译图") + '</button>' +
          '</div>' +
        '</div>' +
        '<p class="figtr-tip">' + PR.t("可将译图拖到任意图片上，或点选后按 Ctrl+V / Cmd+V 粘贴（最大 20 MB）") + '</p>' +
        '<p class="figtr-status" role="status" data-figtr-status hidden></p>';
      node.prepend(bar);
    }
    const done = figures.filter((b) => PR.hasTranslatedFigure(b)).length;
    bar.querySelector("[data-figtr-summary]").textContent = PR.t("图片 {done}/{total} 已译", { done, total: figures.length });
    bar.querySelectorAll("[data-fig-filter]").forEach((btn) => {
      btn.classList.toggle("on", btn.dataset.figFilter === filter);
    });
    const st = bar.querySelector("[data-figtr-status]");
    st.textContent = statusText;
    st.hidden = !statusText;
    st.classList.toggle("err", statusErr);
    return bar;
  };

  PR.galleryMatchesFilter = function (block) {
    if (filter === "all") return true;
    if (block.type !== "figure") return false;
    const has = PR.hasTranslatedFigure(block);
    return filter === "has" ? has : !has;
  };

  PR.figureControlSignature = function (block) {
    const draft = drafts.get(block.id);
    const t = block.translated_image;
    return [
      selectedId === block.id ? 1 : 0,
      busyId === block.id ? 1 : 0,
      draft ? draft.name + ":" + draft.size : "",
      t?.manual ? "m" : (t?.src ? "a" : ""),
      t?.updated || "",
    ].join("|");
  };

  PR.decorateFigureControls = function (block, host) {
    const preview = host.querySelector(".media-preview[data-media-block]");
    if (!preview) return;
    const entry = host.closest(".dock-gallery-entry");
    if (entry) entry.classList.toggle("figtr-selected", selectedId === block.id);

    const st = statusOf(block);
    const trSrc = block.translated_image?.src || "";
    const draft = drafts.get(block.id);
    const isBusy = busyId === block.id;

    if (draft) {
      const box = document.createElement("div");
      box.className = "figtr-draft";
      box.innerHTML =
        '<div class="figtr-draft-preview"><img src="' + PR.esc(draft.data) + '" alt="' + PR.t("待保存译图") + '"></div>' +
        '<div class="figtr-draft-bar">' +
          '<span class="figtr-draft-name">' + PR.esc(PR.t("{name}（{size}）", { name: draft.name, size: formatSize(draft.size) })) + '</span>' +
          '<div class="figtr-draft-acts">' +
            '<button type="button" class="btn sm" data-fig-act="cancel-draft"' + (isBusy ? ' disabled' : '') + '>' + PR.t("取消") + '</button>' +
            '<button type="button" class="btn sm primary" data-fig-act="save"' + (isBusy ? ' disabled' : '') + '>' + PR.t("保存译图") + '</button>' +
          '</div>' +
        '</div>';
      const footer = preview.querySelector(".media-footer");
      if (footer) preview.insertBefore(box, footer);
      else preview.append(box);
    }

    const row = document.createElement("div");
    row.className = "figtr-controls";
    row.innerHTML =
      (st.label ? '<span class="figtr-badge ' + st.kind + '">' + PR.esc(st.label) + '</span>' : '') +
      '<button type="button" class="btn sm line" data-fig-act="pick"' + (isBusy ? ' disabled' : '') + '>' +
        (trSrc || draft ? PR.t("替换译图") : PR.t("添加译图")) +
      '</button>' +
      (trSrc ? '<button type="button" class="btn sm danger" data-fig-act="remove"' + (isBusy ? ' disabled' : '') + '>' + PR.t("删除译图") + '</button>' : '') +
      '<span class="grow"></span>' +
      (block.translated_image?.updated ? '<span class="figtr-meta">' + PR.t("更新于 {time}", { time: PR.shortTime(block.translated_image.updated) }) + '</span>' : '');
    preview.append(row);
  };

  /* ---------- 侧栏事件委托 ---------- */
  const dock = PR.$("#readerDock");
  if (dock) {
    dock.addEventListener("click", (e) => {
      if (PR.store.mode !== "server") return;
      const filterBtn = e.target.closest("[data-fig-filter]");
      if (filterBtn) {
        filter = filterBtn.dataset.figFilter;
        PR.refreshDockResource?.();
        return;
      }
      const preview = e.target.closest(".media-preview[data-media-block]");
      if (!preview) return;
      const id = preview.dataset.mediaBlock;
      const block = PR.blockById?.[id];
      if (!block || block.type !== "figure") return;

      if (selectedId !== id) {
        selectedId = id;
        dock.querySelectorAll(".dock-gallery-entry.figtr-selected").forEach((el) => el.classList.remove("figtr-selected"));
        preview.closest(".dock-gallery-entry")?.classList.add("figtr-selected");
      }

      const actEl = e.target.closest("[data-fig-act]");
      if (!actEl) return;
      const act = actEl.dataset.figAct;
      if (act === "pick") {
        if (busyId) return;
        pickTargetId = id;
        ensureFileInput().click();
      } else if (act === "cancel-draft") {
        drafts.delete(id);
        setStatus("", false);
      } else if (act === "save") {
        saveDraft(id);
      } else if (act === "remove") {
        clearTranslated(id);
      }
    });

    const dropHostOf = (target) => {
      const entry = target.closest(".dock-gallery-entry[data-id]");
      if (entry) {
        const b = PR.blockById?.[entry.dataset.id];
        return b?.type === "figure" ? { el: entry, id: b.id } : null;
      }
      const preview = target.closest(".dock-resource > .media-preview[data-media-block]");
      if (preview) {
        const b = PR.blockById?.[preview.dataset.mediaBlock];
        return b?.type === "figure" ? { el: preview, id: b.id } : null;
      }
      return null;
    };

    dock.addEventListener("dragover", (e) => {
      if (PR.store.mode !== "server" || busyId) return;
      if (!Array.from(e.dataTransfer?.types || []).includes("Files")) return;
      const host = dropHostOf(e.target);
      if (!host) return;
      e.preventDefault();
      host.el.classList.add("figtr-over");
    });

    dock.addEventListener("dragleave", (e) => {
      const host = dropHostOf(e.target);
      if (host && !host.el.contains(e.relatedTarget)) host.el.classList.remove("figtr-over");
    });

    dock.addEventListener("drop", (e) => {
      if (PR.store.mode !== "server" || busyId) return;
      if (!Array.from(e.dataTransfer?.types || []).includes("Files")) return;
      const host = dropHostOf(e.target);
      if (!host) return;
      host.el.classList.remove("figtr-over");
      const file = e.dataTransfer?.files?.[0];
      if (!file) return;
      e.preventDefault();
      stageFile(host.id, file);
    });
  }

  // 侧栏「图表」或单图标签页可见且焦点不在输入区时，Ctrl+V / Cmd+V 直接粘贴译图
  document.addEventListener("paste", (e) => {
    if (PR.store.mode !== "server" || busyId) return;
    const active = document.activeElement;
    if (active && active.closest('input, textarea, [contenteditable="true"], .ProseMirror')) return;
    const side = PR.side || "";
    const targetFromPinned = side.startsWith("fig:") && PR.blockById?.[side.slice(4)]?.type === "figure" ? side.slice(4) : null;
    if (!targetFromPinned && !PR.dockVisible?.("gallery")) return;
    const item = Array.from(e.clipboardData?.items || []).find((it) => it.kind === "file" && it.type.startsWith("image/"));
    if (!item) return;
    const file = item.getAsFile();
    if (!file) return;
    const blocks = figureBlocks();
    const targetId = targetFromPinned || (selectedId && blocks.some((b) => b.id === selectedId) ? selectedId : blocks[0]?.id);
    if (!targetId) return;
    e.preventDefault();
    stageFile(targetId, file);
    if (!targetFromPinned) scrollToGalleryEntry(targetId);
  });

  /* ---------- 统一入口 ---------- */
  PR.manageFigureImage = function (id) {
    if (PR.store.mode !== "server") return;
    selectedId = id || selectedId;
    if (id && PR.dockHasTab?.("fig:" + id)) {
      PR.openSide("fig:" + id);
      PR.refreshDockResource?.();
      return;
    }
    if (id && filter !== "all") {
      const b = PR.blockById?.[id];
      const has = PR.hasTranslatedFigure(b);
      if ((filter === "has" && !has) || (filter === "missing" && has)) filter = "all";
    }
    PR.openSide("gallery");
    PR.refreshDockResource?.();
    requestAnimationFrame(() => scrollToGalleryEntry(selectedId));
  };

  PR.manageAllFigureImages = function () {
    if (PR.store.mode !== "server") return;
    PR.openSide("gallery");
    PR.refreshDockResource?.();
  };
})(window.PR);
