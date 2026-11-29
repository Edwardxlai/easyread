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
      const button = '<button class="ch-pill' + (item.id === "standard" ? "" : " on") + '" data-c="style" data-style="' +
        PR.esc(item.id) + '"' + (st.streaming ? " disabled" : "") + ' aria-expanded="' + st.styleOpen + '" title="' +
        PR.esc(item.prompt) + '">' + PR.esc(item.name) + PR.icon("chevron", "sm") + '</button>';
      if (!st.styleOpen) return button;
      return button + '<div class="ch-menu">' + [...choices.values()].map(({ id, name, prompt }) => {
        const on = id === item.id;
        return '<button data-c="style-pick" data-s="' + PR.esc(id) + '" class="' + (on ? "on" : "") + '"><b>' +
          PR.esc(name) + (on ? '<span class="ch-model-check">✓</span>' : "") + '</b><small>' + PR.esc(prompt.slice(0, 120)) + '</small></button>';
      }).join("") + '<hr><button data-c="new-template">' + PR.icon("plus", "sm") + PR.t("新建模板") + '</button></div>';
    },
    create(onSave) {
      const dialog = PR.$("#chatTemplateDialog");
      if (dialog.open) return;
      const form = dialog.querySelector("form"), error = form.querySelector("[role=alert]");
      const submit = form.querySelector("[type=submit]"), cancel = form.querySelector("[data-cancel]");
      const id = PR.uid("custom-");
      form.reset();
      error.hidden = true;
      cancel.onclick = () => dialog.close();
      dialog.oncancel = event => { if (submit.disabled) event.preventDefault(); };
      form.onsubmit = async event => {
        event.preventDefault();
        if (submit.disabled) return;
        submit.disabled = cancel.disabled = true;
        try {
          const data = await PR.api("/api/chat/templates", { method: "POST", body: {
            id, name: form.elements.namedItem("name").value, prompt: form.elements.namedItem("prompt").value,
          } });
          PR.chatStyles.configure(data);
          PR.ls.set("easyread-answer-prompts-changed", id);
          dialog.close();
          onSave(id);
        } catch (err) {
          error.textContent = err.message;
          error.hidden = false;
        } finally {
          submit.disabled = cancel.disabled = false;
        }
      };
      dialog.showModal();
    },
  };
})(window.PR);
