/* Zoom uses the original crop as its coordinate system, even after a sharper image arrives. */
(function (PR) {
  "use strict";
  function blockFor(img) {
    const host = img.closest("[data-media-block], .blk-figure");
    return host && PR.blockById[host.dataset.mediaBlock || host.dataset.id];
  }
  const translated = (img, b) => img.getAttribute("src") === PR.imageUrl(b.translated_image.src);
  PR.figureDetail = function (dialog, image) {
    let sharp;
    let block, layer, showTranslation, comparing, timer, request, current;
    const toggle = PR.el("button", {class: "btn sm line"});
    const hold = PR.el("button", {class: "btn sm line"}, PR.t("按住看原图"));
    dialog.querySelector(".grow").before(toggle, hold);
    function update() {
      if (!block) return;
      const show = showTranslation && !comparing;
      toggle.textContent = showTranslation ? PR.t("查看原图") : PR.t("查看译图");
      hold.hidden = !showTranslation;
      const src = show ? layer.src : block.src;
      if (current !== src) {
        image.alt = show ? PR.t("译图") : PR.t("原图");
        image.src = (!show && sharp) || PR.imageUrl(src);
        current = src;
      }
      clearTimeout(timer);
      request = null;
      // Only the original can be re-rendered from PDF. Never replace a generated image.
      if (show || PR.store.mode !== "server" || !block.src.startsWith("figures/crop-")) return;
      const target = parseFloat(image.style.width) * (window.devicePixelRatio || 1);
      const w = [1024, 2048, 3072, 4096].find(n => n >= target) || 4096;
      if (image.naturalWidth >= w || image.naturalWidth >= target) return;
      const url = "/p/" + PR.pid + "/figure-view?w=" + w + "&src=" + encodeURIComponent(src);
      timer = setTimeout(() => {
        const probe = request = new Image();
        probe.onload = () => {
          if (probe !== request || !dialog.open || probe.naturalWidth <= image.naturalWidth) return;
          sharp = url;
          image.src = url;
        };
        probe.src = url; // On failure leave the existing image and scroll position untouched.
      }, 130);
    }
    function compare(on) {
      if (!layer || !showTranslation || comparing === on) return;
      comparing = on;
      update();
    }
    toggle.addEventListener("click", () => {
      showTranslation = !showTranslation;
      comparing = false;
      update();
    });
    hold.addEventListener("pointerdown", e => {
      hold.setPointerCapture(e.pointerId);
      compare(true);
    });
    hold.addEventListener("lostpointercapture", () => compare(false));
    window.addEventListener("blur", () => compare(false));
    document.addEventListener("keyup", e => { if (dialog.open && e.key === " ") compare(false); }, true);
    dialog.addEventListener("close", () => {
      clearTimeout(timer);
      request = block = layer = sharp = null;
    });
    return {
      start(source) {
        block = blockFor(source);
        layer = block && PR.hasTranslatedFigure(block) ? block.translated_image : null;
        showTranslation = !!layer && translated(source, block);
        comparing = false;
        toggle.hidden = !layer;
        hold.hidden = !showTranslation;
        current = showTranslation ? layer.src : block?.src;
      },
      update, compare,
    };
  };
})(window.PR);
