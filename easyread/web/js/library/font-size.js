/* The desktop button shares the window zoom used by Ctrl/Cmd +/-. */
(function (PR) {
  "use strict";
  const button = PR.$("#libraryFontBtn");
  const desktop = window.easyreadDesktop;
  const key = "easyread-library-font-percent";
  const presets = [80, 90, 100, 110, 125, 150];
  function apply(percent) {
    if (desktop?.windowZoom) return desktop.windowZoom(percent);
    document.documentElement.style.fontSize = (16 * percent / 100) + "px";
    PR.ls.set(key, percent);
  }
  const saved = () => {
    const percent = PR.ls.get(key, 100);
    return presets.includes(percent) ? percent : 100;
  };
  if (!desktop?.windowZoom) apply(saved());
  button.onclick = async () => {
    const current = desktop?.windowZoom ? await desktop.windowZoom() : saved();
    const sizes = [...new Set([...presets, current])].sort((a, b) => a - b);
    PR.menu(button, sizes.map(size => ({
      label: size + "%", kbd:size === current ? "✓" : "", fn:() => apply(size),
    })));
    PR.$("#ctxmenu button:has(.kbd)")?.focus();
  };
})(window.PR);
