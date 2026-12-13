/* 阅读器 Aa、全局设置、字号快捷键和手机版导出共用的排版规则。 */
(function (PR) {
  "use strict";

  PR.TYPE_DEFAULTS = { fs: 21, measure: 35, lh: 1.9, font: "serif", customFont: "", latinFont: "", margin: true };
  PR.savedDockSide = prefs => prefs.dockSide ?? (PR.ls.get("easyread-dock-left", false) ? "left" : "right");
  PR.typeRanges = {
    fs: { min: 13, max: 28, step: 1 },
    measure: { min: 26, max: 50, step: 1 },
    lh: { min: 1.5, max: 2.4, step: 0.05 },
  };

  PR.typeSlider = function (key, label, unit, value, { min, max, step }) {
    const limits = ' min="' + min + '" max="' + max + '" step="' + step + '" value="' + value + '"';
    const button = (direction, name, disabled) => '<button type="button" data-step="' + direction +
      '" aria-label="' + name + '"' + (disabled ? " disabled" : "") + '>' + (direction < 0 ? "−" : "+") + '</button>';
    return '<div class="type-slider"><label for="range-' + key + '">' + label + '</label>' +
      button(-1, PR.t("减小{setting}", {setting: label}), value <= min) +
      '<input type="range" id="range-' + key + '" data-r="' + key + '"' + limits + '>' +
      button(1, PR.t("增大{setting}", {setting: label}), value >= max) +
      '<label class="type-value"><input type="number" inputmode="' + (step < 1 ? "decimal" : "numeric") +
      '" data-rv="' + key + '" aria-label="' + label + unit + '"' + limits + '></label></div>';
  };

  PR.fontCaption = function (name) {
    const chars = Array.from(name);
    const split = Math.ceil(chars.length * .6);
    return '<span>' + PR.esc(chars.slice(0, split).join('')) + '</span><span>' + PR.esc(chars.slice(split).join('')) + '</span>';
  };

  PR.readingFontField = function (prefs, latin = false) {
    const local = latin ? prefs.latinFont : prefs.font === "custom" && prefs.customFont;
    const sans = prefs.font === "sans";
    const text = local || (latin ? PR.t("跟随正文") : sans ? PR.t("黑体") : PR.t("宋体"));
    const value = PR.esc(text);
    const key = local ? "local:" + value : latin ? "inherit" : sans ? "sans" : "serif";
    const label = latin ? PR.t("西文与数字") : PR.t("字体");
    return '<span class="font-choice"><input class="input reading-font" type="text" role="combobox" aria-expanded="false" aria-autocomplete="list" ' +
      'aria-label="' + PR.esc(label) + '" placeholder="' + PR.esc(PR.t("搜索字体")) + '" autocomplete="off" spellcheck="false" ' +
      (latin ? 'data-latin ' : '') + 'data-choice="' + key + '" value="' + value + '" title="' + value + '">' +
      '<span class="font-caption" aria-hidden="true">' + PR.fontCaption(text) + '</span></span>';
  };

  // 即使选中的西文字体也含汉字，仍由正文字体绘制中日韩文字和标点。
  const latinFaces = new Map();
  function latinFamily(name) {
    if (typeof FontFace !== "function" || !document?.fonts) return CSS.escape(name);
    if (!latinFaces.has(name)) {
      const family = "EasyReadLatin" + latinFaces.size;
      const face = new FontFace(family, "local(" + JSON.stringify(name) + ")", {
        unicodeRange: "U+0020-007E, U+00A0-024F, U+0300-036F, U+1E00-1EFF",
      });
      document.fonts.add(face);
      latinFaces.set(name, family);
    }
    return latinFaces.get(name);
  }

  function fontStack(prefs, fallback) {
    const latin = prefs.latinFont?.trim();
    const body = prefs.font === "custom" && prefs.customFont?.trim();
    return (latin ? latinFamily(latin) + ", " : "") + (body ? CSS.escape(body) + ", " : "") + fallback;
  }

  PR.readingFontPreview = function (prefs) {
    const stack = prefs && fontStack(prefs, prefs.font === "sans" ? "var(--sans-zh)" : "var(--serif-zh)");
    const style = stack ? ' style="font-family:' + PR.esc(stack) + '"' : '';
    return '<div class="reading-font-preview"' + style + '>' + PR.t("准确率 Accuracy 93.2%") + '</div>';
  };

  PR.applyReadingFont = (prefs, root) => {
    const sans = prefs.font === "sans";
    for (const [key, fallback, alternate] of [
      ["--reader-zh", "var(--serif-zh)", "var(--sans-zh)"],
      ["--reader-en", "var(--serif-en)", "var(--sans-en)"],
      ["--reader-table", "var(--serif-en), var(--serif-zh)", "var(--sans-en), var(--sans-zh)"],
    ]) {
      if (sans || prefs.font === "custom" || prefs.latinFont) root.style.setProperty(key, fontStack(prefs, sans ? alternate : fallback));
      else root.style.removeProperty(key);
    }
  };

  PR.typeValues = function (key) {
    const { min, max, step } = PR.typeRanges[key];
    const steps = Math.round((max - min) / step);
    return Array.from({ length: steps + 1 }, (_, i) => Number((min + i * step).toFixed(2)));
  };

  PR.clampFontSize = function (size) {
    const { min, max } = PR.typeRanges.fs;
    return Math.min(max, Math.max(min, size));
  };
})(window.PR);
