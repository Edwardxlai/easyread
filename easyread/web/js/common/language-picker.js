/* Keep native selects, including their mobile UI and form handlers. The adjacent
   search button also accepts endonyms, ISO/BCP 47 codes and accent-free queries. */
(function (PR) {
  "use strict";
  const fold = text => String(text).normalize("NFKD").toLowerCase()
    .replace(/[\p{M}\u0640\u200b-\u200f\u2066-\u2069]/gu, "")
    .replace(/[ی]/g, "ي").replace(/[ک]/g, "ك")
    .replace(/['’ʻʼ‘`]/g, "'").replace(/[\s_-]+/g, " ").trim();
  const entries = PR.TARGETS.map(([code, name]) => {
    const [native, english, chinese] = PR.catalog.languages[code];
    const alias = ({en:"英语", zh:"中文", "zh-Hant":"繁體中文"})[code]; // i18n-ok search aliases
    const aliases = Object.keys(PR.catalog.aliases || {}).filter(key => PR.catalog.aliases[key] === code);
    const searches = PR.catalog.searchAliases?.[code] || [];
    return {code, name, native, keys: [code, name, english, native, chinese, alias, ...aliases, ...searches].filter(Boolean).map(fold)};
  });
  PR.matchLanguages = query => {
    const q = fold(query);
    if (!q) return entries;
    const locale = /^[a-z]{2,3}(?:[-_][a-z0-9]{2,8})+$/i.test(query.trim()) ? PR.languageId?.(query) : "";
    return entries.map(row => {
      const rank = row.code === locale || row.keys.some(k => k === q) ? 0 : row.keys.some(k => k.startsWith(q)) ? 1
        : row.keys.some(k => k.includes(q)) ? 2 : 3;
      return {row, rank};
    }).filter(it => it.rank < 3).sort((a,b) => a.rank - b.rank).map(it => it.row);
  };
  PR.languageSearchButton = id => '<button type="button" class="btn icon language-search" data-language-picker="' +
    PR.esc(id) + '" aria-haspopup="dialog" title="' + PR.esc(PR.t("搜索语言")) + '" aria-label="' +
    PR.esc(PR.t("搜索语言")) + '">' + PR.icon("search", "sm") + "</button>";

  PR.sourceLanguageField = function (id, override, detected) {
    const known = PR.languageId(detected);
    const guide = captionLanguage();
    const auto = PR.t("自动"), local = PR.catalog.readingHelp?.[guide]?.labels.source[4];
    // Keep a wide enough select for the detected language. Native option
    // text can't contain <bdi>, so isolate the translated term here.
    const term = local && local !== auto ? "\u2068" + local + "\u2069" + (known ? "" : " · " + auto) : auto;
    const automatic = term + (known ? " · " + PR.targetName(known) : "");
    const hint = guide && !known ? ' title="' + PR.esc(PR.catalog.readingHelp[guide].source) + '"' : "";
    return '<div class="language-field"><select id="' + PR.esc(id) + '" class="input" data-source-language aria-label="' +
      PR.esc(PR.t("原文语言")) + '"' + hint + '>' + PR.opt([["",automatic], ...PR.TARGETS], override || "") + "</select>" +
      PR.languageSearchButton(id) + "</div>";
  };
  function guideDefault() {
    const viewer = location.protocol === "file:" ? PR.languageId(navigator.languages?.[0] || navigator.language) : "";
    const preferred = PR.guideLanguage || (PR.langChoice === "auto" && viewer);
    return PR.catalog.readingHelp?.[preferred]?.labels ? preferred : PR.lang;
  }
  function captionLanguage() {
    if (PR.langChoice !== "auto") return "";
    const id = guideDefault();
    return id && id !== PR.lang && !PR.catalog.ui.includes(id) ? id : "";
  }
  PR.controlGuide = () => {
    const id = captionLanguage();
    return id && {lang:PR.htmlLang(id), labels:PR.catalog.readingHelp[id].labels};
  };
  PR.htmlExportNotice = () => {
    const id = PR.langChoice === "auto" ? guideDefault() : PR.lang;
    const text = PR.catalog.readingHelp?.[id]?.htmlExport;
    return text && {text, lang:PR.htmlLang(id), dir:PR.rtl(id) ? "rtl" : "ltr"};
  };
  // When the OS language has a guide but no interface, put the reader's
  // term directly on common controls. Never infer an action from its text
  // or change a command, shortcut, native select value or saved preference.
  PR.guideCaptions = (root, items) => {
    const id = captionLanguage();
    if (!id) return;
    const labels = PR.catalog.readingHelp?.[id]?.labels;
    if (!labels) return;
    for (const [selector, topic, index] of items) {
      const el = root.querySelector(selector);
      const text = labels[topic]?.[index];
      if (!el || !text || el.textContent.trim() === text || el.querySelector(".guide-caption")) continue;
      el.append(PR.el("bdi", {class:"guide-caption", lang:PR.htmlLang(id), dir:PR.rtl(id)?"rtl":"ltr", text}));
    }
  };
  PR.readingGuideButton = () => {
    const id = guideDefault();
    const extra = id && id !== PR.lang ? ' · <bdi lang="' + PR.htmlLang(id) + '">' +
      PR.esc(PR.catalog.readingHelp[id].labels.source[0]) + '</bdi>' : "";
    return '<button type="button" class="linkish reading-guide-button" data-reading-guide aria-haspopup="dialog">' +
      '<span aria-hidden="true">?</span> ' + PR.esc(PR.t("阅读指南")) + extra + '</button>';
  };

  // Help stays independent of the interface, paper metadata and translation
  // preferences. An OS language without a full UI still gets its own guide.
  let lastGuide;
  PR.openReadingGuide = function (language) {
    const help = PR.catalog.readingHelp;
    if (!help || document.querySelector(".reading-guide")) return;
    if (language && Object.hasOwn(help, language)) lastGuide = language;
    const initial = lastGuide || guideDefault();
    const dlg = PR.el("dialog", {class:"language-picker reading-guide", "aria-labelledby":"guide-title"},
      '<div class="language-head"><strong id="guide-title">' + PR.esc(PR.t("阅读指南")) +
      '</strong><button type="button" class="btn icon" data-dismiss aria-label="' + PR.esc(PR.t("关闭")) +
      '">' + PR.icon("x") + '</button></div><div class="language-field"><select class="input" id="guideLanguage" ' +
      'aria-labelledby="guide-title"></select>' + PR.languageSearchButton("guideLanguage") + '</div>' +
      '<div class="guide-tips" aria-live="polite"></div>');
    const select = dlg.querySelector("select"), tips = dlg.querySelector(".guide-tips");
    for (const {code, native, name} of entries) {
      if (!help[code]) continue;
      const opt = PR.el("option", {value:code, dir:"auto", text:native + (name === native ? "" : " · " + name)});
      select.append(opt);
    }
    select.value = help[initial] ? initial : "en";
    const labels = {source:PR.t("原文语言"), target:PR.t("译成哪种语言"), search:PR.t("搜索"),
      annotate:PR.t("写笔记"), share:PR.t("导出")};
    function show() {
      const id = select.value;
      if (!help[id]) return;
      const dir = PR.rtl(id) ? "rtl" : "ltr";
      select.dir = dir;
      tips.replaceChildren(...Object.entries(labels).map(([key, label]) => {
        const row = PR.el("section", {"data-tip":key});
        const paragraph = PR.el("p", {lang:PR.htmlLang(id), dir});
        const words = help[id][key].split("Ctrl+F");
        paragraph.append(words[0]);
        if (words.length > 1) {
          paragraph.append(PR.el("kbd", {dir:"ltr", text:"Ctrl+F"}), words[1]);
        }
        const other = help[id].labels?.[key];
        const own = help[PR.lang]?.labels?.[key];
        if (id !== PR.lang && other && own) {
          // Pair the exact button on the current screen with the user's term.
          // A glossary is never used to change a preference or a command.
          const idx = {source:3, search:0, annotate:1, target:1, share:0}[key];
          const name = text => PR.el("bdi", {lang:PR.htmlLang(id), dir, text});
          const more = PR.el("details", {class:"guide-menu"});
          const summary = PR.el("summary");
          summary.append(PR.el("bdi", {text:label}));
          if (label !== other[idx]) summary.append(" · ", name(other[idx]));
          const pairs = PR.el("dl");
          own.forEach((text, i) => {
            const dt = PR.el("dt", {text}), dd = PR.el("dd");
            dd.append(name(other[i]));
            pairs.append(dt, dd);
          });
          more.append(summary, pairs);
          row.append(more, paragraph);
        } else {
          row.append(PR.el("strong", {text:label}), paragraph);
        }
        return row;
      }));
      tips.scrollTop = 0;
    }
    select.addEventListener("change", () => { lastGuide = select.value; show(); });
    dlg.addEventListener("keydown", e => e.stopPropagation());
    dlg.addEventListener("click", e => {
      if (e.target.closest("[data-dismiss]") || e.target === dlg) dlg.close();
    });
    dlg.addEventListener("close", () => dlg.remove(), {once:true});
    document.body.append(dlg);
    show();
    dlg.showModal();
  };

  function open(select) {
    if (!select || select.disabled) return;
    const source = select.hasAttribute("data-source-language");
    const guideLanguage = select.id === "guideLanguage";
    const title = guideLanguage ? PR.t("阅读指南") : source ? PR.t("原文语言") : PR.t("选择译文语言");
    const dlg = PR.el("dialog", {class: "language-picker", "aria-labelledby":"language-label"},
      '<div class="language-head"><strong id="language-label">' + PR.esc(title) +
      '</strong><button type="button" class="btn icon" data-dismiss aria-label="' + PR.esc(PR.t("关闭")) +
      '">' + PR.icon("x") + '</button></div><input class="input" type="search" dir="auto" aria-label="' +
      PR.esc(PR.t("搜索语言")) + '" placeholder="' + PR.esc(PR.t("按名称或语言代码搜索")) +
      '" autocomplete="off" spellcheck="false" role="combobox" aria-controls="language-results" aria-expanded="true" aria-autocomplete="list">' +
      '<div id="language-results" role="listbox"></div>');
    document.body.append(dlg);
    const search = dlg.querySelector("input"), list = dlg.querySelector("#language-results");
    const guide = captionLanguage();
    if (guide && !guideLanguage) {
      const tip = PR.el("p", {id:"language-tip", class:"picker-tip", lang:PR.htmlLang(guide),
        dir:PR.rtl(guide) ? "rtl" : "ltr", text:PR.catalog.readingHelp[guide][source ? "source" : "target"]});
      search.before(tip);
      search.setAttribute("aria-describedby", tip.id);
      search.placeholder = PR.catalog.languages[guide][0] + " · " + guide;
    }
    let rows, active;
    function activate(i) {
      list.querySelector(".active")?.classList.remove("active");
      active = Math.min(rows.length - 1, Math.max(0, i));
      const item = list.children[active];
      if (!item) return search.removeAttribute("aria-activedescendant");
      item.classList.add("active");
      search.setAttribute("aria-activedescendant", item.id);
      item.scrollIntoView({block: "nearest"});
    }
    function render() {
      rows = PR.matchLanguages(search.value);
      if (guideLanguage) rows = rows.filter(row => PR.catalog.readingHelp[row.code]);
      list.replaceChildren(...rows.map(({code, name, native}, i) => {
        const selected = select.value === code;
        return PR.el("div", {id:"language-opt-" + i, role:"option", "data-code":code, "aria-selected":String(selected)},
          '<span><bdi>' + PR.esc(name) + '</bdi>' + (name === native ? "" : ' <small lang="' + code + '"><bdi>' +
          PR.esc(native) + "</bdi></small>") + '</span><small dir="ltr">' + (selected ? "✓ " : "") + code + "</small>");
      }));
      if (!rows.length) list.append(PR.el("p", {class:"hint", text:PR.t("未找到匹配的语言")}));
      activate(search.value ? 0 : rows.findIndex(row => row.code === select.value));
    }
    function choose(code) {
      if (!code) return;
      select.value = code;
      dlg.close();
      select.dispatchEvent(new Event("change", {bubbles:true}));
    }
    dlg.addEventListener("close", () => dlg.remove(), {once:true});
    dlg.addEventListener("click", e => {
      if (e.target.closest("[data-dismiss]") || e.target === dlg) dlg.close();
      else choose(e.target.closest("[data-code]")?.dataset.code);
    });
    dlg.addEventListener("keydown", e => {
      e.stopPropagation();
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === "Enter" && e.target === search) { e.preventDefault(); choose(rows[active]?.code); }
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); activate(active + (e.key === "ArrowDown" ? 1 : -1)); }
    });
    search.oninput = render;
    dlg.showModal();
    render();
    search.focus();
  }
  document.addEventListener("click", event => {
    if (event.target.closest("[data-reading-guide]")) return PR.openReadingGuide();
    const button = event.target.closest("[data-language-picker]");
    if (button) open(document.getElementById(button.dataset.languagePicker));
  });
})(window.PR);
