/* 对话滚动位置只留在本机。切换标签时面板可能隐藏，重绘时列表会整个替换。 */
(function (PR) {
  "use strict";
  const key = () => "pr-chat-reading-" + PR.store.mode + "-" + PR.pid;
  const positionKey = t => key() + "/" + t.id;
  const positions = new WeakMap();
  let box, thread, questions, directory, following = false;
  const gutter = new ResizeObserver(() => {
    if (directory && box.clientHeight)
      box.parentElement.style.setProperty("--ch-gutter", (box.offsetWidth - box.clientWidth) + "px");
  });

  function last(threads) {
    const id = PR.ls.get(key(), null);
    return threads.some(t => t.id === id) ? id : null;
  }
  function remember() {
    if (!thread || !box.clientHeight || !questions.length) return;
    const index = current();
    positions.set(thread, { index, offset: box.scrollTop - top(index), aligned: !!box.style.paddingBottom });
  }
  function save() {
    remember();
    if (thread?.id && !thread.local && positions.has(thread)) PR.ls.set(positionKey(thread), positions.get(thread));
  }
  const saveSoon = PR.debounce(save, 200);
  window.addEventListener("pagehide", save);
  function pause() { following = false; }
  function leave() {
    pause();
    save();
    directory?.hide();
  }
  // Offset within a turn survives reflow of earlier turns.
  function top(i) { return questions[i].offsetTop - questions[0].offsetTop; }
  function current() {
    let lo = 0, hi = questions.length;
    while (lo + 1 < hi) {
      const mid = (lo + hi) >> 1;
      if (top(mid) <= box.scrollTop + 1) lo = mid;
      else hi = mid;
    }
    return lo;
  }
  function follow() {
    if (!following || !box.clientHeight) return;
    const limit = top(questions.length - 1);
    box.scrollTop = Math.min(limit, box.scrollHeight - box.clientHeight);
    if (box.scrollTop >= limit - 1) pause();
  }
  // Only an explicit jump may need extra space below a short final answer.
  function align(target, smooth) {
    const missing = target - (box.scrollHeight - box.clientHeight);
    if (missing > 0) box.style.paddingBottom = (parseFloat(getComputedStyle(box).paddingBottom) + missing) + "px";
    box.scrollTo({ top: target, behavior: smooth && !matchMedia("(prefers-reduced-motion: reduce)").matches ? "smooth" : "instant" });
  }
  function restore() {
    if (!thread || !box.clientHeight || !questions.length) return;
    const pos = positions.get(thread) || (thread.id && !thread.local && PR.ls.get(positionKey(thread)));
    if (following) follow();
    else if (Number.isInteger(pos?.index) && questions[pos.index] && Number.isFinite(pos.offset)) {
      const target = top(pos.index) + pos.offset;
      if (pos.aligned) align(target, false);
      else box.scrollTop = target;
    } else box.scrollTop = Math.min(top(questions.length - 1), box.scrollHeight - box.clientHeight);
    directory?.mark(current());
  }
  function mount(list, t, startTurn, loaded) {
    if (thread !== t) {
      saveSoon.flush();
      pause();
    }
    gutter.disconnect();
    box = list; thread = t; directory = null;
    if (loaded) PR.ls.set(key(), t?.local ? null : t?.id || null);
    questions = t ? [...box.querySelectorAll(":scope > .cm.user")] : [];
    if (!questions.length) return;
    if (questions.length > 1) {
      directory = createDirectory();
      gutter.observe(box);
    }
    if (startTurn) following = true;
    for (const event of ["wheel", "touchstart", "pointerdown", "keydown"]) {
      box.addEventListener(event, pause, { passive: true });
    }
    box.onscroll = () => {
      if (box !== list || !box.clientHeight) return;
      directory?.mark(current());
      saveSoon();
    };
    restore();
  }

  function createDirectory() {
    const rail = document.createElement("nav"), tip = document.createElement("div");
    rail.className = "ch-turns";
    rail.setAttribute("aria-label", PR.t("问题目录"));
    tip.className = "ch-preview"; tip.hidden = true;
    tip.setAttribute("aria-hidden", "true");
    const label = document.createElement("small"), text = document.createElement("span");
    tip.append(label, text);
    const prompts = thread.messages.filter(m => m.role === "user").map(m => (m.content || "").trim().slice(0, 120));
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
        pause(); hide();
        align(top(i), true);
      };
      rail.append(button);
    });
    rail.onpointerleave = e => { if (e.pointerType !== "touch") hide(); };
    rail.onscroll = hide;
    box.onpointerdown = hide;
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
    return { mark, hide };
  }
  PR.chatReading = { last, remember, mount, pause, follow, leave, restore,
    forget(t) { PR.ls.del(positionKey(t)); } };
})(window.PR);
