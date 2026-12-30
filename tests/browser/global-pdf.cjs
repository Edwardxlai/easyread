/* Generate a fresh, offline PDF with one passage per page. Use the same
   Playwright, Python and BROWSER_CHANNEL as tests/browser/global-reading.cjs. */
const {chromium} = require("playwright");
const fs = require("node:fs/promises");
const path = require("node:path");
const os = require("node:os");
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const catalog = require("../../easyread/web/languages.json");
const texts = {
  zh:["合上书之前，我标出了想重读的那一页。"],
  ...require("../../scripts/global_passages.json"),
  ...require("../../scripts/global_script_samples.json")
};
const extra = require("../../scripts/global_mixed_samples.json");
const checkExcerpts = require("./global-excerpts.cjs");
const excerpts = require("./global-excerpts.json");
const root = path.resolve(__dirname, "../..");
const tagged = process.argv.includes("--typst");
const challenge = process.argv.includes("--challenge");
const placed = challenge || process.argv.includes("--fpdf");
assert.ok(!(placed && tagged), "Use one PDF producer per run");
const out = path.resolve(process.env.GLOBAL_OUT || "outputs/global-preview", tagged ? "typst" : challenge ? "challenge" : placed ? "fpdf" : ".");
const size = tagged ? {w:640,h:310} : placed ? {w:660,h:360} : {w:595,h:842};
const python = process.env.PYTHON || (process.platform === "win32" ? ".venv\\Scripts\\python.exe" : "python3");

