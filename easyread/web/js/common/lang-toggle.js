/* 顶栏的界面语言按钮：写着当前语言（中 / 繁 / EN / KO）和一个下拉箭头，点开列出全部语言，选一种就切过去并刷新，再点一下按钮收起。
   “跟随系统”在设置 → 阅读 → 界面语言里选。离线单文件版没有服务存设置，不显示。 */
(function (PR) {
  "use strict";
  const btn = PR.$("#langBtn");
  if (!btn) return;
  if (location.protocol === "file:") { btn.hidden = true; return; }
  // 语言名用各自的写法，不跟随界面语言：看不懂当前界面的人也找得到自己的语言
  const LANGS = [["zh", "中", "简体中文", "zh-Hans"], ["zh-Hant", "繁", "繁體中文", "zh-Hant"], ["en", "EN", "English", "en"], ["ko", "KO", "한국어", "ko"]];  // i18n-ok 末项是这一行的 lang 属性
  const current = LANGS.find(([code]) => code === PR.lang) || LANGS[0];
  btn.innerHTML = "<span>" + current[1] + "</span>" + PR.icon("chevron", "sm");
  btn.title = PR.t("界面语言");
  btn.setAttribute("aria-label", btn.title);
  btn.setAttribute("aria-haspopup", "menu");
  async function choose(lang) {
    if (lang === PR.lang) return;
    btn.disabled = true;
    try {
      await PR.api("/api/prefs", { method: "POST", body: { ui: { lang } } });
      try { if (PR.lib && PR.lib.lastData) sessionStorage.setItem("easyread-lib-snap", JSON.stringify({ t: Date.now(), d: PR.lib.lastData })); } catch (e) { /* 存不下就普通刷新 */ }
      location.replace(location.href.split("#")[0]);  // 不用 reload：普通跳转才有淡入淡出（library.css 的 @view-transition）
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
    list.querySelectorAll("button").forEach((b, i) => {
      b.lang = LANGS[i][3];
      if (LANGS[i][0] === PR.lang) b.setAttribute("aria-current", "true");
    });
  }
  btn.onmousedown = (e) => { if (isOpen()) e.stopPropagation(); };  // 文档上的 mousedown 会先把菜单关掉，拦下来留给 click 收起
  btn.onclick = () => (isOpen() ? PR.closeMenu() : open());
})(window.PR);
