/* 每条短线对应一条提问。面板重绘后，按新列表的实际位置标记当前轮次。 */
(function (PR) {
  "use strict";
  let layout;
  PR.mountChatTurns = function (panel, messages) {
    layout?.disconnect();
    const box = panel.querySelector("#chatList");
    const questions = [...box.querySelectorAll(":scope > .cm.user")];
    if (questions.length < 2) return;
    const top = i => questions[i].offsetTop - questions[0].offsetTop;
    const rail = document.createElement("nav"), tip = document.createElement("div");
    rail.className = "ch-turns";
    rail.setAttribute("aria-label", PR.t("问题目录"));
    tip.className = "ch-preview"; tip.hidden = true;
    tip.setAttribute("aria-hidden", "true");
    const label = document.createElement("small"), text = document.createElement("span");
    tip.append(label, text);
    const prompts = messages.filter(m => m.role === "user").map(m => (m.content || "").trim().slice(0, 120));
    let selected = -1, hot = -1;
    function hide() {
      if (hot < 0) return;
      tip.hidden = true;
      rail.querySelectorAll("[data-near]").forEach(b => delete b.dataset.near);
      hot = -1;
    }
    function preview(i) {
      hide();
      hot = i;
      const button = rail.children[i];
      for (let j = Math.max(0, i - 3); j <= Math.min(i + 3, rail.children.length - 1); j++)
        rail.children[j].dataset.near = Math.abs(j - i);
      label.textContent = PR.t("第 {n} 轮", { n: i + 1 });
      text.textContent = prompts[i];
      tip.hidden = false;
      const y = button.getBoundingClientRect().top - box.getBoundingClientRect().top + button.offsetHeight / 2;
      const half = tip.offsetHeight / 2 + 4;
      tip.style.top = Math.max(half, Math.min(box.clientHeight - half, y)) + "px";
    }
    prompts.forEach((prompt, i) => {
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("aria-label", PR.t("第 {n} 轮", { n: i + 1 }) + " " + prompt);
      button.onpointermove = e => { if (e.pointerType !== "touch" && hot !== i) preview(i); };
      button.onfocus = () => { if (button.matches(":focus-visible")) preview(i); };
      button.onblur = hide;
      button.onkeydown = e => {
        if (e.key === "Escape") hide();
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          rail.children[i + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
        }
      };
      button.onclick = e => {
        if (e.pointerType === "touch" && hot !== i) return preview(i);
        hide();
        // Leave enough room to align a short last turn only on an explicit jump.
        const target = top(i);
        const missing = target - (box.scrollHeight - box.clientHeight);
        if (missing > 0) box.style.paddingBottom = (parseFloat(getComputedStyle(box).paddingBottom) + missing) + "px";
        box.scrollTo({ top: target, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
      };
      rail.append(button);
    });
    rail.onpointerleave = e => { if (e.pointerType !== "touch") hide(); };
    rail.onscroll = hide;
    box.addEventListener("pointerdown", hide);
    box.parentElement.append(rail, tip);
    function mark(i) {
      if (selected === i) return;
      rail.children[selected]?.removeAttribute("aria-current");
      selected = i;
      const button = rail.children[i];
      button.setAttribute("aria-current", "true");
      if (hot < 0 && rail.scrollHeight > rail.clientHeight)
        rail.scrollTop = button.offsetTop - (rail.clientHeight - button.offsetHeight) / 2;
    }
    function update() {
      if (!box.clientHeight) return hide();
      let lo = 0, hi = questions.length;
      while (lo + 1 < hi) {
        const mid = (lo + hi) >> 1;
        if (top(mid) <= box.scrollTop + 1) lo = mid;
        else hi = mid;
      }
      mark(lo);
    }
    box.addEventListener("scroll", update);
    layout = new ResizeObserver(() => {
      box.parentElement.style.setProperty("--ch-gutter", (box.offsetWidth - box.clientWidth) + "px");
      update();
    });
    layout.observe(box);
  };
})(window.PR);
