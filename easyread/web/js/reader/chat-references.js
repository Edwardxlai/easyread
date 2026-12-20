/* Draft reference chips distinguish answer quotes from paper anchors. */
(function (PR) {
  "use strict";
  PR.createChatReferences = function (st, panel, render, focusInput, addFiles) {
  function addRef(anchor, quote) {
    quote = (quote || "").trim();
    if (!PR.blockById[anchor] && !(anchor === "head" && quote)) return false;
    if (st.refs.some((r) => r.anchor === anchor && r.quote === quote)) return false;
    st.refs = st.refs.filter((r) => !(r.anchor === anchor && !r.quote && quote)).concat({ anchor, quote });  // 同段先引整段、再选一句：换成那句
    return true;
  }
  function plainTex(t) {
    return (t || "").replace(/\$\$?([^$]*)\$\$?/g, (m, x) => x.replace(/\\([a-zA-Z]+)\s*/g, (y, name) => ({ mu: "μ", sigma: "σ", epsilon: "ε", alpha: "α", beta: "β", theta: "θ", pi: "π", sum: "Σ", mid: "|", succ: "≻", log: "log ", exp: "exp " })[name] || "").replace(/[{}\\^_]/g, ""));
  }
  function quoteLabel(quote) {
    const text = plainTex(quote).replace(/\*\*|`/g, "");
    return PR.t("「{q}」", { q: text.slice(0, 18) + (text.length > 18 ? "…" : "") });
  }
  function ctxLabel(c) {
    if (c?.kind === "answer") return PR.t("引用 AI 回答：") + quoteLabel(c.quote);
    if (!c || !PR.blockById[c.anchor]) return c?.anchor === "head" ? (c.quote || "").slice(0, 45) : "";
    const b = PR.blockById[c.anchor];
    if (b.type === "pdf") return PR.t("原文第 {n} 页", {n:b.page}) + (c.quote ? " · " + quoteLabel(c.quote) : "");
    if (b.type === "math" && !c.quote) return (PR.sectionOf ? PR.sectionOf(c.anchor) + " · " : "") + (b.tag ? PR.t("公式 ({tag})", { tag: b.tag }) : PR.t("一个公式"));
    const sec = PR.sectionOf ? PR.sectionOf(c.anchor) : "";
    return (sec ? sec + " · " : "") + quoteLabel(c.quote || PR.textFor(PR.blockKeys(b)[0] || b.id) || b.caption_zh || b.tex || "");
  }
  function refChip(r, i) {
    const label = ctxLabel(r);
    return '<span class="chip-ctx" title="' + PR.esc(r.kind === "answer" ? r.quote : label) + '">' + PR.icon(r.kind === "answer" ? "sparkle" : "link", "sm") + "<span>" + PR.esc(label) +
      '</span><button data-c="unref" data-i="' + i + '" title="' + PR.t("不带这段") + '">×</button></span>';
  }
  PR.chatQuote = text => {
    text = text.trim();
    if (!PR.canChat() || !text || st.refs.some(r => r.kind === "answer" && r.quote === text)) return;
    st.refs.push({ kind: "answer", quote: text });
    render(); focusInput();
  };
  function request(text, refs = st.refs) {
    const quotes = refs.filter(r => r.kind === "answer").map(r => PR.t("引用 AI 回答：") + "\n\n" + r.quote.split("\n").map(line => "> " + line).join("\n"));
    return { text: [text, ...quotes].filter(Boolean).join("\n\n"), refs: refs.filter(r => r.kind !== "answer") };
  }
  /* 把正文里选中的文字拖进问 AI 面板：变成一段引用，而不是一堆粘进来的字 */
  let dragRef = null;
  PR.beginChatDrag = ref => {
    dragRef = ref && PR.blockById[ref.anchor] ? { anchor: ref.anchor, quote: (ref.quote || "").trim().slice(0, 1000) } : null;
    if (dragRef && PR.chatOpen()) panel().classList.add("drop-ok");
  };
  PR.endChatDrag = () => { dragRef = null; panel().classList.remove("drop-ok", "drop-on"); };
  document.addEventListener("dragstart", (e) => {
    const sel = window.getSelection();
    const node = sel && sel.rangeCount && sel.getRangeAt(0).startContainer;
    const host = node && (node.nodeType === 1 ? node : node.parentElement).closest("#paper [id^='b-']");
    dragRef = host ? { anchor: host.id.slice(2), quote: sel.toString().trim().slice(0, 1000) } : null;
    if (dragRef && PR.chatOpen()) panel().classList.add("drop-ok");
  });
  document.addEventListener("dragend", () => { dragRef = null; panel().classList.remove("drop-ok", "drop-on"); });
  panel().addEventListener("dragover", (e) => { if (!dragRef && !Array.from(e.dataTransfer.types || []).includes("Files")) return; e.preventDefault(); e.dataTransfer.dropEffect = "copy"; panel().classList.add("drop-on"); });
  panel().addEventListener("dragleave", (e) => { if (!panel().contains(e.relatedTarget)) panel().classList.remove("drop-on"); });
  panel().addEventListener("drop", (e) => {
    if (e.dataTransfer.files?.length) {
      e.preventDefault();
      e.stopPropagation();
      panel().classList.remove("drop-ok", "drop-on");
      dragRef = null;
      return addFiles(Array.from(e.dataTransfer.files));
    }
    if (!dragRef) return;
    e.preventDefault();
    e.stopPropagation();
    panel().classList.remove("drop-ok", "drop-on");
    const { anchor, quote } = dragRef;
    dragRef = null;
    addRef(anchor, quote);
    render(); focusInput();
  }, true);
  return { add: addRef, chip: refChip, label: ctxLabel, request };
  };
})(window.PR);
