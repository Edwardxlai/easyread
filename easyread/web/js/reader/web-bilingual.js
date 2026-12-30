/* A search range or selection crossing <em> must not pass through a run in
   the other language. Keep the two streams contiguous inside a text paragraph. */
(function (PR) {
  "use strict";

  const inline = "span,strong,b,em,i,a,small,abbr,mark,u,s,sub,sup,br,wbr,bdi,q,cite,time,del,ins,code";
  PR.groupWebRuns = function (host, entries) {
    if (entries.length < 2 || !host.matches("p,h1,h2,h3,h4,h5,h6,li,figcaption,blockquote,td,th")) return;
    // Never copy widgets, figures, unrelated blocks or other complex site content.
    const elements = [...host.querySelectorAll("*")];
    if (elements.some(el => !el.matches(inline) || el.hasAttribute("data-easyread-block"))) return;
    if (host.querySelectorAll("[data-easyread-run]").length !== entries.length) return;

    const en = host.ownerDocument.createElement("span");
    en.dataset.easyreadLine = "en";
    en.append(...host.childNodes);
    const zh = en.cloneNode(true);
    zh.dataset.easyreadLine = "zh";
    for (const el of zh.querySelectorAll("[id], [name], [lang], [dir]")) {
      for (const attr of ["id","name","lang","dir"]) el.removeAttribute(attr);
    }
    const copies = new Map([...zh.querySelectorAll("[data-easyread-run]")].map(el => [el.dataset.easyreadRun,el]));
    for (const entry of entries) {
      const node = copies.get(entry.el.dataset.easyreadRun);
      node.removeAttribute("data-easyread-run");
      node.replaceChildren(entry.zh);
      entry.pair = {en,zh};
    }
    host.append(en,zh);
  };

  PR.orderWebLines = function (pair, first, original, target, showEn, showZh) {
    PR.setTextLanguage(pair.en, original, true);
    PR.setTextLanguage(pair.zh, target);
    pair.en.hidden = !showEn;
    pair.zh.hidden = !showZh;
    const head = first ? pair.en : pair.zh;
    if (head.previousElementSibling) head.parentElement.prepend(head);
  };
})(window.PR);
