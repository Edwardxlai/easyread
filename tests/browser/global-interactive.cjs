/* Run with Playwright and optional BROWSER_CHANNEL. Stand-in for Electron IPC
   on an offline fixture, running the actual sandbox preload scripts. */
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const {textLanguage} = require("../../electron/interactive-reader.cjs");

const mock = [
  "const messages = []; const handlers = new Map();",
  "window.onMessage = (channel,...args) => handlers.get('easyread:'+channel)({},...args);",
  "window.lastSelection = () => messages.filter(m=>m[0]==='easyread:guest-selection').at(-1)?.[1];",
  "window.require = name => ({ipcRenderer:{on:(key,cb)=>handlers.set(key,cb), send:(...args)=>messages.push(args)}});"
].join("\n");
async function fixture(browser, files, markup) {
  const page = await browser.newPage({offline:true});
  page.errors = [];
  page.on("pageerror", e=>page.errors.push(e.message));
  page.setDefaultTimeout(7000);
  const scripts = await Promise.all(files.map(file=>fs.readFile(path.join("electron",file),"utf8")));
  await page.addInitScript({content: [mock,...scripts].join(";\n")});
  await page.goto("data:text/html;charset=utf-8,"+encodeURIComponent(markup));
  return page;
}

async function run() {
  const browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || undefined,headless:true});
  try {
    const page = await fixture(browser, ["interactive-language.cjs","interactive-page.js"],
      '<!doctype html><html lang=en><body><article><p lang="en-GB" dir=ltr>Study 12 <strong>results</strong></p>'+
      '<p id="solo">Reading</p><pre>Reading</pre><table><tr><td>Reading</td><td>Text</td></tr></table>'+
      '<figure><svg><text>Reading</text></svg></figure></article></body></html>');
    const pairs = [["Study 12","PDF للدراسة 12"],["results","النتائج"],["Reading","القِراءة"],["Text","النص"]];
    const send = (channel, ...args) => page.evaluate(([channel,...args])=>window.onMessage(channel,...args),[channel,...args]);
    await page.evaluate(()=>{window.prior = document.querySelector("p").firstChild;});
    const zhStart = pairs[0][1].length + 1;
    const runs = [["b1","Study 12 ",0,0],["b1","results",9,zhStart]];
    await send("interactive-text", pairs, [], runs, textLanguage({meta:{target:"ar"}}));
    await send("interactive-visibility", true);
    const p = page.locator("p").first();
    await page.waitForFunction(()=>document.querySelector("p").dir==="rtl");
    assert.equal(await p.textContent(),"PDF للدراسة 12 النتائج");
    assert.equal(await p.getAttribute("lang"),"ar");
    assert.equal(await page.locator("pre").textContent(),"Reading");
    assert.equal(await page.locator("svg text").textContent(),"Reading");
    assert.equal(await page.locator("table").evaluate(t=>getComputedStyle(t).direction),"ltr");
    assert.equal(await page.locator("td").first().getAttribute("dir"),"rtl");
    assert.equal(await page.evaluate(()=>window.prior===document.querySelector("p").firstChild),true);
    await send("interactive-language","translation-first");
    await page.waitForFunction(()=>document.querySelector("p strong").innerText.includes(" / "));
    assert.equal(await p.getAttribute("dir"),"rtl");
    await page.evaluate(()=>{
      const node = document.querySelector("strong").firstChild;
      const r = new Range();
      r.setStart(node,0);
      r.setEnd(node,"النتائج".length);
      getSelection().removeAllRanges();
      getSelection().addRange(r);
    });
    await page.keyboard.press("Shift");
    await page.waitForFunction(()=>window.lastSelection()?.parts?.length===1);
    const [part] = await page.evaluate(()=>window.lastSelection().parts);
    assert.deepEqual([part.anchor,part.side,part.start,part.quote], ["b1","zh",zhStart,"النتائج"]);
    await send("interactive-language","original-first");
    await page.waitForFunction(()=>document.querySelector("p").lang==="en-GB");
    assert.equal(await p.getAttribute("dir"),"ltr");
    assert.equal(await p.locator("strong").textContent(),"results / النتائج");
    await send("interactive-language", false);
    await page.waitForFunction(()=>document.querySelector("p").textContent==="Study 12 results");
    assert.equal(await page.locator("#solo").getAttribute("lang"),null);
    assert.equal(await page.locator("#solo").getAttribute("dir"),null);
    await send("interactive-text", [["Study 12","研究 12"],["results","结果"]], [], runs, textLanguage({meta:{target:"zh"}}));
    await send("interactive-language",true);
    await page.waitForFunction(()=>document.querySelector("p").lang==="zh-CN");
    assert.equal(await p.getAttribute("dir"),"ltr");
    assert.equal(await p.textContent(),"研究 12 结果");
    assert.deepEqual(page.errors,[]);
    console.log("PASS: live document direction, selection offsets, DOM restoration, code and table order");
    const toolbar = await fixture(browser,["selection-toolbar-preload.cjs"],'<!doctype html><html lang="zh"><div id=selbar></div></html>');
    for (const [lang,dir,label] of [["ar","rtl","ترجمة"],["en","ltr","Translate"]]) {
      await toolbar.evaluate(model=>window.onMessage("toolbar-paint",model),{lang,dir,theme:"light",html:"<button>"+label+"</button>"});
      assert.equal(await toolbar.locator("button").evaluate(el=>getComputedStyle(el).direction),dir);
      assert.equal(await toolbar.locator("html").getAttribute("lang"),lang);
    }
    assert.deepEqual(toolbar.errors,[]);
    console.log("PASS: detached desktop selection toolbar in RTL and LTR");
  } finally { await browser.close(); }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
