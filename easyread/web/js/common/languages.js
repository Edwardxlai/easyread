/* Bidi and language hints belong to text, independently of the surrounding UI.
   Never insert Unicode controls into a paper: marks and sentence offsets use its original text. */
(function (PR) {
  "use strict";
  const catalog = PR.catalog.languages;
  // Recover the printed shortcuts on non-Latin keyboards (e.g. Arabic لا on B).
  // Keep typed Latin layouts such as AZERTY, AltGr and active composition intact.
  PR.layoutKey = e => {
    const key = (e.key || "").toLowerCase();
    if (e.altKey || e.isComposing || !/[^\x00-\x7f]/.test(key) || !e.code) return key;
    if (/^Key[A-Z]$/.test(e.code)) return e.code.slice(-1).toLowerCase();
    if (!e.shiftKey && /^Digit[0-9]$/.test(e.code)) return e.code.slice(-1);
    return ({BracketLeft:"[", BracketRight:"]", Slash:"/", Minus:"-", Equal:"="})[e.code] || key;
  };
  const ids = new Map(Object.keys(catalog).map(code => [code.toLowerCase(), code]));
  PR.languageId = value => {
    if (typeof value !== "string" || value.length > 255) return "";
    const tag = value.trim().toLowerCase().split(/[.:@]/, 1)[0].replaceAll("_", "-");
    if (ids.has(tag)) return ids.get(tag);
    const parts = tag.split("-"), aliases = PR.catalog.aliases || {};
    const base = Object.hasOwn(aliases, parts[0]) ? aliases[parts[0]] : parts[0];
    if (base === "zh" && (parts.includes("hant") || tag.includes("traditional") ||
        (!parts.includes("hans") && parts.some(p => ["tw","hk","mo"].includes(p))))) return "zh-Hant";
    if (base === "pa" && (parts.includes("arab") || (parts.includes("pk") && !parts.includes("guru")))) return "pa-Arab";
    for (let i = parts.length - 1; i > 1; i--) {
      const code = ids.get(parts.slice(0, i).join("-"));
      if (code) return code;
    }
    return ids.get(base) || "";
  };

  // A script is a fallback, not a guess between languages sharing that script.
  // Retain explicit hints (e.g. fa vs ar, uk vs ru, Marathi vs Hindi).
  const scripts = [
    [/\p{Script=Arabic}/u, "ar", ["ar", "fa", "ur", "ug", "ps", "sd", "ckb", "pa-Arab"]],
    [/\p{Script=Hebrew}/u, "he", ["he", "yi"]], [/\p{Script=Thaana}/u, "dv"],
    [/[\p{Script=Hiragana}\p{Script=Katakana}]/u, "ja"], [/\p{Script=Hangul}/u, "ko"],
    [/\p{Script=Han}/u, "zh", ["zh", "zh-Hant", "yue", "ja", "ko"]],
    [/\p{Script=Devanagari}/u, "hi", ["hi","ne","mr","sa"]],
    [/\p{Script=Bengali}/u, "bn", ["bn","as"]], [/\p{Script=Thai}/u, "th"],
    [/\p{Script=Tamil}/u, "ta"], [/\p{Script=Telugu}/u, "te"],
    [/\p{Script=Gujarati}/u, "gu"], [/\p{Script=Gurmukhi}/u, "pa"],
    [/\p{Script=Kannada}/u, "kn"], [/\p{Script=Malayalam}/u, "ml"],
    [/\p{Script=Oriya}/u, "or"], [/\p{Script=Sinhala}/u, "si"],
    [/\p{Script=Myanmar}/u, "my"], [/\p{Script=Khmer}/u, "km"], [/\p{Script=Lao}/u, "lo"],
    [/\p{Script=Greek}/u, "el"], [/\p{Script=Georgian}/u, "ka"],
    [/\p{Script=Armenian}/u, "hy"], [/\p{Script=Ethiopic}/u, "am", ["am","ti"]],
    [/\p{Script=Tibetan}/u, "bo"],
    [/\p{Script=Cyrillic}/u, "ru", ["ru","uk","sr","mk","bg","be","kk","ky","mn","tg"]],
  ];
  const special = new Set(scripts.flatMap(([, code, group]) => group || [code]));
  const scriptCache = new Map();
  function scriptOf(c) {
    if (!scriptCache.has(c)) {
      if (scriptCache.size >= 4096) scriptCache.clear();
      scriptCache.set(c, scripts.find(([pattern]) => pattern.test(c)));
    }
    return scriptCache.get(c);
  }
  function sharedScript(code, sample) {
    const rules = PR.catalog.hints?.[code];
    if (!rules) return code;
    const lower = sample.normalize("NFC").toLowerCase();
    const counts = new Map();
    for (const c of lower) counts.set(c, (counts.get(c) || 0) + 1);
    let words;
    for (const rule of rules) {
      if (rule.chars && [...rule.chars].reduce((n, c) => n + (counts.get(c) || 0), 0) < (rule.min || 1)) continue;
      if (rule.with && ![...rule.with].some(c => counts.has(c))) continue;
      if (rule.snippets && rule.snippets.filter(part => lower.includes(part)).length < (rule.min || 1)) continue;
      if (rule.words) {
        words ??= new Set(lower.match(/[\p{L}\p{M}]+/gu));
        if (rule.words.filter(word => words.has(word)).length < (rule.wordMin || rule.min || 1)) continue;
      }
      return rule.code;
    }
    return code;
  }
  PR.detectLanguage = function (text, hint, fallback = "") {
    const known = PR.languageId(hint);
    const sample = String(text || "").slice(0, 1400)
      .replace(/https?:\/\/\S+|\$[^$]*\$|`[^`]+`/g, " ");
    const letters = sample.match(/\p{L}/gu) || [];
    if (!letters.length) return known || fallback;
    if (/[\p{Script=Hiragana}\p{Script=Katakana}]/u.test(sample) && !/\p{Script=Arabic}|\p{Script=Hebrew}/u.test(sample)) return "ja";
    const counts = new Map();
    for (const c of letters) {
      if (/\p{Script=Latin}/u.test(c)) continue;
      const entry = scriptOf(c);
      if (entry) counts.set(entry, (counts.get(entry) || 0) + 1);
    }
    const [entry, count] = [...counts].sort((a,b) => b[1] - a[1])[0] || [];
    if (!entry || count * 3 < letters.length) return known && !special.has(known) ? known : fallback;
    const [, code, group] = entry;
    if (group?.includes(known)) return known;
    return sharedScript(code, sample);
  };

  PR.sourceLanguage = (meta, text, block) =>
    PR.languageId(block?.source_lang) || PR.languageId(meta?.source_lang) || PR.detectLanguage(text);
  PR.setTextLanguage = function (el, code, original = false) {
    if (!el) return;
    const id = PR.languageId(code);
    const lang = PR.htmlLang(id);
    // A declared language takes precedence even when the paragraph starts with an acronym.
    const dir = id ? PR.rtl(id) ? "rtl" : "ltr" : "auto";
    if (el.lang !== lang || !el.hasAttribute("lang")) el.lang = lang;
    if (el.dir !== dir) el.dir = dir;
    if (original && !id) el.lang = ""; // Unknown language must not inherit the translation's lang.
  };
  PR.selectionLanguage = function (selection) {
    const meta = PR.state?.paper?.meta || {};
    const original = selection.side === "en" || PR.isEnKey?.(selection.key || selection.anchor || "");
    const block = PR.blockById?.[selection.anchor];
    const hint = original ? PR.sourceLanguage(meta, selection.quote, block) : meta.target || "zh";
    return PR.detectLanguage(selection.quote, hint, "en");
  };

  // Ignore optional Hebrew and Arabic vowel signs, stretching and bidi formatting only for
  // search. Retain hamza and the meaningful vowel marks of other scripts.
  const skip = /[\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7\u0610-\u061a\u0640\u064b-\u0652\u0670\u06d6-\u06dc\u06df-\u06e4\u06e7\u06e8\u06ea-\u06ed\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/gu;
  // Decimal digits occur in ordered Unicode sets of ten. Cache each set
  // after first use, including non-BMP scripts. Only search keys change.
  const digits = new Map();
  const decimal = /\p{Nd}/u;
  function decimalDigit(ch) {
    const cp = ch.codePointAt(0);
    if (cp <= 57) return ch;
    if (!digits.has(cp)) {
      let start = cp;
      while (decimal.test(String.fromCodePoint(start - 1))) start--;
      start += Math.floor((cp - start) / 10) * 10;
      for (let n = 0; n < 10; n++) digits.set(start + n, String(n));
    }
    return digits.get(cp);
  }
  // Chromium can silently discard Arabic, Persian and Indic digits before
  // the input event of a native spinbutton. Convert at the insertion point
  // so selection, undo, range validation and the arrow keys still work.
  // Text fields (papers, notes, metadata and credentials) are never touched.
  window.document?.addEventListener("beforeinput", e => {
    if (!e.cancelable || e.defaultPrevented || e.isComposing || !e.data ||
        !["insertText", "insertFromPaste", "insertReplacementText"].includes(e.inputType) ||
        !e.target.matches?.('input[type="number"]:is(#pgFrom,#pgTo,[data-rv],[data-fs-input],[data-zoom-percent])')) return;
    let value = e.data.replace(/\p{Nd}/gu, decimalDigit);
    if (e.target.inputMode === "decimal") value = value.replace(/[,٫]/gu, ".");
    if (value !== e.data && document.execCommand?.("insertText", false, value)) e.preventDefault();
  });
  // Unicode 17.0, table 12-42. Limit the conversion to the five legacy
  // Malayalam chillus. In other contexts ZWJ and ZWNJ remain significant.
  const chillu = { "ണ":"ൺ", "ന":"ൻ", "ര":"ർ", "ല":"ൽ", "ള":"ൾ" };
  const fold = text => text.normalize("NFKC").toLowerCase().replace(skip, "")
    .replace(/[ണനരലള]\u0d4d\u200d/gu, s => chillu[s[0]])
    .replace(/ന\u0d4dറ/gu, "ൻ\u0d4dറ")
    // Accept common keyboard and typographic apostrophes. A prime in a
    // formula is different, and a missing apostrophe is not a match.
    .replace(/[‘’ʻʼ]/gu, "'")
    // Accept Persian ezafe on final heh in both encoded forms. Do not strip
    // hamza from other letters. Projection retains the printed combining sign.
    .replace(/ه\u0654|ۀ/gu, "ه")
    .replace(/\p{Nd}/gu, decimalDigit).replaceAll("٫", ".").replaceAll("٬", ",").replaceAll("٪", "%")
    .replaceAll("i\u0307", "i").replaceAll("ß", "ss").replaceAll("ς", "σ");
  PR.searchText = fold;
  // Used on request or when the entire document has no exact match.
  // Keep short words like Vietnamese ma, má and mà distinct. Greek keeps the diaeresis.
  // Restrict Cyrillic transliteration to passages with evidence for Serbian.
  function serbian(text) {
    if (!/[ђћјљњџ]/iu.test(text)) return false;
    const lang = PR.detectLanguage(text);
    return lang === "sr" || (lang === "ru" && /[јљњџ].*[јљњџ]/iu.test(text) && !/[ыэяюёщъ]/iu.test(text));
  }
  const latin = {а:"a",б:"b",в:"v",г:"g",д:"d",ђ:"đ",е:"e",ж:"ž",з:"z",и:"i",
    ј:"j",к:"k",л:"l",љ:"lj",м:"m",н:"n",њ:"nj",о:"o",п:"p",р:"r",с:"s",т:"t",
    ћ:"ć",у:"u",ф:"f",х:"h",ц:"c",ч:"č",џ:"dž",ш:"š"};
  PR.canTryPlainWord = value => (/[a-zα-ωčćđšž]{4}/u.test(value) && /^[\x20-\x7eα-ωϊϋčćđšž]+$/u.test(value)) ||
    (/\p{Script=Cyrillic}{4}/u.test(value) && serbian(value)) ||
    (/^[ሀ-ፚ ]+$/u.test(value) && /[ሀ-ፚ]{3}/u.test(value) && /[ሠ-ሦሰ-ሶ]/u.test(value));
  // The same script is used for Tigrinya. Never extend the Amharic
  // spelling fallback to text tagged or detected as another language.
  PR.allowPlainWord = (query, text, lang) => !/\p{Script=Ethiopic}/u.test(query) ||
    (PR.languageId(lang) || PR.detectLanguage(text)) === "am";
  const plainLetters = {ł:"l", đ:"d", ø:"o", ı:"i", ħ:"h", æ:"ae", œ:"oe"};
  PR.plainWord = (value, sr = serbian(value)) => {
    if (sr) value = value.replace(/\p{Script=Cyrillic}/gu, c => latin[c] || c);
    value = value.replace(/[ሠ-ሦ]/gu, c => String.fromCharCode(c.charCodeAt(0) + 16));
    return value.replace(/[άέήίόύώΐΰ]/gu, letter =>
    letter.normalize("NFD").replace("\u0301", "").normalize("NFC")).replace(/[a-z]\p{M}+|(?=\p{Script=Latin})[^\x00-\x7f]\p{M}*/gu, part => {
      const base = part.normalize("NFD").replace(/\p{M}/gu, "");
      return plainLetters[base] || base;
    });
  };
  const graphemes = typeof Intl.Segmenter === "function" ? new Intl.Segmenter("und") : null;
  function* units(text) {
    // Modern Hangul can compose across multiple base letters. Retain the
    // complete span of an original syllable, even when it was typed as jamo.
    if (graphemes && /[\u1100-\u11ff\u3130-\u318f\uffa0-\uffdc]/u.test(text)) {
      for (const {index,segment} of graphemes.segment(text)) yield {index,segment};
    } else {
      for (const match of text.matchAll(/(?:[ണനരലള]\u0d4d\u200d|ന\u0d4dറ|\P{M})\p{M}*|\p{M}+/gu)) {
        yield {index:match.index,segment:match[0]};
      }
    }
  }
  // DOM Range and saved notes count UTF-16 units. Reconstruct the offsets when
  // e.g. a ligature expands, a decomposed accent contracts or a vowel disappears.
  PR.searchProjection = function (text, plain = false) {
    const sr = plain && serbian(text);
    // Keep a word-initial Hawaiian ʻokina (U+02BB) with the vowel in a
    // broader match. Quotation marks and apostrophes within words stay put.
    const initial = i => plain && text[i-1] === "ʻ" && /[aeiouāēīōū]/iu.test(text[i]) &&
      (i === 1 || !/[\p{L}\p{M}\p{N}]/u.test(text[i-2])) ? i-1 : i;
    const key = plain ? part => PR.plainWord(fold(part), sr) : fold;
    const value = key(text);
    if (text.length === value.length && text.toLowerCase().length === text.length &&
        text.normalize("NFKC") === text && !/[\u00df\u1e9e]/u.test(text) && !(plain && /[æœљњџ]/iu.test(text))) {
      return { value, start: initial, end: i => i };
    }
    const starts = [], ends = [];
    let normalized = "";
    for (const {index,segment} of units(text)) {
      const part = key(segment);
      normalized += part;
      for (let i = 0; i < part.length; i++) {
        starts.push(index);
        ends.push(index + segment.length);
      }
    }
    return { value: normalized, start: i => initial(starts[i]), end: i => ends[i - 1] };
  };
})(window.PR);
