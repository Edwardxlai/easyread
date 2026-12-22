/* Zoom uses the original crop as its coordinate system, even after a sharper image arrives. */
(function (PR) {
  "use strict";
  const selector = "#paper .figure-media img, .media-preview .media-image img";
  function blockFor(img) {
    const host = img.closest("[data-media-block], .blk-figure");
    return host && PR.blockById[host.dataset.mediaBlock || host.dataset.id];
  }
  const translated = (img, b) => img.getAttribute("src") === PR.imageUrl(b.translated_image.src);
  let tip;
  function hide() { if (tip) tip.hidden = true; }
  function hint(e, img, layer, parent) {
    if (!layer?.regions || e.buttons) return hide();
    const rect = img.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width, y = (e.clientY - rect.top) / rect.height;
    const hit = layer.regions.find(([, [l,t,r,b]]) => l <= x && x <= r && t <= y && y <= b);
    if (!hit) return hide();
    if (!tip) {
      tip = document.createElement("div");
      tip.className = "figure-label-tip";
      tip.setAttribute("role", "tooltip");
    }
    if (tip.parentNode !== parent) parent.appendChild(tip);
    tip.textContent = hit[0];
    tip.hidden = false;
    tip.style.left = Math.max(8, Math.min(innerWidth - tip.offsetWidth - 8, e.clientX + 12)) + "px";
    tip.style.top = Math.max(8, e.clientY - tip.offsetHeight - 12) + "px";
  }
  function paperHint(e) {
    const img = e.target.closest?.(selector);
    if (!img) return;
    const b = blockFor(img);
    if (b?.translated_image && translated(img, b)) hint(e, img, b.translated_image, document.body);
  }
  document.addEventListener("pointermove", paperHint);
  document.addEventListener("pointerout", e => { if (e.target.matches?.(selector)) hide(); });
  document.addEventListener("scroll", hide, true);

  PR.figureDetail = function (dialog, image, viewport) {
    const sharp = new Map();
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
        hide();
        image.alt = show ? PR.t("译图") : PR.t("原图");
        image.src = sharp.get(src) || PR.imageUrl(src);
        current = src;
      }
      clearTimeout(timer);
      request = null;
      if (PR.store.mode !== "server" || !block.src.startsWith("figures/crop-") || (show && !layer.labels)) return;
      const target = parseFloat(image.style.width) * (window.devicePixelRatio || 1);
      const w = [1024, 2048, 3072, 4096].find(n => n >= target) || 4096;
      if (image.naturalWidth >= w || image.naturalWidth >= target) return;
      const url = "/p/" + PR.pid + "/figure-view?w=" + w + "&src=" + encodeURIComponent(src);
      timer = setTimeout(() => {
        const probe = request = new Image();
        probe.onload = () => {
          if (probe !== request || !dialog.open || probe.naturalWidth <= image.naturalWidth) return;
          sharp.set(src, url);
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
    const viewerHint = e => hint(e, image, showTranslation && !comparing && layer, dialog);
    viewport.addEventListener("pointermove", viewerHint);
    viewport.addEventListener("pointerup", e => { if (e.pointerType === "touch") viewerHint(e); });
    viewport.addEventListener("pointerleave", e => { if (e.pointerType !== "touch") hide(); });
    dialog.addEventListener("close", () => {
      hide();
      clearTimeout(timer);
      sharp.clear();
      request = block = layer = null;
    });
    return {
      start(source) {
        hide();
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
