/* The desktop button shares the window zoom used by Ctrl/Cmd +/-. */
(function (PR) {
  "use strict";
  const panel = PR.$("#libraryTypePanel");
  const desktop = window.easyreadDesktop;
  const key = "easyread-library-font-percent";
  const range = desktop?.windowZoom ? { min: 50, max: 200, step: 1 } : { min: 80, max: 150, step: 1 };
  const stored = PR.ls.get(key, 100);
  const current = Number.isFinite(stored) && stored >= range.min && stored <= range.max ? stored : 100;
  PR.$("#libraryTypeSlider").innerHTML = PR.typeSlider("zoom", PR.t("字号"), "%", current, range);
  const slider = panel.querySelector("input");
  const label = panel.querySelector("[data-rv]");

  function sync(percent) {
    slider.value = percent;
    label.textContent = percent + "%";
  }
  function apply(percent) {
    sync(percent);
    if (desktop?.windowZoom) return desktop.windowZoom(percent);
    document.documentElement.style.fontSize = (16 * percent / 100) + "px";
    PR.ls.set(key, percent);
  }
  if (desktop?.windowZoom) {
    const refresh = async () => {
      if (panel.matches(":popover-open")) sync(await desktop.windowZoom());
    };
    panel.addEventListener("toggle", refresh);
    window.addEventListener("resize", refresh);
  } else {
    apply(current);
  }
  slider.oninput = () => apply(slider.valueAsNumber);
  panel.querySelector("[data-reset-type]").onclick = () => apply(100);
})(window.PR);
