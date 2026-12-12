/* Copy selected prose with complete TeX, independently of highlight offsets. */
(function (PR) {
  "use strict";
  PR.mathSelectionRange = range => {
    const copy = range.cloneRange();
    const element = node => node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
    const start = element(range.startContainer)?.closest(".katex");
    const end = element(range.endContainer)?.closest(".katex");
    if (start) copy.setStartBefore(start.closest(".katex-display") || start);
    if (end) copy.setEndAfter(end.closest(".katex-display") || end);
    return copy;
  };
  PR.selectionMarkdown = range => {
    function text(node) {
      if (node.nodeType === Node.TEXT_NODE) return node.textContent;
      if (node.matches?.(".katex-display, .katex")) {
        const tex = node.querySelector('annotation[encoding="application/x-tex"]')?.textContent;
        if (tex) return node.matches(".katex-display") ? "\n$$" + tex + "$$\n" : "$" + tex + "$";
      }
      if (node.matches?.(".katex-mathml, button, .stale-tag")) return "";
      if (node.nodeName === "BR") return "\n";
      if (node.nodeName === "PRE" || node.nodeName === "CODE") {
        const value = node.textContent;
        const width = Math.max(node.nodeName === "PRE" ? 3 : 1, ...[...value.matchAll(/`+/g)].map(m => m[0].length + 1));
        const fence = "`".repeat(width);
        return node.nodeName === "PRE" ? "\n" + fence + "\n" + value + "\n" + fence + "\n" : fence + value + fence;
      }
      const value = [...node.childNodes].map(text).join("");
      return value + (/^(P|DIV|LI|H[1-6]|BLOCKQUOTE|PRE)$/.test(node.nodeName) ? "\n" : "");
    }
    return text(PR.mathSelectionRange(range).cloneContents()).trim();
  };
})(window.PR);
