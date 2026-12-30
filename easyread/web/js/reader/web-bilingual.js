/* Keep each language contiguous when a saved web paragraph contains inline formatting. */
(function (PR) {
  "use strict";
  const inline = "span,strong,b,em,i,a,small,abbr,mark,u,s,sub,sup,br,wbr,bdi,q,cite,time,del,ins,code";

  PR.webParagraphLayout = function (host, entries) {
    if (entries.length < 2 || !host.matches("p,h1,h2,h3,h4,h5,h6,li,figcaption,blockquote,td,th")) return;
    // Leave widgets, figures and nested blocks in the site's original layout.
    if ([...host.querySelectorAll("*")].some(el => !el.matches(inline) || el.hasAttribute("data-easyread-block"))) return;
    const byId = new Map(entries.map(entry => [entry.el.dataset.easyreadRun, entry]));
    const wrappers = [...host.querySelectorAll("[data-easyread-run]")];
    if (wrappers.length !== entries.length || wrappers.some(el => byId.get(el.dataset.easyreadRun)?.el !== el)) return;

    const content = [...host.childNodes];
    let original, translation;
    return function (both, originalFirst) {
      if (!both) {
        if (original) {
          original.before(...content);
          for (const entry of entries) entry.el.append(entry.zh);
          original.remove();
          translation.remove();
          original = translation = null;
        }
        return false;
      }
      if (!original) {
        original = host.ownerDocument.createElement("span");
        original.dataset.easyreadLine = "en";
        content[0].before(original);
        original.append(...content);
        translation = original.cloneNode(true);
        translation.dataset.easyreadLine = "zh";
        for (const el of translation.querySelectorAll("[id], [name]")) {
          el.removeAttribute("id");
          el.removeAttribute("name");
        }
        const copies = translation.querySelectorAll("[data-easyread-run]");
        for (const copy of copies) {
          const entry = byId.get(copy.dataset.easyreadRun);
          copy.removeAttribute("data-easyread-run");
          copy.replaceChildren(entry.zh);
        }
        original.after(translation);
      }
      const first = originalFirst ? original : translation;
      const second = originalFirst ? translation : original;
      if (first.nextElementSibling !== second) second.before(first);
      return true;
    };
  };
})(window.PR);
