/* Run from the repo with Playwright in NODE_PATH, PYTHON set to the project
   interpreter, and (optionally) BROWSER_CHANNEL=msedge. Uses no private papers. */
const assert = require("node:assert/strict");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {spawn, execFileSync} = require("node:child_process");
const fs = require("node:fs/promises");
const os = require("node:os");
const {chromium} = require("playwright");
const catalog = require("../../easyread/web/languages.json");
const samplesByLanguage = require("../../scripts/global_passages.json");
const checkCaptions = require("./global-guides.cjs");

const python = process.env.PYTHON || (process.platform === "win32" ? ".venv\\Scripts\\python.exe" : "python3");
const fixture = "scripts/preview_global.py";
const out = path.resolve(process.env.GLOBAL_OUT || "outputs/global-preview");
const options = {windowsHide: true, encoding: "utf8", env: {...process.env, PYTHONUTF8: "1"}};
function ready(proc) {
  return new Promise((resolve, reject) => {
    let log = "";
    const timer = setTimeout(() => reject(new Error("Reader startup timed out. " + log.slice(-1400))), 70000);
    proc.stdout.setEncoding("utf8").on("data", s => {
      log += s;
      const url = log.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
      if (url) { clearTimeout(timer); resolve(url); }
    });
    proc.stderr.setEncoding("utf8").on("data", s => { log += s; });
    proc.on("error", reject);
    proc.on("exit", () => { clearTimeout(timer); reject(new Error(log.slice(-2600))); });
  });
}
async function main() {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "easyread-global-pdf-"));
  const browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || undefined, headless:true});
  let proc, base, token;
  const errors = [];
  let page;
  try {
    page = await browser.newPage({viewport:{width:1440, height:950}, locale:"en-US"});
    page.setDefaultTimeout(9000);
    page.on("pageerror", err => errors.push(err.message));
    page.on("response",async res => {
      if(res.url().includes("/pages/") && res.headers()["content-length"] === "0") errors.push("empty page variant");
      if(res.status() >= 400 && !res.url().includes("favicon")) console.error("HTTP",res.status(),res.url().slice(0,125), (await res.text().catch(()=>"")).slice(-110));
    });
    page.on("requestfailed", r=>{if(r.url().includes("/pages/")) console.warn("failed load",r.url().slice(0,125),r.failure());});
    await page.route(/^https?:\/\/(?!127\.0\.0\.1:)/, route => route.abort());
    const samples = JSON.parse(execFileSync(python, [fixture, "--sources"], options));
    await fs.mkdir(out, {recursive:true});
    for (const [id, source] of Object.entries(samples)) {
      await page.setContent(source);
      await page.pdf({path:path.join(root, id+".pdf"), preferCSSPageSize:true, tagged:true});
      await fs.copyFile(path.join(root, id+".pdf"), path.join(out, id+"-source.pdf"));
    }
    proc = spawn(python, ["-u", fixture,"--files",root,"--out",out],options);
    base = await ready(proc);
    token = (await (await fetch(base + "/api/library")).json()).token;
    assert.ok(token);
    const post = async (endpoint,body) => {
      const response = await fetch(base + endpoint, {method:"POST",headers:{"X-Token":token,"Content-Type":"application/json"},body:JSON.stringify(body)});
      assert.equal(response.status,200, (await response.text()).slice(0,130));
    };
    const shot = name => page.screenshot({path:path.join(out,name+".png"), animations:"disabled"});
    const openReader = async id => {
      await page.goto(id.startsWith("file:") ? id : base+"/read/"+id);
      await page.locator("#b-p1 .zh").waitFor({state:"attached"});
      await page.evaluate(() => { PR.finishPaperChunks?.(); PR.setView("both"); });
      await page.locator("#b-p1 .en").waitFor();
      await page.evaluate(() => document.fonts.ready);
    };
    await page.goto(base + "/");
    await page.locator("#list .row").first().waitFor();
    await page.click("#langBtn");
    const menuSearch = page.locator("#ctxmenu .ui-language-search");
    await menuSearch.fill("nonexistent-locale");
    assert.equal(await page.locator('#ctxmenu button:visible').count(),0);
    assert.ok(await page.locator('#ctxmenu [role="status"]').isVisible());
    const previousLanguage=await page.evaluate(()=>[PR.lang,PR.target]);
    await menuSearch.fill("ps");
    assert.equal(await page.locator('#ctxmenu button:visible').first().getAttribute("data-guide-lang"),"ps");
    await menuSearch.press("Enter");
    await page.locator(".reading-guide[open]").waitFor();
    assert.equal(await page.inputValue("#guideLanguage"), "ps");
    await page.locator(".reading-guide [data-dismiss]").click();
    assert.deepEqual(await page.evaluate(()=>[PR.lang,PR.target]),previousLanguage);
    await page.click("#langBtn");
    await menuSearch.fill("阿拉伯语");
    assert.equal(await page.locator('#ctxmenu button:visible').first().getAttribute("lang"),"ar");
    await menuSearch.press("ArrowDown");
    assert.equal(await page.evaluate(()=>document.activeElement.lang),"ar");
    await page.keyboard.press("Escape");
    await page.click("#langBtn");
    await menuSearch.fill("ar-SA");
    await menuSearch.press("Enter");
    await page.waitForFunction(() => document.documentElement.lang === "ar");
    await page.locator("#list .row").first().waitFor();
    await shot("ar-library");
    const fit = async (view, selectors = []) => {
      const issues = await page.evaluate(selectors => {
        const all = [document.documentElement, ...selectors.flatMap(s => Array.from(document.querySelectorAll(s)))];
        return all.filter(e => e.clientWidth && e.scrollWidth > e.clientWidth + 3)
          .map(e => [e.id || e.className || e.tagName,e.scrollWidth,e.clientWidth]);
      }, selectors);
      assert.deepEqual(issues, [], view+" "+JSON.stringify(issues));
    };
    const selectText = async (selector, target) => {
      await page.locator(selector).scrollIntoViewIfNeeded();
      const text = await page.evaluate(([selector,target]) => {
        const el = document.querySelector(selector);
        const it = document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
        for (let node; (node=it.nextNode());) {
          const pos = node.textContent.indexOf(target);
          if (pos < 0) continue;
          const range = document.createRange();
          range.setStart(node,pos);
          range.setEnd(node,pos+target.length);
          const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
          el.dispatchEvent(new MouseEvent("mouseup",{bubbles:true}));
          return selection.toString();
        }
      }, [selector,target]);
      assert.equal(text,target);
      await page.waitForFunction(()=>PR.hasPendingSelection());
    };
    const checkPair = async (source, target) => {
      const sides = await page.evaluate(()=>["#b-p1 .en","#b-p1 .zh","#b-p3 .en","#b-p3 .zh","#b-eq1 .katex"].map(selector=>{
        const el=document.querySelector(selector);
        return [el.lang, getComputedStyle(el).direction];
      }));
      const pair = [source,target].map(lang=>[lang,lang==="ar"?"rtl":"ltr"]);
      assert.deepEqual(sides,[...pair,...pair,["","ltr"]]);
      assert.equal(await page.locator("#b-p1 .zh .snt").count(),2);
      assert.equal(await page.locator(".blk-error").count(),0);
      assert.equal(await page.locator(".blk-list li").count(),2);
    };
    const find = async (q, expected) => {
      await page.keyboard.press("Control+f");
      await page.locator(".find-panel input").fill(q);
      await page.waitForFunction(()=>CSS.highlights.get("reader-find-active")?.size === 1);
      assert.equal(await page.evaluate(()=>[...CSS.highlights.get("reader-find-active")][0].toString()),expected);
      await page.keyboard.press("Escape");
    };
    await fit("Arabic library",[".topbar",".list-head",".main"]);
    await page.click("#settingsBtn");
    await page.click('[data-set-tab="reading"]');
    assert.equal(await page.locator("#targetSel option").count(),Object.keys(catalog.languages).length);
    assert.equal(await page.locator("#langSel option").count(),catalog.ui.length+1);
    await shot("ar-settings");
    await page.click('[data-language-picker="targetSel"]');
    const search = page.locator(".language-picker input");
    for (const [name,code] of [["francais","fr"],["العربية","ar"],["日本語","ja"],["pt-br","pt-BR"],["हिन्दी","hi"],["he","he"]]) {
      await search.fill(name);
      assert.ok(await page.locator('.language-picker [data-code="'+code+'"]').count(), name);
    }
    await search.fill("فارسی");
    await shot("ar-picker");
    await search.press("Enter");
    assert.equal(await page.inputValue("#targetSel"),"fa");
    await page.keyboard.press("Escape");
    await page.goto(base + "/");
    await page.click("#importBtn");
    await shot("ar-import");
    await page.locator("#importDlg .dialog").screenshot({path:path.join(out,"arabic-import.png")});
    const ref = page.locator("#arxivRef");
    for (const [value, dir] of [["","ltr"],["10.18653/v1/N19-1423","ltr"],["القِراءة على الشاشة","rtl"]]) {
      await ref.fill(value);
      assert.equal(await ref.evaluate(el=>getComputedStyle(el).direction),dir);
    }
    await ref.fill("المقال ٤٢");
    await ref.evaluate(el => {
      el.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true,isComposing:true}));
    });
    assert.ok(await ref.isVisible(), "cancel composition without closing import");
    assert.equal(await ref.inputValue(), "المقال ٤٢");
    await page.keyboard.press("Escape");
    await openReader("en-ar");
    await checkPair("en","ar");
    await fit("bilingual",["#bar","#paper"]);
    await shot("ar-reader");
    // Swapping the first language also changes #paper.dir. It must not undo
    // the column swap. Text direction still belongs to each individual side.
    const chooseOrder = async (key, value) => {
      await page.click("#bar [data-order-menu]");
      await page.click('#orderMenu [data-'+key+'="'+value+'"]');
    };
    const initialSize = page.viewportSize();
    await chooseOrder("layout", "columns");
    for (const order of ["original", "translation"]) {
      await chooseOrder("order", order);
      await checkPair("en", "ar");
      const [source, translation] = await Promise.all([".en", ".zh"].map(
        side => page.locator("#b-p1 > " + side).boundingBox()));
      assert.ok(Math.abs(source.y - translation.y) < 2);
      assert.ok(order === "original" ? source.x > translation.x : translation.x > source.x,
        "first column on the right in the Arabic interface");
    }
    await shot("ar-columns");
    await page.setViewportSize({width: 360, height: 760});
    await page.waitForFunction(() => !document.body.classList.contains("bi-columns"));
    await checkPair("en", "ar");
    await fit("narrow fallback", ["#paper"]);
    assert.equal(await page.evaluate(() => PR.prefs.biLayout), "columns");
    await page.setViewportSize(initialSize);
    await page.waitForFunction(() => document.body.classList.contains("bi-columns"));
    assert.equal(await page.evaluate(() => PR.prefs.biOrder), "translation");
    await chooseOrder("layout", "stacked");
    // Force a single paragraph taller than a screen. The second match is
    // near the very end. A block-level jump would leave it out of sight.
    const longSide = page.locator("#b-p1 .zh").first();
    await longSide.evaluate(el => {
      el.textContent = "مدخلنا " + "نقرأ الكلمات على الشاشة ونقارنها بالنص الأصلي. ".repeat(120) + " مدخلنا";
    });
    await page.keyboard.press("Control+f");
    const findInput = page.locator(".find-panel input");
    await findInput.fill("مدخلنا");
    assert.equal(await page.locator(".find-count").textContent(), "1 / 2");
    const compositionKeys = await findInput.evaluate(el => ["Enter","Escape"].map(key =>
      el.dispatchEvent(new KeyboardEvent("keydown",{key,isComposing:true,bubbles:true,cancelable:true}))));
    assert.deepEqual(compositionKeys,[true,true]);
    assert.ok(await findInput.isVisible());
    assert.equal(await page.locator(".find-count").textContent(), "1 / 2");
    await findInput.press("Enter");
    assert.equal(await page.locator(".find-count").textContent(), "2 / 2");
    await page.waitForFunction(()=>{
      const hit = [...CSS.highlights.get("reader-find-active")][0].getBoundingClientRect();
      return document.querySelector("#b-p1 .zh").getBoundingClientRect().top < -innerHeight &&
        hit.top > document.querySelector("#bar").getBoundingClientRect().bottom && hit.bottom < innerHeight;
    });
    await page.locator("#readerFind [data-close]").press("Enter");
    assert.ok(!await findInput.isVisible());
    await openReader("en-ar");
    await page.click('#bar [data-act="settings"]');
    for (const [entry, number] of [["٢٫١",2.1],["1,95",1.95],["١٫٩",1.9]]) {
      const lineHeight = page.locator('#settings [data-rv="lh"]');
      await lineHeight.selectText();
      await page.keyboard.insertText(entry);
      assert.equal(await lineHeight.evaluate(e=>e.valueAsNumber),number);
      await lineHeight.press("Enter");
      await page.waitForFunction(n=>PR.prefs.lh===n,number);
    }
    await page.click('[data-language-picker="readerSource"]');
    await search.fill("français");
    await search.press("Enter");
    await page.waitForFunction(()=>document.querySelector("#b-p1 .en")?.lang==="fr");
    await page.reload();
    await page.locator("#b-p1 .en[lang=fr]").waitFor();
    assert.equal(await page.locator("#b-p1 .zh").getAttribute("lang"),"ar");
    await page.click('#bar [data-act="settings"]');
    assert.equal(await page.inputValue("#readerSource"),"fr");
    await page.selectOption("#readerSource","");
    await page.waitForFunction(()=>document.querySelector("#b-p1 .en")?.lang==="en");
    await page.keyboard.press("Escape");
    await checkPair("en","ar");
    await page.click('#bar [data-view="original"]');
    assert.ok(!await page.locator("#b-p1 .zh").isVisible());
    await page.click('#bar [data-view="translation"]');
    assert.ok(!await page.locator("#b-p1 .en").isVisible());
    const arabicKey = (key, code, ctrlKey = false) => page.evaluate(([key,code,ctrlKey]) =>
      document.body.dispatchEvent(new KeyboardEvent("keydown", {key, code, ctrlKey, bubbles:true, cancelable:true})),[key,code,ctrlKey]);
    assert.equal(await arabicKey("لا","KeyB"), false);
    assert.equal(await page.evaluate(()=>PR.readingView()),"both");
    assert.equal(await arabicKey("ب","KeyF",true), false);
    await page.locator(".find-panel input").waitFor();
    await page.locator(".find-panel input").press("Escape");
    await page.click('#bar [data-view="translation"]');
    await find("Does reading change","Does reading change");
    assert.equal(await page.evaluate(()=>PR.readingView()),"both");
    await find("القراءة","القِراءة");
    await page.click("#bar [data-order-menu]");
    await page.click('#orderMenu [data-order="original"]');
    assert.equal(await page.locator("#b-p1 > div:first-of-type").getAttribute("dir"),"ltr");
    await page.click("#bar [data-order-menu]");
    await page.click('#orderMenu [data-order="translation"]');
    await selectText("#b-p1 .zh","القِراءة على الشاشة");
    await shot("ar-selection");
    await page.keyboard.press("1");
    await page.locator("#b-p1 .zh mark.hl").first().waitFor();
    await selectText("#b-p2 .zh","24 شخصًا");
    await page.keyboard.press("n");
    await page.locator(".card textarea:visible").first().fill("ملاحظة عن 24 شخصًا · PDF");
    await page.keyboard.press("Control+Enter");
    await page.evaluate(()=>{ PR.closeNoteEditor?.(); return PR.flush(); });
    await page.reload();
    await page.locator("#b-p1 .zh mark.hl").first().waitFor();
    assert.equal((await page.locator("#b-p1 .zh mark.hl").allTextContents()).join(""), "القِراءة على الشاشة");
    assert.ok(await page.evaluate(()=>PR.myNotes().some(n=>n.body==="ملاحظة عن 24 شخصًا · PDF")));
    await shot("ar-notes");
    // These exports are created after edits, unlike the pristine startup
    // samples. Check the actual payload behind both menu actions.
    const live = async part => (await (await fetch(base+"/api/p/en-ar/part/"+part)).json()).data;
    const saved = await live("reader"), discussion = await live("discussion");
    assert.ok(JSON.stringify(saved.notes).includes("ملاحظة عن 24 شخصًا · PDF"));
    assert.ok(Object.keys(saved.notes).length>=2);
    for (const variant of ["","?mobile=1"]) {
      const response = await fetch(base+"/api/p/en-ar/export"+variant);
      assert.equal(response.status,200);
      const raw = (await response.text()).match(/<script id="pr-data" type="application\/json">([^<]+)<\/script>/);
      const data = JSON.parse(raw[1]);
      assert.deepEqual(data.reader.notes,saved.notes);
      assert.deepEqual(data.discussion,discussion);
    }
    await page.keyboard.press("o");
    await page.waitForFunction(()=>document.querySelector(".pv-page[data-n='1'] img")?.naturalWidth>0);
    await page.locator('.pv-page[data-n="1"] .pdf-text-content').waitFor({state:"attached"});
    await shot("ar-page");
    await page.click('[data-pv="next"]');
    await page.waitForFunction(()=>document.querySelector(".pv-label").textContent.includes("2 / 2"));
    await page.click('[data-pv="prev"]');
    await page.waitForFunction(()=>document.querySelector(".pv-label").textContent.includes("1 / 2"));
    await page.keyboard.press("o");
    await page.setViewportSize({width:390,height:844});
    await page.evaluate(()=>window.scrollTo(0,0));
    await fit("mobile bilingual",["#paper","#bar"]);
    await shot("ar-reader-mobile");
    await page.click('#bar [data-act="settings"]');
    await shot("ar-reader-settings-mobile");
    await page.keyboard.press("Escape");
    await page.goto(base+"/");
    await page.locator("#list .row").first().waitFor();
    assert.ok(await page.evaluate(()=>document.querySelector(".topbar").getBoundingClientRect().bottom <= document.querySelector(".list-head").getBoundingClientRect().top+1));
    await shot("ar-library-mobile");
    await page.click("#settingsBtn");
    await page.click('[data-set-tab="reading"]');
    await shot("ar-settings-mobile");
    await page.setViewportSize({width:1440,height:950});
    await openReader("ar-en");
    await checkPair("ar","en");
    await shot("ar-original");
    await page.keyboard.press("o");
    await page.waitForFunction(()=>document.querySelector(".pv-page[data-n='1'] img")?.naturalWidth>0);
    await page.locator('.pv-page[data-n="1"] .pdf-text-content').waitFor({state:"attached"});
    assert.ok((await page.locator('.pv-page[data-n="1"] .pdf-text-content').textContent()).includes("القِراءة"));
    await shot("ar-pdf");
    await page.keyboard.press("o");
    await selectText("#b-p1 .en","القِراءة");
    await page.keyboard.press("2");
    await page.locator("#b-p1 .en mark.hl").first().waitFor();
    await page.evaluate(()=>PR.flush());
    await page.reload();
    await page.locator("#b-p1 .en mark.hl").first().waitFor();
    assert.equal(await page.locator("#b-p1 .en mark.hl").first().textContent(),"القِراءة");
    for (const [file,width] of [["",1080],["ar-raw.html",1080],["ar-raw-mobile.html",360]]) {
      await page.setViewportSize({width,height:730});
      await page.goto(file ? pathToFileURL(path.join(out,file)).href + "#orig-1" : base+"/read/ar-raw");
      await page.locator("#orig-1 .pdf-text-content").waitFor({state:"attached"});
      assert.equal(await page.locator("#paper .blk").count(),0);
      assert.equal(await page.locator('#bar [data-view="translation"]').isVisible(),false);
      assert.ok(await page.evaluate(()=>document.querySelector(".paper-head .scope").textContent.includes(PR.t("有文字层的 PDF 可以直接搜索、选择和复制文字。"))));
      if (file) await page.click('#bar [data-act="find"]');
      else await page.keyboard.press("Control+f");
      const needle = page.locator(".find-panel input");
      const verify = async (n, value, number) => {
        await page.waitForFunction(([n,value,number])=>{
          const active = [...document.querySelectorAll("#orig-"+n+" .pdf-find-active")];
          return active.map(s=>s.textContent).join("") === value &&
            document.querySelector(".find-count")?.textContent === number &&
            active[0]?.getBoundingClientRect().top < innerHeight && active[0]?.getBoundingClientRect().top > 0;
        },[n,value,number],{timeout:6000});
      };
      await needle.fill("القراءة");
      await verify(1,"القِراءة","1 / 1");
      await needle.fill("المؤقت");
      await verify(2,"المؤقّت","1 / 2");
      if (file && width === 1080) {
        // The delayed alignment with #orig-1 after fonts load must not undo a search.
        await page.waitForFunction(() => performance.now() >= 1150);
        assert.equal(new URL(page.url()).hash,"#orig-2");
      }
      await needle.press("Enter");
      await verify(2,"المؤقّت","2 / 2");
      await needle.press("Shift+Enter");
      await verify(2,"المؤقّت","1 / 2");
      await needle.fill("09:15:08");
      await verify(2,"09:15:08","1 / 1");
      await shot(file ? "raw-find-"+width : "raw-find-online");
      await needle.fill("٠٩:١٥:٠٨");
      await verify(2,"09:15:08","1 / 1");
      await needle.fill("غيرموجود");
      await page.waitForFunction(()=>document.querySelector(".find-count").textContent==="0 / 0");
      await needle.fill("القراءة");
      await verify(1,"القِراءة","1 / 1");
      if (file) await page.click('#readerFind [data-close]');
      else await needle.press("Escape");
      assert.equal(await page.getAttribute('#bar [data-act="find"]',"aria-expanded"), "false");
      assert.equal(await page.locator(".pdf-find").count(),0);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1),true);
    }
    console.log("PASS: raw PDF search on server, offline and mobile (Arabic without vowels, repeated words, times)");
    await page.setViewportSize({width:1440,height:950});
    for (const ui of ["zh","en","ar"]) {
      await post("/api/prefs",{ui:{lang:ui}});
      await openReader("en-ar");
      assert.equal(await page.evaluate(()=>PR.lang),ui);
      await checkPair("en","ar");
      if (ui==="zh") await shot("zh-reading-ar");
    }
    const langs = process.env.GLOBAL_LOCALES === "all" ? catalog.ui : (process.env.GLOBAL_LOCALES || "").split(",").filter(Boolean);
    const clipping=[];
    for (const ui of langs) {
      await post("/api/prefs",{ui:{lang:ui}});
      const check = async (screen, selectors) => {
        await page.evaluate(() => document.fonts.ready);
        await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        const metrics = await page.evaluate(selectors => {
          const root = document.documentElement;
          const widths = [root, ...selectors.flatMap(s => Array.from(document.querySelectorAll(s)))];
          const leaks = [];
          const it = document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
          for (let node; (node = it.nextNode());) {
            if (!/[\u3400-\u9fff]/.test(node.textContent)) continue;
            const el = node.parentElement;
            if (el?.closest("option,script,style,[translate=no],.t1,.t2") || !el?.getClientRects().length) continue;
            leaks.push(node.textContent.trim().slice(0,60));
          }
          return {lang:root.lang,dir:root.dir,leaks,overflow:widths.filter(el => el.clientWidth && el.scrollWidth>el.clientWidth+4)
            .map(el => [el.id || el.className || el.tagName,el.scrollWidth,el.clientWidth])};
        },selectors);
        assert.equal(metrics.lang,ui==="zh" ? "zh-CN" : ui);
        assert.equal(metrics.dir,catalog.rtl.includes(ui) ? "rtl":"ltr");
        if(!["zh","zh-Hant","ja"].includes(ui) && metrics.leaks.length) clipping.push([ui,screen,"Han",metrics.leaks.slice(0,5)]);
        if(metrics.overflow.length) clipping.push([ui,screen,metrics.overflow]);
        if(process.env.GLOBAL_SHOTS?.split(",").includes(ui)) await shot(ui+"-"+screen);
      };
      await page.setViewportSize({width:1280,height:840});
      await page.goto(base+"/");
      await page.locator("#list .row").first().waitFor();
      assert.equal(await page.evaluate(()=>PR.lang),ui);
      assert.ok(await page.locator("#langBtn").isVisible());
      await check("library",[".topbar",".list-head",".main"]);
      await page.click("#settingsBtn");
      await page.click('[data-set-tab="reading"]');
      assert.equal(await page.inputValue("#langSel"),ui);
      assert.equal(await page.locator("#targetSel option").count(),Object.keys(catalog.languages).length);
      await check("settings",[".dialog",".set-head",".set-tabs"]);
      await page.setViewportSize({width:360,height:800});
      await check("settings-narrow",[".dialog",".set-head",".set-tabs"]);
      await page.keyboard.press("Escape");
      await check("library-narrow",[".topbar",".list-head",".main"]);
      await checkCaptions.library(page, ui);
      // Exercise all three nonempty category prompts. Use temporary in-memory
      // categories only and cancel without saving, even in the test profile.
      for (const [sub,n] of [[0,7],[1,0],[2,7]]) {
        const name=sub===0 ? "W".repeat(30) : "AI (2026) · مراجعة";
        const prompt=await page.evaluate(({sub,n,name})=>{
          const L=PR.lib, cats=L.side.cats, items=L.items;
          try {
            L.side.cats=[name,...Array.from({length:sub},(_,i)=>name+"/"+i)];
            L.items=Array.from({length:n},()=>({tags:[sub?name+"/0":name]}));
            L.deleteCat(name);
          } finally { L.side.cats=cats; L.items=items; }
          const box=document.querySelector("dialog.confirm[open]");
          return {title:box.querySelector(".cf-title").textContent,body:box.querySelector(".cf-body").textContent,
            focus:document.activeElement?.dataset.cf};
        },{sub,n,name});
        assert.equal(prompt.focus,"no");
        assert.ok(prompt.title.includes("\u2068"+name+"\u2069"));
        if(sub)assert.ok(prompt.body.includes(String(sub)),ui+" "+prompt.body);
        if(n)assert.ok(prompt.body.includes(String(n)),ui+" "+prompt.body);
        await check("category-"+sub,[".confirm",".cf-title",".cf-body",".cf-acts",".cf-acts button"]);
        await page.keyboard.press("Escape");
        await page.locator("dialog.confirm").waitFor({state:"detached"});
      }
      // The real no-model state and a test model must remain distinguishable in
      // review screenshots. Never send papers to an actual model in this test.
      const action = mode => page.locator('#afterSeg [data-after="'+mode+'"]');
      await page.evaluate(() => {
        PR.ls.del("easyread-import");
        PR.openImport();
      });
      assert.ok(await action("read").isDisabled());
      assert.ok(await action("translate").isDisabled());
      assert.ok(await action("none").evaluate(e=>e.classList.contains("on")));
      await check("import-off",["#importDlg .dialog","#afterSeg","#modelRow",".imp-source"]);
      assert.ok(await page.isDisabled("#impModel"));
      assert.ok(await page.isVisible("#importOnlyHint"));
      assert.equal(await page.inputValue("#impSource"), "");
      await page.click("#importDlg [data-reading-guide]");
      await page.locator(".reading-guide[open]").waitFor();
      assert.equal(await page.locator(".guide-tips p").count(),5);
      await page.click('[data-language-picker="guideLanguage"]');
      await page.fill(".language-picker input", "ps");
      await page.locator(".language-picker input").press("Enter");
      assert.equal(await page.inputValue("#guideLanguage"), "ps");
      assert.equal(await page.locator(".guide-tips p[lang=ps][dir=rtl]").count(),5);
      await page.locator(".guide-menu summary").first().click();
      assert.equal(await page.locator(".guide-menu[open] dd").count(),13);
      assert.equal(await page.locator(".guide-tips kbd").first().textContent(),"Ctrl+F");
      await check("guide-narrow",[".reading-guide",".guide-tips",".guide-menu[open] dl"]);
      const captureGuides = process.env.GLOBAL_GUIDES === "1";
      if (captureGuides) {
        // Render each native guide in its actual fallback UI. Expand all five
        // sections at phone width to catch clipping in mixed-direction labels.
        const ids = await page.evaluate(() => Object.keys(PR.catalog.readingHelp)
          .filter(id => (PR.catalog.ui.includes(id) ? id : id==="pt-BR" ? "pt" : "en") === PR.lang));
        for (const id of ids) {
          await page.selectOption("#guideLanguage",id);
          await page.evaluate(() => document.fonts.ready);
          if (process.env.GLOBAL_SHOTS?.split(",").includes(ui)) {
            await page.locator(".reading-guide").screenshot({path:path.join(out,"guide-"+id+".png"),animations:"disabled"});
          }
          const metrics=await page.evaluate(id=>{
            const root=document.querySelector(".reading-guide");
            const all=q=>[...root.querySelectorAll(q)];
            const menus=all(".guide-menu");
            for (const d of menus) d.open=true;
            const spills=[root,...all(".guide-tips, .guide-menu, .guide-menu dl, dt, dd, p, summary")]
              .filter(el=>el.clientWidth&&el.scrollWidth>el.clientWidth+2)
              .map(el=>[el.tagName,el.textContent.slice(0,26)]);
            const wrong=all(".guide-tips p, .guide-menu dd bdi").filter(el=>
              el.lang!==PR.htmlLang(id)||getComputedStyle(el).direction!==(PR.rtl(id)?"rtl":"ltr")).length
              + all(".guide-menu summary").filter(el=>el.childElementCount===2 &&
                el.firstElementChild.textContent===el.lastElementChild.textContent).length;
            return {spills,wrong,tips:all(".guide-tips p").length,pairs:all(".guide-menu dd").length};
          },id);
          assert.deepEqual(metrics,{spills:[],wrong:0,tips:5,pairs:ui===id?0:66},id+" reading guide "+JSON.stringify(metrics));
        }
      }
      await page.keyboard.press("Escape");
      await page.locator(".reading-guide").waitFor({state:"detached"});
      assert.equal(await page.inputValue("#impSource"), "");
      assert.ok(await action("none").evaluate(e=>e.classList.contains("on")));
      await page.click('[data-language-picker="impSource"]');
      await page.fill(".language-picker input", "pa-PK");
      await page.locator(".language-picker input").press("Enter");
      assert.equal(await page.inputValue("#impSource"), "pa-Arab");
      assert.ok(await action("none").evaluate(e=>e.classList.contains("on")));
      await page.click("#impEngine");
      await page.locator('#settingsDlg [data-set-tab="chat"].on').waitFor();
      await page.keyboard.press("Escape");
      await page.evaluate(() => {
        PR.lib.engine = "test";
        PR.lib.engineLabel = "EasyRead Test";
        PR.openImport();
      });
      assert.equal(await page.inputValue("#impSource"), "");
      assert.ok(await action("none").evaluate(e=>e.classList.contains("on")));
      await action("read").click();
      assert.ok(await page.isEnabled("#impModel"));
      assert.equal(await page.isVisible("#importOnlyHint"),false);
      assert.ok((await page.textContent("#originalModelHint")).includes(await action("none").textContent()), ui);
      await action("translate").click();
      assert.ok((await page.textContent("#originalTargetHint")).includes(await action("read").textContent()), ui);
      await page.locator("#importDlg .imp-more > summary").click();
      await page.locator('#scopeSeg [data-scope="range"]').click();
      await check("import-narrow",["#importDlg .dialog","#afterSeg","#afterSeg button","#scopeSeg","#scopeSeg button",
        "#importDlg .imp-opts","#importDlg .imp-bulk","#importDlg .first-n"]);
      if (["ar","he","ur","fa","hi","bn","en"].includes(ui)) {
        const from = page.locator("#pgFrom"), to = page.locator("#pgTo");
        const before = (await from.boundingBox()).x < (await to.boundingBox()).x;
        assert.equal(before, !catalog.rtl.includes(ui), ui+" range order");
        await from.selectText();
        await page.keyboard.insertText("١٢");
        assert.equal(await from.inputValue(),"12");
        await from.press("ArrowUp");
        assert.equal(await from.inputValue(),"13");
        await to.selectText();
        await page.keyboard.insertText("۴۵");
        assert.equal(await to.inputValue(),"45");
        await to.press("Control+z");
        assert.equal(await to.inputValue(),"10");
        await to.selectText();
        await page.keyboard.insertText("७५");
        assert.equal(await to.inputValue(),"75");
        const p = await page.evaluate(() => PR.ls.get("easyread-import"));
        assert.deepEqual([p.scope,p.from,p.to],["range",13,75]);
      }
      await checkCaptions(page, out, ui, "import");
      await page.keyboard.press("Escape");
      await openReader("en-ar");
      await checkPair("en","ar");
      await check("reader-narrow",["#bar","#paper"]);
      await page.click('#bar [data-act="settings"]');
      await check("prefs-narrow",["#settings","#settings .seg"]);
      await checkCaptions(page, out, ui, "prefs");
      await page.keyboard.press("Escape");
      // The captions fixture above emulates other system locales. Restore
      // the single-UI reader, including hidden dialogs, for the leak check.
      if (captureGuides && ["en","pt"].includes(ui)) await openReader("en-ar");
      // Exercise the real template preview API while the paper target is
      // Arabic and the UI cycles through all supported languages.
      await page.evaluate(() => PR.chatStyles.manage("standard", "standard", () => {}));
      const dialog = page.locator("#chatTemplateDialog");
      await check("templates",["#chatTemplateDialog","#chatTemplateDialog li button"]);
      await dialog.locator('[data-view="ste100"]').click();
      const template = dialog.locator("[data-prompt]");
      await template.filter({hasText:"ASD-STE100"}).waitFor();
      const prompt = (await template.textContent()).trim();
      assert.ok(prompt.includes("العربية"),ui+" did not preserve the paper language");
      assert.equal(await template.evaluate(el=>getComputedStyle(el).direction),
        catalog.rtl.includes(ui) ? "rtl" : "ltr", "answer template direction "+ui);
      await check("template-detail",["#chatTemplateDialog","#chatTemplateDialog [data-prompt]"]);
      await dialog.locator("[data-copy]").click();
      const copy = dialog.locator('textarea[name="prompt"]');
      assert.equal(await copy.inputValue(),prompt,ui+" template copied intact");
      await copy.fill("English text 123");
      assert.equal(await copy.evaluate(el=>getComputedStyle(el).direction),"ltr");
      await copy.fill("نص عربي 123");
      assert.equal(await copy.evaluate(el=>getComputedStyle(el).direction),"rtl");
      await dialog.locator("[data-close]").click();
      await page.setViewportSize({width:1280,height:840});
      await check("reader",["#bar","#paper"]);
    }
    if (langs.length) {
      await fs.writeFile(path.join(out,"locale-layout.json"), JSON.stringify({langs,clipping},null,2));
      assert.deepStrictEqual(clipping,[],JSON.stringify(clipping).slice(0,850));
      console.log(`PASS: library, reading settings and bilingual reader in ${langs.length} locales at 360 and 1280px.`);
    }
    const shared = await browser.newPage({viewport:{width:1080,height:800}});
    try {
      const url = pathToFileURL(path.join(out,"ar-en.html")).href;
      await shared.goto(url);
      await shared.locator("#paper .blk-para .en").first().waitFor();
      assert.deepEqual(await shared.evaluate(()=>[PR.readingView(),PR.originalFirst()]), ["both",true]);
      await shared.locator('#bar [data-view="translation"]').click();
      await shared.reload();
      await shared.locator("#paper .blk-para .zh").first().waitFor();
      assert.equal(await shared.evaluate(()=>PR.readingView()), "translation");
    } finally { await shared.close(); }
    for (const file of ["en-ar.html","ar-en.html","en-ar-mobile.html"]) {
      if (file.includes("mobile")) await page.setViewportSize({width:375,height:812});
      await openReader(pathToFileURL(path.join(out,file)).href);
      await checkPair(...file.slice(0,5).split("-"));
      await fit("offline "+file,["#paper","#bar"]);
      await shot(file.split(".")[0]+"-offline");
    }
    await post("/api/prefs",{ui:{lang:"zh"}});
    for (const online of [true,false]) {
      await page.setViewportSize(online ? {width:1280,height:840} : {width:390,height:844});
      await page.goto(online ? base+"/read/web-ar-zh" : pathToFileURL(path.join(out,"web-ar-zh.html")).href);
      await page.waitForFunction(()=>window.PR?.webContentWindow?.()?.document.querySelector("p [data-easyread-side]"));
      await page.evaluate(()=>PR.setView("both"));
      const frame = page.frameLocator("#webSnapshot");
      const paragraph = frame.locator("p").first();
      await shot(online?"web-ar-zh":"web-ar-zh-mobile");
      assert.equal(await paragraph.locator("strong [data-easyread-side=en]").getAttribute("dir"),"rtl");
      assert.equal(await paragraph.locator("strong [data-easyread-side=zh]").getAttribute("lang"),"zh-CN");
      await page.keyboard.press("Control+f");
      await page.locator(".find-panel input").fill("تتغير لغة القراءة");
      await page.waitForFunction(()=>PR.webContentWindow().CSS.highlights.get("reader-find-active")?.size===1);
      assert.equal(await page.evaluate(()=>[...PR.webContentWindow().CSS.highlights.get("reader-find-active")][0].toString()),
        "تتغيّر لغةُ القِراءة");
      await page.keyboard.press("Escape");
      await page.evaluate(()=>PR.setView("original"));
      assert.equal(await paragraph.getAttribute("dir"),"rtl");
      await page.evaluate(()=>PR.setView("translation"));
      assert.equal(await paragraph.getAttribute("dir"),"ltr");
      await page.evaluate(()=>PR.setView("both"));
      assert.equal(await frame.locator("pre").evaluate(el=>getComputedStyle(el).direction),"ltr");
      if(!online) await page.click('#bar [data-act="settings"]');
      await page.click('[data-web-layout="reader"]:visible');
      await page.locator("#paper .en[lang=ar]").first().waitFor();
      await fit("web article",["#bar","#paper"]);
      await page.click('[data-web-layout="native"]:visible');
    }
    const allSamples = {...samplesByLanguage, ...require("../../scripts/global_script_samples.json")};
    assert.deepEqual(Object.keys({...allSamples,zh:null}).sort(),Object.keys(catalog.languages).sort());
    const expected = Object.entries(allSamples).map(([code,[source,translation]]) =>
      [code,catalog.rtl.includes(code) ? "rtl":"ltr",source,"zh-CN","ltr",translation]);
    await page.setViewportSize({width:1280,height:900});
    await page.goto(pathToFileURL(path.join(out,"atlas.html")).href);
    await page.waitForFunction(()=>PR.webContentWindow?.()?.document.querySelector("p [data-easyread-side]"));
    await page.evaluate(()=>{ PR.setView("both"); PR.setBiOrder("original"); });
    const native = await page.evaluate(()=>[...PR.webContentWindow().document.querySelectorAll("article > p")].map(p =>
      ["en","zh"].flatMap(side => {
        const s=p.querySelector('[data-easyread-side="'+side+'"]');
        return [s.lang,s.dir,s.textContent];
      })));
    assert.deepStrictEqual(native,expected);
    await shot("world");
    await page.click('#bar [data-web-layout="reader"]');
    await page.locator("#paper .blk-para .en").first().waitFor();
    const reader = await page.evaluate(()=>{
      PR.finishPaperChunks?.();
      return [...document.querySelectorAll("#paper .blk-para")].map(p=>["en","zh"].flatMap(side=>{
        const s=p.querySelector("."+side);
        return [s.lang, getComputedStyle(s).direction,s.textContent];
      }));
    });
    assert.deepStrictEqual(reader,expected);
    await page.keyboard.press("Control+f");
    const searchBox = page.locator(".find-panel input");
    for (const [query,original,approx] of [
      ["zrodlo","źródło",true], ["źródło","źródło",false],
      ["τυπος παραμενει","τύπος παραμένει",true], ["τύπος παραμένει","τύπος παραμένει",false]
    ]) {
      await searchBox.fill(query);
      await page.waitForFunction(([original,approx])=>{
        const counter=document.querySelector(".find-count");
        const hit=CSS.highlights.get("reader-find-active");
        return hit?.size===1 && [...hit][0].toString()===original &&
          counter.textContent.startsWith("≈ ")===approx &&
          counter.title===(approx?PR.t("近似匹配"):"") &&
          counter.hasAttribute("aria-label")===approx;
      },[original,approx],{timeout:4500});
    }
    await searchBox.press("Escape");
    await page.click('#bar [data-act="settings"]');
    await page.click("#settings [data-reading-guide]");
    await page.selectOption("#guideLanguage","ps");
    assert.equal(await page.locator(".guide-tips p[lang=ps][dir=rtl]").count(),5);
    await page.locator(".guide-menu summary").first().click();
    assert.equal(await page.locator(".guide-menu[open] dd").count(),13);
    await page.locator(".reading-guide [data-dismiss]").click();
    await page.keyboard.press("Escape");
    const typography = await page.evaluate(()=>{
      const check = code=>getComputedStyle(document.querySelector('#paper .en[lang="'+code+'"]')).fontFamily;
      const defaults = ["ja","zh-Hant","ar","ur"].map(check);
      const root=document.documentElement;
      PR.applyReadingFont({font:"custom",customFont:"Sample Local Font"},root);
      const custom=check("ja");
      PR.applyReadingFont(PR.prefs,root);
      return {defaults,custom};
    });
    for (const [index,font] of ["Noto Serif JP","Noto Serif TC","Noto Naskh Arabic","Noto Nastaliq Urdu"].entries()) {
      assert.ok(typography.defaults[index].includes(font),typography.defaults.join(" / "));
    }
    assert.match(typography.custom,/Sample Local Font.*Noto Serif JP/);
    assert.ok(await page.evaluate(()=>PR.searchText("ڪتاب")!==PR.searchText("کتاب")));
    // A selection or an independently rendered block in any of the catalog
    // languages must not inherit the UI direction, even on a mixed page.
    const targets = await page.evaluate(()=>PR.TARGETS.map(([id,name])=>{
      const el = document.createElement("span");
      PR.setTextLanguage(el,id);
      return [id,el.lang,el.dir,!!name,PR.matchLanguages(id)[0]?.code];
    }));
    assert.equal(targets.length,Object.keys(catalog.languages).length);
    for(const [code,lang,dir,hasName,firstMatch] of targets) {
      assert.deepEqual([lang,dir,hasName,firstMatch],[code==="zh"?"zh-CN":code,catalog.rtl.includes(code)?"rtl":"ltr",true,code]);
    }
    await fit("multilingual reading",["#bar","#paper"]);
    await page.setViewportSize({width:360,height:800});
    await fit("multilingual on narrow screens",["#bar","#paper"]);
    await shot("world-narrow");
    for(const [q,match] of [["סימנייה","סימנייה"],["جملے","جملے"],["सामान्य","सामान्य"],["অনুচ্ছেদে","অনুচ্ছেদে"],
      ["ประโยคเดิม","ประโยคเดิม"],["istanbul","İstanbul"],["re\u0301sume\u0301","résumé"],["źródło","źródło"],
      ["بىرىنچى","بىرىنچى"],["לייען","לייען"],["ފޮތެއް","ފޮތެއް"],
      ["ڪتاب جي","ڪتاب جي"],["පිටුවේ","පිටුවේ"],["መጀመሪያው","መጀመሪያው"]]) {
      await find(q,match);
    }
    console.log("PASS: paragraph languages and directions in both layouts across "+expected.length+" language pairs.");
    assert.deepStrictEqual(errors, []);
    console.log("PASS: Arabic interface, two real PDFs, web snapshot, direction, search, sentence spans, mixed-script notes, highlights, reload, settings and offline exports.");
  } catch (e) {
    console.error("page errors",errors);
    console.error("images",await page?.evaluate(()=>Array.from(document.querySelectorAll(".pv-page img"),img=>[img.src.slice(0,110),img.naturalWidth])).catch(()=>[]));
    await page?.screenshot({path:path.join(out,"failed.png")}).catch(()=>{});
    throw e;
  } finally {
    if (base && token) await fetch(base+"/api/shutdown", {method:"POST",headers:{"X-Token":token, "Content-Type":"application/json"},body:"{}"}).catch(()=>{});
    else if (proc && proc.exitCode == null) proc.kill();
    await browser.close();
    if (proc && proc.exitCode == null) await new Promise(r => {
      const timer = setTimeout(()=>{proc.kill(); r()},4500);
      proc.once("exit",()=>{clearTimeout(timer);r()});
    });
    await fs.rm(root,{recursive:true,force:true});
  }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
