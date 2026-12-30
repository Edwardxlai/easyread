/* Reuse extracted PDF characters: selectable text over the original page image. */
(function (PR) {
  "use strict";
  const cache = new Map(), roots = new Set(), states = new WeakMap();
  PR.pdfTextSelectionIn = function (parent) {
    const selection = getSelection(), layer = parent.querySelector(".pdf-text-layer");
    return !!(layer && selection && !selection.isCollapsed && selection.rangeCount &&
      selection.getRangeAt(0).intersectsNode(layer));
  };
  const canvas = document.createElement("canvas"), measure = canvas.getContext("2d");
  const resize = new ResizeObserver(entries => entries.forEach(({target}) => {
    const content = target.firstElementChild;
    if (content) content.style.transform = "scale(" + target.clientWidth / states.get(target).page.w + ")";
  }));
  function* positionedText(chars) {
    // A detached combining sign has no reliable caret of its own. Paint its
    // hit area with the base, keeping every character and the source cache.
    let last;
    for (const row of chars) {
      if (!Array.isArray(row) || row.length !== 5 || typeof row[0] !== "string" || !row.slice(1).every(Number.isFinite)) continue;
      if (last && /^\p{M}+$/u.test(row[0]) && /[\p{L}\p{M}]$/u.test(last[0])) {
        const h = Math.max(last[4]-last[2], row[4]-row[2]);
        const gap = Math.max(last[1]-row[3], row[1]-last[3], last[2]-row[4], row[2]-last[4]);
        if (h > 0 && gap < h) {
          last = [last[0]+row[0], Math.min(last[1],row[1]), Math.min(last[2],row[2]),
            Math.max(last[3],row[3]), Math.max(last[4],row[4])];
          continue;
        }
      }
      if (last) yield last;
      last = row;
    }
    if (last) yield last;
  }
  async function show(root) {
    const state = states.get(root), page = state.page;
    if (root.firstChild || state.loading) return;
    state.loading = true;
    try {
      let chars = PR.state.pdfChars?.[page.n] || cache.get(page.n);
      if (!chars) {
        if (PR.store.mode !== "server") return;
        const response = await fetch(PR.imageUrl("extract/page-" + String(page.n).padStart(3, "0") + ".chars.json") + "?selection=2");
        if (!response.ok) throw Error("No extracted text");
        chars = await response.json();
        if (!Array.isArray(chars) || chars.length > 100000) throw Error("Invalid PDF text");
        cache.set(page.n, chars);
        if (cache.size > 12) cache.delete(cache.keys().next().value);
      }
      if (!state.visible || !root.isConnected) return;
      const content = document.createElement("div");
      content.className = "pdf-text-content";
      content.style.cssText = "width:" + page.w + "px;height:" + page.h + "px;transform:scale(" + root.clientWidth / page.w + ")";
      const fragment = document.createDocumentFragment();
      let previous = null;
      for (const row of positionedText(chars)) {
        const [text, x0, y0, x1, y1] = row;
        if (/^[\s\u200c\u200d\u2060]+$/u.test(text)) {
          fragment.append(document.createTextNode(text));
          if (/[\r\n]/.test(text)) previous = null;
          continue;
        }
        // PDFium provides physical breaks. Infer a missing one only between
        // clearly separate lines. Arabic descenders and vowel signs can have
        // very different top coordinates even within a single printed word.
        if (previous && !/^\p{M}/u.test(text) && !/\p{M}$/u.test(previous[0])) {
          const gap = Math.max(y0, previous[2]) - Math.min(y1, previous[4]);
          if (gap > Math.max(y1 - y0, previous[4] - previous[2]) * .25) fragment.append(document.createTextNode("\n"));
        }
        const height = Math.max(1, (y1 - y0) * page.h), width = Math.max(0, (x1 - x0) * page.w);
        const span = document.createElement("span");
        span.textContent = text;
        // Positioned spans are separate bidi runs. A digit has no strong
        // direction of its own, but both Arabic and Western numbers advance
        // left-to-right. The caret must hit the correct half of each glyph.
        // A percent sign or closing bracket can be on either side of a
        // number. Inspect the physical edge for a citation such as (2026).
        if (/^\p{Nd}/u.test(text) || (previous && /\p{Nd}$/u.test(previous[0]) &&
            /^[.,:%‰٫٬٪)\]}]$/u.test(text) && x0 >= previous[1])) span.dir = "ltr";
        else if (/\p{L}/u.test(text)) span.dir = "auto";
        previous = row;
        measure.font = height + "px sans-serif";
        const natural = measure.measureText(text).width;
        span.style.cssText = "left:" + x0 * page.w + "px;top:" + y0 * page.h + "px;font-size:" + height + "px;line-height:1;height:" + height + "px;transform:scaleX(" + (natural && width ? width / natural : 1) + ")";
        fragment.append(span);
      }
      content.append(fragment);
      if (PR.setTextLanguage && PR.sourceLanguage) {
        PR.setTextLanguage(content, PR.sourceLanguage(PR.state.paper.meta, content.textContent), true);
      }
      root.replaceChildren(content);
      root.style.pointerEvents = chars.length ? "auto" : "none";
      if (!chars.length) root.parentElement.title = PR.t("这一页没有可选文字，可能是扫描页");
      PR.emit?.("pdf-text-ready", content);
    } catch (error) {
      root.style.pointerEvents = "none";
      if (root.parentElement) root.parentElement.title = PR.t("这一页的文字暂未提取，可先阅读原图");
    } finally { state.loading = false; }
  }
  const observer = new IntersectionObserver(entries => entries.forEach(({target, isIntersecting}) => {
    const state = states.get(target); state.visible = isIntersecting;
    if (isIntersecting) show(target);
    else {
      const selection = getSelection();
      if (!selection || selection.isCollapsed || !selection.rangeCount || !selection.getRangeAt(0).intersectsNode(target)) target.replaceChildren();
    }
  }), {rootMargin: "600px"});
  PR.attachPdfText = function (parent, image, number) {
    if (PR.store.mode !== "server" && !Array.isArray(PR.state.pdfChars?.[number])) return;
    if (parent.querySelector(".pdf-text-layer")) return;
    const raw = (PR.state.paper.meta.pages || []).find(p => p.n === number);
    if (!raw) return;
    const page = {n:number, w:Number(raw.w) || 612, h:Number(raw.h) || 792};
    let surface = parent;
    if (parent.classList.contains("orig-page")) {
      surface = document.createElement("div"); surface.className = "pdf-page-surface";
      image.replaceWith(surface); surface.append(image);
    }
    const root = document.createElement("div"); root.className = "pdf-text-layer";
    root.setAttribute("aria-label", PR.t("第 {page} 页文字，可选择和复制", {page:number}));
    states.set(root, {page, loading:false, visible:false});
    surface.append(root); roots.add(root); resize.observe(root); observer.observe(root);
  };
  function attachPages(pages) {
    pages.forEach(parent => PR.attachPdfText(parent, parent.querySelector("img"), Number(parent.id.slice(5))));
  }
  PR.on("paper-chunk", fragment => attachPages(fragment.querySelectorAll(".orig-page")));
  PR.on("rendered", () => {
    for (const root of roots) if (!root.isConnected) { observer.unobserve(root); resize.unobserve(root); roots.delete(root); }
    attachPages(PR.$$("#paper .orig-page"));
  });
  // Chromium can move both ends of the selection together when a drag
  // starts at a bidi boundary between separate, positioned glyphs. Recover
  // only an otherwise empty drag on one page. Leave natural selections,
  // clicks, multi-clicks, keyboard and touch selection alone.
  let drag = null;
  const glyph = e => e.target.closest?.(".pdf-text-content > span");
  document.addEventListener("mousedown", e => {
    const span = e.button === 0 && e.detail === 1 && !e.shiftKey && !e.defaultPrevented &&
      !e.sourceCapabilities?.firesTouchEvents && glyph(e);
    drag = span ? {span, x:e.clientX, y:e.clientY} : null;
  });
  document.addEventListener("mousemove", () => {
    if (!drag || drag.node) return;
    // Read the browser's initial caret before it processes the first move.
    const selection = getSelection();
    if (!selection?.isCollapsed || selection.anchorNode !== drag.span.firstChild) {
      drag = null;
      return;
    }
    drag.node = selection.anchorNode;
    drag.offset = selection.anchorOffset;
  }, true);
  document.addEventListener("mouseup", e => {
    const start = drag;
    drag = null;
    if (!start?.node?.isConnected || e.button !== 0 || e.defaultPrevented) return;
    const selection = getSelection(), end = glyph(e);
    if (!selection?.isCollapsed || !end || end === start.span || end.parentNode !== start.span.parentNode ||
        selection.focusNode !== end.firstChild || Math.hypot(e.clientX-start.x,e.clientY-start.y) < 4) return;
    selection.setBaseAndExtent(start.node, start.offset, selection.focusNode, selection.focusOffset);
  }, true);
  document.addEventListener("copy", event => {
    const selection = getSelection();
    if (!event.clipboardData || !selection || selection.isCollapsed || !selection.rangeCount) return;
    const range = selection.getRangeAt(0), node = range.startContainer;
    const layer = (node.nodeType === 1 ? node : node.parentElement).closest(".pdf-text-content");
    if (!layer) return;
    // Positioned character spans otherwise copy with a newline after every character.
    const raw = range.cloneContents().textContent.replace(/\r\n?/g, "\n");
    event.clipboardData.setData("text/plain", PR.pdfFind?.copyMatch?.(layer, range, raw) ?? raw);
    event.preventDefault();
  });
})(window.PR);
