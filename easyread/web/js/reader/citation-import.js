/* Import straight from the reference. Ask for a URL or PDF only on failure. */
(function (PR) {
  'use strict';
  let dialog, current, importing = false, latestRequest = 0;
  const $ = selector => dialog.querySelector(selector);
  const openPaper = id => PR.citationNav.go('/read/' + encodeURIComponent(id));

  function retryDialog(job, message, ref) {
    if (!dialog) {
      dialog = document.createElement('div');
      dialog.className = 'dialog-backdrop';
      document.body.appendChild(dialog);
      dialog.addEventListener('click', e => {
        if (e.target === dialog || e.target.closest('[data-ci-close]')) dialog.classList.remove('open');
        if (e.target.closest('[data-ci-file]')) $('[data-ci-pdf]').click();
      });
      dialog.addEventListener('submit', e => {
        e.preventDefault();
        start(current, $('[data-ci-ref]').value.trim());
      });
      dialog.addEventListener('change', e => {
        if (e.target.matches('[data-ci-pdf]') && e.target.files[0]) start(current, '', e.target.files[0]);
      });
      dialog.addEventListener('keydown', e => {
        if (e.key === 'Escape') dialog.classList.remove('open');
      });
    }
    dialog.innerHTML = '<form class="dialog citation-import" role="dialog" aria-modal="true" aria-labelledby="citationImportTitle">' +
      '<h2 id="citationImportTitle">' + PR.t('加入文献库') + '</h2>' +
      '<p class="hint" role="status" data-ci-status></p>' +
      '<label class="field"><span>' + PR.t('论文链接、DOI 或 arXiv 编号') +
      '</span><input class="input" data-ci-ref required></label>' +
      '<input type="file" accept="application/pdf,.pdf" data-ci-pdf hidden>' +
      '<div class="actions"><button type="button" class="btn" data-ci-close>' + PR.t('关闭') +
      '</button><button type="button" class="btn line" data-ci-file>' + PR.t('选择 PDF') +
      '</button><button class="btn accent" data-ci-add>' + PR.t('加入文献库') + '</button></div></form>';
    current = job;
    const search = document.createElement('a');
    search.href = 'https://scholar.google.com/scholar?q=' + encodeURIComponent(job.entry.text.slice(0, 300));
    search.target = '_blank';
    search.rel = 'noopener noreferrer';
    search.textContent = PR.t('搜索论文');
    $('[data-ci-status]').after(search);
    $('[data-ci-status]').textContent = message;
    $('[data-ci-ref]').value = ref;
    dialog.classList.add('open');
    $('[data-ci-ref]').focus();
  }

  async function start(job, ref, file) {
    if (importing) return;
    importing = true;
    const base = '/api/p/' + encodeURIComponent(job.paper) + '/';
    const {id: ref_id, fingerprint, text} = job.entry;
    const progress = file ? PR.t('正在加入 PDF…') : PR.t('正在查找并下载 PDF…');
    if (dialog?.classList.contains('open')) {
      $('[data-ci-status]').textContent = progress;
      $('[data-ci-add]').disabled = true;
      $('[data-ci-file]').disabled = true;
    } else PR.toast(progress);
    try {
      const imported = file
        ? await PR.api(base + 'citation-import-pdf?name=' + encodeURIComponent(file.name) +
            '&ref_id=' + encodeURIComponent(ref_id) + '&fingerprint=' + encodeURIComponent(fingerprint), {method:'POST', body:file})
        : await PR.api(base + 'citation-import', {method:'POST', body: ref
            ? {ref_id, fingerprint, ref} : {ref_id, fingerprint, citation_text:text}});
      dialog?.classList.remove('open');
      PR.refreshCitations();
      const message = imported.citation_error
        ? PR.t('论文已加入文献库，但未能关联此引用：{msg}', {msg:imported.citation_error})
        : imported.new ? PR.t('已加入文献库并关联此引用，原页正在准备。') : PR.t('论文已在文献库中，已关联此引用。');
      PR.toast(PR.esc(message), {label:PR.t('打开论文'), fn:() => openPaper(imported.id)}, 8000);
    } catch (e) {
      retryDialog(job, e.message, ref);
    } finally {
      importing = false;
    }
  }

  PR.importCitation = async function (paper, ref) {
    if (importing) { PR.toast(PR.t('一篇论文正在导入，请稍候。')); return; }
    const request = ++latestRequest;
    dialog?.classList.remove('open');
    try {
      const data = await PR.api('/api/p/' + encodeURIComponent(paper) + '/citations');
      if (request !== latestRequest) return;
      const entry = data.references.find(r => r.id === ref);
      if (!entry) throw new Error(PR.t('参考文献已变化，请重新选择条目'));
      if (entry.target) { openPaper(entry.target); return; }
      await start({paper, entry}, entry.source_url || '');
    } catch (e) {
      if (request === latestRequest) PR.toast(PR.t('无法读取引用：{msg}', {msg:PR.esc(e.message)}));
    }
  };
})(window.PR);
