/* Uses a local synthetic library and the same UI code as live auto detection.
   Each check temporarily provides the language that the server would inject.
   global-desktop.cjs separately exercises real startup with a fallback locale. */
const assert = require("node:assert/strict");
const path = require("node:path");

async function checkCaptions(page, out, ui, view) {
  if (!["en", "pt"].includes(ui) || process.env.GLOBAL_GUIDES !== "1") return;
  const ids = await page.evaluate(() => Object.keys(PR.catalog.readingHelp)
    .filter(id=>!PR.catalog.ui.includes(id) && (id==="pt-BR" ? "pt" : "en") === PR.lang));
  const where = view==="import" ? "#importDlg .dialog" : "#settings";
  const previous = await page.evaluate(()=>[PR.langChoice, PR.guideLanguage]);
  for (const id of ids) {
    const metrics = await page.evaluate(async ({id,where,view})=>{
      PR.langChoice = "auto";
      PR.guideLanguage = id;
      if (view==="import") {
        PR.lib.engine = "none";
        PR.lib.engineLabel = PR.t("不翻译");
        PR.openImport();
      } else PR.renderSettings();
      const root = document.querySelector(where);
      await document.fonts.ready;
      const labels = PR.catalog.readingHelp[id].labels;
      const captions = [...root.querySelectorAll(".guide-caption")];
      const incorrect = captions.filter(c=>c.lang!==PR.htmlLang(id) ||
        c.dir!==(PR.rtl(id)?"rtl":"ltr") || !Object.values(labels).flat().includes(c.textContent));
      const overflow = [root,...captions,...captions.map(c=>c.parentElement)]
        .filter(e=>e.clientWidth && (e.scrollWidth>e.clientWidth+2 || (e!==root && e.scrollHeight>e.clientHeight+2)))
        .map(e=>[e.nodeName,e.textContent.slice(0,24),e.clientWidth,e.scrollWidth,e.clientHeight,e.scrollHeight]);
      const selector = view==="import" ? "#impSource" : "#readerSource";
      const auto = root.querySelector(selector+' option[value=""]');
      const hasSource = root.querySelector("label[for="+selector.slice(1)+"]")?.textContent.includes(labels.source[3])
        && auto?.textContent.includes(labels.source[4]);
      root.scrollTop = 0;
      return {overflow, incorrect:incorrect.length,hasSource,ui:PR.lang};
    },{id,where,view});
    assert.deepEqual(metrics,{overflow:[],incorrect:0,hasSource:true,ui},id+" "+view+" "+JSON.stringify(metrics));
    if (view==="import") {
      const lookup=await page.evaluate(id=>{
        const source=document.querySelector("#impSource");
        const help=PR.catalog.readingHelp[id];
        document.querySelector('[data-language-picker="impSource"]').click();
        const picker=document.querySelector(".language-picker[open]");
        const input=picker.querySelector("input"),tip=picker.querySelector("#language-tip");
        const correct=source.title===help.source && tip.lang===PR.htmlLang(id) &&
          tip.textContent===help.source && tip.dir===(PR.rtl(id)?"rtl":"ltr") &&
          input.placeholder.endsWith(" · "+id) && !input.value && !source.value &&
          picker.scrollWidth<=picker.clientWidth+2;
        input.value=id;
        input.dispatchEvent(new Event("input",{bubbles:true}));
        const first=picker.querySelector("[data-code]")?.dataset.code;
        picker.close();
        return {correct,first};
      },id);
      assert.deepEqual(lookup,{correct:true,first:id},id+" language search");
    }
    if (process.env.GLOBAL_SHOTS?.split(",").includes(ui)) {
      await page.screenshot({path:path.join(out, "caption-"+view+"-"+id+".png"),animations:"disabled"});
      if (view === "import") {
        await page.evaluate(()=>{
          PR.lib.engine = "test"; PR.lib.engineLabel = "EasyRead Test";
          PR.openImport();
        });
        await page.click("#afterSeg [data-after=translate]");
        await page.locator("#impTarget").scrollIntoViewIfNeeded();
        assert.ok(await page.isVisible("#impTarget"));
        assert.ok(await page.isEnabled("#impModel"));
        await page.screenshot({path:path.join(out, "caption-enabled-"+id+".png"),animations:"disabled"});
      }
    }
  }
  if(view==="prefs"){
    // Supply a real sentence, with a fixed rectangle for this geometry
    // check. No model request and no save to the filesystem are needed.
    const issues=await page.evaluate(async ids=>{
      const api=PR.api, destination=PR.exportDirectory, selectFile=PR.canChooseExportFile;
      const rect={top:310,bottom:350,x:20,left:20,right:250,y:310,width:230,height:40};
      const quote=document.querySelector("#b-p1 .en").textContent;
      const pair=document.querySelector("#b-p1 .zh").textContent;
      const problems=[];
      function check(root,id,terms) {
        const captions=[...root.querySelectorAll(".guide-caption")];
        for(const term of terms)if(!root.textContent.includes(term)) problems.push([id,root.id,term]);
        for(const el of [root,...captions,...captions.map(el=>el.parentElement)]){
          if (el.clientWidth && el.scrollWidth>el.clientWidth+2) problems.push([id,root.id,el.className,el.scrollWidth,el.clientWidth]);
        }
      }
      try {
        PR.api=(url,...rest)=>url.endsWith("/translate-selection")?Promise.resolve({translation:pair}):api(url,...rest);
        PR.exportDirectory=async()=>"Demo";
        PR.canChooseExportFile=()=>false;
        for (const id of ids){
          PR.guideLanguage=id;
          const {source,search,annotate,target,share}=PR.catalog.readingHelp[id].labels;
          const trigger=document.querySelector('#bar [data-act="find"]');
          trigger.click();
          const find=document.querySelector("#readerFind");
          const expected=[search[1],search[4],search[2],search[3],source[8]];
          const controls=[trigger,...find.querySelectorAll("button")];
          if(find.hidden || find.lang!==PR.htmlLang(id) || find.querySelector("input").placeholder!==search[1] ||
            controls.length!==expected.length || controls.some((el,n)=>el.title!==expected[n] ||
              el.getAttribute("aria-label")!==expected[n])) problems.push([id,"search labels"]);
          find.querySelector("[data-close]").click();
          PR.showSelectionBar({quote,rect,anchor:"p1",key:"p1",side:"en"});
          check(document.querySelector("#selbar"),id,[annotate[1],target[0]]);
          PR.showSelectionBar(null);
          PR.translateSelection({quote,rect,anchor:"p1",side:"en"});
          await new Promise(resolve=>requestAnimationFrame(resolve));
          check(document.querySelector(".selection-translation"),id,[annotate[4],annotate[14],annotate[15],target[9]]);
          PR.hidePopover();
          await PR.openExportDialog({title:"Demo",filename:"article.md"});
          check(document.querySelector("[data-export-dialog]"),id,[share[8],share[0]]);
          document.querySelector("[data-export-close]").click();
          PR.chatStyles.manage("standard","standard",()=>{});
          const templates=document.querySelector("#chatTemplateDialog");
          check(templates,id,[target[11],target[12],target[13]]);
          templates.close();
          await new Promise(resolve=>requestAnimationFrame(resolve));
        }
      }finally{
        PR.api=api;PR.exportDirectory=destination;PR.canChooseExportFile=selectFile;
      }
      return problems;
    },ids);
    assert.deepEqual(issues,[],JSON.stringify(issues).slice(0,600));
  }
  await page.evaluate(([choice,guide])=>{
    PR.langChoice = choice; PR.guideLanguage = guide;
  },previous);
}
module.exports = checkCaptions;

