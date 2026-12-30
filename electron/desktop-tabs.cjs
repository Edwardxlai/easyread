// The desktop shell owns reader tabs; native IPC remains in its main frame.
function shellUrl(base, target) {
  const url = new URL('/web/tabs.html', base);
  if (target) url.searchParams.set('open', target);
  return url.href;
}

function openPaper(window, target) {
  return window.webContents.executeJavaScript(
    `window.easyreadTabs ? (window.easyreadTabs.open(${JSON.stringify(target)}), true) : false`
  );
}

function windowZoom(window, percent) {
  const wc = window.webContents;
  if (Number.isFinite(percent)) wc.setZoomFactor(Math.min(200, Math.max(50, percent)) / 100);
  return Math.round(wc.getZoomFactor() * 100);
}

function tabShortcut(input) {
  if (input.alt || input.isComposing || !(input.control || input.meta)) return "";
  if (input.key === "Tab") return "Tab";
  return /^[wW]$/.test(input.key) || (input.code === "KeyW" && /[^\x00-\x7f]/.test(input.key)) ? "w" : "";
}

function bindShortcuts(window) {
  window.webContents.on('before-input-event', (event, input) => {
    if (input.type !== 'keyDown' || !(input.control || input.meta) || input.alt) return;
    if (['+', '=', '-', '0'].includes(input.key)) {
      event.preventDefault();
      const step = input.key === '-' ? -10 : 10;
      const percent = input.key === '0' ? 100 : windowZoom(window) + step;
      windowZoom(window, percent);
      return;
    }
    const shortcut = tabShortcut(input);
    if (!shortcut) return;
    event.preventDefault();
    const key = JSON.stringify({ key: shortcut, ctrlKey: true, shiftKey: input.shift });
    window.webContents.executeJavaScript(
      `window.easyreadTabs?.keyboard({...${key}, preventDefault(){}, stopImmediatePropagation(){}})`
    ).catch(() => {});
  });
}

module.exports = { shellUrl, openPaper, bindShortcuts, windowZoom, tabShortcut };
