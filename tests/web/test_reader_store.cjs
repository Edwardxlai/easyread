const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");

async function offlineReader() {
  const storage = new Map();
  const PR = {
    t: (s, v) => (v ? s.replace(/\{(\w+)\}/g, (m, k) => v[k]) : s),
    uid: () => "client", nowIso: () => "2026-10-01T00:00:00Z", emit() {},
    ls: { get: (key, fallback) => storage.get(key) || fallback, set: (key, value) => { storage.set(key, value); return true; } },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../easyread/web/js/reader/store.js"), "utf8"), {
    window: { PR, addEventListener() {} }, location: { pathname: "" },
    document: { getElementById: () => ({ textContent: JSON.stringify({ paper: { meta: { source_sha256: "paper0001" } }, reader: {} }) }) },
    setTimeout() {}, clearTimeout() {},
  });
  await PR.load();
  return PR;
}

test("progress keeps the block, the position inside it and the ratio", async () => {
  const PR = await offlineReader();
  PR.commit({ op: "progress", block: "p2", off: 0.32, ratio: 0.43 });
  assert.equal(PR.state.reader.progress.block, "p2");
  assert.equal(PR.state.reader.progress.off, 0.32);
  assert.equal(PR.state.reader.progress.ratio, 0.43);
  PR.commit({ op: "progress", block: "p9", off: 0.1, ratio: 0.8 });  // 后到的位置说了算
  assert.equal(PR.state.reader.progress.block, "p9");
  assert.equal(PR.state.reader.progress.off, 0.1);
  PR.commit({ op: "progress", block: "p10", ratio: 0.9 });
  assert.equal(PR.state.reader.progress.off, undefined);
});

test('image feature changes in another tab propagate without paper changes', async () => {
  let enabled = false;
  const events = [];
  const PR = {t: s => s, uid: () => 'client', emit: name => events.push(name),
    ls: {get: (_key, fallback) => fallback, set: () => true}};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../../easyread/web/js/reader/store.js'), 'utf8'), {
    window: {PR, addEventListener() {}}, location: {pathname: '/read/paper'},
    document: {getElementById: () => null}, setTimeout() {}, clearTimeout() {},
    fetch: async url => ({ok: true, json: async () => url.endsWith('/state')
      ? {paper: {meta: {}}, reader: {}, versions: {}, figure_images_enabled: enabled}
      : {figure_images_enabled: enabled}}),
  });
  await PR.load();
  assert.equal(PR.state.figure_images_enabled, false);
  enabled = true;
  await PR.poll();
  assert.equal(PR.state.figure_images_enabled, true);
  enabled = false;
  await PR.poll();
  assert.equal(PR.state.figure_images_enabled, false);
  assert.equal(events.filter(name => name === 'figure-images-setting').length, 2);
});

test("awaited exit saves image notes larger than the keepalive body quota", async () => {
  const requests = [];
  const PR = { t: s => s, uid: () => "client", nowIso: () => "2026-10-30T00:00:00Z", emit() {},
    ls: { get: (_key, fallback) => fallback, set: () => true } };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../easyread/web/js/reader/store.js"), "utf8"), {
    window: { PR, addEventListener() {} }, location: { pathname: "/read/paper" },
    document: { getElementById: () => null }, setTimeout() {}, clearTimeout() {},
    fetch: async (url, options) => {
      if (url.endsWith("/state")) return { ok: true, json: async () => ({ paper: { meta: {} }, reader: {}, token: "token" }) };
      requests.push(options);
      if (options.keepalive && Buffer.byteLength(options.body) > 65536) throw new TypeError("keepalive quota exceeded");
      return { ok: true, json: async () => ({ rev: 1 }) };
    },
  });
  await PR.load();
  const body = "![figure](data:image/png;base64," + "A".repeat(80000) + ")";
  PR.commit({ op: "paper_note", body });
  assert.equal(await PR.flushPending(), true);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].keepalive, false);
  assert.equal(JSON.parse(requests[0].body).ops[0].body, body);
  assert.equal(PR.store.pending, 0);
});

test("exit waits for an in-flight save and drains the newer progress", async () => {
  const pending = [];
  const PR = { t: s => s, uid: () => "client", nowIso: () => "2026-10-14T00:00:00Z", emit() {},
    ls: { get: (_key, fallback) => fallback, set: () => true } };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../easyread/web/js/reader/store.js"), "utf8"), {
    window: { PR, addEventListener() {} }, location: { pathname: "/read/paper" },
    document: { getElementById: () => null }, setTimeout() {}, clearTimeout() {},
    fetch: async (url, options) => url.endsWith("/state")
      ? { ok: true, json: async () => ({ paper: { meta: {} }, reader: {}, token: "token" }) }
      : new Promise(resolve => pending.push({ options, finish: () => resolve({ ok: true, json: async () => ({ rev: 1 }) }) })),
  });
  await PR.load();
  PR.commit({ op: "progress", block: "p1", off: 0.1 });
  const first = PR.flush();
  PR.commit({ op: "progress", block: "p2", off: 0.2 });
  let saved = false;
  const exit = PR.flushPending().then(value => { saved = value; });
  await Promise.resolve();
  assert.equal(saved, false);
  pending[0].finish();
  await first;
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(pending.length, 2);
  assert.equal(JSON.parse(pending[1].options.body).ops[0].block, "p2");
  assert.equal(pending[1].options.keepalive, true);
  assert.equal(saved, false);
  pending[1].finish(); await exit;
  assert.equal(saved, true);
  assert.equal(PR.store.pending, 0);
});

