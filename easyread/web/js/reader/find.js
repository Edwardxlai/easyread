/* Search rendered original and translated text without rewriting note/Math DOM. */
(function (PR) {
  "use strict";
  const panel = PR.el("section", { class: "reader-nav find-panel", hidden: true, "aria-label": PR.t("搜索") });
  panel.innerHTML = '<input class="input" type="search" dir="auto" aria-label="' + PR.t("搜索原文与译文") + '" placeholder="' + PR.t("搜索原文与译文") + '"><span class="find-count" role="status"></span><button class="btn" data-prev aria-label="' + PR.t("上一个结果") + '">↑</button><button class="btn" data-next aria-label="' + PR.t("下一个结果") + '">↓</button><button class="btn" data-close aria-label="' + PR.t("关闭") + '">×</button>';
  document.body.append(panel);
  const trigger = document.querySelector('#bar [data-act="find"]');
  panel.id = "readerFind";
  if (trigger) {
    trigger.innerHTML = PR.icon("search");
    trigger.setAttribute("aria-label", PR.t("搜索原文与译文"));
    trigger.onclick = () => panel.hidden ? open() : close();
  }
  const input = panel.querySelector("input"), count = panel.querySelector(".find-count");
  let hits = [], active = -1, returnFocus = null, query = "", epoch = 0, busy = false, nextStep = 0;
  // A book can contain both Serbian alphabets. Let the reader include
  // spelling variants even when a standard hit exists elsewhere in it.
  const broaden = PR.el("button", {class:"btn", type:"button", hidden:true,
    "aria-label":PR.t("近似匹配"), title:PR.t("近似匹配"), "aria-pressed":"false", text:"≈"});
  count.before(broaden);
  let approximate = false, manual = null;
  function paint(center = false) {
    const prefix = approximate && hits.length && !busy ? "≈ " : "";
    count.textContent = hits.length ? prefix + (active + 1) + " / " + hits.length : "0 / 0";
    if (busy) count.textContent = "…";
    if (prefix) {
      count.title = broaden.title;
      count.setAttribute("aria-label", count.title + " " + count.textContent.slice(2));
    } else {
      count.removeAttribute("title");
      count.removeAttribute("aria-label");
    }
    panel.querySelector("[data-prev]").disabled = panel.querySelector("[data-next]").disabled = !hits.length;
    PR.pdfFind?.paint(query, hits[active], center, approximate);
    for (const win of [window, PR.webContentWindow?.()].filter(Boolean)) {
      if (!win.CSS?.highlights || !win.Highlight) continue;
      const own = hit => hit.range?.startContainer.ownerDocument === win.document;
      const matches = new win.Highlight();
      for (const h of hits) if (own(h)) matches.add(h.range);
      win.CSS.highlights.set("reader-find", matches);
      win.CSS.highlights.set("reader-find-active", new win.Highlight(...(hits[active] && own(hits[active]) ? [hits[active].range] : [])));
    }
  }
  function search(step = 0, plain = manual === true) {
    const version = ++epoch;
    approximate = plain;
    busy = false;
    nextStep = step;
    hits = []; active = -1;
    query = input.value.trim() && PR.searchText(input.value.trim()).trim();
    broaden.hidden = !query || !PR.canTryPlainWord(query);
    broaden.setAttribute("aria-pressed", String(plain));
    if (plain) query = PR.plainWord(query);
    if (query) {
      // Each block is searched as one stream, so queries can span inline formatting.
      const groups = PR.webSearchGroups?.() || PR.$$("#paper > .blk, #paper > .paper-head").map(block => ({ block, roots: [block] }));
      for (const { block, roots, domId } of groups) {
        const streams = [];
        for (const root of roots) {
          const walker = (root.ownerDocument || document).createTreeWalker(root, NodeFilter.SHOW_TEXT, {
            acceptNode: n => n.parentElement.closest("button, .katex-mathml, .stale-tag, .inline-notes, script, style") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
          });
          for (let node; (node = walker.nextNode());) {
            // Keep inline emphasis searchable across nodes. Never join the end
            // of a translation to the beginning of its original or a new item.
            const owner = domId ? block : node.parentElement.closest(".zh, .en, th, td, li") || block;
            if (streams.at(-1)?.owner !== owner) streams.push({ owner, nodes: [], text: "" });
            const stream = streams.at(-1);
            stream.nodes.push({ node, start: stream.text.length });
            stream.text += node.data;
          }
        }
        for (const { owner, nodes, text } of streams) {
          if (plain && !PR.allowPlainWord(query, text, owner?.lang)) continue;
          const projection = PR.searchProjection(text, plain), lower = projection.value;
          for (let pos = lower.indexOf(query); pos >= 0; pos = lower.indexOf(query, pos + query.length)) {
            const begin = projection.start(pos), end = projection.end(pos + query.length);
            const first = nodes.find(n => n.start + n.node.length > begin);
            const last = nodes.find(n => n.start + n.node.length >= end);
            if (!first || !last) continue;
            const range = (first.node.ownerDocument || document).createRange();
            range.setStart(first.node, begin - first.start);
            range.setEnd(last.node, end - last.start);
            hits.push({ range, block, domId });
          }
        }
      }
      const pages = PR.$$("#paper .orig-page");
      if (pages.length && PR.pdfFind) {
        busy = true;
        paint();
        const stale = () => version !== epoch || panel.hidden;
        PR.pdfFind.search(pages, query, stale, plain).then(found => {
          if (stale()) return;
          busy = false;
          if (!plain && !hits.length && !found.length && !broaden.hidden && manual === null) return search(nextStep, true);
          if (hits.length && found.length) {
            const order = new Map(PR.$$("#paper > .blk, #paper > .paper-head, #paper .orig-page").map((el,i) => [el,i]));
            hits = hits.concat(found).sort((a,b) => order.get(a.block) - order.get(b.block));
          } else if (found.length) hits = found;
          if (nextStep && hits.length) move(nextStep);
          else paint();
        });
        return;
      }
      if (!plain && !hits.length && !broaden.hidden && manual === null) return search(step, true);
    }
    if (step && hits.length) move(step);
    else paint();
  }
  function move(step) {
    if (busy) { nextStep = step; return; }
    if (!hits.length) return;
    active = active < 0 ? (step < 0 ? hits.length - 1 : 0) : (active + step + hits.length) % hits.length;
    let hit = hits[active];
    if (!hit.pdf && !hit.range.getClientRects().length && PR.readingView() !== "both") {
      const index = active;
      PR.setView("both");
      if (PR.webSearchGroups?.()) {
        search(); active = Math.min(index, hits.length - 1); hit = hits[active];
        if (!hit) return;
      }
    }
    PR.$$("#paper .flash").forEach((el) => el.classList.remove("flash"));
    PR.jumpTo(hit.domId || hit.block.id, { noFlash: true, instant: true, range: hit.range });
    paint(true);
  }
  function close() {
    ++epoch;
    manual = null;
    busy = false;
    hits = [];
    active = -1;
    PR.pdfFind?.paint("", null);
    panel.hidden = true;
    trigger?.setAttribute("aria-expanded", "false");
    for (const win of [window, PR.webContentWindow?.()].filter(Boolean)) {
      if (win.CSS?.highlights) { win.CSS.highlights.delete("reader-find"); win.CSS.highlights.delete("reader-find-active"); }
    }
    if (returnFocus?.isConnected) returnFocus.focus({preventScroll:true});
    else input.blur();
  }
  function open() {
    PR.finishPaperChunks?.();
    updateLabels();
    if (panel.hidden) returnFocus = document.activeElement;
    document.querySelector("#settings")?.classList.remove("open");
    trigger?.setAttribute("aria-expanded", "true");
    panel.hidden = false; search(); input.focus(); input.select();
  }
  document.querySelector("#bar")?.addEventListener("click", e => {
    if (!panel.hidden && !trigger?.contains(e.target)) close();
  });
  function changed() { manual = null; search(1); }
  input.oninput = e => { if (!e.isComposing) changed(); };
  input.oncompositionend = changed;
  broaden.onclick = () => {
    manual = !approximate;
    search(1);
    input.focus();
  };
  panel.querySelector("[data-prev]").onclick = () => move(-1);
  panel.querySelector("[data-next]").onclick = () => move(1);
  panel.querySelector("[data-close]").onclick = close;
  document.addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (!e.altKey && (e.ctrlKey || e.metaKey) && (PR.layoutKey?.(e) || e.key.toLowerCase()) === "f" && !document.querySelector(".dialog-backdrop.open")) { e.preventDefault(); open(); }
    else if (!panel.hidden && (e.key === "Escape" || (e.key === "Enter" && e.target === input))) {
      e.preventDefault(); e.stopImmediatePropagation();
      if (e.key === "Escape") close(); else move(e.shiftKey ? -1 : 1);
    }
  }, true);
  // Icon-only controls have no space for a second line. Present the
  // system-language guide term to the screen reader and in the tooltip.
  function updateLabels() {
    const guide = PR.controlGuide?.();
    const labels = guide?.labels;
    const original = document.body.classList.contains("en-only");
    const label = original ? labels?.search[0] || PR.t("搜索") : labels?.search[1] || PR.t("搜索原文与译文");
    panel.setAttribute("aria-label", labels?.search[0] || PR.t("搜索"));
    if (guide) panel.lang = guide.lang;
    else panel.removeAttribute("lang");
    input.placeholder = label;
    input.setAttribute("aria-label", label);
    if (trigger) {
      if (guide) trigger.lang = guide.lang;
      else trigger.removeAttribute("lang");
    }
    for (const [button, text] of [
      [trigger,label], [broaden,labels?.search[4] || PR.t("近似匹配")],
      [panel.querySelector("[data-prev]"),labels?.search[2] || PR.t("上一个结果")],
      [panel.querySelector("[data-next]"),labels?.search[3] || PR.t("下一个结果")],
      [panel.querySelector("[data-close]"),labels?.source[8] || PR.t("关闭")],
    ]) {
      if (!button) continue;
      button.title = text;
      button.setAttribute("aria-label", text);
    }
  }
  PR.on("rendered", () => {
    updateLabels();
    if (!panel.hidden) search();
  });
  PR.on("block-rendered", () => { if (!panel.hidden) search(); });
})(window.PR);
