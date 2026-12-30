/* The library and paper details open the same picker and saved searches. */
(function (PR) {
  "use strict";
  const L = PR.lib, dialog = PR.$("#categoryMatch"), entry = PR.$("#smartCategoryBtn");
  const form = dialog.querySelector("form"), results = dialog.querySelector("[data-results]");
  const seed = PR.$("#similarSeed"), note = PR.$("#similarNote"), submit = form.querySelector("[data-start]");
  const error = dialog.querySelector("[data-error]"), endpoint = "/api/library/similar";
  const title = id => L.byId(id) ? PR.titles(L.byId(id)).main : id;
  const running = t => ["queued", "running"].includes(t.state);
  const rows = new Map();
  let choices = [], seedId = null, tasks = [], timer, sequence = 0, busy = false;
  const picker = L.categoryPicker(seed, () => choices, id => { seedId = id; submit.disabled = !id; });

  function message(text = "") {
    error.hidden = !text;
    error.textContent = text;
  }
  L.openCategoryMatch = async function (id) {
    if (busy || (L.loadStatus !== "ready" && !await L.load())) return;
    const items = L.items.filter(i => i.ai_indexed !== false && !i.load_error);
    const counts = new Map();
    for (const item of items) counts.set(title(item.id), (counts.get(title(item.id)) || 0) + 1);
    choices = items.map(item => {
      const name = title(item.id);
      return {key: item.id, label: counts.get(name) > 1 ? name + " · " + item.id : name,
        alt: [item.title_en, item.title_zh].filter(Boolean).join(" ")};
    });
    const chosen = choices.find(row => row.key === id);
    seedId = chosen?.key;
    picker.set(chosen?.label || "", seedId);
    note.value = "";
    submit.disabled = !seedId;
    message();
    if (!dialog.open) dialog.showModal();
    paint();
    refresh();
    seed.focus();
  };
  dialog.querySelector("[data-close]").innerHTML = PR.icon("x", "sm");
  dialog.querySelector("[data-close]").onclick = () => dialog.close();
  dialog.oncancel = e => { if (busy) e.preventDefault(); };

  async function send(path, body, done) {
    if (busy) return;
    message();
    busy = dialog.inert = true;
    try {
      const result = await PR.api(endpoint + path, {method: "POST", body});
      await done(result);
    } catch (err) { message(err.message); }
    finally { busy = dialog.inert = false; refresh(); }
  }
  function start(focus, hint, retry) {
    return send("", {focus, note: hint, retry, folders: L.cats()}, () => {
      dialog.close();
      PR.toast(PR.t("已开始查找，可在「智能分类」查看"));
    });
  }
  form.onsubmit = e => {
    e.preventDefault();
    if (seedId) start(seedId, note.value);
  };

  function filing(panel, task, matches) {
    const key = "easyread-similar-" + task.id, draft = PR.ls.get(key, {});
    const locked = task.state === "filing", fieldId = "match-folder-" + task.id;
    const folderRow = document.createElement("div");
    folderRow.innerHTML = '<label for="' + PR.esc(fieldId) + '">' + PR.t("分类") + '</label><div class="match-picker">' +
      '<input class="input" autocomplete="off" maxlength="120"><button type="button" tabindex="-1"></button></div>' +
      '<footer><button type="button" class="btn accent"></button></footer>';
    const folder = folderRow.querySelector("input"), toggle = folderRow.querySelector(".match-picker button");
    const file = folderRow.querySelector("footer button");
    folder.id = fieldId;
    folder.placeholder = PR.t("选择或输入分类名称");
    toggle.setAttribute("aria-label", PR.t("选择分类"));
    const list = document.createElement("div");
    list.className = "match-papers";
    const omitted = new Set(draft.omitted || []);
    const boxes = matches.map(id => {
      const label = document.createElement("label"), box = document.createElement("input");
      box.type = "checkbox"; box.value = id;
      box.checked = locked ? task.members.includes(id) : !omitted.has(id);
      box.disabled = locked;
      label.append(box, title(id)); list.append(label);
      return box;
    });
    if (boxes.length) panel.append(list);
    panel.append(folderRow);
    const selected = () => boxes.filter(box => box.checked).map(box => box.value);
    function update() {
      file.textContent = PR.t("归入（{n}）", {n: 1 + selected().length});
      file.disabled = !folder.value.trim();
    }
    function save() {
      PR.ls.set(key, {folder: folder.value, omitted: boxes.filter(box => !box.checked).map(box => box.value)});
      update();
    }
    const folders = L.categoryPicker(folder, () => L.cats().map(name => ({key: name, label: name})), save, true);
    const name = locked ? task.folder : draft.folder ?? task.suggested_folder ?? "";
    folders.set(name, name);
    if (!locked) {
      const recommendation = document.createElement("button");
      recommendation.type = "button";
      recommendation.className = "linkish";
      if (task.suggested_folder) {
        recommendation.textContent = PR.t("推荐分类：{name}", {name: task.suggested_folder});
        recommendation.onclick = () => { folders.set(task.suggested_folder, task.suggested_folder); save(); };
      } else {
        recommendation.textContent = PR.t("推荐分类");
        recommendation.onclick = () => send("/recommend", {id: task.id, folders: L.cats()}, result => {
          folders.set(result.folder, result.folder);
          save();
        });
      }
      folderRow.insertBefore(recommendation, folderRow.querySelector("footer"));
    }
    folder.disabled = toggle.disabled = locked;
    list.onchange = save;
    update();
    file.onclick = () => {
      const name = folder.value.trim();
      const papers = locked ? task.members.filter(id => id !== task.focus) : selected();
      send("/file", {id: task.id, folder: name, papers}, async () => {
        PR.ls.del(key);
        dialog.close();
        PR.toast(PR.t("已加入「{name}」", {name: PR.esc(name)}));
        await L.load();
      });
    };
  }

  function setExpanded(button, open) {
    button.setAttribute("aria-expanded", String(open));
    button.parentElement.querySelector(".match-body").hidden = !open;
  }

  function resultRow(task, open) {
    const summary = document.createElement("button"), heading = document.createElement("strong");
    summary.type = "button";
    summary.className = "match-summary";
    heading.textContent = title(task.focus);
    const status = document.createElement("small");
    const panel = document.createElement("div");
    panel.className = "match-body";
    panel.id = "match-body-" + task.id;
    summary.setAttribute("aria-controls", panel.id);
    summary.onclick = () => {
      const previous = results.querySelector('.match-summary[aria-expanded="true"]');
      if (previous) setExpanded(previous, false);
      if (previous !== summary) setExpanded(summary, true);
    };
    summary.append(heading, status);
    summary.insertAdjacentHTML("beforeend", PR.icon("chevron", "sm"));
    if (task.note || tasks.some(t => t.id !== task.id && t.focus === task.focus && t.note === task.note)) {
      const desc = document.createElement("p");
      desc.className = "hint";
      desc.textContent = [task.note, new Date(task.at).toLocaleString(PR.locale)].filter(Boolean).join(" · ");
      panel.append(desc);
    }
    if (running(task)) {
      status.textContent = PR.t("查找中");
      summary.title = PR.t("正在后台查找相似论文…");
      const progress = document.createElement("progress");
      progress.setAttribute("aria-label", PR.t("查找中"));
      if (task.total) { progress.max = task.total; progress.value = task.done; }
      panel.append(progress);
    } else if (task.state === "error") {
      status.textContent = PR.t("查找失败");
      const reason = document.createElement("p"), retry = document.createElement("button");
      reason.className = "hint"; reason.textContent = task.error;
      retry.className = "btn line sm"; retry.textContent = PR.t("重试");
      retry.onclick = () => start(task.focus, task.note, task.id);
      panel.append(reason, retry);
    } else {
      const matches = task.matches.filter(id => L.byId(id));
      status.textContent = matches.length ? PR.t("{n} 篇相似", {n: matches.length}) : PR.t("未找到相似论文");
      filing(panel, task, matches);
    }
    const remove = document.createElement("button");
    remove.type = "button"; remove.className = "btn sm icon danger";
    remove.title = PR.t("删除查找记录");
    remove.setAttribute("aria-label", PR.t("删除《{name}》的查找记录", {name: title(task.focus)}));
    remove.innerHTML = PR.icon("trash", "sm");
    remove.onclick = async () => {
      if (await PR.confirm({title: remove.title, body: [title(task.focus), task.note].filter(Boolean).join(" · "),
        ok: PR.t("删除"), danger: true})) {
        send("/delete", {id: task.id}, () => PR.ls.del("easyread-similar-" + task.id));
      }
    };
    const record = document.createElement("div");
    record.className = "match-record";
    record.append(summary, remove, panel);
    setExpanded(summary, open);
    return record;
  }

  L.smartCategoryLabel = () => tasks.length ? PR.t("智能分类（{n}）", {n: tasks.length}) : PR.t("智能分类");

  function paint() {
    entry.textContent = L.smartCategoryLabel();
    const sidebarLabel = PR.$("[data-category-match] .t");
    if (sidebarLabel) sidebarLabel.textContent = entry.textContent;
    if (!dialog.open || busy) return;
    results.parentElement.hidden = !tasks.length;
    let previous = null;
    for (const task of tasks) {
      const signature = JSON.stringify(task), old = rows.get(task.id);
      let row = old?.row;
      if (old?.signature !== signature) {
        row = resultRow(task, old?.row.querySelector(".match-summary").getAttribute("aria-expanded") === "true");
        if (old) old.row.replaceWith(row);
        rows.set(task.id, {row, signature});
      }
      const next = previous ? previous.nextElementSibling : results.firstElementChild;
      if (next !== row) results.insertBefore(row, next);
      previous = row;
    }
    const ids = new Set(tasks.map(t => t.id));
    for (const [id, {row}] of rows) if (!ids.has(id)) { row.remove(); rows.delete(id); }
  }
  async function refresh() {
    const seq = ++sequence;
    clearTimeout(timer);
    try {
      const response = await PR.api(endpoint);
      if (seq === sequence) { tasks = response.tasks; paint(); }
    } catch (err) {
      if (seq === sequence && dialog.open) message(err.message);
    } finally {
      if (seq === sequence) timer = setTimeout(refresh, tasks.some(running) ? 1800 : 20000);
    }
  }
  entry.onclick = () => L.openCategoryMatch();
  window.addEventListener("pageshow", refresh);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})(window.PR);
