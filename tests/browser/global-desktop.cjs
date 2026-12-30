/* Run the actual Electron entry point with isolated test profiles.
   Only generated content, a private profile, and local desktop HTTP are used. */
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const os = require("node:os");
const {createHash} = require("node:crypto");
const {execFileSync} = require("node:child_process");
const { _electron: electron } = require("playwright");
const executablePath = process.env.ELECTRON_EXECUTABLE || require("electron");
const python = process.env.PYTHON || (process.platform === "win32" ? ".venv\\Scripts\\python.exe" : ".venv/bin/python");
const out = path.resolve(process.env.GLOBAL_OUT || "outputs/global-preview");
const dict = code => require("../../easyread/web/i18n/" + code + ".json");
const pdfId = bytes => createHash("sha256").update(bytes).digest("hex").slice(0,12);

async function run() {
  const tmp = await fs.mkdtemp(path.join(os.tmpdir(), "easyread-global-desktop-"));
  let home = path.join(tmp, "جديد 多语");
  const env = {...process.env, EASYREAD_HOME:home, EASYREAD_SYSTEM_LANG:"ar-EG", PYTHONUTF8:"1"};
  // Do not claim the user's easyread: links or reuse their desktop state.
  const entry = path.join(tmp, "start.cjs");
  await fs.writeFile(entry, [
    'const {app} = require("electron");',
    'app.setPath("appData", process.env.EASYREAD_HOME);',
    'app.setAsDefaultProtocolClient = () => false;',
    'require(' + JSON.stringify(require.resolve("../../electron/main.cjs")) + ');',
  ].join("\n"));
  for (const key of ["EASYREAD_LANG","EASYREAD_LIBRARY","COREAD_LIBRARY","EASYREAD_TARGET","ELECTRON_RUN_AS_NODE"]) delete env[key];
  const save = (name, data) => fs.writeFile(path.join(home,name + ".json"), JSON.stringify(data));
  const load = async name => JSON.parse(await fs.readFile(path.join(home,name + ".json"),"utf8"));
  let app, page;
  const errors = [];
  const start = async () => {
    app = await electron.launch({executablePath, args:[entry], env, timeout:45000});
    page = await app.firstWindow({timeout:30000});
    page.on("pageerror", e => errors.push(e.message));
    page.setDefaultTimeout(20000);
    await app.evaluate(({BrowserWindow}) => BrowserWindow.getAllWindows().forEach(w => {
      w.hide();
      if (w.isMaximized()) w.unmaximize();
      w.setContentSize(1280,900);
    }));
    const state = await app.evaluate(({app}) => [app.getPath("userData"), process.env.EASYREAD_HOME]);
    assert.deepEqual(state, [path.join(home, "EasyRead"), home]);
    await page.waitForURL("**/web/tabs.html*", {timeout:60000});
    await page.frameLocator("#pane-library").locator("#langBtn").waitFor();
    console.log("Desktop reader ready", await page.locator("html").getAttribute("lang"));
  };
  async function check(code, paper = false, target = "ar") {
    const rtl = ["ar","ur","fa","he"].includes(code);
    await page.locator('html[lang="'+code+'"][dir="'+(rtl ? "rtl" : "ltr")+'"]').waitFor();
    const library = page.frameLocator("#pane-library");
    await library.locator('html[lang="'+code+'"] #langBtn').waitFor({state:"attached"});
    assert.equal((await page.textContent("#tab-library")).trim(),dict(code)["文献库"]);
    if (paper) {
      await page.frameLocator("#pane-ar-zh").locator('html[lang="'+code+'"] #paper').waitFor({state:"attached"});
      assert.match(page.url(),/paper=ar-zh/);
      assert.equal(await page.locator("#tabs [role=tab]").count(),2);
    }
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth + 1), true);
    assert.equal(await library.locator("html").evaluate(el=>el.dataset.target), target);
    return library;
  }
  try {
    await fs.mkdir(out,{recursive:true});
    // A model-free environment with no UI preference or imported documents.
    await fs.mkdir(home);
    await save("config", {engine:"none", target:"ar", auto_translate:false, check_updates:false});
    await start();
    const fresh = await check("ar");
    await fresh.locator("#helpBtn").click();
    assert.equal(await fresh.locator("#textDlg .help-head h2").innerText(), "EasyRead");
    await fresh.locator("#textDlg [data-close]").click();
    await fresh.locator("#importBtn").click();
    assert.equal(await fresh.locator("#afterSeg .on").getAttribute("data-after"), "none");
    assert.equal(await fresh.locator("#impTarget").inputValue(), "ar");
    assert.equal(await fresh.locator("#impSource").inputValue(), "");
    await fresh.locator("#impSource").selectOption("ar");
    await page.screenshot({path:path.join(out, "desktop-first-import.png")});
    const source = path.join(out,"ar-en-source.pdf");
    if (await fs.stat(source).catch(()=>null)) {
      const result = page.waitForResponse(res=>res.url().includes("/api/import?") && res.request().method()==="POST");
      const buffer = await fs.readFile(source);
      await fresh.locator("#fileInput").setInputFiles({name:"تجربة القِراءة.pdf",mimeType:"application/pdf",buffer});
      const response = await result;
      assert.equal(new URL(response.url()).searchParams.get("translate"), "0");
      assert.equal(new URL(response.url()).searchParams.get("source_lang"), "ar");
      assert.ok(response.ok());
      // Electron can evict the response body when the newly imported tab opens.
      const id = pdfId(buffer);
      await fresh.locator('.row[data-id="'+id+'"]').waitFor();
      const item = JSON.parse(await fs.readFile(path.join(home,"library",id,"item.json"),"utf8"));
      assert.equal(item.meta_override.source_lang,"ar");
      await page.evaluate(id=>window.easyreadTabs.open("/read/"+id),id);
      const body = page.frameLocator("#pane-"+id);
      await body.locator("#paper").waitFor({state:"attached"});
      const extract = path.join(home,"library",id,"extract","page-001.txt");
      const deadline = Date.now()+30000;
      let text = "";
      while (Date.now()<deadline && !text) {
        text = await fs.readFile(extract,"utf8").catch(()=>"");
        if (!text) await new Promise(resolve=>setTimeout(resolve,150));
      }
      assert.ok(text.includes("القِراءة"),"Expected logical Arabic text in the desktop reader");
      await body.locator("#orig-1 .pdf-text-content").waitFor({state:"attached"});
      assert.equal(await body.locator('#bar [data-view="translation"]').isVisible(),false);
      assert.ok((await body.locator(".paper-head .scope").innerText()).includes(dict("ar")["有文字层的 PDF 可以直接搜索、选择和复制文字。"]));
      await body.locator('#bar [data-act="find"]').click();
      await body.locator("#readerFind input").fill("المؤقت");
      await body.locator("#orig-2 .pdf-find-active").first().waitFor({state:"attached"});
      assert.equal((await body.locator("#orig-2 .pdf-find-active").allTextContents()).join(""),"المؤقّت");
      assert.equal(await body.locator(".find-count").textContent(),"1 / 2");
      await body.locator("#readerFind input").press("Escape");
      assert.equal(await body.locator(".pdf-find-active").count(),0);
      console.log("PASS: new Arabic profile, Arabic filename, actual PDF upload and extraction without a model");
    }
    // Also check tagged and individually positioned glyphs when the extra fixtures exist.
    for (const producer of ["typst","fpdf"]) {
      const marked = path.join(out,producer,"global-text.pdf");
      if (!(await fs.stat(marked).catch(()=>null))) continue;
      const rows = JSON.parse(await fs.readFile(path.join(out,producer,"global-text.json"),"utf8"));
      await page.click("#tab-library");
      await fresh.locator("#importBtn").click();
      assert.equal(await fresh.locator("#impSource").inputValue(), "");
      const upload = page.waitForResponse(res=>res.url().includes("/api/import?") && res.request().method()==="POST");
      await fresh.locator("#fileInput").setInputFiles(marked);
      assert.ok((await upload).ok());
      const id = pdfId(await fs.readFile(marked));
      await fresh.locator('.row[data-id="'+id+'"]').waitFor();
      await page.evaluate(id=>window.easyreadTabs.open("/read/"+id), id);
      const body = page.frameLocator("#pane-"+id);
      const last = rows.at(-1).page;
      await body.locator("#orig-"+last).waitFor({state:"attached", timeout:60000});
      const normalized = text => text.replace(/\r\n/g,"\n").trim().normalize("NFC");
      for (const row of rows) {
        const name = "page-" + String(row.page).padStart(3,"0") + ".txt";
        const text = await fs.readFile(path.join(home,"library",id,"extract",name),"utf8");
        assert.equal(normalized(text), normalized(row.text), name + " / " + row.language);
      }
      await body.locator('#bar [data-act="find"]').click();
      await body.locator("#readerFind input").fill("الطالب");
      await body.locator("#orig-4 .pdf-find-active").first().waitFor({state:"attached"});
      assert.equal((await body.locator("#orig-4 .pdf-find-active").allTextContents()).join(""),"الطَّالِبُ");
      if (producer === "fpdf") {
        await body.locator("#readerFind input").fill("مرحبًا بكم");
        await body.locator("#orig-39 .pdf-find-active").first().waitFor({state:"attached"});
        assert.equal((await body.locator("#orig-39 .pdf-find-active").allTextContents()).join(""), "مرحبًابكم");
        console.log("PASS: desktop untagged PDF extraction on",rows.length,"pages and mixed-script quotation");
        continue;
      }
      await body.locator("#readerFind input").fill("يتكرر النص مرتين.");
      await body.locator("#orig-"+last+" .pdf-find-active").first().waitFor({state:"attached"});
      assert.equal(await body.locator(".find-count").textContent(), "1 / 2");
      await body.locator("#readerFind input").press("Enter");
      assert.equal(await body.locator(".find-count").textContent(), "2 / 2");
      console.log("PASS: desktop tagged PDF extraction on",rows.length,"pages, diacritics and repeated columns");
    }
    await app.close(); app = null;
    home = path.join(tmp,"seeded");
    await fs.mkdir(home);
    env.EASYREAD_HOME = home;
    delete env.EASYREAD_LIBRARY;
    await save("config", {engine:"none", target:"ar", library_dir:path.join(home,"library"),
      auto_translate:false, check_updates:false});
    await save("prefs",{ui:{lang:"auto"},reader:{mode:"bi"}});
    execFileSync(python, ["-X","utf8","-c",
      "from scripts.preview_global import web_sample; from pathlib import Path; import os; web_sample(Path(os.environ['EASYREAD_HOME']) / 'library' / 'ar-zh')"],
      {env, windowsHide:true});
    await start();
    const library = await check("ar");
    await page.evaluate(()=>window.easyreadTabs.open("/read/ar-zh"));
    await page.frameLocator("#pane-ar-zh").locator("#paper").waitFor({state:"attached"});
    await page.click("#tab-library");
    await page.screenshot({path:path.join(out, "desktop-ar.png")});
    await library.locator("#langBtn").click();
    await library.locator('#ctxmenu button[lang="en"]').click();
    const english = await check("en", true);
    assert.equal((await load("prefs")).ui.lang, "en");
    console.log("PASS: Arabic auto → English across the desktop shell, library and open article");
    await english.locator("#settingsBtn").click();
    await english.locator('[data-set-tab="reading"]').click();
    await english.locator("#langSel").selectOption("he");
    await english.locator("#setSave").click();
    await check("he", true);
    await page.click("#tab-ar-zh");
    const paper = page.frameLocator("#pane-ar-zh");
    await paper.locator("#bar").waitFor();
    await page.screenshot({path:path.join(out, "desktop-he.png")});
    assert.equal((await load("prefs")).ui.lang,"he");
    await app.close(); app = null;
    await start();
    await check("he");
    assert.equal((await load("config")).target,"ar");
    assert.deepEqual(errors, []);
    console.log("PASS: Hebrew on restart with Arabic translation target and isolated profile");
    await app.close(); app = null;
    home = path.join(tmp,"shahmukhi");
    env.EASYREAD_HOME = home;
    env.EASYREAD_SYSTEM_LANG = "pa-PK";
    await fs.mkdir(home);
    await save("config", {engine:"none", target:"pa-Arab", auto_translate:false, check_updates:false});
    await start();
    const fallback = await check("en", false, "pa-Arab");
    await fallback.locator("#importBtn").click();
    await fallback.locator("#afterSeg [data-after=none] .guide-caption[lang=pa-Arab][dir=rtl]").waitFor();
    assert.equal(await fallback.locator("#impSource").inputValue(), "");
    assert.ok(await fallback.locator("#impSource").evaluate(el=>el.options[0].textContent
      .includes(PR.catalog.readingHelp["pa-Arab"].labels.source[4])));
    await fallback.locator("#importDlg [data-reading-guide] bdi[lang=pa-Arab]").click();
    assert.equal(await fallback.locator("#guideLanguage").inputValue(),"pa-Arab");
    assert.equal(await fallback.locator(".guide-tips p[lang=pa-Arab][dir=rtl]").count(),5);
    await fallback.locator(".guide-menu summary").first().click();
    assert.equal(await fallback.locator(".guide-menu[open] dd").count(),13);
    await page.screenshot({path:path.join(out, "desktop-shahmukhi.png")});
    assert.deepEqual(errors, []);
    console.log("PASS: Shahmukhi guide and translation target with English UI");
  } catch (err) {
    if (page) {
      console.error("Desktop page", page.url().split("?")[0].slice(0,120), errors);
      await page.screenshot({path:path.join(out,"desktop-error.png"),timeout:4000}).catch(()=>{});
    }
    throw err;
  } finally {
    if (app) await app.close().catch(()=>{});
    await fs.rm(tmp,{recursive:true,force:true,maxRetries:8,retryDelay:300});
  }
}
run().catch(e=>{console.error(e);process.exitCode=1});
