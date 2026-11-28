/* Settings → Ask AI. Edits stay in the dialog until Save. */
(function (PR) {
  "use strict";
  function draft(s) {
    if (!s.promptDraft) s.promptDraft = structuredClone(s.cfg.answer_prompts || { default: "standard", templates: [] });
    return s.promptDraft;
  }
  function rowHtml(row) {
    return '<div class="settings-sec answer-template" data-template="' + PR.esc(row.id) + '">' +
      '<label class="field"><span>' + PR.t("模板名称") + '</span><input class="input" data-name value="' + PR.esc(row.name) + '"></label>' +
      '<label class="field"><span>' + PR.t("提示词") + '</span><textarea class="input" rows="3" data-prompt placeholder="' +
      PR.t("例如：先给结论，再用一个能手算的例子解释公式。") + '">' + PR.esc(row.prompt) + '</textarea></label>' +
      '<button type="button" class="btn sm" data-remove-template>' + PR.t("删除模板") + '</button></div>';
  }
  function sync(s, dlg) {
    const select = dlg.querySelector("[data-default-style]");
    if (!select) return;
    const data = draft(s);
    data.default = select.value;
    for (const el of dlg.querySelectorAll("[data-template]")) {
      const row = data.templates.find(t => t.id === el.dataset.template);
      row.name = el.querySelector("[data-name]").value;
      row.prompt = el.querySelector("[data-prompt]").value;
      const option = Array.from(select.options).find(o => o.value === row.id);
      if (option) option.textContent = row.name.trim() || PR.t("未命名模板");
    }
  }
  PR.settingsTabs.prompts = {
    render(s) {
      const data = draft(s);
      const choices = [["standard", PR.t("标准回答")], ["ste100", PR.t("简明回答")], ["xray", PR.t("精读")],
        ...data.templates.map(t => [t.id, t.name.trim() || PR.t("未命名模板")])];
      return '<label class="field"><span>' + PR.t("新对话默认回答方式") + '</span><select class="input" data-default-style>' +
        PR.opt(choices, data.default) + '</select></label><h4 class="set-h">' + PR.t("自定义回答提示词") + '</h4>' +
        data.templates.map(rowHtml).join("") + '<button class="btn sm" data-add-template>' + PR.t("添加模板") + '</button>';
    },
    sync,
    change(e, s, dlg) { sync(s, dlg); },
    click(e, s, dlg) {
      const add = e.target.closest("[data-add-template]");
      const remove = e.target.closest("[data-remove-template]");
      if (!add && !remove) return false;
      sync(s, dlg);
      const data = draft(s);
      if (add) {
        const id = "custom-" + Array.from(crypto.getRandomValues(new Uint32Array(3)), n => n.toString(16).padStart(8, "0")).join("");
        data.templates.push({ id, name: "", prompt: "" });
        requestAnimationFrame(() => dlg.querySelector('[data-template="' + id + '"] [data-name]')?.focus());
      } else {
        const id = remove.closest("[data-template]").dataset.template;
        data.templates = data.templates.filter(t => t.id !== id);
        if (data.default === id) data.default = "standard";
      }
      return true;
    },
  };
})(window.PR);
