/* 跳转后能回去：点引用 [n]、“公式 (4)”、目录、笔记卡片这类跳到远处时，记下原来的位置，
   左下角出现“返回刚才读的地方”；浏览器的后退（Alt+←、鼠标侧键、手机返回手势）也能回去。跳了几次就能回几次。 */
(function (PR) {
  "use strict";
  const stack = [], forward = [];
  let position = history.state?.easyreadBack || 0;
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  let btn = null;
  let group = null, dismissed = false;
  let hit = null;  // 刚才点的是哪一段（点了这段里的 [n]、“公式 (4)”），回来时高亮的就是它
  document.addEventListener("pointerdown", (e) => {
    const b = e.target.closest && e.target.closest('#paper [id^="b-"]');
    hit = b ? { el: b, t: Date.now() } : null;
  }, true);

  /* 在跳转前调用：目标就在眼前（一屏以内）就不记 */
  PR.rememberSpot = function (target, origin) {
    const r = target.getBoundingClientRect();
    if (!origin && r.top > -innerHeight * 0.5 && r.bottom < innerHeight * 1.5) return;
    const from = origin?.closest('#paper [id^="b-"]') ||
      (hit && Date.now() - hit.t < 3000 && hit.el.isConnected ? hit.el : null);  // 从目录、笔记卡片跳的就没有
    hit = null;
    const id = from ? from.id.slice(2) : PR.readingBlock();
    const el = document.getElementById("b-" + id) || document.getElementById("b-head");
    forward.length = 0;
    stack.push({ id, targetId: target.id || "", off: el ? el.getBoundingClientRect().top : 0, y: scrollY, exact: !!from, origin });
    if (stack.length > 30) stack.shift();
    try {
      // 浏览器在 popstate 之后恢复滚动位置，会打断阅读器的平滑滚动。
      history.scrollRestoration = "manual";
      history.pushState({ easyreadBack: position + 1 }, "", location.href);
      position++;
    } catch (e) { /* file:// 下可能不让改历史 */ }
    dismissed = false;
    show();
  };

  // Keep same-paper return steps when a citation opens another paper.
  PR.snapshotJumpBack = () => stack.map(({id, off, y, exact}) => ({id, off, y, exact}));
  PR.restoreJumpBack = function (saved) {
    if (!Array.isArray(saved)) return;
    stack.length = 0;
    forward.length = 0;
    saved.slice(-30).forEach(s => {
      if (s && typeof s.id === "string" && Number.isFinite(s.off) && Number.isFinite(s.y)) stack.push(s);
    });
    if (stack.length) { dismissed = false; show(); }
  };

  function label() {
    const s = stack[stack.length - 1];
    const sec = s && PR.blockById[s.id] && PR.sectionOf ? PR.sectionOf(s.id) : "";
    return sec ? PR.t("返回刚才读的地方：{sec}", { sec }) : PR.t("返回刚才读的地方");
  }
  function show() {
    if (!btn) {
      group = PR.el("div", { class: "jump-back" });
      btn = PR.el("button", { class: "jump-back-go", type: "button", title: PR.t("回到跳转前的位置（浏览器后退也可以）") });
      btn.onclick = () => (history.state && history.state.easyreadBack ? history.back() : goBack());
      const close = PR.el("button", { class: "jump-back-close", type: "button", title: PR.t("关闭"), "aria-label": PR.t("关闭") });
      close.textContent = "×";
      close.onclick = () => { dismissed = true; group.hidden = true; };
      group.append(btn, close);
      document.body.appendChild(group);
    }
    btn.innerHTML = PR.icon("back", "sm") + "<span>" + PR.esc(label()) + "</span>" + (stack.length > 1 ? "<em>" + stack.length + "</em>" : "");
    group.hidden = dismissed;
  }
  function goBack() {
    const s = stack.pop();
    if (!s) return;
    forward.push(s);
    const el = document.getElementById("b-" + s.id);
    const instant = reducedMotion.matches;
    if (el && s.exact) {
      PR.centerOn(s.origin?.isConnected && s.origin.getClientRects().length ? s.origin : el, instant);
      el.classList.remove("flash"); void el.offsetWidth; el.classList.add("flash");
    } else if (el) PR.centerOn(el, instant, s.off);
    else window.scrollTo({ top: s.y, behavior: instant ? "instant" : "smooth" });
    if (stack.length) show(); else group.hidden = true;
  }
  window.addEventListener("popstate", e => {
    const next = e.state?.easyreadBack || 0;
    const delta = next - position;
    position = next;
    if (delta < 0 && stack.length) {
      for (let i = 1; i < -delta && stack.length > 1; i++) forward.push(stack.pop());
      goBack();
    } else if (delta > 0 && forward.length) {
      let s;
      for (let i = 0; i < delta && forward.length; i++) stack.push(s = forward.pop());
      let target = "";
      try { target = decodeURIComponent(location.hash.slice(1)); } catch { /* ignore malformed hash */ }
      target = target || s?.targetId || "";
      if (target) PR.jumpTo(target, { noBack: true, instant: reducedMotion.matches });
      dismissed = false;
      show();
    }
  });

  /* 自己滚回原处了，按钮就收起来 */
  window.addEventListener("scroll", PR.debounce(() => {
    const s = stack[stack.length - 1];
    if (!s || s.origin || !group || group.hidden) return;
    const el = document.getElementById("b-" + s.id);
    if (el && Math.abs(el.getBoundingClientRect().top - s.off) < innerHeight * 0.4) group.hidden = true;
  }, 300), { passive: true });
})(window.PR);
