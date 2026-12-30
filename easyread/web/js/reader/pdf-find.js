/* Search unprocessed PDF pages without mounting an entire book of glyphs.
   Only page numbers leave the browser. Use the same folding as reflowed text. */
(function (PR) {
  "use strict";
  const texts = new Map();
  const number = page => Number(page.id.slice(5));
  const sourceLanguage = () => PR.state.item?.meta_override?.source_lang || PR.state.paper?.meta?.source_lang;
  const spaces = text => text.replace(/\s+/gu, " ").trim();
  const breaks = text => text.replace(/\s+/gu, run => /[\r\n\u2028\u2029]/u.test(run) ? "\n" : " ");
  // Record only the gaps at which a physical PDF line can split a word.
  // A Korean line break, for instance, could also be a real word boundary.
  const lineBreak = /[\p{Script=Han}\p{Script=Hangul}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Thai}\p{Script=Khmer}\p{Script=Myanmar}\p{Script=Lao}\p{M}]\n(?=[\p{Script=Han}\p{Script=Hangul}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Thai}\p{Script=Khmer}\p{Script=Myanmar}\p{Script=Lao}])/gu;
  const hyphen = /(?<=[\p{L}\p{M}])(?:[-\u2010\u00ad]\n|\u00ad)(?=\p{L})/gu;
  function index(folded) {
    const optional = new Map();
    for (const m of folded.matchAll(lineBreak)) optional.set(m.index + m[0].length - 1, 1);
    for (const m of folded.matchAll(hyphen)) {
      // A hyphen and line break can disappear together, or keep the hyphen.
      optional.set(m.index, m[0].length);
      if (m[0].length > 1) optional.set(m.index + 1, 1);
    }
    return {text: folded.replaceAll("\n", " "), folded, optional};
  }
  // Locate candidates without separators, then check their real spelling.
  // Only recorded line wraps are optional. Never merge hard spaces, join
  // controls or visible internal hyphens, or count an occurrence twice.
  const separator = /[ \u00ad\u2010-]/u;
  function* ranges({text, optional}, needle) {
    if (!needle) return;
    if (!optional.size || separator.test(needle[0]) || separator.test(needle.at(-1))) {
      for (let i = text.indexOf(needle); i >= 0; i = text.indexOf(needle, i + needle.length)) {
        yield [i, i + needle.length];
      }
      return;
    }
    const key = needle.replace(/[ \u00ad\u2010-]/gu, "");
    const positions = [];
    let compact = "";
    for (let i = 0; i < text.length; i++) {
      if (separator.test(text[i])) continue;
      compact += text[i];
      positions.push(i);
    }
    for (let i = compact.indexOf(key); i >= 0;) {
      const start = positions[i], end = positions[i + key.length - 1] + 1;
      let j = 0;
      for (let n = start; n < end;) {
        if (text[n] === needle[j]) { j++; n++; }
        else if (optional.has(n)) n += optional.get(n);
        else break;
      }
      if (j === needle.length) yield [start, end];
      i = compact.indexOf(key, i + (j === needle.length ? key.length : 1));
    }
  }
  const marks = new WeakMap();
  let current = null;

  function load(numbers) {
    if (PR.store.mode === "static") {
      for (const n of numbers) {
        const rows = PR.state.pdfChars?.[n];
        if (Array.isArray(rows)) texts.set(n, index(PR.searchText(breaks(rows.map(row => row[0]).join("")))));
      }
      return;
    }
    // Share the entire operation, including populating the cache, between
    // successive keystrokes. Missing pages can be retried on a later search.
    const pending = PR.api("/api/p/" + PR.pid + "/page-text?pages=" + numbers.join(","))
      .catch(() => ({})).then(result => {
        for (const n of numbers) {
          if (typeof result?.[n] === "string") texts.set(n, index(PR.searchText(breaks(result[n]))));
          else texts.delete(n);
        }
      });
    numbers.forEach(n => texts.set(n, pending));
  }

  async function search(figures, query, cancelled, plain = false) {
    const matches = [], needle = spaces(plain ? PR.plainWord(query) : query);
    if (!needle) return matches;
    const numbers = figures.map(number);
    for (let i = 0; i < numbers.length && !cancelled(); i += 32) {
      const batch = numbers.slice(i, i + 32);
      const missing = batch.filter(n => !texts.has(n));
      if (missing.length) load(missing);
      const active = new Set(batch.map(n => texts.get(n)).filter(v => typeof v?.then === "function"));
      if (active.size) await Promise.all(active);
      if (cancelled()) return [];
      for (const [j, n] of batch.entries()) {
        const entry = texts.get(n);
        if (!entry) continue;
        if (plain && !PR.allowPlainWord(needle, entry.folded, sourceLanguage())) continue;
        let occurrence = 0;
        const haystack = plain ? (entry.plain ??= index(PR.plainWord(entry.folded))) : entry;
        for (const _ of ranges(haystack, needle)) {
          matches.push({ block: figures[i+j], pdf: true, occurrence: occurrence++, needle, plain });
        }
      }
    }
    return matches;
  }

  // The layer contains positioned spans and separate whitespace text nodes.
  // Never wrap, split or move them, as that would change selection offsets.
  function mark(content, needle, plain) {
    const previous = marks.get(content);
    const lang = sourceLanguage();
    if (previous?.needle === needle && previous.plain === plain && previous.lang === lang) return previous.groups;
    for (const el of content.querySelectorAll(".pdf-find")) el.classList.remove("pdf-find", "pdf-find-active");
    const visible = [], groups = [];
    for (const node of content.childNodes) {
      const value = node.textContent;
      for (let i=0; i<value.length; i++) {
        if (!/\s/u.test(value[i])) visible.push(node.nodeType === 1 ? node : null);
      }
    }
    const text = breaks(content.textContent);
    marks.set(content, { needle, plain, lang, groups });
    if (plain && !PR.allowPlainWord(needle, text, lang)) return groups;
    // Map UTF-16 offsets back to the original positioned spans. Whitespace
    // normalization and search never change the underlying text layer.
    const glyphs = [];
    for (let i=0, k=0; i<text.length; i++) glyphs.push(/\s/u.test(text[i]) ? null : visible[k++]);
    const projection = PR.searchProjection(text, plain);
    for (const [start, end] of ranges(index(projection.value), needle)) {
      const group = glyphs.slice(projection.start(start), projection.end(end)).filter(Boolean);
      group.forEach(el => el.classList.add("pdf-find"));
      groups.push(group);
    }
    return groups;
  }
  function render(content, center) {
    const page = content.closest("#paper .orig-page");
    if (!page || !current) return;
    const groups = mark(content, current.needle, current.plain);
    if (page !== current.active?.block) return;
    const group = groups[current.active.occurrence] || [];
    group.forEach(el => el.classList.add("pdf-find-active"));
    if (group.length && center && current.center) {
      current.center = false;
      PR.centerOn(group[0], true);
    }
  }
  function paint(query, active, center, plain = active?.plain || false) {
    current = query ? { needle: spaces(plain ? PR.plainWord(query) : query), active, center, plain } : null;
    for (const layer of PR.$$("#paper .orig-page .pdf-text-content")) {
      if (!current) {
        marks.delete(layer);
        layer.querySelectorAll(".pdf-find").forEach(el => el.classList.remove("pdf-find", "pdf-find-active"));
      } else {
        layer.querySelectorAll(".pdf-find-active").forEach(el => el.classList.remove("pdf-find-active"));
        render(layer, center);
      }
    }
  }
  PR.on("pdf-text-ready", content => render(content, true));
  // A physical line break may be a word boundary, or even split a Hangul
  // word in two. Rejoin only a complete, active standard match where the
  // search disambiguates the spacing. Copy the PDF characters, never the
  // user's folded query. Leave normal selections and blank lines alone.
  function copyMatch(layer, range, raw) {
    if (!current?.active || current.plain || !raw.includes("\n") || /\n\s*\n/u.test(raw) ||
        !current.active.block.contains(layer)) return raw;
    const group = marks.get(layer)?.groups[current.active.occurrence];
    if (!group?.length || !range.intersectsNode(group[0]) || !range.intersectsNode(group[group.length - 1])) return raw;
    const active = document.createRange();
    active.setStartBefore(group[0]);
    active.setEndAfter(group[group.length - 1]);
    if (active.toString().replace(/\r\n?/g, "\n") !== raw) return raw;
    const spaced = raw.replaceAll("\n", " ");
    if (spaces(PR.searchText(spaced)) === current.needle) return spaced;
    const joined = raw.replace(lineBreak, run => run.slice(0, -1)).replaceAll("\n", " ");
    return spaces(PR.searchText(joined)) === current.needle ? joined : raw;
  }
  PR.pdfFind = {search, paint, copyMatch};
})(window.PR);
