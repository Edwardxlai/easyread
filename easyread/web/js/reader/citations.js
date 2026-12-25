/* Local citation tree and bibliography-to-passage links. The tree is derived
   from the current library, and never claims to be a complete citation index. */
(function (PR) {
  "use strict";
  const cache = new Map();
  let passages = new Map();
  let generation = 0, bibliographyObserver;
  function invalidate() { cache.clear(); generation++; }
  const E = PR.esc;
  function graph(id) {
    if (!cache.has(id)) {
      const request = PR.api("/api/p/" + encodeURIComponent(id) + "/citations");
      cache.set(id, request);
      request.catch(() => { if (cache.get(id) === request) cache.delete(id); });
    }
    return cache.get(id);
  }
  const readUrl = (id) => "/read/" + encodeURIComponent(id);
  function node(id, title, path, suffix) {
    const loop = path.includes("|" + id + "|");
    const link = '<a data-cite-paper href="' + readUrl(id) + (suffix || "") + '">' + E(title) + '</a>';
    if (loop) return '<div class="cite-tree-leaf">' + link + ' <span class="hint">' + PR.t("已在上层") + '</span></div>';
    return '<details class="cite-tree-node" data-cite-node="' + E(id) + '" data-path="' + E(path + id + "|") + '"><summary>' + link + '</summary><div class="cite-tree-children"></div></details>';
  }
  const importButton = (paper, ref) => '<button class="linkish" data-cite-import="' + E(paper) + '" data-cite-ref="' + E(ref) + '">' + PR.t("加入文献库") + '</button>';
  function groups(data, path) {
    const refs = data.references.map(r => {
      const label = PR.refLabel(r.cite_key || r.id);
      const prefix = label ? E(label) + ' ' : '';
      return r.target ? '<div class="cite-tree-entry">' + prefix + node(r.target, r.title, path, '') + '</div>'
        : '<div class="cite-tree-entry cite-unmatched">' + prefix + E(r.text) + '<div>' + importButton(data.paper.id, r.id) + '</div></div>';
    }).join('');
    const citing = data.cited_by.map(r => node(r.id, r.title, path, '#ref-' + encodeURIComponent(r.ref_id))).join('');
    return (data.incomplete ? '<p class="hint">' + PR.t("部分论文数据无法读取，引用关系可能不完整。") + '</p>' : '') +
      '<details class="cite-tree-group" open><summary>' + PR.t("本文引用的文献（{n}）", {n: data.references.length}) + '</summary>' +
      (refs || '<p class="hint">' + PR.t("没有已整理的参考文献。") + '</p>') + '</details>' +
      '<details class="cite-tree-group" open><summary>' + PR.t("库中引用本文的论文（{n}）", {n: data.cited_by.length}) + '</summary>' +
      (citing || '<p class="hint">' + PR.t("没有发现匹配的库内论文。") + '</p>') + '</details>';
  }
  async function fill(details) {
    const container = details.querySelector(':scope > .cite-tree-children');
    if (!container || container.dataset.loaded) return;
    container.textContent = PR.t("加载中…");
    try {
      const d = await graph(details.dataset.citeNode);
      container.innerHTML = groups(d, details.dataset.path);
      container.dataset.loaded = '1';
    } catch (_) {
      container.textContent = PR.t("加载引用关系失败，收起后重新展开可重试。");
    }
  }
  PR.citationsDrawer = function (box, reopened) {
    if (reopened) invalidate(); // Account for edits or imports made in another tab.
    if (box.citationGeneration === generation && box.querySelector('.cite-tree-root')) return;
    box.citationGeneration = generation;
    box.innerHTML = '<p class="hint">' + PR.t("展开论文可查看它引用的文献，以及库中引用它的论文。") + '</p>' +
      '<div class="cite-tree-root"><p class="hint">' + PR.t("加载中…") + '</p></div>';
    if (!box.citationToggleBound) {
      box.addEventListener('toggle', e => { if (e.target.matches('details[data-cite-node]') && e.target.open) fill(e.target); }, true);
      box.citationToggleBound = true;
    }
    const version = generation;
    graph(PR.pid).then(data => {
      if (version !== generation) return;
      decorate(data);
      if (!box.isConnected || !box.classList.contains('citations')) return;
      box.querySelector('.cite-tree-root').innerHTML = groups(data, '|' + PR.pid + '|');
    }).catch(() => {
      if (box.isConnected && box.querySelector('.cite-tree-root')) box.querySelector('.cite-tree-root').textContent = PR.t("加载引用关系失败，请重新打开引用面板。");
    });
  };
  // Decorate entries without replacing the rendered bibliography or reader's edits.
  function decorate(data) {
    const refs = new Map((data?.references || []).map(r => [r.id, r]));
    const locations = new Map();
    for (const a of PR.$$('#paper a.cite')) {
      const block = a.closest('#paper .blk');
      if (!block || block.classList.contains('blk-references')) continue;
      const byBlock = locations.get(a.dataset.ref) || new Map();
      byBlock.set(block.dataset.id, block);
      locations.set(a.dataset.ref, byBlock);
    }
    passages = locations;
    for (const r of PR.state.paper.references || []) {
      const id = String(r.id), row = document.getElementById('ref-' + id);
      if (!row) continue;
      row.querySelector('.ref-tools')?.remove();
      const container = row.lastElementChild, info = refs.get(id), found = locations.get(id);
      let html = '';
      if (info?.target) html += '<a data-cite-paper href="' + readUrl(info.target) + '">' + PR.t("打开库中论文") + '</a>';
      else if (info && PR.store.mode === 'server') html += importButton(PR.pid, id);
      // The printed number doubles as the route back to the citing passages.
      const number = row.querySelector(':scope > .n');
      if (found?.size) {
        const label = PR.t("正文引用位置（{n}）", {n: found.size});
        const button = '<button class="ref-back" type="button" data-cite-locations="' + E(id) +
          '" aria-label="' + E(label) + '" title="' + E(label) + '">' +
          (number ? E(PR.refLabel(String(r.cite_key || r.id))) : '↩') + '</button>';
        if (number) number.innerHTML = button;
        else html += button;
      } else if (number) number.textContent = PR.refLabel(String(r.cite_key || r.id));
      if (html) { const tools = document.createElement('div'); tools.className = 'ref-tools'; tools.innerHTML = html; container.appendChild(tools); }
    }
  }
  function refresh() {
    bibliographyObserver?.disconnect();
    if (!PR.state.paper.references?.length) return;
    decorate(null);
    if (PR.store.mode !== 'server') return;
    const version = generation;
    const load = () => graph(PR.pid).then(data => { if (version === generation) decorate(data); }).catch(() => {});
    if (!window.IntersectionObserver || (cache.has(PR.pid) && !PR.$('#paper [data-paper-chunk]'))) { load(); return; }
    const refs = document.querySelector('#paper .blk-references');
    if (!refs) return;
    bibliographyObserver = new IntersectionObserver((entries, observer) => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      observer.disconnect();
      // Reverse citation links search all passages once the bibliography is in view.
      PR.finishPaperChunks?.();
      if (version === generation) load();
    });
    bibliographyObserver.observe(refs);
  }
  PR.refreshCitations = function () { invalidate(); refresh(); if (document.body.classList.contains('drawer-open')) PR.renderDrawer(); };
  PR.on('rendered', refresh);
  PR.on('paper-chunk', fragment => {
    if (fragment.querySelector('.blk-references')) queueMicrotask(refresh);
  });
  PR.on('block-rendered', refresh);
  PR.on('remote', changed => { if (changed.includes('paper')) invalidate(); });
  document.addEventListener('click', e => {
    const add = e.target.closest('[data-cite-import]');
    if (add) { e.preventDefault(); PR.importCitation(add.dataset.citeImport, add.dataset.citeRef); return; }
    const paper = e.target.closest('[data-cite-paper]');
    if (paper && !e.defaultPrevented && e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
      e.preventDefault(); PR.citationNav.go(paper.href); return;
    }
    const back = e.target.closest('[data-cite-locations]');
    if (!back) return;
    const found = passages.get(back.dataset.citeLocations);
    if (!found?.size) return;
    const items = [...found].map(([id, block]) => {
      const page = PR.blockById[id]?.page;
      return {label:(page ? PR.t("第 {page} 页", {page}) + ' · ' : '') +
        block.textContent.trim().replace(/\s+/g, ' ').slice(0, 95), fn:() => PR.jumpTo('b-' + id)};
    });
    if (items.length === 1) items[0].fn();
    else PR.menu(back, items);
  });
})(window.PR);
