/* Test long paragraphs in the actual offline atlas. Only a temporary DOM
   copy of each synthetic sentence is repeated. No paper data is edited. */
const {chromium}=require("playwright");
const fs=require("node:fs/promises"), path=require("node:path"), {pathToFileURL}=require("node:url");
const assert=require("node:assert/strict");
const root=path.resolve(process.argv[2]||process.env.GLOBAL_OUT||"outputs/global-preview");
const out=path.resolve(process.argv[3]||path.join(root,"lines"));

(async()=>{
  const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||undefined});
  try {
    const page=await browser.newPage({viewport:{width:1280,height:820},offline:true});
    page.setDefaultTimeout(9000);
    const errors=[];
    page.on("pageerror", e=>errors.push(e.message));
    await fs.mkdir(out,{recursive:true});
    await page.goto(pathToFileURL(path.join(root,"atlas.html")).href);
    await page.waitForFunction(()=>window.PR?.webContentWindow?.()?.document.querySelector("p [data-easyread-side]"));
    await page.evaluate(()=>{PR.setView("both");PR.setBiOrder("original")});
    await page.click('#bar [data-web-layout="reader"]');
    await page.locator('#paper .blk-para .en').first().waitFor();
    await page.setViewportSize({width:404,height:860});
    await page.evaluate(()=>PR.finishPaperChunks?.());
    // Both Unicode spellings must occupy the same width. Include a visual
    // reference for tone placement, which a width assertion cannot judge.
    const tones={vi:"Dấu ấ ề ắ ố ộ ệ ờ ứ ỷ ữ",yo:"àkọ́kọ́ ọ́ ọ̀ ẹ́ ẹ̀ ẹ̄ ọ̄ ń ǹ ṣ",ig:"ọ́ ọ̀ ị́ ị̀ ụ́ ụ̀ ṅ"};
    for(const [code,sample] of Object.entries(tones)){
      const el=page.locator('#paper .blk-para .en[lang="'+code+'"]').first();
      const before=await el.innerHTML();
      const widths=await el.evaluate(async(e,text)=>{
        e.replaceChildren(...["NFC","NFD"].map(form=>{
          const line=document.createElement("div");
          line.style.width="max-content";
          line.textContent=text.normalize(form);
          return line;
        }));
        e.scrollIntoView({behavior:"instant",block:"center"});
        await document.fonts.ready;
        return [...e.children].map(s=>s.getBoundingClientRect().width);
      },sample);
      await el.screenshot({path:path.join(out,code+"-tones.png"),animations:"disabled"});
      assert.ok(Math.abs(widths[0]-widths[1])<1,code+" decomposed widths "+widths);
      await el.evaluate((e,html)=>{e.innerHTML=html},before);
    }
    await page.evaluate(async()=>{
      PR.finishPaperChunks?.();
      const all = [...document.querySelectorAll("#paper .blk-para .en"),document.querySelector("#paper .blk-para .zh")];
      for(const el of all){
        const sample=el.textContent.trim();
        el.textContent=Array(10).fill(sample).join(" ");
        el.dataset.lineTest=PR.languageId(el.lang);
      }
      await document.fonts.ready;
    });
    const results=[];
    for(const [width,size] of [[404,20],[320,28]]) {
      await page.setViewportSize({width,height:860});
      const batch=await page.evaluate(async size=>{
        document.documentElement.style.setProperty("--fs",size+"px");
        await new Promise(resolve=>requestAnimationFrame(resolve));
        await document.fonts.ready;
        const ctx=document.createElement("canvas").getContext("2d");
        return [...document.querySelectorAll("[data-line-test]")].map(el=>{
          const style=getComputedStyle(el);
          ctx.font=style.fontWeight+" "+style.fontSize+" "+style.fontFamily;
          const ink=ctx.measureText(el.textContent);
          const range=document.createRange();range.selectNodeContents(el);
          const lines=new Set([...range.getClientRects()].map(r=>Math.round(r.y)));
          const glyphHeight=ink.actualBoundingBoxAscent+ink.actualBoundingBoxDescent;
          const lineHeight=parseFloat(style.lineHeight);
          return {id:el.dataset.lineTest,width:innerWidth,requestedSize:size,actualSize:parseFloat(style.fontSize),
            lines:lines.size,overflow:Math.max(0,el.scrollWidth-el.clientWidth),
            lineHeight,glyphHeight,inkGap:+(lineHeight-glyphHeight).toFixed(2),dir:style.direction};
        });
      },size);
      results.push(...batch);
      assert.equal(new Set(batch.map(b=>b.id)).size,118);
      for(const code of ["bo","my","ar","dv","hi","km","th","ur","pa-Arab","vi","yo","ig"]) {
        const el=page.locator('[data-line-test="'+code+'"]');
        await el.evaluate(e=>e.scrollIntoView({behavior:"instant",block:"center"}));
        await el.screenshot({path:path.join(out,code+"-"+width+".png"),animations:"disabled"});
      }
    }
    await fs.writeFile(path.join(out,"lines.json"),JSON.stringify(results,null,2));
    assert.deepEqual(errors,[]);
    console.log("Cases with estimated ink height exceeding line advance",results.filter(x=>x.inkGap<0).map(x=>[x.id,x.width,x.inkGap]));
    assert.deepEqual(results.filter(x=>x.overflow>1||x.lines<2),[]);
    console.log("PASS: "+results.length+" multilingual wrap checks.");
  }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