async function checkClipboard(page, results, temp) {
  if (!tagged && !placed) assert.deepEqual(Object.keys(excerpts).sort(),Object.keys(catalog.languages).sort());
  // Exercise the real selection overlay and copy handler without touching the
  // system clipboard. The route serves only synthetic, locally generated text.
  await page.route("https://pdf.test/**", async route => {
    const filename = new URL(route.request().url()).pathname;
    const pageNo = filename.match(/^\/extract\/page-(\d+)\.chars\.json$/)?.[1];
    if (pageNo) return route.fulfill({path:path.join(temp, Number(pageNo) + ".json"), contentType:"application/json"});
    return route.fulfill({contentType:"text/html",body:'<!doctype html><html lang="en"><body></body></html>'});
  });
  await page.goto("https://pdf.test/");
  await page.addStyleTag({path:path.join(root,"easyread/web/css/reader.css")});
  await page.evaluate(({results, catalog, size}) => {
    window.PR = {catalog,store:{mode:"server"}, state:{paper:{meta:{
      pages: results.map(({page:n}) => ({n,...size}))
    }}},imageUrl:file=>file, t:s=>s, on:()=>{}, rtl:code=>catalog.rtl.includes(code), htmlLang:code=>code||"",
      api:async url => {
        const requested = url.split("=")[1].split(",").map(Number);
        return Object.fromEntries(results.filter(r=>requested.includes(r.page)).map(r=>[r.page,r.text]));
      },
      $$:s=>[...document.querySelectorAll(s)]};
  }, {results,catalog,size});
  for (const script of ["common/languages","reader/pdf-text","reader/pdf-find"]) {
    await page.addScriptTag({path:path.join(root,"easyread/web/js",script+".js")});
  }
  for (let start=0; start<results.length; start+=12) {
    const batch = results.slice(start,start+12);
    await page.evaluate(batch=>{
      document.body.innerHTML = '<main id="paper"></main>';
      for (const {page,language} of batch) {
        const el = document.createElement("div");
        el.id="orig-"+page;
        el.dir = PR.rtl(language) ? "ltr" : "rtl";
        const {w,h} = PR.state.paper.meta.pages[page-1];
        el.style.cssText = "position:absolute;top:0;left:0;width:"+w+"px;height:"+h+"px";
        document.querySelector("#paper").append(el);
        PR.attachPdfText(el,null,page);
        el.classList.add("orig-page");
      }
    },batch);
    await page.waitForFunction(n=>document.querySelectorAll(".pdf-text-content").length===n, batch.length, {timeout:10000});
    if (!tagged && !placed && start < Object.keys(catalog.languages).length) {
      const primary = batch.filter(r=>r.page<=Object.keys(catalog.languages).length);
      const fixtures = Object.fromEntries(primary.map(r=>[r.language,excerpts[r.language]]));
      await page.evaluate(checkExcerpts,{batch:primary,fixtures});
    }
    // Full phrases exercise spaces, punctuation, vowel signs and soft wraps.
    const searched = await page.evaluate(async batch=>{
      const checks = [];
      for (const {page,expected} of batch) {
        const fig = document.getElementById("orig-"+page);
        const q = PR.searchText(expected);
        const found = await PR.pdfFind.search([fig],q,()=>false);
        PR.pdfFind.paint(q,found[0],false);
        const spans = fig.querySelectorAll(".pdf-find-active");
        // Joiners such as Persian ZWNJ have no painted box, but must remain
        // between the first and last matched glyph in a copied range.
        if (!spans.length) { checks.push(false); continue; }
        const range = document.createRange();
        range.setStartBefore(spans[0]);
        range.setEndAfter(spans[spans.length-1]);
        const clean = value => value.replace(/\s/gu,"").normalize("NFC");
        const allMarked = [...range.cloneContents().querySelectorAll("span")].every(el=>el.classList.contains("pdf-find-active"));
        checks.push(found.length === 1 && allMarked && clean(range.toString()) === clean(expected));
        for (const [source,typed] of [["٢٠٢٦","2026"],["۳٫۱۴","3.14"],["남습니다","남습니다"]]) {
          if (!expected.includes(source)) continue;
          const digits = PR.searchText(typed);
          const foundSource = await PR.pdfFind.search([fig],digits,()=>false);
          PR.pdfFind.paint(digits,foundSource[0],false);
          const original = [...fig.querySelectorAll(".pdf-find-active")].map(el=>el.textContent).join("");
          if (original !== source) throw Error("Lost original spelling: "+source+" / "+original);
        }
      }
      PR.pdfFind.paint("",null,false);
      return checks;
    },batch);
    const copies = await page.evaluate(()=>[...document.querySelectorAll(".pdf-text-content")].map(layer=>{
      const selection = getSelection(), range = document.createRange();
      range.selectNodeContents(layer);
      selection.removeAllRanges();
      selection.addRange(range);
      const data = new DataTransfer();
      const event = new ClipboardEvent("copy",{clipboardData:data, bubbles:true, cancelable:true});
      document.dispatchEvent(event);
      selection.removeAllRanges();
      if (!event.defaultPrevented) throw Error("PDF copy handler did not run");
      return data.getData("text/plain");
    }));
    batch.forEach((r,i) => {
      r.found = searched[i];
      r.copied = copies[i];
      r.clipboard = r.copied === r.selected.replace(/\r\n?/g,"\n") ? r.selectable : "different";
    });
  }
  const failed = results.filter(r=>r.copied!==r.selected.replace(/\r\n?/g,"\n"));
  assert.equal(failed.length,0, "Unexpected clipboard changes on pages " + failed.map(r=>r.page).join(", "));
  const known = results.filter(r=>r.source_mismatch).map(r=>r.page);
  assert.deepEqual(results.filter(r=>!r.found).map(r=>r.page),known, "Unexpected full-phrase search result");
  console.log("Search and exact visible highlights on " + (results.length-known.length) + "/" + results.length + " raw PDF pages.");
  console.log("PASS: DOM selection and clipboard preserve all " + results.length + " text layers.");
  if (!tagged && !placed) console.log("PASS: " + Object.values(excerpts).flat().length + " short query, highlight and copy checks.");
}

// These are synthetic text layers only, outside the printed page totals.
// Test the real copy handler with keyboard variants and combining marks.
async function checkExtraSpellings(page) {
  const samples = [
    ["eo","Ŝi aŭdis ĝin.","aŭdis ĝin","aŭdis ĝin"],
    ["sm","Fa‘amālō!".normalize("NFD"),"fa'amālō","Fa‘amālō".normalize("NFD")],
    ["gn","(Avañe’ẽ)","Avañe'ẽ","Avañe’ẽ"],
    ["yo","Mo tún ka gbólóhùn àkọ́kọ́.".normalize("NFD"),"àkọ́kọ́","àkọ́kọ́".normalize("NFD")],
    ["haw","He ʻōlelo kēia.","olelo","ʻōlelo",true],
  ];
  const batch=samples.map(([language,expected],i)=>({page:i+1001,language,expected}));
  const fixtures=Object.fromEntries(samples.map(([lang,,...pair])=>[lang,[pair]]));
  await page.evaluate(batch=>{
    PR.store.mode="static";
    PR.state.pdfChars={};
    document.body.innerHTML='<main id="paper"></main>';
    for(const {page:n,expected} of batch) {
      PR.state.paper.meta.pages.push({n,w:600,h:60});
      PR.state.pdfChars[n]=[...expected].map((char,i)=>[char,i*.02,.2,i*.02+.02,.6]);
      const el=document.createElement("div");
      el.id="orig-"+n;
      el.style.cssText="position:relative;width:600px;height:60px";
      document.querySelector("#paper").append(el);
      PR.attachPdfText(el,null,n);
      el.classList.add("orig-page");
    }
  },batch);
  await page.waitForFunction(n=>document.querySelectorAll(".pdf-text-content").length===n,batch.length);
  await page.evaluate(checkExcerpts,{batch,fixtures});
  console.log("PASS: five additional spelling and copy checks on synthetic layers.");
}