test("offline deletes survive delayed note creation and export/import", async () => {
  const note = { op: "note", note: { id: "n1", body: "old", updated: "2026-10-01T00:01:00Z" } };
  const remove = { op: "note_del", id: "n1", at: "2026-10-01T00:02:00Z" };
  for (const ops of [[note, remove], [remove, note]]) {
    const PR = await offlineReader();
    ops.forEach(op => PR.commit(op));
    assert.equal(PR.state.reader.notes.n1.deleted, true);
    assert.equal(PR.exportOps().ops.find(op => op.op === "note").note.deleted, true);
    PR.commit({ ...note, note: { ...note.note, updated: "2026-10-01T00:03:00Z" } });
    assert.ok(!PR.state.reader.notes.n1.deleted);
  }
});

test("storage quota failures retain the export warning and block unsafe exit", async () => {
  for (const staticMode of [true, false]) {
    const events = {}, statuses = [];
    let storageWorks = false, connected = false;
    const data = { paper: { meta: { source_sha256: "paper" } }, reader: {} };
    const PR = { t: s => s, uid: () => "client", nowIso: () => "2026-10-30T00:00:00Z",
      emit: (name, value) => { if (name === "status") statuses.push(value); },
      ls: { get: (_key, fallback) => fallback, set: () => storageWorks } };
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../easyread/web/js/reader/store.js"), "utf8"), {
      window: { PR, addEventListener: (name, fn) => { events[name] = fn; } },
      location: { pathname: "/read/paper" }, setTimeout() {}, clearTimeout() {},
      document: { getElementById: () => staticMode ? { textContent: JSON.stringify(data) } : null },
      fetch: async url => {
        if (!url.endsWith("/state") && !connected) throw new Error("offline");
        return { ok: true, json: async () => url.endsWith("/state") ? data : { rev: 1 } };
      },
    });
    await PR.load();
    PR.commit({ op: "paper_note", body: "unsaved image note" });
    assert.equal(PR.store.status, "error");
    assert.equal(await PR.flushPending(), false);
    assert.equal(PR.store.status, "error");
    let blocked = false;
    events.beforeunload({ preventDefault: () => { blocked = true; } });
    assert.equal(blocked, true);
    assert.match(statuses.at(-1).text, /内存/);
    assert.equal(PR.exportOps().ops.find(op => op.op === "paper_note").body, "unsaved image note");
    storageWorks = true; connected = true;
    if (staticMode) PR.commit({ op: "paper_note", body: "saved image note" });
    else { await PR.flush(); await PR.flushPending(); }
    assert.equal(PR.store.status, staticMode ? "local" : "saved");
    assert.equal(await PR.flushPending(), true);
  }
});


function readerModule(name, context) {
  const source = fs.readFileSync(path.join(__dirname, "../../easyread/web/js/reader", name + ".js"), "utf8");
  // Exercise the event listeners without starting the application.
  const script = name === "main" ? source.replace(/\n  boot\(\);/, "") : source;
  if (name === "main") assert.notEqual(script, source, "isolate boot before evaluating main.js");
  vm.runInNewContext(script, context, {filename: name + ".js"});
}

async function discussionStore() {
  const events = [], requests = [], listeners = {}, timers = new Set(), handlers = {}, batches = [];
  const PR = {
    t: s => s, uid: () => "client", nowIso: () => "2026-01-02", debounce: f => f, throttle: f => f,
    ls: {get: (_, fallback) => fallback, set: () => true},
    on: (name, fn) => { (handlers[name] ||= []).push(fn); },
    emit(name, data) {
      if (name === "remote") events.push(Array.from(data));
      for (const fn of handlers[name] || []) fn(data);
    },
    blockById: {p: {page: 1}, q: {page: 2}}, order: {p: 0, q: 1},
  };
  const initial = {
    paper: {meta: {}, blocks: []}, discussion: {entries: []}, versions: {reader: "r0", discussion: "d0"},
    reader: {notes: {n: {id: "n", kind: "question", anchor: "p", created: "1", body: "why?"},
      next: {id: "next", kind: "question", anchor: "q", created: "2", body: "what?"}}},
  };
  const entries = [{id: "reply", kind: "reply", reply_to: "n", body: "answer", at: "3"},
                   {id: "check", kind: "check", anchor: "q", body: "advice", at: "4"}];
  const response = data => ({ok: true, json: async () => data});
  const listen = (name, fn) => { listeners[name] = fn; };
  const context = {
    document: {getElementById: () => null, addEventListener: listen, body: {classList: {contains: () => false}}},
    window: {PR, addEventListener: listen}, location: {pathname: "/read/paper"},
    setTimeout() {}, clearTimeout() {},
    setInterval(fn) { timers.add(fn); return fn; }, clearInterval: fn => timers.delete(fn),
    fetch: async (url, options) => {
      const part = url.slice("/api/p/paper/".length);
      requests.push(part);
      if (part === "state") return response(initial);
      if (part === "versions") return response({discussion: "d1", reader: batches.length ? "r1" : "r0"});
      if (part === "part/discussion") return response({data: {entries}, version: "d1"});
      if (part === "ops") return new Promise(resolve => batches.push({
        ops: JSON.parse(options.body).ops,
        finish: () => resolve(response({rev: 1, versions: {reader: "r1", discussion: "d2"}})),
      }));
      throw new Error(url);
    },
  };
  readerModule("store", context);
  readerModule("margin", context);
  await PR.load();
  return {PR, context, entries, requests, events, listeners, timers, batches};
}

