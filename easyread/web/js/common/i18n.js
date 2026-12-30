/* Read only trusted UI data embedded by the server or the offline exporter. */
window.PR = window.PR || {};
(function (PR) {
  "use strict";

  function embedded(id) {
    try { return JSON.parse(document.getElementById(id)?.textContent || "{}"); }
    catch (_) { return {}; }
  }
  const dict = embedded("pr-i18n");
  PR.catalog = embedded("pr-languages");
  const root = document.documentElement;
  PR.lang = root.lang === "zh-CN" ? "zh" : root.lang || "en";
  PR.langChoice = root.dataset.langChoice || "auto";
  PR.guideLanguage = root.dataset.guideLang || "";
  PR.target = root.dataset.target || "zh";
  PR.uiLanguages = (PR.catalog.ui || []).map(code => [code, PR.catalog.languages[code][0]]);
  PR.rtl = code => !!PR.catalog.rtl?.includes(code);
  PR.htmlLang = code => code === "zh" ? "zh-CN" : code || "";
  PR.locale = ({zh: "zh-CN", "zh-Hant": "zh-TW", en: "en-US", ko: "ko-KR"})[PR.lang] || PR.lang;

  const fill = (s, vars) => vars ? s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m)) : s;
  PR.t = (zh, vars) => fill(PR.lang !== "zh" && Object.hasOwn(dict, zh) ? dict[zh] : zh, vars);

  // The desktop tab strip, library and every reader embed their own dictionary.
  // Save pending edits before changing the preference or replacing any frames.
  PR.applyLanguageChanges = async function (commit) {
    let tabs;
    try { tabs = window.parent !== window && window.parent.easyreadTabs; }
    catch (_) { /* A cross-origin embed can refresh its own document only. */ }
    if (tabs?.reloadLanguage) return tabs.reloadLanguage(commit);
    PR.finishPanelNote?.();
    PR.autosaveNote?.flush();
    await PR.flushPrefs?.();
    if (await PR.flushProgress?.() === false) throw new Error(PR.t("尚未保存成功，请保持标签打开，稍后重试"));
    await commit();
    if (PR.lib) location.replace(location.href.split("#")[0]);
    else location.reload();
  };

  /* 写死在 HTML 里的中文：按原文整句对照替换，HTML 不用改 */
  const CJK = /[一-鿿]/;
  const ATTRS = ["placeholder", "title", "aria-label", "alt"];
  PR.translateDom = function (root) {
    if (PR.lang === "zh") return;
    root = root || document.body;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const raw = n.nodeValue, key = raw.trim();
      if (key && CJK.test(key) && dict[key] && !n.parentElement?.closest("script, style, [translate=no]")) n.nodeValue = raw.replace(key, () => dict[key]);
    }
    root.querySelectorAll("*").forEach((el) => ATTRS.forEach((a) => {
      const v = el.getAttribute(a);
      if (v && CJK.test(v) && dict[v.trim()]) el.setAttribute(a, dict[v.trim()]);
    }));
  };
  if (PR.lang !== "zh") {
    if (dict[document.title]) document.title = dict[document.title];
    if (document.body) PR.translateDom(document.body);
    else document.addEventListener("DOMContentLoaded", () => PR.translateDom(document.body));
  }
})(window.PR);
