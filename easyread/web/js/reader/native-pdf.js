/* Native pages are transient reader anchors. Never persist them as translated blocks. */
(function (PR) {
  "use strict";
  const S = PR.state, base = "/web/vendor/pdfjs/";
  let pdfjs, pdf, ratio, failed = false;
  const active = () => PR.store.mode === "server" && !!S.paper?.meta?.native_pdf && !S.paper.blocks?.length;

  PR.nativePdfActive = active;
  PR.loadNativePdf = async function () {
    if (!active()) return;
    PR.$("#paper").textContent = PR.t("正在打开 PDF…");
    try {
      pdfjs = await import(base + "pdf.min.mjs");
      pdfjs.GlobalWorkerOptions.workerSrc = base + "pdf.worker.min.mjs";
      pdf = await pdfjs.getDocument({
        url: PR.imageUrl("source.pdf"), cMapUrl: base + "cmaps/", cMapPacked: true,
        standardFontDataUrl: base + "standard_fonts/", wasmUrl: base + "wasm/",
      }).promise;
      const view = (await pdf.getPage(1)).getViewport({scale:1});
      ratio = view.width / view.height;
    } catch {
      failed = true;
    } finally {
      PR.$("#paper").replaceChildren();
    }
  };

  PR.nativePdfHtml = function () {
    if (!active()) return "";
    if (failed) return '<div class="pending">' + PR.t("无法打开 PDF，请检查文件是否损坏或加密。") +
      ' <a href="' + PR.esc(PR.imageUrl("source.pdf")) + '" download>' + PR.t("下载原文") + '</a></div>';
    if (!pdf) return "";
    const crop = PR.feature("chat") ? '<button class="btn sm line" data-pdf-crop aria-pressed="false">' +
      PR.t("框选问 AI") + '</button>' : "";
    let html = '<p class="hint">' + PR.t("原生 PDF · 划词可提问或做笔记。提问会附上本页及前后各一页的文字。") + '</p>';
    for (let n = 1; n <= pdf.numPages; n++) {
      const id = "pdf-" + n, title = PR.t("原文第 {n} 页", {n});
      const block = {id, page:n, type:"pdf", level:1, zh:title};
      PR.blockById[id] = block;
      PR.headings.push(block);
      PR.order[id] = n;
      html += '<section class="blk native-pdf" id="b-' + id + '" data-id="' + id + '">' +
        '<div class="pdf-caption"><span>' + title + '</span>' + crop + '</div>' +
        '<div class="native-sheet" style="aspect-ratio:' + ratio + '"></div></section>';
    }
    return html;
  };

  const visible = new Map();
  function fit(sheet) {
    const layer = sheet.querySelector(".native-text");
    if (layer) layer.style.setProperty("--total-scale-factor", sheet.clientWidth / Number(layer.dataset.width));
  }
  const resize = new ResizeObserver(entries => entries.forEach(({target}) => fit(target)));

  async function paint(sheet) {
    const id = sheet.parentElement.dataset.id, state = {};
    visible.set(sheet, state);
    const current = () => visible.get(sheet) === state && sheet.isConnected;
    try {
      const page = await pdf.getPage(Number(id.slice(4)));
      if (!current()) return;
      state.page = page;
      const viewport = page.getViewport({scale:1});
      const {width, height} = viewport;
      sheet.style.aspectRatio = width / height;
      // Preserve enough detail for a formula crop without unbounded canvas sizes.
      const scale = Math.min(1800 / width, 4096 / height, Math.sqrt(5000000 / (width * height)));
      const canvas = document.createElement("canvas");
      canvas.width = Math.ceil(width * scale);
      canvas.height = Math.ceil(height * scale);
      state.render = page.render({canvas, viewport:page.getViewport({scale})});
      await state.render.promise;
      if (!current()) return;
      sheet.replaceChildren(canvas);
      const layer = document.createElement("div");
      layer.className = "zh en-main native-text";
      layer.dataset.key = id;
      layer.dataset.width = width;
      sheet.append(layer);
      fit(sheet);
      resize.observe(sheet);
      state.text = new pdfjs.TextLayer({container:layer, viewport, textContentSource:page.streamTextContent()});
      await state.text.render();
      if (!current()) return;
      // Keep line breaks in the offsets used by the shared quote/highlight code.
      layer.querySelectorAll("br").forEach(br => br.replaceWith("\n"));
      PR.applyMarks(id);
      PR.layoutMargin();
    } catch {
      if (current() && !sheet.querySelector("canvas")) sheet.textContent = PR.t("本页显示失败，请重新打开 PDF。");
    }
  }
  function release(sheet) {
    const state = visible.get(sheet);
    if (!state) return;
    if (armed?.sheet === sheet) disarm();
    visible.delete(sheet);
    resize.unobserve(sheet);
    state.render?.cancel();
    state.text?.cancel();
    state.page?.cleanup();
    sheet.replaceChildren();
  }
  const observer = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (isIntersecting && !visible.has(target)) paint(target);
      if (!isIntersecting) release(target);
    }
  }, {rootMargin:"700px"});
  PR.on("rendered", () => {
    if (!pdf) return;
    observer.disconnect();
    for (const sheet of visible.keys()) if (!sheet.isConnected) release(sheet);
    if (active()) PR.$$("#paper .native-sheet").forEach(sheet => observer.observe(sheet));
    else { pdf.destroy(); pdf = null; }
  });

  // A crop goes through the same attachment checks as a pasted screenshot.
  let armed = null;
  function disarm() {
    if (!armed) return;
    armed.button.setAttribute("aria-pressed", "false");
    armed.button.textContent = PR.t("框选问 AI");
    armed.sheet.classList.remove("cropping");
    armed.box?.remove();
    armed = null;
  }
  document.addEventListener("keydown", e => {
    if (armed && e.key === "Escape") { e.preventDefault(); disarm(); }
  });
  document.addEventListener("click", e => {
    const button = e.target.closest("[data-pdf-crop]");
    if (!button) return;
    PR.hideBlockbar();
    const cancel = armed?.button === button;
    disarm();
    if (cancel) return;
    const sheet = button.closest(".native-pdf").querySelector(".native-sheet");
    if (!sheet.querySelector("canvas")) return PR.toast(PR.t("正在打开 PDF…"));
    armed = {button, sheet};
    button.setAttribute("aria-pressed", "true");
    button.textContent = PR.t("取消框选");
    sheet.classList.add("cropping");
    getSelection().removeAllRanges();
  }, true);
  function point(e) {
    const r = armed.sheet.getBoundingClientRect();
    return [Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)),
      Math.max(0, Math.min(1, (e.clientY - r.top) / r.height))];
  }
  document.addEventListener("pointerdown", e => {
    if (!armed || armed.box || e.button !== 0 || !armed.sheet.contains(e.target)) return;
    e.preventDefault();
    const box = document.createElement("div");
    box.className = "pdf-crop-box";
    armed.sheet.append(box);
    armed.sheet.setPointerCapture(e.pointerId);
    Object.assign(armed, {box, start:point(e), pointer:e.pointerId});
  });
  function bounds(e) {
    const [x, y] = point(e), [x0, y0] = armed.start;
    return [Math.min(x, x0), Math.min(y, y0), Math.abs(x - x0), Math.abs(y - y0)];
  }
  document.addEventListener("pointermove", e => {
    if (armed?.pointer !== e.pointerId) return;
    const [x, y, w, h] = bounds(e);
    Object.assign(armed.box.style, {left:x*100+"%", top:y*100+"%", width:w*100+"%", height:h*100+"%"});
  });
  document.addEventListener("pointercancel", e => { if (armed?.pointer === e.pointerId) disarm(); });
  document.addEventListener("pointerup", e => {
    if (armed?.pointer !== e.pointerId) return;
    const [x, y, w, h] = bounds(e);
    const {sheet} = armed, canvas = sheet.querySelector("canvas"), anchor = sheet.parentElement.dataset.id;
    disarm();
    if (!canvas || w * sheet.clientWidth < 5 || h * sheet.clientHeight < 5) return;
    // The synthetic click following pointerup should not open the paragraph menu.
    const stop = event => event.stopPropagation();
    sheet.addEventListener("click", stop, {once:true});
    setTimeout(() => sheet.removeEventListener("click", stop), 0);
    const crop = document.createElement("canvas");
    crop.width = Math.round(w * canvas.width);
    crop.height = Math.round(h * canvas.height);
    crop.getContext("2d").drawImage(canvas, x * canvas.width, y * canvas.height, crop.width, crop.height,
      0, 0, crop.width, crop.height);
    crop.toBlob(image => {
      if (image) PR.chatAsk({anchor, image});
      else PR.toast(PR.t("图片读取失败"));
    }, "image/png");
  });
})(window.PR);
