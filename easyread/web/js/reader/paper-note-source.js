/* Format selected Markdown in the textarea without round-tripping it through rich text. */
(function (PR) {
  "use strict";
  function toolbar() {
    const buttons = [
      ["heading", "H₂", PR.t("标题 2")], ["list", PR.icon("bulletList", "sm"), PR.t("无序列表")],
      ["bold", "<b>B</b>", PR.t("粗体")], ["italic", "<i>I</i>", PR.t("斜体")],
      ["quote", PR.icon("blockquote", "sm"), PR.t("引用块")],
    ];
    return '<div class="pn-md-format" role="group" aria-label="Markdown" hidden>' + buttons.map(([action, icon, name]) =>
      '<button type="button" class="btn sm" data-md-format="' + action + '" title="' + PR.esc(name) +
      '" aria-label="' + PR.esc(name) + '">' + icon + '</button>').join("") + "</div>";
  }

  function replace(ta, start, end, text, from, to) {
    ta.focus({ preventScroll: true });
    ta.setSelectionRange(start, end);
    // A native edit participates in the textarea's typing and undo history.
    if (!document.execCommand(text ? "insertText" : "delete", false, text)) {
      ta.setRangeText(text, start, end, "end");
      ta.dispatchEvent(new Event("input", { bubbles: true }));
    }
    ta.setSelectionRange(start + from, start + to);
  }

  function hasMark(left, right, mark) {
    const trailing = left.match(/\*+$/), leading = right.match(/^\*+/);
    const count = Math.min(trailing?.[0].length || 0, leading?.[0].length || 0);
    return mark === "**" ? count >= 2 : count % 2 === 1;
  }

  function formatInline(ta, start, end, mark) {
    const selected = ta.value.slice(start, end);
    if (hasMark(ta.value.slice(0, start), ta.value.slice(end), mark)) {
      replace(ta, start - mark.length, end + mark.length, selected, 0, selected.length);
      return;
    }
    if (!selected.trim()) {
      replace(ta, start, end, mark + selected + mark, mark.length, mark.length + selected.length);
      return;
    }
    const lines = selected.split("\n");
    const marked = word => word.length > 2 * mark.length && hasMark(word, word, mark);
    const remove = lines.filter(line => line.trim()).every(line => marked(line.trim()));
    const result = lines.map(line => line.replace(/\S(?:.*\S)?/, word => {
      if (remove) return word.slice(mark.length, -mark.length);
      return marked(word) ? word : mark + word + mark;
    })).join("\n");
    const inset = remove || lines.length > 1 ? 0 : mark.length;
    const from = lines.length > 1 ? 0 : result.length - result.trimStart().length + inset;
    const to = lines.length > 1 ? result.length : result.trimEnd().length - inset;
    replace(ta, start, end, result, from, to);
  }

  function format(ta, action) {
    const { value, selectionStart: start, selectionEnd: end } = ta;
    if (action === "bold" || action === "italic") {
      formatInline(ta, start, end, action === "bold" ? "**" : "*");
      return;
    }
    const prefix = { heading: "## ", list: "- ", quote: "> " }[action];
    const first = start ? value.lastIndexOf("\n", start - 1) + 1 : 0;
    // A selection ending at the start of the next line excludes that line.
    const until = end > start && value[end - 1] === "\n" ? end - 1 : end;
    const newline = value.indexOf("\n", until);
    const last = newline === -1 ? value.length : newline;
    const lines = value.slice(first, last).split("\n");
    const content = lines.filter(line => line.trim());
    const remove = content.length > 0 && content.every(line => line.trimStart().startsWith(prefix));
    const formatted = lines.map(line => {
      if (!line.trim() && lines.length > 1) return line;
      const body = line.trimStart(), indent = line.slice(0, line.length - body.length);
      if (remove) return indent + body.slice(prefix.length);
      if (body.startsWith(prefix)) return line;
      return indent + prefix + (action === "heading" ? body.replace(/^#{1,6}\s+/, "") : body);
    }).join("\n");
    const caret = Math.max(0, Math.min(formatted.length, start - first + formatted.length - (last - first)));
    replace(ta, first, last, formatted, start === end ? caret : 0, start === end ? caret : formatted.length);
  }
  PR.paperNoteSource = { toolbar, format };
})(window.PR);
