/* 对话滚动位置只留在本机。切换标签时面板可能隐藏，重绘时列表会整个替换。 */
(function (PR) {
  "use strict";
  const key = () => "pr-chat-reading-" + PR.store.mode + "-" + PR.pid;
  const positionKey = t => key() + "/" + t.id;
  const positions = new WeakMap();
  let box, thread, questions, following = false;

  function last(threads) {
    const id = PR.ls.get(key(), null);
    return threads.some(t => t.id === id) ? id : null;
  }
  function remember() {
    if (!thread || !box.clientHeight || !questions.length) return;
    const index = current();
    positions.set(thread, { index, offset: box.scrollTop - top(index) });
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
  function restore() {
    if (!thread || !box.clientHeight || !questions.length) return;
    const pos = positions.get(thread) || (thread.id && !thread.local && PR.ls.get(positionKey(thread)));
    if (following) follow();
    else if (Number.isInteger(pos?.index) && questions[pos.index] && Number.isFinite(pos.offset)) {
      const target = top(pos.index) + pos.offset;
      // 面板变高或列表重绘后，短回答下方可能没有足够空间让原本置顶的问题回到顶部。
      const missing = target - (box.scrollHeight - box.clientHeight);
      if (Math.abs(pos.offset) <= 1 && missing > 0)
        box.style.paddingBottom = (parseFloat(getComputedStyle(box).paddingBottom) + missing) + "px";
      box.scrollTop = target;
    } else box.scrollTop = Math.min(top(questions.length - 1), box.scrollHeight - box.clientHeight);
  }
  function mount(list, t, startTurn, loaded) {
    if (thread !== t) {
      saveSoon.flush();
      pause();
    }
    box = list; thread = t;
    if (loaded) PR.ls.set(key(), t?.local ? null : t?.id || null);
    questions = t ? [...box.querySelectorAll(":scope > .cm.user")] : [];
    if (!questions.length) return;
    if (startTurn) following = true;
    box.addEventListener("wheel", pause, { passive: true });
    box.addEventListener("scroll", saveSoon);
    restore();
  }

  PR.chatReading = { last, remember, mount, pause, follow, leave, restore,
    forget(t) { PR.ls.del(positionKey(t)); } };
})(window.PR);