// Read-only fixtures for irreversible operations and both HTML export paths.
// Never dispatch an export or a delete. Backend content tests are separate.
checkCaptions.library = async function(page, ui) {
  if (process.env.GLOBAL_GUIDES !== "1") return;
  const errors = await page.evaluate(async () => {
    const original = {api:PR.api, langChoice:PR.langChoice, guideLanguage:PR.guideLanguage};
    const ids = Object.keys(PR.catalog.readingHelp)
      .filter(id=>(PR.catalog.ui.includes(id) ? id : id==="pt-BR" ? "pt" : "en") === PR.lang);
    const errors = [];
    const trigger = document.createElement("button");
    trigger.dataset.trash = "";
    document.querySelector("#side").append(trigger);
    try {
      PR.api = (url,o) => {
        if (url !== "/api/trash") return original.api(url,o);
        if (o?.method) errors.push("write attempted");
        return Promise.resolve({items:[{name:"test",title_en:"قراءة · Title with a long word "+"A".repeat(80),deleted:1234567890}]});
      };
      for (const id of ids) {
        const expect = (value,error)=>{if(!value)errors.push([id,error])};
        const guide = PR.catalog.readingHelp[id], {share} = guide.labels;
        PR.guideLanguage = id;
        PR.langChoice = id === PR.lang ? id : "auto";
        function fit(root,sel) {
          for (const el of [root,...root.querySelectorAll(sel)]) {
            if(el.clientWidth && el.scrollWidth>el.clientWidth+2)
              errors.push([id,el.nodeName,el.className,el.scrollWidth,el.clientWidth]);
          }
        }
        for (const detail of [true,false]) {
          PR.rowMenu("en-ar", detail ? document.querySelector("#detail") : {x:25,y:120});
          if (!detail) {
            const groups = document.querySelectorAll("#ctxmenu button[aria-haspopup]");
            groups[groups.length-1].click();
          }
          const menu = document.querySelector((detail?"#ctxmenu":"#ctxsubmenu")+".open");
          const note = menu.querySelector(".menu-notice");
          expect(note?.textContent===guide.htmlExport && note.lang===PR.htmlLang(id) &&
            note.dir===(PR.rtl(id)?"rtl":"ltr"),"description");
          const described = [...menu.querySelectorAll('[aria-describedby="'+note.id+'"]')];
          expect(described.length===2 && described[0]===note.nextElementSibling &&
            described[1]===described[0].nextElementSibling && described[1].nextElementSibling.textContent.includes("EPUB"),"HTML only");
          fit(menu,".menu-list,p,button");
          PR.closeMenu();
        }
        trigger.click();
        await Promise.resolve();
        const modal = document.querySelector("#trashDlg.open");
        expect(modal.textContent.includes(share[10]) && modal.textContent.includes(share[11]),"trash actions");
        fit(modal,".dialog,.trash-list,.trash-row,.actions,button,.guide-caption");
        for (const action of ["empty","purge"]) {
          modal.querySelector("[data-tr="+action+"]").click();
          const box = document.querySelector("dialog.confirm[open]");
          expect(document.activeElement.dataset.cf==="no","unsafe default");
          if (id!==PR.lang) expect(box.textContent.includes(share[12]),"missing confirmation");
          fit(box,".cf-body,.cf-acts,button,.guide-caption");
          box.querySelector("[data-cf=no]").click();
          await Promise.resolve();
          expect(!box.isConnected && !!modal.querySelector("[data-tr=restore]"),"cancel");
        }
        modal.querySelector("[data-tr=close]").click();
      }
    } finally {
      trigger.remove();
      Object.assign(PR, original);
    }
    return errors;
  });
  assert.deepEqual(errors,[],JSON.stringify(errors).slice(0,800));
  // Drop the transient trash list and the last simulated locale (e.g.
  // Cantonese with English UI), including closed menu contents.
  await page.reload();
  await page.locator("#list .row").first().waitFor();
};
