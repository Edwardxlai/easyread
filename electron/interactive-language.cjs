/* Live pages own their DOM. Keep nodes and selection offsets intact and only
   change text blocks, never the document, table order, or a chart's axes. */
(() => {
  const painted = new WeakMap();
  const block = 'p,h1,h2,h3,h4,h5,h6,figcaption,li,dt,dd,td,th,summary,caption';
  globalThis.easyreadTextLanguage = (node, language) => {
    const parent = node.parentElement;
    if (!language || !parent || parent.closest('svg,math,pre,code,bdi,bdo,[translate=no]')) return;
    const el = parent.closest(block) ||
      (parent.childElementCount === 0 && parent.matches('span,div,label,button') ? parent : null);
    if (!el) return;
    let item = painted.get(el);
    if (!item) {
      if (el.querySelector('canvas,svg,table,math,figure,video,iframe,ul,ol,[contenteditable]')) return;
      item = {count:0, lang:el.getAttribute('lang'), dir:el.getAttribute('dir')};
      painted.set(el, item);
      el.lang = language.lang;
      el.dir = language.dir;
    }
    item.count++;
    return () => {
      if (--item.count) return;
      painted.delete(el);
      for (const key of ['lang','dir']) {
        // The page may have changed language itself in the meantime.
        if (el.getAttribute(key) !== language[key]) continue;
        if (item[key] === null) el.removeAttribute(key);
        else el.setAttribute(key, item[key]);
      }
    };
  };
})();
