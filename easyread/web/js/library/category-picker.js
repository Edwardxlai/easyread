/* Editable paper and folder fields in the library's classification dialog. */
(function (PR) {
  "use strict";
  PR.lib.categoryPicker = function (input, options, change, freeText = false) {
    const wrap = input.parentElement, toggle = wrap.querySelector("button");
    const menu = document.createElement("div");
    menu.className = "menu menu-list reading-font-list match-options";
    menu.id = input.id + "-options";
    menu.setAttribute("role", "listbox");
    menu.setAttribute("aria-label", toggle.getAttribute("aria-label"));
    wrap.append(menu);
    toggle.innerHTML = PR.icon("chevron", "sm");
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-controls", menu.id);
    input.setAttribute("aria-autocomplete", "list");
    let rows = [], active = -1, selected = null, listeners;

    function close() {
      listeners?.abort();
      listeners = null;
      menu.hidden = true;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
    }
    function position() {
      if (!input.getClientRects().length) return close();
      const r = wrap.getBoundingClientRect(), below = innerHeight - r.bottom - 12;
      const above = r.top - 12, flip = below < Math.min(210, menu.scrollHeight) && above > below;
      Object.assign(menu.style, {width: r.width + "px", left: r.left + "px",
        maxHeight: Math.min(244, Math.max(48, flip ? above : below)) + "px",
        top: flip ? "auto" : (r.bottom + 4) + "px", bottom: flip ? (innerHeight - r.top + 4) + "px" : "auto"});
    }
    function open(query = "") {
      const needle = query.trim().toLocaleLowerCase();
      rows = options().filter(row => (row.label + " " + (row.alt || "")).toLocaleLowerCase().includes(needle));
      active = -1;
      input.removeAttribute("aria-activedescendant");
      if (freeText && !needle) rows.unshift({create: true, label: "+ " + PR.t("新建分类…")});
      if (!rows.length && freeText) return close();
      menu.innerHTML = rows.map((row, i) => '<button type="button" tabindex="-1" role="option" id="' + menu.id + '-' + i +
        '" data-index="' + i + '" aria-selected="' + (row.key === selected) + '"><span>' + PR.esc(row.label) +
        '</span>' + (row.key === selected ? PR.icon("check", "sm") : "") + '</button>').join("") ||
        '<div class="font-empty" role="status">' + PR.t("未找到论文") + '</div>';
      menu.scrollTop = 0;
      menu.hidden = false;
      menu.classList.add("open");
      input.setAttribute("aria-expanded", "true");
      position();
      if (!listeners) {
        listeners = new AbortController();
        const opts = {signal: listeners.signal};
        window.addEventListener("resize", position, opts);
        document.addEventListener("scroll", e => { if (!menu.contains(e.target)) position(); }, {...opts, capture: true});
        input.closest("dialog").addEventListener("close", close, opts);
      }
    }
    function choose(i) {
      const row = rows[i];
      selected = row.create ? null : row.key;
      input.value = row.create ? "" : row.label;
      if (row.create) input.placeholder = PR.t("新分类名称");
      close();
      input.focus();
      change(selected);
    }
    input.onclick = () => {
      if (menu.hidden) { open(); input.select(); }
    };
    toggle.onmousedown = menu.onmousedown = e => e.preventDefault();
    toggle.onclick = () => {
      input.focus();
      if (menu.hidden) { open(); input.select(); } else close();
    };
    menu.onclick = e => {
      const row = e.target.closest("[data-index]");
      if (row) choose(Number(row.dataset.index));
    };
    input.onblur = close;
    input.oninput = () => {
      const value = input.value.trim();
      selected = options().find(row => row.label === value)?.key || null;
      change(freeText ? value : selected);
      open(value);
    };
    input.onkeydown = e => {
      if (e.isComposing || e.keyCode === 229) return;
      if (["ArrowDown", "ArrowUp"].includes(e.key)) {
        if (menu.hidden) open();
        if (rows.length) {
          menu.children[active]?.classList.remove("kb-on");
          active = Math.max(0, Math.min(rows.length - 1, active + (e.key === "ArrowDown" ? 1 : -1)));
          const row = menu.children[active];
          row.classList.add("kb-on");
          input.setAttribute("aria-activedescendant", row.id);
          row.scrollIntoView({block: "nearest"});
        }
      } else if (!menu.hidden && e.key === "Enter" && (active >= 0 || (!freeText && rows.length === 1))) {
        choose(active >= 0 ? active : 0);
      } else if (!menu.hidden && e.key === "Escape") close();
      else return;
      e.preventDefault(); e.stopPropagation();
    };
    close();
    return {set(value, key) { close(); input.value = value; selected = key; }};
  };
})(window.PR);
