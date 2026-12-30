/* The composer resolves saved template IDs against the current settings.
   Past messages retain the template name used for that answer. */
(function (PR) {
  "use strict";
  const builtins = [
    ["standard", PR.t("标准回答")],
    ["ste100", PR.t("简明回答")],
    ["xray", PR.t("精读")],
  ];
  const initial = new Map(builtins.map(([id, name]) => [id, { id, name }]));
  let choices = new Map(initial);
  const resolve = id => choices.has(id) ? id : "standard";
  PR.chatStyles = {
    resolve,
    configure(settings) {
      choices = new Map(initial);
      for (const row of settings?.templates || []) choices.set(row.id, row);
      return resolve(settings?.default);
    },
    name(id) { return choices.get(id)?.name || ""; },
    picker(st) {
      const item = choices.get(resolve(st.answerStyle));
      const button = '<button class="ch-pill ch-style' + (item.id === "standard" ? "" : " on") + '" data-c="style" data-style="' +
        PR.esc(item.id) + '"' + (st.streaming ? " disabled" : "") + ' aria-expanded="' + st.styleOpen + '" title="' +
        PR.esc(PR.t("回答模板")) + '"><span dir="auto">' + PR.esc(item.name) + '</span>' + PR.icon("chevron", "sm") + '</button>';
      if (!st.styleOpen) return button;
      return button + '<div class="ch-menu ch-style-menu">' + [...choices.values()].map(({ id, name }) => {
        const on = id === item.id;
        return '<button data-c="style-pick" aria-pressed="' + on + '" data-s="' + PR.esc(id) + '"><span dir="auto">' +
          PR.esc(name) + '</span>' + (on ? PR.icon("check", "sm") : "") + '</button>';
      }).join("") + '<hr><button data-c="manage-templates">' + PR.t("模板管理") + '</button></div>';
    },
    manage(activeStyle, defaultStyle, onChange) {
      const dialog = PR.$("#chatTemplateDialog");
      if (dialog.open) return;
      const find = selector => dialog.querySelector(selector);
      const form = find("form"), overview = find("[data-overview]"), title = find("h2");
      const name = form.elements.namedItem("name"), prompt = form.elements.namedItem("prompt");
      const error = find("[role=alert]"), remove = find("[data-delete]"), add = find("[data-add]");
      const custom = find("[data-custom]");
      const detail = find("[data-detail]"), back = find("[data-back]"), copy = find("[data-copy]");
      let editing, id, busy = false, viewing = null, prompts;

      function row(t, builtin) {
        const status = [];
        if (t.id === resolve(activeStyle)) status.push(PR.t("当前使用"));
        if (t.id === resolve(defaultStyle)) status.push(PR.t("新对话默认"));
        return '<li><button type="button" ' + (builtin ? "data-view" : "data-edit") + '="' + PR.esc(t.id) + '">' +
          '<span dir="auto">' + PR.esc(t.name) + '</span><small>' + status.join(" · ") + "</small>" + PR.icon("back", "sm") + "</button></li>";
      }

      function showList() {
        title.textContent = PR.t("模板管理");
        find("[data-builtins]").innerHTML = builtins.map(([key]) => row(choices.get(key), true)).join("");
        PR.guideCaptions?.(dialog, [
          ["[data-view=standard] > span", "target", 11], ["[data-view=ste100] > span", "target", 12],
          ["[data-view=xray] > span", "target", 13],
        ]);
        custom.innerHTML = [...choices.values()].filter(t => t.id.startsWith("custom-")).map(t => row(t, false)).join("");
        detail.hidden = back.hidden = true;
        form.hidden = true; overview.hidden = false; error.hidden = true;
        if (dialog.open) (find('[data-view="' + viewing + '"]') || add).focus();
        viewing = null;
      }
      async function inspect(key) {
        viewing = key;
        const text = find("[data-prompt]");
        title.textContent = choices.get(key).name;
        back.hidden = detail.hidden = false;
        overview.hidden = form.hidden = error.hidden = true;
        copy.disabled = true;
        text.textContent = PR.t("加载中…");
        back.focus();
        try {
          prompts ||= await PR.api("/api/p/" + encodeURIComponent(PR.pid) + "/answer-templates");
          if (!dialog.open || viewing !== key) return;
          text.textContent = prompts[key].trim();
          text.scrollTop = 0;
          copy.disabled = false;
        } catch (err) {
          if (!dialog.open || viewing !== key) return;
          text.textContent = "";
          error.textContent = err.message; error.hidden = false;
        }
      }
      function edit(template, source) {
        editing = template;
        id = template?.id || PR.uid("custom-");
        title.textContent = template ? PR.t("编辑模板") : PR.t("新建模板");
        name.value = template?.name || (source ? PR.t("{name}（副本）", { name: choices.get(source).name }) : "");
        prompt.value = template?.prompt || (source ? prompts[source].trim() : "");
        remove.hidden = !template;
        overview.hidden = detail.hidden = error.hidden = true;
        form.hidden = back.hidden = false;
        name.focus();
        name.select();
      }
      async function save(action) {
        if (busy) return;
        busy = true;
        dialog.querySelectorAll("button, input, textarea").forEach(node => node.disabled = true);
        try {
          const body = { action, id, previous: editing };
          if (action !== "delete") Object.assign(body, { name: name.value, prompt: prompt.value });
          PR.chatStyles.configure(await PR.api("/api/chat/templates", { method: "POST", body }));
          PR.ls.set("easyread-answer-prompts-changed", PR.uid());
          onChange();
          showList();
        } catch (err) {
          error.textContent = err.message;
          error.hidden = false;
        } finally {
          busy = false;
          dialog.querySelectorAll("button, input, textarea").forEach(node => node.disabled = false);
          if (!overview.hidden) add.focus();
        }
      }
      add.onclick = () => edit(null);
      back.innerHTML = PR.icon("back", "sm");
      back.onclick = showList;
      copy.onclick = () => edit(null, viewing);
      find("[data-builtins]").onclick = event => {
        const button = event.target.closest("[data-view]");
        if (button) inspect(button.dataset.view);
      };
      custom.onclick = event => {
        const button = event.target.closest("[data-edit]");
        if (button) edit(choices.get(button.dataset.edit));
      };
      find("[data-close]").onclick = () => dialog.close();
      find("[data-cancel]").onclick = showList;
      dialog.oncancel = event => {
        if (busy || overview.hidden) event.preventDefault();
        if (!busy && overview.hidden) showList();
      };
      dialog.onclose = () => {
        viewing = null;
        PR.$('[data-c="style"]')?.focus();
      };
      remove.onclick = async () => {
        if (await PR.confirm({ title: PR.t("删除「{name}」？", { name: editing.name }), ok: PR.t("删除"), danger: true })) {
          await save("delete");
        }
      };
      form.onsubmit = async event => {
        event.preventDefault();
        await save(editing ? "update" : "create");
      };
      showList();
      dialog.showModal();
    },
  };
})(window.PR);
