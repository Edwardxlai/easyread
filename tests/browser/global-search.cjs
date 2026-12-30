/* Run against the synthetic global-text.html and global-text.json samples.
   Drive Ctrl+F on the entire multilingual document, separately from the
   single-page assertions in global-pdf.cjs. */
const fs=require("node:fs"), path=require("node:path"), {pathToFileURL}=require("node:url");
const {chromium}=require("playwright"), assert=require("node:assert/strict");
const home=path.resolve(process.argv[2]), output=path.resolve(process.argv[3]);
const load=file=>JSON.parse(fs.readFileSync(file,"utf8"));
const rows=load(path.join(home,"global-text.json"));
const examples=load(process.argv[4] || path.join(__dirname,"global-excerpts.json"));
const tasks=Object.entries(examples).flatMap(([code,tests])=>tests.map(([word,expected,approx])=>({
  code,word,expected,approx:!!approx,page:rows.find(v=>v.language===code).page,
})));
(async()=>{
 const b=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||undefined});
 try{
  const p=await b.newPage({offline:true,viewport:{width:1240,height:880}});
  const errors=[];
  p.on("pageerror",e=>errors.push(e.message));
  p.setDefaultTimeout(8000);
  await p.goto(pathToFileURL(path.join(home,"global-text.html")).href);
  await p.waitForFunction(()=>window.PR?.state?.pdfChars?.[1]&&document.querySelector(".pdf-text-content"));
  await p.keyboard.press("Control+f");
  const search=p.locator(".find-panel input");
  const results=[];
  for(const task of tasks){
    await search.fill("");
    await search.fill(task.word);
    await p.waitForFunction(()=>document.querySelector(".find-count").textContent!=="…");
    const normal=await p.locator(".find-count").innerText();
    const broader=p.locator(".find-panel button[aria-pressed]");
    const optIn=task.approx && !normal.startsWith("≈");
    if(optIn){
      assert.equal(await broader.getAttribute("aria-pressed"),"false");
      await broader.click();
      await p.waitForFunction(()=>document.querySelector(".find-count").textContent!=="…");
      assert.equal(await broader.getAttribute("aria-pressed"),"true");
    }
    const status=await p.locator(".find-count").innerText();
    const count=Number(status.split("/").at(-1));
    const result={...task,normal,optIn,status,count,pages:[],picked:"",copied:"",reached:false};
    for(let i=0;i<count;i++){
      if(i) await search.press("Enter");
      const handle=await p.waitForFunction(()=>document.querySelector(".pdf-find-active")?.closest(".orig-page")?.id);
      const number=Number((await handle.jsonValue()).slice(5));await handle.dispose();
      result.pages.push(number);
      if(number!==task.page)continue;
      const text=await p.evaluate(()=>{
        const spans=document.querySelectorAll(".pdf-find-active");
        const r=document.createRange();r.setStartBefore(spans[0]);r.setEndAfter(spans[spans.length-1]);
        const sel=getSelection();sel.removeAllRanges();sel.addRange(r);
        const dt=new DataTransfer(),evt=new ClipboardEvent("copy",{clipboardData:dt,bubbles:true,cancelable:true});
        document.dispatchEvent(evt);
        const data={picked:r.toString(),copied:dt.getData("text/plain"),event:evt.defaultPrevented};
        sel.removeAllRanges();
        return data;
      });
      const norm=s=>s.normalize("NFC").replace(/\s/gu,"");
      Object.assign(result,text);
      if(norm(text.picked)===norm(task.expected)&&text.event&&text.copied===task.expected){
        result.reached=true;break;
      }
    }
    if(optIn){
      await broader.click();
      await p.waitForFunction(()=>document.querySelector(".find-count").textContent!=="…");
      assert.equal(await p.locator(".find-count").innerText(),normal);
    }
    results.push(result);
  }
  fs.writeFileSync(output,JSON.stringify(results,null,2));
  const bad=results.filter(s=>!s.reached);
  console.log("Full PDF",results.length,"queries,",bad.length,"missed",bad.slice(0,5));
  assert.deepEqual(errors,[]);
  assert.equal(bad.length,0);
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
