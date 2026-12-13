/* Manual translated figures: drop, paste or upload an image onto a figure.
   No separate panel: the figure itself is the target, in the paper and in the dock. */
(function (PR) {
  "use strict";
  const MAX_BYTES = 20 * 1024 * 1024;
  const TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp"];
  const EXT = { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp", gif: "image/gif", bmp: "image/bmp" };
  const MEDIA = "application/x-easyread-media";
  const busy = new Set();
  let input = null, inputTarget = null, hoverId = null, overHost = null, internalDrag = false;

  const enabled = () => PR.store.mode === "server";
  const isFigure = (id) => PR.blockById[id]?.type === "figure";
  const jobBusy = () => ["queued", "running"].includes((PR.state.job || {}).state);
  const hostsOf = (id) => [document.getElementById("b-" + id),
    ...document.querySelectorAll('#readerDock .media-preview[data-media-block="' + CSS.escape(id) + '"]')].filter(Boolean);

  // A figure in the paper, or a figure preview in the dock (gallery or pinned tab).
  function figureAt(target) {
    const el = target?.closest?.('#paper .blk-figure[data-id], #readerDock .media-preview[data-media-block]');
    const id = el && (el.dataset.id || el.dataset.mediaBlock);
    return id && isFigure(id) ? { el, id } : null;
  }

  function toDataUrl(blob) {
    return new Promise((resolve, reject) => {
      const ext = (blob.name || "").split(".").pop().toLowerCase();
      const type = TYPES.includes(blob.type) ? blob.type : EXT[ext];
      if (!type) return reject(new Error(PR.t("仅支持 PNG、JPEG、WebP、GIF 或 BMP 图片")));
      if (blob.size > MAX_BYTES) return reject(new Error(PR.t("图片过大，单张最多 20 MB")));
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).replace(/^data:[^;,]*;/, "data:" + type + ";"));
      reader.onerror = () => reject(new Error(PR.t("图片读取失败")));
      reader.readAsDataURL(blob);
    });
  }

  async function save(id, blob) {
    if (!enabled() || !blob || busy.has(id)) return;
    if (jobBusy()) return PR.toast(PR.t("请等当前任务完成后再修改译图"));
    busy.add(id);
    hostsOf(id).forEach((el) => el.classList.add("figtr-busy"));
    try {
      const data = await toDataUrl(blob);
      const res = await PR.api("/api/p/" + PR.pid + "/figure-translated-image", { method: "POST", body: { id, data } });
      const src = res?.block?.translated_image?.src;
      if (src) PR.clearFailedFigureImage?.(PR.imageUrl(src));
      await PR.poll();
      PR.toast(PR.t("译图已保存"));
    } catch (error) {
      PR.toast(PR.esc(error.message));
    } finally {
      busy.delete(id);
      hostsOf(id).forEach((el) => el.classList.remove("figtr-busy"));
    }
  }

  async function remove(id) {
    if (busy.has(id)) return;
    if (jobBusy()) return PR.toast(PR.t("请等当前任务完成后再修改译图"));
    const ok = await PR.confirm({ title: PR.t("删除这张译图？"), body: PR.t("删除后恢复显示原图。"), ok: PR.t("删除"), danger: true });
    if (!ok) return;
    busy.add(id);
    try {
      await PR.api("/api/p/" + PR.pid + "/figure-translated-image", { method: "POST", body: { id, remove: true } });
      await PR.poll();
      PR.toast(PR.t("译图已删除"));
    } catch (error) {
      PR.toast(PR.esc(error.message));
    } finally {
      busy.delete(id);
    }
  }

  function upload(id) {
    if (!input) {
      input = PR.el("input", { type: "file", accept: TYPES.join(","), hidden: true });
      input.addEventListener("change", () => {
        const file = input.files?.[0], target = inputTarget;
        input.value = ""; inputTarget = null;
        if (file && target) save(target, file);
      });
      document.body.appendChild(input);
    }
    inputTarget = id;
    input.click();
  }

  async function pasteFromClipboard(id) {
    try {
      for (const item of await navigator.clipboard.read()) {
        const type = item.types.find((t) => t.startsWith("image/"));
        if (type) return save(id, await item.getType(type));
      }
      PR.toast(PR.t("剪贴板里没有图片"));
    } catch {
      PR.toast(PR.t("无法读取剪贴板，可改用上传或拖入图片"));
    }
  }

  /* One label and one short menu, shared by the paper menu, the dock menu and the dock button. */
  const hasTranslated = (b) => !!(PR.hasTranslatedFigure?.(b) || b?.translated_image?.manual === true);
  PR.figureImageLabel = (b) => (hasTranslated(b) ? PR.t("更换译图") : PR.t("添加译图"));
  PR.figureImageItems = function (b) {
    if (!enabled() || b?.type !== "figure") return [];
    return [
      { label: PR.t("上传图片…"), icon: "upload", fn: () => upload(b.id) },
      { label: PR.t("粘贴剪贴板图片"), icon: "copy", fn: () => pasteFromClipboard(b.id) },
      ...(hasTranslated(b) ? ["-", { label: PR.t("删除译图"), icon: "trash", danger: true, fn: () => remove(b.id) }] : []),
    ];
  };

  // Dock figure footer: one button next to “定位正文 / PDF”.
  PR.addFigureImageButton = function (b, node) {
    const footer = enabled() && b?.type === "figure" && node.querySelector(".media-footer");
    if (!footer) return;
    const button = PR.el("button", { type: "button", class: "btn sm", "aria-haspopup": "menu", text: PR.figureImageLabel(b) });
    button.addEventListener("click", (e) => { e.stopPropagation(); PR.menu(button, PR.figureImageItems(PR.blockById[b.id] || b)); });
    footer.appendChild(button);
  };

  /* ---------- Drag an image file onto a figure ---------- */
  function setOver(host) {
    if (overHost?.el === host?.el) return;
    if (overHost) { overHost.el.classList.remove("figtr-over"); overHost.el.querySelector(":scope > .figtr-hint")?.remove(); }
    overHost = host;
    if (host) {
      host.el.classList.add("figtr-over");
      host.el.appendChild(PR.el("div", { class: "figtr-hint", text: PR.t("松开以设为译图") }));
    }
  }
  const externalFiles = (e) => enabled() && !internalDrag && Array.from(e.dataTransfer?.types || []).includes("Files") &&
    !Array.from(e.dataTransfer.types).includes(MEDIA);

  document.addEventListener("dragstart", () => { internalDrag = true; }, true);
  document.addEventListener("dragend", () => { internalDrag = false; setOver(null); }, true);
  document.addEventListener("dragover", (e) => {
    if (!externalFiles(e)) return;
    const host = figureAt(e.target);
    setOver(host);
    if (!host) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
  });
  document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) setOver(null); });
  document.addEventListener("drop", (e) => {
    setOver(null);
    if (!externalFiles(e)) return;
    const host = figureAt(e.target);
    if (!host) return;
    e.preventDefault();
    e.stopPropagation();
    const file = Array.from(e.dataTransfer.files || []).find((f) => f.type.startsWith("image/") || EXT[(f.name || "").split(".").pop().toLowerCase()]);
    if (file) save(host.id, file);
    else PR.toast(PR.t("没有读取到图片文件，可先保存到本地再拖入"));
  }, true);

  /* ---------- Hover a figure (or select it) and press Ctrl+V / Cmd+V ---------- */
  document.addEventListener("pointerover", (e) => { hoverId = figureAt(e.target)?.id || null; }, { passive: true });
  document.addEventListener("pointerleave", () => { hoverId = null; });
  window.addEventListener("blur", () => { hoverId = null; });
  document.addEventListener("paste", (e) => {
    if (!enabled() || document.querySelector("dialog[open]")) return;
    if (document.activeElement?.closest?.('input, textarea, select, [contenteditable="true"], .ProseMirror')) return;
    const current = PR.currentBlock?.();
    const id = hoverId || (isFigure(current) ? current : null);
    if (!id) return;
    const file = Array.from(e.clipboardData?.items || []).find((i) => i.kind === "file" && i.type.startsWith("image/"))?.getAsFile();
    if (!file) return;
    e.preventDefault();
    save(id, file);
  });
})(window.PR);
