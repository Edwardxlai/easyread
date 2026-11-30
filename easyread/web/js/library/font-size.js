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
  const slider = panel.querySelector("input[type=range]");
  const label = panel.querySelector("[data-rv]");
  const number = panel.querySelector("[data-zoom-percent]");
  const steps = panel.querySelectorAll("[data-zoom-step]");
  number.min = range.min;
  number.max = range.max;
  let applied = current, revision = 0;

  function sync(percent) {
    applied = percent;
    slider.value = percent;
    label.textContent = percent + "%";
    number.value = percent;
    for (const button of steps) {
      button.disabled = Number(button.dataset.zoomStep) < 0 ? percent <= range.min : percent >= range.max;
    }
  }
  function apply(percent) {
    revision++;
    percent = Number.isFinite(percent) ? Math.max(range.min, Math.min(range.max, Math.round(percent))) : applied;
    sync(percent);
    if (desktop?.windowZoom) return desktop.windowZoom(percent);
    document.documentElement.style.fontSize = (16 * percent / 100) + "px";
    PR.ls.set(key, percent);
  }
  if (desktop?.windowZoom) {
    sync(current);
    const refresh = async () => {
      if (!panel.matches(":popover-open")) return;
      const before = revision, percent = await desktop.windowZoom();
      if (before === revision && percent !== applied && document.activeElement !== number) sync(percent);
    };
    panel.addEventListener("toggle", refresh);
    window.addEventListener("resize", refresh);
  } else {
    apply(current);
  }
  slider.oninput = () => { label.textContent = slider.value + "%"; number.value = slider.value; };
  slider.onchange = () => apply(slider.valueAsNumber);
  number.onchange = () => apply(number.valueAsNumber);
  number.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); number.blur(); } };
  for (const button of steps) button.onclick = () => apply(applied + Number(button.dataset.zoomStep));
  panel.querySelector("[data-reset-type]").onclick = () => apply(100);
})(window.PR);