async function dragTest(page,results) {
  // Drag in both directions. Include words that run counter to the surrounding
  // paragraph and neutral punctuation on the outside of a numeric run.
  const cases = [
    ["ar","اليمين",true], ["ar","24"], ["ar","PDF"], ["ar","٢٠٢٦"], ["ar","09:15:08"],
    ["ar","12.5%"], ["he","12.5%"], ["ar","القِراءة",true], ["he","המשפט",true],
    ["fa","تغییر",true], ["ur","مختصر",true], ["fa","می‌خوانم",true], ["fa","۳٫۱۴"],
    ["en","القراءة",true], ["en","שלום",true], ["ko","번역문의"], ["ja","目次"],
    ["fr","résumé"], ["hi","सामान्य"], ["ta","படம்"], ["bn","লিখে"],
    ["ar","[13]",true], ["ar","(A)",true], ["ar","(PDF)",true], ["ar","٢٠٢٦،"],
    ["ar","x = 2 + 3"], ["en","Hebrew"], ["ar","من اليمين",true]
  ];
  const more = [
    ["ar","مشاركًا",true], ["ar","ثلاثة",true], ["ar","الطَّالِبُ",true],
    ["ar","الْمَكْتَبَةِ",true], ["ar","الفقرة",true],
    ["ur","لکھیں",true], ["fa","صفحهٔ",true], ["hi","विद्यार्थी"], ["bn","পৃষ্ঠা"],
    ["ckb","یەکەمدا",true], ["pa-Arab","پڑھیا",true], ["th","บรรทัดนี้"]
  ];
  const trials = challenge ? [
    ["ar","ثانية",true], ["ar","21.7"], ["ar","١٠:٣٠"], ["ar","Smith et al. (2020)"],
    ["ar","https://example.org/ar/1"], ["ar","الطَّالِبُ",true], ["ar","PDF"], ["ar","y = 2x + 1"],
    ["he","המסמך",true], ["he","14:30"], ["fa","دقیق‌تر",true], ["ur","مختصر",true],
    ["hi","अध्ययन"], ["bn","গবেষণায়"], ["th","ผู้อ่าน"], ["en","الجزء الأول",true]
  ] : tagged || placed ? [...cases.filter(([c,w])=>results.some(r=>r.language===c&&r.expected.includes(w))),...more] : cases;
  if (placed && !challenge) trials.push(["ar","https://example.org/id/2026?a=14"],["ar","١٫٢"],["ar","(2026)",true],
    ["he","הזה",true],["ur","۲۳"],["fa","۱۴۰۳"],["fr","مرحبًا بكم",true]);
  const failures = [];
  for (const [language,word,rtl=false] of trials) {
    const result = results.find(r => r.language === language && r.expected.includes(word));
    const number = result?.page;
    assert.ok(number, word);
    for (const width of [size.w,455]) {
      await page.evaluate(({number,width})=>{
        getSelection().removeAllRanges();
        document.body.replaceChildren();
        const el = document.createElement("div");
        const {w,h} = PR.state.paper.meta.pages[number-1];
        el.style.cssText = "position:absolute;top:0;left:0;width:" + width + "px;height:" + width*h/w + "px";
        document.body.append(el);
        PR.attachPdfText(el,null,number);
      }, {number,width});
      const layer = page.locator(".pdf-text-content");
      await layer.waitFor({state:"attached"});
      const pos = await layer.evaluate((el,{word,rtl})=>{
        const start=el.textContent.indexOf(word);
        if (start < 0) throw Error("Word not present");
        const rectAt=offset=>{
          for(const node of el.childNodes) {
            if(offset<node.textContent.length) return node.getBoundingClientRect();
            offset-=node.textContent.length;
          }
          throw Error("Missing selection endpoint");
        };
        const first=rectAt(start), last=rectAt(start+word.length-1);
        const target = (r,f) => ({x:r.left + r.width*f, y:r.top + r.height*.5});
        const mirroredTail = /[%،]$/.test(word) && last.left < first.left;
        return [target(first,rtl ? .85 : .15), target(last,rtl || mirroredTail ? .15 : .85)];
      },{word,rtl});
      if (width < size.w) pos.reverse();
      await page.mouse.move(pos[0].x,pos[0].y);
      await page.mouse.down();
      await page.mouse.move(pos[1].x,pos[1].y,{steps:4});
      await page.mouse.up();
      const copied = await page.evaluate(()=>{
        const data = new DataTransfer();
        document.dispatchEvent(new ClipboardEvent("copy",{clipboardData:data,bubbles:true,cancelable:true}));
        return data.getData("text/plain");
      });
      if (copied !== word) failures.push({word,width,copied});
      (result.pointer ??= []).push({word,width,copied});
    }
  }
  assert.deepEqual(failures,[]);
  console.log("PASS: " + (trials.length*2) + " pointer selections on original and scaled pages.");
}

