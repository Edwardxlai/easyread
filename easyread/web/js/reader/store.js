/* 阅读页的数据与保存。
   - paper / discussion / layout / job 来自翻译方，只读；
   - reader（我的修改、笔记、论文笔记、进度）只通过“操作”改：先进浏览器里的待存队列，再发给本地服务，
     服务确认写进 reader.json 后才从队列删。断网、服务没开、页面崩了，队列都还在，下次自动补发。
   - 离线版（导出的单文件）没有服务，队列本身就是存储，可导出后并回。 */
(function (PR) {
  "use strict";
  const S = (PR.state = { paper: null, discussion: { entries: [] }, reader: {}, layout: {}, item: {}, job: {}, images: {}, versions: {}, engine: "none" });
  let mode = "server";
  let serverReader = null;
  let outbox = [];
  let outboxKey = "";
  let storageFailed = false;
  let flushing = false, retryMs = 1500, retryT = null, flushT = null;
  let flushPromise = null;
  const client = PR.uid("c");
  PR.pid = decodeURIComponent((location.pathname.match(/\/read\/([^/]+)/) || [])[1] || "");
  const base = () => "/api/p/" + PR.pid;

  PR.store = { get mode() { return mode; }, get pending() { return outbox.length; } };

  /* ---------- 和 Python store.apply_ops 同一套规则 ---------- */
  function applyOps(reader, ops) {
    reader.edits = reader.edits || {};
    reader.notes = reader.notes || {};
    reader.progress = reader.progress || {};
    for (const op of ops) {
      const at = op.at || PR.nowIso();
      if (op.op === "edit") {
        const cur = reader.edits[op.block];
        if (cur && (cur.at || "") > at) continue;
        if (op.zh == null) { if (cur) reader.edits[op.block] = { reverted: true, prev: cur.zh, at }; }
        else {
          const e = { zh: op.zh, base: op.base || "", at };
          if (cur && cur.zh && cur.zh !== op.zh) e.prev = cur.zh;
          reader.edits[op.block] = e;
        }
      } else if (op.op === "note") {
        const cur = reader.notes[op.note.id];
        if (cur && (cur.updated || "") > (op.note.updated || "")) continue;
        reader.notes[op.note.id] = JSON.parse(JSON.stringify(op.note));
      } else if (op.op === "note_del") {
        const cur = reader.notes[op.id];
        if (!cur || at >= (cur.updated || "")) reader.notes[op.id] = { ...(cur || { id: op.id }), deleted: true, updated: at };
      } else if (op.op === "paper_note") {
        const cur = reader.paper_note || {};
        if (at >= (cur.at || "")) reader.paper_note = { body: op.body || "", at };
      } else if (op.op === "progress") {
        if (at >= (reader.progress.at || "")) {
          Object.assign(reader.progress, { block: op.block, at });
          delete reader.progress.off;
          for (const key of ["ratio", "off"]) if (op[key] != null) reader.progress[key] = op[key];
        }
      }
    }
    return reader;
  }

  function rebuildReader() { S.reader = applyOps(JSON.parse(JSON.stringify(serverReader || {})), outbox); }
  function storageWarning() { setStatus("error", PR.t("浏览器存储已满，修改只在内存里，请尽快导出")); }
  function saveOutbox() {
    storageFailed = !PR.ls.set(outboxKey, outbox) && outbox.length > 0;
    if (storageFailed) storageWarning();
  }
  function setStatus(s, text) { PR.store.status = s; PR.emit("status", { s, text, pending: outbox.length }); }
  function statusIdle() {
    if (storageFailed) { storageWarning(); return; }
    if (mode === "static") setStatus("local", outbox.length ? PR.t("存在本浏览器") : PR.t("离线版"));
    else setStatus("saved", PR.t("已保存"));
  }

  /* 页面调用这个提交修改 */
  PR.commit = function (op) {
    op.at = op.at || PR.nowIso();
    const noteId = op.op === "note" ? op.note.id : op.op === "note_del" ? op.id : null;
    const previous = noteId && S.reader.notes?.[noteId];
    // 同一目标还没发出去的旧操作合并掉，避免队列无限长
    if (op.op === "note") outbox = outbox.filter((o) => !(o.op === "note" && o.note.id === op.note.id));
    if (op.op === "edit") outbox = outbox.filter((o) => !(o.op === "edit" && o.block === op.block));
    if (op.op === "progress" || op.op === "paper_note") outbox = outbox.filter((o) => o.op !== op.op);
    outbox.push(op);
    saveOutbox();
    rebuildReader();
    const changed = noteId ? [previous, S.reader.notes?.[noteId]].filter(Boolean) : [];
    if (changed.length && changed.every(n => n.kind === "highlight" && n.anchor && !n.parts?.length)) {
      PR.emit("reader", { ...op, highlightBlocks: [...new Set(changed.map(n => n.anchor))] });
    } else PR.emit("reader", op);
    if (mode === "server") { if (op.op !== "progress" && !storageFailed) setStatus("saving", PR.t("保存中")); scheduleFlush(op.op === "progress" ? 3000 : 250); }
    else statusIdle();
  };

  function scheduleFlush(ms) { clearTimeout(flushT); flushT = setTimeout(flush, ms); }

  function flush(opts) {
    if (flushPromise) return flushPromise;
    if (mode !== "server" || !outbox.length) return Promise.resolve(true);
    flushPromise = sendBatch(opts).finally(() => { flushPromise = null; });
    return flushPromise;
  }

  async function sendBatch(opts) {
    flushing = true;
    const batch = outbox.slice();
    try {
      const r = await fetch(base() + "/ops", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Token": PR.token || "" },
        body: JSON.stringify({ ops: batch, client }),
        keepalive: !!(opts && opts.keepalive) || batch.every(o => o.op === "progress"),
      });
      if (r.status === 403) { await reloadToken(); throw new Error("token"); }
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.status);
      const res = await r.json();
      outbox = outbox.filter((o) => !batch.includes(o));   // 已落盘的删掉，期间新加的保留
      saveOutbox();
      serverReader = applyOps(JSON.parse(JSON.stringify(serverReader || {})), batch);
      serverReader.rev = res.rev;
      // 只认 reader 的新版本：paper / layout 等要由轮询去取内容，这里提前记上版本号，轮询就以为没变、不再重画
      if (res.versions && res.versions.reader) S.versions.reader = res.versions.reader;
      rebuildReader();
      retryMs = 1500;
      if (outbox.length) scheduleFlush(50); else statusIdle();
      return true;
    } catch (e) {
      if (storageFailed) storageWarning();
      else setStatus("offline", PR.t("未连上本地服务，{n} 条修改暂存在浏览器", { n: outbox.length }));
      clearTimeout(retryT);
      retryT = setTimeout(flush, retryMs);
      retryMs = Math.min(retryMs * 2, 15000);
      return false;
    } finally {
      flushing = false;
    }
  }
  PR.flush = flush;
  /* 待发的操作立刻发出去（关页面、退出软件前用） */
  PR.flushPending = async (opts = {}) => {
    if (mode !== "server") return !storageFailed;
    clearTimeout(flushT);
    if (opts.leaving && flushing && outbox.length) {
      // A closing document cannot wait to start its final request. Operations
      // are idempotent; retain the local queue for a safe replay on next open.
      return fetch(base() + "/ops", {
        method: "POST", keepalive: true,
        headers: { "Content-Type": "application/json", "X-Token": PR.token || "" },
        body: JSON.stringify({ ops: outbox.slice(), client }),
      }).then(r => r.ok).catch(() => false);
    }
    if (flushPromise && !await flushPromise) return false;
    // Desktop close waits for this promise; large image notes must use a normal
    // request. Keepalive has a small body quota and is only needed on page leave.
    while (outbox.length) if (!await flush({ keepalive: !!opts.leaving })) return false;
    return true;
  };

  async function reloadToken() {
    try { PR.token = (await (await fetch(base() + "/state", { cache: "no-store" })).json()).token; } catch (e) { /* 下次重试 */ }
  }

  /* ---------- 载入 ---------- */
  function applyItemMetadata() {
    const meta = S.paper.meta;
    S.rawSourceLanguage = meta.source_lang || "";
    for (const [k,v] of Object.entries(S.item?.meta_override || {})) if (v) meta[k] = v;
  }
  PR.saveSourceLanguage = async function (value) {
    if (mode !== "server") return;
    const item = await PR.api(base() + "/item", {method:"POST", body:{source_lang:value}});
    S.item = item;
    S.paper.meta.source_lang = item.meta_override?.source_lang || S.rawSourceLanguage || "";
    PR.rerenderKeepingPlace();
  };
  PR.load = async function () {
    const embedded = document.getElementById("pr-data");
    if (embedded) {
      const d = JSON.parse(embedded.textContent);
      mode = "static";
      S.pdfChars = d.pdf_chars || {};
      Object.assign(S, { paper: d.paper, web_snapshot: d.web_snapshot || "", discussion: d.discussion || { entries: [] }, layout: d.layout || {}, images: d.images || {}, item: d.item || {}, chat: d.chat || null, demo: d.demo || null });
      serverReader = d.reader || {};
      PR.pid = PR.pid || (S.paper.meta.source_sha256 || "paper").slice(0, 12);
    } else {
      if (!PR.pid) throw new Error(PR.t("地址里没有论文 id"));
      const r = await fetch(base() + "/state", { cache: "no-store" });
      if (!r.ok) throw new Error(r.status === 404 ? PR.t("文献库里没有这篇论文") : PR.t("读取数据失败：{status}", { status: r.status }));
      const d = await r.json();
      PR.token = d.token;
      Object.assign(S, { paper: d.paper, discussion: d.discussion, layout: d.layout || {}, item: d.item || {}, job: d.job || {}, versions: d.versions, engine: d.engine,
        figure_provider: d.figure_provider, figure_text_enabled: d.figure_text_enabled === true, figure_images_enabled: d.figure_images_enabled === true });
      serverReader = d.reader || {};
    }
    applyItemMetadata();
    outboxKey = "pr-outbox-" + PR.pid + (mode === "static" ? "-static" : "");
    PR.paperKey = PR.pid;
    outbox = PR.ls.get(outboxKey, []);
    rebuildReader();
    if (mode === "server" && outbox.length) { setStatus("saving", PR.t("补存上次未保存的 {n} 条修改", { n: outbox.length })); scheduleFlush(300); }
    else statusIdle();
  };

  PR.imageUrl = (rel) => ((S.paper?.meta || {}).source_type === "web" && /^https?:\/\//.test(rel) ? rel : mode === "static" ? S.images[rel] || "" : "/p/" + PR.pid + "/" + rel);
  PR.pdfUrl = (page) => (mode === "static" ? "" : "/p/" + PR.pid + "/source.pdf#page=" + page);
  PR.canAsk = () => mode === "server" && S.engine && S.engine !== "none";

  /* ---------- 轮询：翻译方追加讨论/译文、后台翻译进度、另一个标签页改了笔记 ---------- */
  let pollingPaused = false;
  async function poll() {
    if (mode !== "server" || document.hidden || pollingPaused) return;
    let v;
    try {
      v = await (await fetch(base() + "/versions", { cache: "no-store" })).json();
      if (PR.store.status === "offline") flush();
    } catch (e) {
      if (!outbox.length) setStatus("offline", PR.t("未连上本地服务（只读）"));
      return;
    }
    if (pollingPaused) return;
    const changed = [];
    for (const name of ["paper", "discussion", "layout", "reader", "job"]) if (v[name] && v[name] !== S.versions[name]) changed.push(name);
    const imagesChanged = S.figure_images_enabled !== (v.figure_images_enabled === true);
    S.figure_provider = v.figure_provider;
    S.figure_text_enabled = v.figure_text_enabled === true;
    S.figure_images_enabled = v.figure_images_enabled === true;
    if (!changed.length) { if (imagesChanged) PR.emit("figure-images-setting"); return; }
    for (const name of changed) {
      if (name === "reader" && (flushing || outbox.length)) continue; // 自己正在写，等写完
      const d = await (await fetch(base() + "/part/" + name, { cache: "no-store" })).json();
      S.versions[name] = d.version;
      if (name === "reader") { serverReader = d.data; rebuildReader(); } else S[name] = d.data || {};
    }
    if (changed.includes("paper")) applyItemMetadata();
    PR.emit("remote", changed);
    if (imagesChanged) PR.emit("figure-images-setting");
  }
  PR.poll = poll;
  PR.setPollingPaused = paused => {
    if (pollingPaused === paused) return;
    pollingPaused = paused;
    if (!paused) void poll();
  };
  PR.startPolling = function () {
    if (mode !== "server") return;
    setInterval(poll, 2500);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
    window.addEventListener("focus", poll);
    window.addEventListener("online", flush);
  };

  window.addEventListener("beforeunload", (e) => {
    if (PR.captureProgress) PR.captureProgress();
    if (storageFailed && outbox.length) {
      if (mode === "server") flush();
      e.preventDefault(); e.returnValue = ""; return;
    }
    if (mode !== "server" || !outbox.length) return;
    if (outbox.some((o) => o.op !== "progress")) { flush(); e.preventDefault(); e.returnValue = ""; return; }
    flush({ keepalive: true });  // 只有读到哪儿没存：不拦着人走，但别丢
  });

  /* 让模型做事（回答问题、重译一段）：交给服务的小任务队列 */
  PR.ask = async function (kind, body) {
    const job = await PR.api(base() + "/" + kind, { method: "POST", body });
    PR.emit("job-started", job);
    const t = setInterval(async () => {
      const list = (await PR.api("/api/jobs?pid=" + encodeURIComponent(PR.pid))).jobs;
      const j = list.find((x) => x.id === job.id);
      if (!j || ["done", "error"].includes(j.state)) {
        clearInterval(t);
        await poll();
        PR.emit("job-finished", j || job);
      }
    }, 2000);
    return job;
  };

  /* ---------- 导出 ---------- */
  PR.exportOps = function () {
    const ops = [];
    for (const [block, e] of Object.entries(S.reader.edits || {})) if (e.zh != null) ops.push({ op: "edit", block, zh: e.zh, base: e.base, at: e.at });
    for (const n of Object.values(S.reader.notes || {})) ops.push({ op: "note", note: n, at: n.updated });
    if ((S.reader.paper_note || {}).body) ops.push({ op: "paper_note", body: S.reader.paper_note.body, at: S.reader.paper_note.at });
    return { paper: PR.paperKey, exported: PR.nowIso(), ops };
  };
})(window.PR);
