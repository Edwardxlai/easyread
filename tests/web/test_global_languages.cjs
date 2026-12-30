const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");
const catalog = require("../../easyread/web/languages.json");
const examples = require("../../scripts/global_passages.json");

function context(lang="en") {
  const dict = lang === "zh" ? {} : require("../../easyread/web/i18n/"+lang+".json");
  const PR = {catalog,lang,rtl:code=>catalog.rtl.includes(code),htmlLang:code=>code==="zh"?"zh-CN":code,
    t: key=>dict[key]||key};
  const window = {PR,addEventListener(){}};
  const sandbox={window,document:{addEventListener(){}},location:{},navigator:{}};
  for(const name of ["util","languages","language-picker"]) {
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../../easyread/web/js/common/",name+".js"),"utf8"),sandbox);
  }
  return PR;
}
test("shortcuts use the layout when possible and recover on Arabic, Cyrillic and Hebrew keyboards",()=>{
  const PR = context();
  for (const [key,code,want] of [["لا","KeyB","b"],["ب","KeyF","f"],["и","KeyB","b"],
    ["ד","KeyS","s"],["a","KeyQ","a"],["Z","KeyW","z"],["Dead","KeyJ","dead"],["١","Digit1","1"]]) {
    assert.equal(PR.layoutKey({key,code}),want);
  }
  assert.equal(PR.layoutKey({key:"لا",code:"KeyB",isComposing:true}),"لا");
  assert.equal(PR.layoutKey({key:"€",code:"KeyE",altKey:true}),"€");
});
test("unaccented word fallback is explicit and projects ranges back onto the original spelling",()=>{
  const PR=context();
  for(const q of ["ma","má","mà","là","làm","αέρα","للقراءة","やまだ","ไทย","12345"]) {
    assert.equal(PR.canTryPlainWord(PR.searchText(q)),false,q);
  }
  assert.equal(new Set(["ma","má","mà"].map(PR.searchText)).size,3);
  assert.equal(PR.plainWord("किताब 한글 كأَنّ"),"किताब 한글 كأَنّ");
  assert.equal(PR.plainWord("αΐδιος"),"αϊδιος");
  for (const [term,word] of [["zrodlo","źródło"],["cteni","čtení"],["o intrebare","o întrebare"],
    ["τυπος παραμενει","τύπος παραμένει"],["coeur","cœur"],["espanol","espan\u0303ol"]]) {
    const text="a ß 😀 "+word+" ×";
    const query=PR.searchText(term);
    assert.ok(PR.canTryPlainWord(query));
    assert.ok(!PR.searchProjection(text).value.includes(query));
    const proj=PR.searchProjection(text,true);
    const i=proj.value.indexOf(query);
    assert.ok(i>=0,term);
    assert.equal(text.slice(proj.start(i),proj.end(i+query.length)),word);
  }
});
test("a broad match keeps the word-initial ʻokina but not a surrounding quote",()=>{
  const PR=context();
  for(const [sample,expected] of [["ʻōlelo","ʻōlelo"],["‘ōlelo’","ōlelo"],["aʻōlelo","ōlelo"],["ß ʻo\u0304lelo","ʻo\u0304lelo"]]){
    const p=PR.searchProjection(sample,true);
    const i=p.value.indexOf("olelo");
    assert.ok(i>=0);
    assert.equal(sample.slice(p.start(i),p.end(i+5)),expected);
  }
});
test("Malayalam legacy chillu spellings find the same letters without losing selection offsets",()=>{
  const PR=context("ml");
  for(const [i,base] of [..."ണനരലള"].entries()) {
    const old=base+"\u0d4d\u200d", chillu="ൺൻർൽൾ"[i];
    assert.equal(PR.searchText(old),chillu);
    assert.notEqual(PR.searchText(base+"\u0d4d\u200c"),chillu);
    const text="A "+old+" Z";
    const map=PR.searchProjection(text);
    assert.equal(text.slice(map.start(2),map.end(3)),old);
  }
  assert.equal(PR.searchText("പേജില്\u200d"),"പേജിൽ");
  assert.equal(PR.searchText("ന്റ"),"ൻ്റ");
  assert.notEqual(PR.searchText("ന്\u200dറ"),"ൻ്റ");
});
test("Samoan keyboards can type the glottal stop without changing quoted source text",()=>{
  const PR=context("en"); // Samoan text with the default fallback UI.
  const query=PR.searchText("fa'amālō");
  for (const stop of ["ʻ","‘","’","ʼ"]) {
    const original=("fa"+stop+"amālō").normalize("NFD");
    const text="(“"+original+"”).";
    const projection=PR.searchProjection(text);
    const start=projection.value.indexOf(query);
    assert.ok(start>=0);
    assert.equal(text.slice(projection.start(start),projection.end(start+query.length)),original);
    assert.notEqual(PR.searchText(original.replace(stop,"")),query);
  }
  assert.notEqual(PR.searchText("fa'amalo"),query);
});
test("apostrophes from common keyboards work with Welsh, Gaelic, Maltese and Uzbek text",()=>{
  const PR=context();
  for (const [q,word] of [["Mae’r","Mae'r"],["a' chiad","a’ chiad"],["ta' kliem","ta’ kliem"],["so'zni","soʻzni"]]) {
    const key=PR.searchText(q), projection=PR.searchProjection(word);
    assert.equal(projection.value,key);
    assert.equal(word.slice(projection.start(0),projection.end(key.length)),word);
    assert.notEqual(PR.searchText(word.replace(/['’ʻ]/u,"")),key);
  }
  assert.notEqual(PR.searchText("x′"),PR.searchText("x'"));
});
test("catalog identifiers, script directions and accessible native names are consistent",()=>{
  const PR=context();
  assert.equal(PR.TARGETS.length,Object.keys(catalog.languages).length);
  for (const [code,[native,english]] of Object.entries(catalog.languages)) {
    assert.equal(PR.languageId(code),code);
    assert.ok(PR.matchLanguages(native).some(e=>e.code===code),native);
    assert.ok(PR.matchLanguages(english).some(e=>e.code===code),english);
    assert.ok(PR.matchLanguages(code).some(e=>e.code===code),code);
    const el={hasAttribute(){return false}};
    PR.setTextLanguage(el,code);
    assert.equal(el.lang,code==="zh"?"zh-CN":code);
    assert.equal(el.dir,catalog.rtl.includes(code)?"rtl":"ltr");
  }
  assert.equal(PR.matchLanguages("francais")[0].code,"fr");
  assert.equal(PR.matchLanguages("PT_BR")[0].code,"pt-BR");
  assert.equal(PR.matchLanguages("zh-hant")[0].code,"zh-Hant");
  assert.equal(PR.matchLanguages("ar_SA")[0].code,"ar");
  assert.equal(PR.matchLanguages("شاہ مکھی")[0].code,"pa-Arab");
  assert.equal(PR.matchLanguages("正體中文")[0].code,"zh-Hant");
  assert.equal(PR.matchLanguages("Farsi")[0].code,"fa");
  for (const [code,aliases] of Object.entries(catalog.searchAliases)) {
    for (const alias of aliases) assert.ok(PR.matchLanguages(alias).some(row=>row.code===code), alias);
  }
  for (const [alias,code] of Object.entries(catalog.aliases)) assert.equal(PR.matchLanguages(alias)[0].code,code,alias);
  assert.equal(context("ar").matchLanguages("英语")[0].code,"en");
  assert.equal(context("ar").matchLanguages("简体中文")[0].code,"zh");
  assert.equal(PR.matchLanguages("language-does-not-exist").length,0);
});
test("regional tags, platform aliases and unsupported values stay inside the catalog",()=>{
  const PR=context();
  for (const [value,code] of [["zh_Hant_HK","zh-Hant"],["zh-Hans-TW","zh"],["zh_HK.UTF-8","zh-Hant"],
    ["ar_SA.UTF-8","ar"],["pa-PK","pa-Arab"],["pa-Guru-IN","pa"],["pt_BR","pt-BR"],["pt-br-u-nu-latn","pt-BR"],
    ["he-IL","he"],["iw","he"],["sr-Latn-RS","sr-Latn"],["no","nb"],["in","id"],["tl","fil"],["ji","yi"],
    ["pa-Guru-PK","pa"],["pa-Arab-IN","pa-Arab"],["chinese-traditional","zh-Hant"],["tl_PH","fil"],
    ["__proto__",""],["toString",""],["../ar",""],["xx",""],[42,""],[null,""]]) {
    assert.equal(PR.languageId(value),code,String(value));
  }
});
test("bilingual text and speech use the paper and paragraph languages, independent of UI",()=>{
  const PR=context();
  for (const [code,[source]] of Object.entries(examples)) {
    PR.state={paper:{meta:{source_lang:"en",target:"zh"}}};
    PR.blockById={p:{source_lang:code}};
    assert.equal(PR.sourceLanguage(PR.state.paper.meta,source,PR.blockById.p),code);
    assert.equal(PR.selectionLanguage({anchor:"p",side:"en",quote:source}),code,source);
    assert.equal(PR.selectionLanguage({anchor:"p",quote:"译文保持中文"}),"zh");
  }
  for(const [s,lang] of [["PDF القِراءة","ar"],["מחקר","he"],["یک پژوهش","fa"],["یہاں","ur"],
    ["हे पुस्तक","hi"],["สวัสดี","th"],["Україна","uk"],["日本語の本","ja"],["안녕","ko"],["မြန်မာ","my"]]) {
    assert.equal(PR.detectLanguage(s),lang,s);
  }
  assert.equal(PR.sourceLanguage({source_lang:"ar"},"PDF 123"),"ar");
  assert.equal(PR.sourceLanguage({},"PDF 123"),"");
});
test("shared scripts use the same passage cues as the server and respect explicit tags",()=>{
  const PR=context();
  for (const [code,samples] of Object.entries(require("../app/script_hint_samples.json"))) {
    for (const text of samples) assert.equal(PR.detectLanguage(text),code,text);
  }
  for (const [text,hint] of [["كتاب پڙهڻ", "pa-Arab"], ["زبان کوردی", "ckb"],
      ["حکومت پاکستان", "ur"], ["וואָס איז דאָס", "he"], ["Дякуємо", "be"],
      ["喺第一頁寫低咗一個問題", "zh-Hant"]]) {
    assert.equal(PR.detectLanguage(text,hint),hint,text);
  }
});
test("search normalization maps ranges back to original UTF-16 offsets and spelling",()=>{
  const PR=context();
  assert.notEqual(PR.searchText("أتى"),PR.searchText("اتى"));
  for (const [source,query] of [["القِــراءةُ","القراءة"],["שָׁלוֹם","שלום"],["Straße","STRASSE"],
    ["اندازهٔ قلم","اندازه قلم"],["اندازۀ","اندازه"],
    ["oﬃce","office"],["re\u0301sume\u0301","résumé"],["İstanbul","istanbul"],["Σίσυφος","ΣΊΣΥΦΟΣ"],
    ["한글".normalize("NFD"),"한글"],["বাংলা","বাংলা"],["सामान्य","सामान्य"],["ש\u200fלום","שלום"],
    ["٢٠٢٦","2026"],["۱۲٬۳۴۵٫۶٪","12,345.6%"],["09:15:08","٠٩:١٥:٠٨"],["२०२६","২০২৬"],
    ["๑๒๓","123"],["𞥐𞥑𞥒","012"],["१२ किमी","12 किमी"]]) {
    const s="📖 24 · "+source+" ★ "+source+"!";
    const projected=PR.searchProjection(s);
    assert.equal(projected.value,PR.searchText(s),source);
    const key=PR.searchText(query), at=projected.value.lastIndexOf(key);
    assert.ok(at>=0,source);
    const start=projected.start(at),end=projected.end(at+key.length);
    assert.equal(start,s.lastIndexOf(source),source);
    assert.equal(s.slice(start,end),source);
  }
  assert.notEqual(PR.searchText("का"),PR.searchText("क"));
  assert.notEqual(PR.searchText("má"),PR.searchText("ma"));
  assert.notEqual(PR.searchText("أتى"),PR.searchText("اتى"));
});