async function main() {
  await fs.mkdir(out, {recursive:true});
  const controls = ["ar","he","fa","ur","ps","sd","ug","ckb","yi","dv","pa-Arab","ru","el","fr","de","es","en","vi","th"];
  const rows = challenge ? require("../../scripts/global_extra_samples.json") :
    tagged || placed ? [...extra,...controls.map(code=>[code,texts[code][0]]),
    ["ar","شملت الدراسة ثلاث مجموعات من ٤٨ مشاركًا، واستغرق كل اختبار 15 دقيقة. وقد بدأ المشاركون بقراءة الفقرة الأولى على شاشة الحاسوب، ثم عادوا إليها بعد 09:15."],
    ...(tagged ? [["ar","يتكرر النص مرتين.\nيتكرر النص مرتين."]] : [
      ["ar","هذا النص باللغة العربية. الفصل الثالث. هذه جملة إضافية لاختبار ترتيب الكلمات."],
      ["ar","التجربة الأولى (2026) — مثال رقم ١٢: انظر الشكل 3، ثم قارن النتائج."],
      ["ar","تغيّر متوسط وقت القراءة من ١٫٢ إلى ٢٫٣ ثانية لكل كلمة في الإصدار الجديد."],
      ["en","The term القراءة means reading. Use PDF, 3:15 PM (UTC)."],
      ["fr","L’auteur a dit «مرحبًا بكم» et a commencé la lecture à 13 h 30."],
      ["ur","کیا آپ نے صفحہ ۲۳ پر درج ہدایات پڑھی ہیں؟"],
      ["fa","پژوهشگران متن فارسی را در روز ۱۲ آذر ۱۴۰۳ بازخوانی کردند."],
      ["he","תקראו את המשפט הזה פעם שנייה ואז חזרו לעמוד 12."]])]
    : [...Object.keys(catalog.languages).map(code => [code, texts[code][0]]), ...extra];
  const browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || undefined, headless:true});
  const dir = await fs.mkdtemp(path.join(os.tmpdir(),"easyread-clipboard-"));
  try {
    const page = await browser.newPage();
    await page.setContent('<!doctype html><html><meta charset="utf-8"><title>Text-layer checks</title>' +
      '<style>@page{size:A4;margin:22mm}body{font:21px/1.8 Arial,sans-serif}section+section{break-before:page}</style><body></body></html>');
    await page.evaluate(({rows,rtl}) => {
      for (const [code,text] of rows) {
        const el = document.createElement("section");
        el.lang = code;
        el.dir = rtl.includes(code) ? "rtl" : "ltr";
        el.textContent = text;
        document.body.append(el);
      }
    }, {rows,rtl:catalog.rtl});
    await page.evaluate(() => document.fonts.ready);
    if (!(tagged || placed)) await page.pdf({path:path.join(out,"global-text.pdf"), preferCSSPageSize:true});
    const producer = tagged ? ["--typst"] : challenge ? ["--challenge"] : placed ? ["--fpdf"] : [];
    const offline = process.argv.includes("--offline") ? ["--offline"] : [];
    execFileSync(python, ["-X","utf8","scripts/verify_global_pdf.py",out,dir,...producer,...offline], {
      cwd:root, input:JSON.stringify(rows), stdio:["pipe","inherit","inherit"], windowsHide:true
    });
    const results = JSON.parse(await fs.readFile(path.join(out,"global-text.json"),"utf8"));
    await checkClipboard(page,results,dir);
    await dragTest(page,results);
    if (!tagged && !placed) await checkExtraSpellings(page);
    await fs.writeFile(path.join(out,"global-text.json"),JSON.stringify(results,null,2)+"\n");
  } finally {
    await browser.close();
    await fs.rm(dir,{recursive:true,force:true});
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
