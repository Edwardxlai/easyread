/* Copy the displayed figure, or the full table as spreadsheet cells. */
(function (PR) {
  "use strict";
  async function png(image) {
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    canvas.getContext("2d").drawImage(image, 0, 0);
    return new Promise((resolve, reject) => canvas.toBlob(blob => {
      if (blob) resolve(blob);
      else reject(new Error(PR.t("图片未能加载，请查看原页")));
    }, "image/png"));
  }

  function tableText(block) {
    const {head, rows} = PR.tableParts(block);
    function cell(value) {
      const text = String(value ?? "").replace(/\u00a0/g, " ").replace(/[\t\r\n]+/g, " ");
      // Spreadsheet apps may otherwise execute a formula copied from a paper.
      return /^\s*[=+@-]/.test(text) && !/^\s*[+-]?\d+(?:[.,Ee+-]\d+)*%?\s*$/.test(text) ? "'" + text : text;
    }
    return [...head, ...rows].map(row => row.map(cell).join("\t")).join("\r\n");
  }

  PR.mediaExportItems = function (block, host, target) {
    if (!host || !block || !["figure", "table"].includes(block.type)) return [];
    const figure = block.type === "figure";
    const image = target?.closest("img") || [...host.querySelectorAll(".figure-media img, .media-image img")]
      .find(img => img.getClientRects().length && !img.hidden);
    if (figure && !image) return [];
    const filename = (block.type + "-" + (block.num || block.id)).replace(/[^\w.-]+/g, "_") + (figure ? ".png" : ".tsv");
    const label = figure ? PR.t("保存图片") : PR.t("保存表格");
    return [
      {label: figure ? PR.t("复制图片") : PR.t("复制表格"), icon: "copy", fn: async () => {
        try {
          if (figure) await navigator.clipboard.write([new ClipboardItem({"image/png": png(image)})]);
          else await navigator.clipboard.writeText(tableText(block));
          PR.toast(PR.t("已复制"));
        } catch { PR.toast(PR.t("复制失败，可用右键菜单保存文件")); }
      }},
      {label, icon: "download", fn: () => PR.openExportDialog({
        title: label, filename,
        prepare: () => figure ? png(image) : new Blob(["\ufeff", tableText(block)], {type: "text/tab-separated-values;charset=utf-8"}),
      })},
    ];
  };

  document.addEventListener("contextmenu", event => {
    const preview = event.target.closest(".media-preview[data-media-block]");
    if (!preview || getSelection().toString()) return;
    const block = PR.blockById[preview.dataset.mediaBlock];
    const items = PR.mediaExportItems(block, preview, event.target);
    if (block?.type === "figure" && PR.store.mode === "server" && PR.manageFigureImage) {
      items.push({label: PR.hasTranslatedFigure(block) ? PR.t("管理译图") : PR.t("添加译图"), icon: "upload", fn: () => PR.manageFigureImage(block.id)});
    }
    if (!items.length) return;
    event.preventDefault();
    PR.menu({x: event.clientX, y: event.clientY}, items);
  });
})(window.PR);
