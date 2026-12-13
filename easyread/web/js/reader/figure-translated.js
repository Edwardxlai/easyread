/* Manual translated figure upload and management (single figure + whole paper overview). */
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

  function formatSize(bytes) {
    if (!bytes) return "";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  }

  function trapFocus(wrap, onClose) {
    const key = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopImmediatePropagation();
        onClose();
      } else if (e.key === "Tab") {
        const list = [...wrap.querySelectorAll('button:not(:disabled), input:not(:disabled):not([hidden]), select:not(:disabled)')];
        if (!list.length) return;
        const next = list[(list.indexOf(document.activeElement) + (e.shiftKey ? -1 : 1) + list.length) % list.length];
        if (next) { e.preventDefault(); next.focus(); }
      }
    };
    document.addEventListener("keydown", key, true);
    return () => document.removeEventListener("keydown", key, true);
  }

  /* ---------- 单图管理弹窗 ---------- */
  PR.manageFigureImage = function (id, opts) {
    if (PR.store.mode !== "server") return;
    const blocks = figureBlocks();
    const index = blocks.findIndex((b) => b.id === id);
    const block = index >= 0 ? blocks[index] : PR.blockById[id];
    if (!block || block.type !== "figure") return;
    if (jobBusy()) return PR.toast(PR.t("请等当前任务完成后再修改译图"));

    const focus = document.activeElement;
    const onDone = opts && opts.onDone;
    const wrap = document.createElement("div");
    wrap.className = "dialog-backdrop open figtr-backdrop";
    const status = statusOf(block);
    const caption = figureCaption(block);
    const existingSrc = block.translated_image?.src || "";
    const existingUrl = existingSrc ? PR.imageUrl(existingSrc) : "";
    const updatedText = block.translated_image?.updated ? PR.shortTime(block.translated_image.updated) : "";

    wrap.innerHTML =
      '<div class="dialog figtr-dialog" role="dialog" aria-modal="true" aria-labelledby="figtrTitle">' +
        '<div class="figtr-head">' +
          '<div>' +
            '<h2 id="figtrTitle">' + PR.esc(existingSrc ? PR.t("管理译图") : PR.t("添加译图")) + '</h2>' +
            '<p class="figtr-sub">' + PR.esc(figureTitle(block, Math.max(index, 0))) + (caption ? " · " + PR.esc(caption.slice(0, 90)) : "") + '</p>' +
          '</div>' +
          (blocks.length > 1 && !opts?.fromOverview ? '<button type="button" class="btn sm line" data-figtr="all">' + PR.t("管理全部译图") + '</button>' : '') +
        '</div>' +
        '<div class="figtr-meta">' +
          '<span class="figtr-badge ' + status.kind + '">' + PR.esc(status.label) + '</span>' +
          (updatedText ? '<span>' + PR.t("更新于 {time}", { time: updatedText }) + '</span>' : '') +
          '<span>' + PR.t("支持选择文件、拖拽到右侧区域，或直接 Ctrl+V / Cmd+V 粘贴图片") + '</span>' +
        '</div>' +
        '<div class="figtr-compare">' +
          '<div class="figtr-pane">' +
            '<div class="figtr-pane-hd"><span>' + PR.t("原始图片") + '</span></div>' +
            '<div class="figtr-box">' +
              (block.src
                ? '<img src="' + PR.esc(PR.imageUrl(block.src)) + '" alt="' + PR.t("原图") + '">'
                : '<p class="figtr-empty">' + PR.t("该图暂无原图截图，上传译图后仍可在正文直接显示") + '</p>') +
            '</div>' +
          '</div>' +
          '<div class="figtr-pane">' +
            '<div class="figtr-pane-hd">' +
              '<span data-figtr-label>' + PR.esc(existingUrl ? PR.t("当前译图") : PR.t("翻译后图片")) + '</span>' +
              '<div class="figtr-tools">' +
                '<button type="button" class="btn sm line" data-figtr="pick">' + PR.t("选择图片") + '</button>' +
                '<button type="button" class="btn sm line" data-figtr="clear-draft" hidden>' + PR.t("取消已选") + '</button>' +
              '</div>' +
            '</div>' +
            '<div class="figtr-box figtr-drop" data-figtr-drop tabindex="0" role="button" aria-label="' + PR.t("点击选择或拖拽翻译后的图片") + '">' +
              '<div class="figtr-drop-tip" data-figtr-empty' + (existingUrl ? ' hidden' : '') + '>' +
                '<span>' + PR.t("点击选择图片、拖放到这里，或按 Ctrl+V 粘贴") + '</span>' +
                '<small>' + PR.t("支持 PNG、JPEG、WebP、GIF、BMP，单张最大 20 MB") + '</small>' +
              '</div>' +
              '<img data-figtr-preview alt="' + PR.t("译图") + '"' + (existingUrl ? ' src="' + PR.esc(existingUrl) + '"' : ' hidden') + '>' +
            '</div>' +
            '<input type="file" accept="' + ACCEPT + '" hidden data-figtr-input>' +
          '</div>' +
        '</div>' +
        '<p class="hint figtr-status" role="status" data-figtr-status></p>' +
        '<div class="actions">' +
          (existingSrc ? '<button type="button" class="btn danger" data-figtr="remove">' + PR.t("删除译图") + '</button>' : '') +
          '<span class="grow"></span>' +
          '<button type="button" class="btn" data-figtr="close">' + PR.t("取消") + '</button>' +
          '<button type="button" class="btn primary" data-figtr="save" disabled>' + PR.t("保存译图") + '</button>' +
        '</div>' +
      '</div>';

    document.body.appendChild(wrap);
    const input = wrap.querySelector("[data-figtr-input]");
    const drop = wrap.querySelector("[data-figtr-drop]");
    const preview = wrap.querySelector("[data-figtr-preview]");
    const emptyTip = wrap.querySelector("[data-figtr-empty]");
    const paneLabel = wrap.querySelector("[data-figtr-label]");
    const statusEl = wrap.querySelector("[data-figtr-status]");
    const saveBtn = wrap.querySelector('[data-figtr="save"]');
    const removeBtn = wrap.querySelector('[data-figtr="remove"]');
    const clearDraftBtn = wrap.querySelector('[data-figtr="clear-draft"]');

    let pending = null;
    let busy = false;

    function setStatus(text, isErr) {
      statusEl.textContent = text || "";
      statusEl.classList.toggle("err", !!isErr);
    }

    function sync() {
      if (pending) {
        preview.src = pending.data;
        preview.hidden = false;
        emptyTip.hidden = true;
        paneLabel.textContent = PR.t("待保存译图");
        clearDraftBtn.hidden = false;
      } else if (existingUrl) {
        preview.src = existingUrl;
        preview.hidden = false;
        emptyTip.hidden = true;
        paneLabel.textContent = PR.t("当前译图");
        clearDraftBtn.hidden = true;
      } else {
        preview.removeAttribute("src");
        preview.hidden = true;
        emptyTip.hidden = false;
        paneLabel.textContent = PR.t("翻译后图片");
        clearDraftBtn.hidden = true;
      }
      saveBtn.disabled = busy || !pending;
      if (removeBtn) removeBtn.disabled = busy;
    }

    async function pickFile(file) {
      if (busy || !file) return;
      try {
        pending = await readImageFile(file);
        setStatus(PR.t("已选择：{name}（{size}），点击“保存译图”生效", { name: pending.name, size: formatSize(pending.size) }), false);
        sync();
      } catch (err) {
        setStatus(err.message, true);
      }
    }

    const onPaste = (e) => {
      if (busy) return;
      const item = Array.from(e.clipboardData?.items || []).find((it) => it.kind === "file" && it.type.startsWith("image/"));
      if (!item) return;
      const file = item.getAsFile();
      if (!file) return;
      e.preventDefault();
      pickFile(file);
    };
    document.addEventListener("paste", onPaste);

    let untrap = () => {};
    const close = (changed) => {
      if (busy) return;
      document.removeEventListener("paste", onPaste);
      untrap();
      wrap.remove();
      if (onDone) onDone(!!changed);
      else focus?.focus();
    };
    untrap = trapFocus(wrap, () => close(false));

    input.onchange = () => {
      const file = input.files && input.files[0];
      input.value = "";
      if (file) pickFile(file);
    };

    drop.onclick = () => { if (!busy) input.click(); };
    drop.onkeydown = (e) => {
      if ((e.key === "Enter" || e.key === " ") && !busy) { e.preventDefault(); input.click(); }
    };
    drop.ondragover = (e) => { e.preventDefault(); if (!busy) drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = (e) => {
      e.preventDefault();
      drop.classList.remove("over");
      const file = e.dataTransfer?.files?.[0];
      if (file) pickFile(file);
    };

    wrap.onclick = async (e) => {
      if (e.target === wrap) return close(false);
      const act = e.target.closest("[data-figtr]")?.dataset.figtr;
      if (!act || busy) return;
      if (act === "close") return close(false);
      if (act === "pick") return input.click();
      if (act === "clear-draft") {
        pending = null;
        setStatus("", false);
        sync();
        return;
      }
      if (act === "all") {
        close(false);
        PR.manageAllFigureImages();
        return;
      }
      if (act === "save" && pending) {
        busy = true; sync(); setStatus(PR.t("正在保存译图…"), false);
        try {
          await uploadImage(id, pending.data);
          busy = false;
          close(true);
          PR.toast(PR.t("译图已保存"));
        } catch (err) {
          busy = false; sync(); setStatus(err.message, true);
        }
        return;
      }
      if (act === "remove") {
        busy = true; sync(); setStatus(PR.t("正在移除译图…"), false);
        try {
          await removeImage(id);
          busy = false;
          close(true);
          PR.toast(PR.t("译图已删除，已恢复显示原图"));
        } catch (err) {
          busy = false; sync(); setStatus(err.message, true);
        }
      }
    };

    sync();
    wrap.querySelector('[data-figtr="pick"]')?.focus();
  };

  /* ---------- 整篇论文译图总览弹窗 ---------- */
  PR.manageAllFigureImages = function () {
    if (PR.store.mode !== "server") return;
    if (jobBusy()) return PR.toast(PR.t("请等当前任务完成后再修改译图"));
    const focus = document.activeElement;
    const wrap = document.createElement("div");
    wrap.className = "dialog-backdrop open figtr-backdrop";
    wrap.innerHTML =
      '<div class="dialog figtr-dialog" role="dialog" aria-modal="true" aria-labelledby="figtrAllTitle">' +
        '<div class="figtr-head">' +
          '<div>' +
            '<h2 id="figtrAllTitle">' + PR.t("管理译图") + '</h2>' +
            '<p class="figtr-sub" data-figtr-summary></p>' +
          '</div>' +
          '<button type="button" class="btn sm" data-figtr-all="close">' + PR.t("关闭") + '</button>' +
        '</div>' +
        '<div class="figtr-all-bar">' +
          '<div class="seg" role="group" aria-label="' + PR.t("筛选译图状态") + '">' +
            '<button type="button" data-filter="all" class="on">' + PR.t("全部") + '</button>' +
            '<button type="button" data-filter="has">' + PR.t("已有译图") + '</button>' +
            '<button type="button" data-filter="missing">' + PR.t("未添加") + '</button>' +
          '</div>' +
          '<span class="hint">' + PR.t("可将译图文件直接拖放到对应卡片上快速替换") + '</span>' +
        '</div>' +
        '<div class="figtr-list" data-figtr-list></div>' +
        '<p class="hint figtr-status" role="status" data-figtr-all-status></p>' +
      '</div>';

    document.body.appendChild(wrap);
    const summaryEl = wrap.querySelector("[data-figtr-summary]");
    const listEl = wrap.querySelector("[data-figtr-list]");
    const statusEl = wrap.querySelector("[data-figtr-all-status]");
    let filter = "all";
    let busy = false;

    function setStatus(text, isErr) {
      statusEl.textContent = text || "";
      statusEl.classList.toggle("err", !!isErr);
    }

    function render() {
      const blocks = figureBlocks();
      const total = blocks.length;
      const translatedCount = blocks.filter((b) => PR.hasTranslatedFigure(b)).length;
      const manualCount = blocks.filter((b) => b.translated_image?.manual === true && PR.hasTranslatedFigure(b)).length;
      summaryEl.textContent = PR.t("共 {total} 张图，已有译图 {done} 张（手动 {manual} 张）", {
        total, done: translatedCount, manual: manualCount,
      });

      const visible = blocks.filter((b) => {
        const has = PR.hasTranslatedFigure(b);
        if (filter === "has") return has;
        if (filter === "missing") return !has;
        return true;
      });

      if (!visible.length) {
        listEl.innerHTML = '<p class="figtr-empty">' + PR.t("当前筛选下没有图片") + '</p>';
        return;
      }

      listEl.innerHTML = visible.map((b) => {
        const idx = blocks.indexOf(b);
        const st = statusOf(b);
        const cap = figureCaption(b);
        const trSrc = b.translated_image?.src || "";
        return '<article class="figtr-card" data-fig-id="' + PR.esc(b.id) + '">' +
          '<div class="figtr-card-main">' +
            '<div class="figtr-thumbs">' +
              '<div class="figtr-thumb" title="' + PR.t("原始图片") + '">' +
                (b.src ? '<img src="' + PR.esc(PR.imageUrl(b.src)) + '" alt="' + PR.t("原图") + '" loading="lazy">' : '<span>' + PR.t("无原图") + '</span>') +
              '</div>' +
              '<div class="figtr-thumb" title="' + PR.t("翻译后图片") + '">' +
                (trSrc ? '<img src="' + PR.esc(PR.imageUrl(trSrc)) + '" alt="' + PR.t("译图") + '" loading="lazy">' : '<span>' + PR.t("未添加") + '</span>') +
              '</div>' +
            '</div>' +
            '<div class="figtr-card-info">' +
              '<div class="figtr-card-title">' +
                '<span>' + PR.esc(figureTitle(b, idx)) + '</span>' +
                '<span class="figtr-badge ' + st.kind + '">' + PR.esc(st.label) + '</span>' +
              '</div>' +
              (cap ? '<p class="figtr-card-cap">' + PR.esc(cap) + '</p>' : '') +
              (b.translated_image?.updated ? '<p class="figtr-card-hint">' + PR.t("更新于 {time}", { time: PR.shortTime(b.translated_image.updated) }) + '</p>' : '') +
            '</div>' +
          '</div>' +
          '<div class="figtr-card-acts">' +
            '<button type="button" class="btn sm line" data-card-act="edit">' + (trSrc ? PR.t("替换 / 查看") : PR.t("添加译图")) + '</button>' +
            (trSrc ? '<button type="button" class="btn sm danger" data-card-act="remove">' + PR.t("删除") + '</button>' : '') +
            '<button type="button" class="btn sm" data-card-act="jump">' + PR.t("定位") + '</button>' +
          '</div>' +
        '</article>';
      }).join("");
    }

    let untrap = () => {};
    const close = () => {
      if (busy) return;
      untrap();
      wrap.remove();
      focus?.focus();
    };
    untrap = trapFocus(wrap, close);

    wrap.addEventListener("dragover", (e) => {
      const card = e.target.closest(".figtr-card");
      if (!card || busy) return;
      e.preventDefault();
      card.classList.add("over");
    });
    wrap.addEventListener("dragleave", (e) => {
      const card = e.target.closest(".figtr-card");
      if (card && !card.contains(e.relatedTarget)) card.classList.remove("over");
    });
    wrap.addEventListener("drop", async (e) => {
      const card = e.target.closest(".figtr-card");
      if (!card || busy) return;
      e.preventDefault();
      card.classList.remove("over");
      const file = e.dataTransfer?.files?.[0];
      if (!file) return;
      const id = card.dataset.figId;
      busy = true;
      setStatus(PR.t("正在上传译图…"), false);
      try {
        const loaded = await readImageFile(file);
        await uploadImage(id, loaded.data);
        setStatus(PR.t("译图已保存"), false);
        render();
      } catch (err) {
        setStatus(err.message, true);
      } finally {
        busy = false;
      }
    });

    wrap.onclick = async (e) => {
      if (e.target === wrap) return close();
      if (e.target.closest('[data-figtr-all="close"]')) return close();
      const filterBtn = e.target.closest("[data-filter]");
      if (filterBtn) {
        filter = filterBtn.dataset.filter;
        wrap.querySelectorAll("[data-filter]").forEach((btn) => btn.classList.toggle("on", btn === filterBtn));
        render();
        return;
      }
      const actBtn = e.target.closest("[data-card-act]");
      if (!actBtn || busy) return;
      const card = actBtn.closest(".figtr-card");
      const id = card && card.dataset.figId;
      if (!id) return;
      const act = actBtn.dataset.cardAct;
      if (act === "jump") {
        close();
        PR.jumpTo("b-" + id);
        return;
      }
      if (act === "edit") {
        wrap.style.display = "none";
        PR.manageFigureImage(id, {
          fromOverview: true,
          onDone: (changed) => {
            wrap.style.display = "";
            if (changed) setStatus(PR.t("已更新译图列表"), false);
            render();
          },
        });
        return;
      }
      if (act === "remove") {
        busy = true;
        setStatus(PR.t("正在移除译图…"), false);
        try {
          await removeImage(id);
          setStatus(PR.t("译图已删除，已恢复显示原图"), false);
          render();
        } catch (err) {
          setStatus(err.message, true);
        } finally {
          busy = false;
        }
      }
    };

    render();
    wrap.querySelector('[data-figtr-all="close"]')?.focus();
  };
})(window.PR);
