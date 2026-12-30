/* The menu always uses native names so a reader can switch out of an unfamiliar UI. */
(function (PR) {
  "use strict";
  const btn = PR.$("#langBtn");
  if (!btn) return;
  if (location.protocol === "file:") { btn.hidden = true; return; }
  // 语言名用各自的写法，不跟随界面语言：看不懂当前界面的人也找得到自己的语言
  const LANGS = PR.uiLanguages.map(([code, name]) => [
    code, ({"zh":"中", "zh-Hant":"繁"})[code] || code.toUpperCase(), name, code === "zh" ? "zh-Hans" : code,  // i18n-ok
  ]);
  const current = LANGS.find(([code]) => code === PR.lang) || LANGS[0];
  btn.innerHTML = "<span>" + current[1] + "</span>" + PR.icon("chevron", "sm");
  btn.title = PR.t("界面语言");
  btn.setAttribute("aria-label", btn.title);
  btn.setAttribute("aria-haspopup", "menu");
  async function choose(lang) {
    if (lang === PR.lang) return;
    btn.disabled = true;
    try {
      await PR.applyLanguageChanges(async () => {
        await PR.api("/api/prefs", { method: "POST", body: { ui: { lang } } });
        try { if (PR.lib?.lastData) sessionStorage.setItem("easyread-lib-snap", JSON.stringify({ t: Date.now(), d: PR.lib.lastData })); } catch (e) { /* 存不下就普通刷新 */ }
      });
    } catch (e) {
      btn.disabled = false;
      PR.toast(PR.t("保存失败：{msg}", { msg: PR.esc(e.message) }));
    }
  }
  const isOpen = () => Boolean(PR.$('#ctxmenu.open [data-owner="lang"]'));
  function open() {
    PR.menu(btn, LANGS.map(([code, , name]) => ({ label: name, kbd: code === PR.lang ? "✓" : "", fn: () => choose(code) })));
    const list = PR.$("#ctxmenu .menu-list");
    list.dataset.owner = "lang";  // 菜单是共用的，下一个菜单会重画这个列表，标记随之消失
    const buttons = [...list.querySelectorAll("button")];
    buttons.forEach((b, i) => {
      b.lang = LANGS[i][3];
      b.dir = PR.rtl?.(LANGS[i][0]) ? "rtl" : "ltr";
      if (LANGS[i][0] === PR.lang) b.setAttribute("aria-current", "true");
    });
    let search, visible = buttons;
    if (PR.matchLanguages) {
      const frame = list.parentElement;
      search = PR.el("input", {class:"input ui-language-search", type:"search", autocomplete:"off",
        "aria-label": PR.t("搜索语言"), placeholder: PR.t("搜索语言"), dir:"auto"});
      const empty = PR.el("p", {class:"hint", role:"status", text:PR.t("未找到匹配的语言")});
      empty.hidden = true;
      list.append(empty);
      frame.insertBefore(search, list);
      const byCode = new Map(LANGS.map(([code], i) => [code, buttons[i]]));
      search.oninput = () => {
        const matches = search.value.trim() ? PR.matchLanguages(search.value) : null;
        visible = matches ? matches.map(row => byCode.get(row.code)).filter(Boolean) : buttons;
        if (matches?.length && PR.openReadingGuide && !byCode.has(matches[0].code)) {
          const guides = matches.filter(row => !byCode.has(row.code) && PR.catalog.readingHelp?.[row.code]?.labels);
          const links = [];
          for (const {code, native} of guides.slice(0, visible.length ? 1 : 6)) {
            const title = PR.catalog.readingHelp[code].labels.source[0];
            const entry = PR.el("button", {type:"button", class:"menu-guide", "data-guide-lang":code, role:"menuitem"});
            entry.append(PR.el("small", {text:PR.t("阅读指南")}),
              PR.el("bdi", {lang:code, dir:PR.rtl(code)?"rtl":"ltr", text:native + " · " + title}));
            entry.onclick = () => { PR.closeMenu(); btn.focus(); PR.openReadingGuide(code); };
            links.push(entry);
          }
          visible.unshift(...links);
        }
        buttons.forEach(b => { b.hidden = !visible.includes(b); });
        list.replaceChildren(...visible, ...buttons.filter(b=>b.hidden), empty);
        empty.hidden = Boolean(visible.length);
        list.scrollTop = 0;
      };
    }
    // The shared menu was measured before the scrollable language list acquired its owner.
    if (list.getBoundingClientRect) {
      const frame = list.parentElement, rect = btn.getBoundingClientRect();
      frame.style.top = Math.max(8, Math.min(rect.bottom + 4, innerHeight - frame.offsetHeight - 8)) + "px";
      const left = document.documentElement.dir === "rtl" ? rect.left : rect.right - frame.offsetWidth;
      frame.style.left = Math.max(8, Math.min(left, innerWidth - frame.offsetWidth - 8)) + "px";
    }
    const selected = list.querySelector?.("[aria-current]");
    selected?.focus({preventScroll: true});
    selected?.scrollIntoView({block: "nearest"});
    const keydown = event => {
      if (event.isComposing || event.keyCode === 229) return;
      if (event.key === "Escape") {
        event.preventDefault(); event.stopPropagation(); PR.closeMenu(); btn.focus(); return;
      }
      const typing = event.target === search, index = visible.indexOf(document.activeElement);
      if (typing && event.key === "Enter") { event.preventDefault(); visible[0]?.click(); return; }
      if (!typing && search && event.key.length === 1 && event.key !== " " && !event.metaKey && !event.ctrlKey && !event.altKey) {
        event.preventDefault(); search.focus(); search.value += event.key; search.oninput(); return;
      }
      if (typing && !["ArrowUp","ArrowDown"].includes(event.key)) return;
      const n = visible.length;
      const pos = {ArrowDown:(index+1)%n, ArrowUp:index < 1 ? n-1 : index-1, Home:0, End:n-1}[event.key];
      if (pos != null && n) { event.preventDefault(); event.stopPropagation(); visible[pos].focus(); }
    };
    list.onkeydown = keydown;
    if (search) search.onkeydown = keydown;
  }
  btn.onmousedown = (e) => { if (isOpen()) e.stopPropagation(); };  // 文档上的 mousedown 会先把菜单关掉，拦下来留给 click 收起
  btn.onclick = () => (isOpen() ? PR.closeMenu() : open());
})(window.PR);
