/* The chat draft reuses the note editor's Markdown and math nodes. */
(function (PR) {
  "use strict";
  PR.createChatComposer = function (st, send) {
    let editor, root, activeMath;
    const parse = text => editor.markdown.parse(text);
    function mathView(display) {
      return (node, view, getPos) => {
        const dom = document.createElement(display ? "div" : "span");
        dom.dataset.type = display ? "block-math" : "inline-math";
        dom.contentEditable = "false";
        let field;
        function resize() {
          if (!field) return;
          if (display) { field.style.height = "auto"; field.style.height = field.scrollHeight + "px"; }
          else field.style.width = Math.max(2, field.value.length + 1) + "ch";
        }
        function edit(focus) {
          if (!field) {
            field = document.createElement(display ? "textarea" : "input");
            field.className = "ch-math-source"; field.value = node.attrs.latex;
            field.setAttribute("aria-label", PR.t("LaTeX 公式"));
            if (display) field.rows = 1;
            field.oninput = () => { activeMath = commit; resize(); };
            field.onfocus = () => { activeMath = commit; };
            field.onblur = commit;
            field.onkeydown = event => {
              if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
                event.preventDefault(); field.blur(); editor.commands.focus(getPos() + node.nodeSize);
              }
            };
            dom.replaceChildren(field); resize(); requestAnimationFrame(resize);
          }
          if (focus) { field.focus(); field.select(); }
        }
        function paint() {
          dom.dataset.latex = node.attrs.latex;
          let html;
          try { html = katex.renderToString(node.attrs.latex, { displayMode: display, throwOnError: true, strict: "ignore", trust: false }); }
          catch { edit(false); return; }
          field = null; dom.innerHTML = html;
        }
        function commit() {
          if (!field) return;
          if (activeMath === commit) activeMath = null;
          const tex = field.value, pos = getPos();
          if (typeof pos !== "number") return;
          if (tex !== node.attrs.latex) view.dispatch(view.state.tr.setNodeMarkup(pos, null, { ...node.attrs, latex: tex }));
          else paint();
        }
        dom.onclick = event => { if (event.target !== field) { event.preventDefault(); edit(true); } };
        paint();
        return {
          dom,
          update(next) {
            if (next.type !== node.type) return false;
            node = next; dom.dataset.latex = node.attrs.latex;
            if (field && document.activeElement === field) { field.value = node.attrs.latex; resize(); }
            else paint();
            return true;
          },
          stopEvent: event => !!field && field.contains(event.target),
          ignoreMutation: () => true,
          destroy() { if (activeMath === commit) activeMath = null; },
        };
      };
    }
    function mount(host) {
      if (!host) return;
      if (!editor) {
        root = document.createElement("div"); root.className = "ch-input-editor";
        const surface = document.createElement("div"); root.append(surface);
        editor = PR.noteLibraries.createEditor({
          element: surface, content: "", onChange: value => { st.draft = value; }, onSelection() {},
          onMathClick() {},
        });
        editor.setOptions({ editorProps: {
          ...editor.options.editorProps,
          nodeViews: { ...editor.view.props.nodeViews, inlineMath: mathView(false), blockMath: mathView(true) },
          attributes: { id: "chatInput", class: "ch-input", role: "textbox", "aria-multiline": "true",
            "aria-label": PR.t("提问，可粘贴图片") },
          handleKeyDown(view, event) {
            if (event.key === "Enter" && !event.shiftKey && !event.isComposing && !view.composing) {
              event.preventDefault(); send(read()); return true;
            }
            if (event.key === "Escape") view.dom.blur();
            return false;
          },
          handlePaste(view, event) {
            // File attachments continue to the chat's existing paste handler.
            if (Array.from(event.clipboardData?.items || []).some(item => item.kind === "file")) return false;
            const text = event.clipboardData?.getData("text/plain");
            if (!text) return false;
            event.preventDefault(); editor.commands.insertContent(parse(text).content); return true;
          },
          handleDrop() { return false; },
        } });
        editor.commands.setContent(parse(st.draft), { emitUpdate: false });
      }
      host.append(root);
      editor.view.dom.dataset.placeholder = st.images.length ? PR.t("补充问题，或直接发送图片…") : PR.t("输入问题，或粘贴截图…");
    }
    function read() { activeMath?.(); return editor ? editor.getMarkdown() : st.draft; }
    function write(text) {
      st.draft = text; activeMath = null;
      if (editor) editor.commands.setContent(parse(text), { emitUpdate: false });
    }
    return { mount, read, write, focus() { editor?.commands.focus(); } };
  };
})(window.PR);