test("discussion refresh preserves in-flight and newer local edits and groups replies by question", async () => {
  const {PR, context, events, requests, batches} = await discussionStore();
  const rendered = [], panelEvents = {};
  const panel = {querySelector: () => null, addEventListener(name, fn) { panelEvents[name] = fn; }};
  Object.assign(PR, {
    $: () => panel, $$: () => [], esc: s => s, autosize() {},
    cardHtml: item => { rendered.push(item.data.id); return ""; },
  });
  readerModule("notespanel", context);
  const openQuestions = () => {
    rendered.length = 0;
    panelEvents.click({target: {closest: s => s === "[data-nf]" ? {dataset: {nf: "open"}} : null}});
    return rendered.slice();
  };
  assert.deepEqual(openQuestions(), ["n", "next"]);
  PR.commit({op: "edit", block: "p", zh: "first"});
  const saving = PR.flush();
  PR.commit({op: "edit", block: "p", zh: "newer"});
  await PR.poll();
  assert.deepEqual(requests, ["state", "ops", "versions", "part/discussion"]);
  // The event lists changed versions even when reader is deferred until the outbox drains.
  assert.deepEqual(events, [["discussion", "reader"]]);
  assert.equal(PR.state.versions.reader, "r0");
  assert.deepEqual(openQuestions(), ["next"]);
  const groups = PR.collectNotes();
  assert.deepEqual(Array.from(groups.p, i => i.data.id), ["n", "reply"]);
  assert.deepEqual(Array.from(groups.q, i => i.data.id), ["next", "check"]);
  assert.equal(PR.repliesTo("n").length, 1);
  assert.equal(batches[0].ops[0].zh, "first");
  batches[0].finish();
  assert.equal(await saving, true);
  assert.equal(PR.state.versions.discussion, "d1");
  assert.equal(PR.state.reader.edits.p.zh, "newer");
  assert.equal(PR.store.pending, 1);
  const again = PR.flush();
  assert.deepEqual(batches[1].ops.map(o => o.zh), ["newer"]);
  batches[1].finish();
  await again;
  assert.equal(PR.store.pending, 0);
});

test("remote discussion redraw waits for editing to end", async () => {
  const {PR, context, timers, events} = await discussionStore();
  const redraw = [];
  Object.assign(PR, {
    editingKey: "p", noteMedia: {isRenaming: () => false}, plain: s => s, esc: s => s, toast() {},
    applyMarks: () => redraw.push("marks"), renderMargin: () => redraw.push("margin"),
    notesPanelOpen: () => true, renderNotesPanel: () => redraw.push("panel"), flashCard: id => redraw.push(id),
  });
  readerModule("main", context);
  await PR.poll();
  assert.deepEqual(events, [["discussion"]]);
  assert.equal(PR.state.discussion.entries.length, 2);
  assert.equal(timers.size, 1);
  for (const tick of timers) tick();
  assert.deepEqual(redraw, []);
  PR.editingKey = null;
  for (const tick of timers) tick();
  assert.equal(timers.size, 0);
  assert.deepEqual(redraw, ["marks", "margin", "panel", "reply", "check"]);
});

test("visible reader catches up once while static exports never poll", async () => {
  const {PR, context, requests, listeners, events} = await discussionStore();
  PR.startPolling();
  context.document.hidden = true;
  await PR.poll();
  assert.deepEqual(requests, ["state"]);
  context.document.hidden = false;
  listeners.visibilitychange();
  await new Promise(resolve => setImmediate(resolve));
  await listeners.focus();
  assert.deepEqual(requests, ["state", "versions", "part/discussion", "versions"]);
  assert.deepEqual(events, [["discussion"]]);
  const offline = await offlineReader();
  offline.startPolling();
  await offline.poll();
  assert.equal(offline.store.mode, "static");
  assert.equal(offline.store.status, "local");
  assert.equal(offline.state.discussion.entries.length, 0);
});
