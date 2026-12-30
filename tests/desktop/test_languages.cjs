const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const os = require("node:os");
const fs = require("node:fs");
const {localeFor, resolve, text, isRtl} = require("../../electron/languages.cjs");
const {tabShortcut} = require("../../electron/desktop-tabs.cjs");
const {textLanguage} = require("../../electron/interactive-reader.cjs");
const {loadingUrl} = require("../../electron/startup-feedback.cjs");
const catalog = require("../../easyread/web/languages.json");

test("interactive pages use the paper target independently of the UI", () => {
  for (const target of Object.keys(catalog.languages)) {
    assert.deepEqual(textLanguage({meta:{target}}), {
      lang:target === "zh" ? "zh-CN" : target, dir:catalog.rtl.includes(target) ? "rtl" : "ltr"
    });
  }
  assert.deepEqual(textLanguage({}), {lang:"zh-CN",dir:"ltr"});
  assert.equal(textLanguage({meta:{target:"toString"}}), null);
});

test("desktop locale selection uses explicit configuration, preferences, then system", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(),"easyread-ui-"));
  const app = {isPackaged:true, getLocale:()=>"ar-EG"};
  const env = {EASYREAD_HOME:home};
  try {
    assert.equal(localeFor(app,env),"ar");
    fs.writeFileSync(path.join(home,"prefs.json"),JSON.stringify({ui:{lang:"fr"}}));
    assert.equal(localeFor(app,env),"fr");
    assert.equal(localeFor(app,{...env,EASYREAD_LANG:"zh_HK.UTF-8"}),"zh-Hant");
    fs.writeFileSync(path.join(home,"prefs.json"),JSON.stringify({ui:{lang:"auto"}}));
    assert.equal(localeFor(app,{...env,EASYREAD_SYSTEM_LANG:"pt-BR"}),"pt");
    assert.equal(localeFor(app,{...env,EASYREAD_SYSTEM_LANG:"zzzz"}),"en");
    assert.equal(localeFor(app,{...env,EASYREAD_SYSTEM_LANG:"iw_IL"}),"he");
    fs.writeFileSync(path.join(home,".prefs.json"),JSON.stringify({ui:{lang:"ko"}}));
    assert.equal(localeFor(app,{...env,EASYREAD_LIBRARY:home}), "ko");
  } finally { fs.rmSync(home,{recursive:true,force:true}); }
  for(const tag of ["__proto__",null,false,"../zh","en/../../ja","toString"]) assert.equal(resolve(tag),"");
  for (const [alias, code] of Object.entries(catalog.aliases)) {
    assert.equal(resolve(alias + "_XX.UTF-8"), catalog.ui.includes(code) ? code : "", alias);
  }
  assert.equal(resolve("zh-Hans-HK"), "zh");
  assert.equal(resolve("pa-PK"), "");
  assert.equal(resolve("pa-Arab-IN"), "");
  assert.equal(resolve("pa-Guru-PK"), catalog.ui.includes("pa") ? "pa" : "");
});

test("native startup uses the same language, direction and localized labels as the reader",()=>{
  for(const code of catalog.ui) {
    const locale = code === "zh" ? "zh-CN" : code;
    const html = decodeURIComponent(loadingUrl(code).split(",").slice(1).join(","));
    assert.ok(html.includes('lang="'+locale+'" dir="'+(isRtl(code)?"rtl":"ltr")+'"'));
    for(const key of ["正在打开 EasyRead","正在准备文献库，请稍候…"]) {
      const label = text(code,key);
      if (code !== "zh" && code !== "zh-Hant") assert.notEqual(label,key,code);
      assert.ok(html.includes(label.replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;")),code);
    }
  }
  assert.ok(text("ar","已选择{lang}",{lang:"English"}).includes("English"));
});

test("tab shortcuts remain available on non-Latin keyboards and respect AltGr",()=>{
  const w={key:"ص",code:"KeyW",control:true};
  assert.equal(tabShortcut(w),"w");
  assert.equal(tabShortcut({...w,key:"z"}),"");
  assert.equal(tabShortcut({...w,isComposing:true}),"");
  assert.equal(tabShortcut({...w,alt:true}),"");
  assert.equal(tabShortcut({key:"Tab",meta:true}),"Tab");
  assert.equal(tabShortcut({key:"W",meta:true}),"w");
});
