/* The composer resolves saved template IDs against the current settings.
   Past messages retain the template name used for that answer. */
(function (PR) {
  "use strict";
  const builtins = [
    ["standard", PR.t("标准回答"), PR.t("标准回答：直接、具体，能举例就举例。")],
    ["ste100", PR.t("简明回答"), PR.t("简明回答：短句、一句只讲一件事、步骤分条列出，数字和前提条件一个不丢。")],
    ["xray", PR.t("精读"), PR.t("精读：解释设计动机、推导公式、核对实验依据；没有报告的内容明确说明。")],
  ];
  let choices = new Map(builtins.map(([id, name, prompt]) => [id, { id, name, prompt }]));
  const resolve = id => choices.has(id) ? id : "standard";
  PR.chatStyles = {
    resolve,
    configure(settings) {
      choices = new Map(builtins.map(([id, name, prompt]) => [id, { id, name, prompt }]));
      for (const row of settings?.templates || []) choices.set(row.id, row);
      return resolve(settings?.default);
    },
    name(id) { return choices.get(id)?.name || ""; },
    picker(st) {
      const item = choices.get(resolve(st.answerStyle));
      const button = '<button class="ch-pill ch-style' + (item.id === "standard" ? "" : " on") + '" data-c="style" data-style="' +
        PR.esc(item.id) + '"' + (st.streaming ? " disabled" : "") + ' aria-expanded="' + st.styleOpen + '" title="' +
        PR.esc(PR.t("回答模板")) + '"><span>' + PR.esc(item.name) + '</span>' + PR.icon("chevron", "sm") + '</button>';
      if (!st.styleOpen) return button;
      return button + '<div class="ch-menu ch-style-menu">' + [...choices.values()].map(({ id, name }) => {
        const on = id === item.id;
        return '<button data-c="style-pick" aria-pressed="' + on + '" data-s="' + PR.esc(id) + '"><span>' +
          PR.esc(name) + '</span>' + (on ? PR.icon("check", "sm") : "") + '</button>';
      }).join("") + '<hr><button data-c="manage-templates">' + PR.t("模板管理") + '</button></div>';
    },
    manage(onChange) {
      const dialog = PR.$("#chatTemplateDialog");
      if (dialog.open) return;
      const find = selector => dialog.querySelector(selector);
      const form = find("form"), overview = find("[data-overview]"), title = find("h2");
      const name = form.elements.namedItem("name"), prompt = form.elements.namedItem("prompt");
      const error = find("[role=alert]"), remove = find("[data-delete]"), add = find("[data-add]");
      const custom = find("[data-custom]");
      let editing, id, busy = false;

      function showList() {
        title.textContent = PR.t("模板管理");
        find("[data-builtins]").innerHTML = builtins.map(([, label, hint]) =>
          '<li title="' + PR.esc(hint) + '">' + PR.esc(label) + '</li>').join("");
        custom.innerHTML = [...choices.values()].filter(t => t.id.startsWith("custom-")).map(t =>
          '<li><button type="button" data-edit="' + PR.esc(t.id) + '"><span>' + PR.esc(t.name) +
          '</span>' + PR.icon("edit", "sm") + '</button></li>').join("");
        form.hidden = true; overview.hidden = false; error.hidden = true;
        if (dialog.open) add.focus();
      }
      function edit(template) {
        editing = template;
        id = template?.id || PR.uid("custom-");
        title.textContent = PR.t(template ? "编辑模板" : "新建模板");
        name.value = template?.name || "";
        prompt.value = template?.prompt || "";
        remove.hidden = !template;
        overview.hidden = true; form.hidden = false; error.hidden = true;
        name.focus();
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
      custom.onclick = event => {
        const button = event.target.closest("[data-edit]");
        if (button) edit(choices.get(button.dataset.edit));
      };
      find("[data-close]").onclick = () => dialog.close();
      find("[data-cancel]").onclick = showList;
      dialog.oncancel = event => { if (busy) event.preventDefault(); };
      dialog.onclose = () => PR.$('[data-c="style"]')?.focus();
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
