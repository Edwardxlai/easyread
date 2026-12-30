const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");
const catalog = require("../../easyread/web/languages.json");

function reader(api) {
  const layers = [], listeners = {};
  const PR = {
    catalog, pid: "sample", api, store: {mode: api ? "server" : "static"}, state: {pdfChars: {}},
    $$: () => layers, on: (event, fn) => { listeners[event] = fn; },
    centerOn: el => { PR.centered = el; },
  };
  const sandbox = {window: {PR}};
  for (const file of ["common/languages", "reader/pdf-find"]) {
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../easyread/web/js", file+".js"), "utf8"), sandbox);
  }
  PR.attach = (page, text) => {
    const childNodes = [...text].map(textContent => {
      const names = new Set();
      return {
        textContent, nodeType: /\s/u.test(textContent) ? 3 : 1,
        classList: { add: name => names.add(name), remove: (...list) => list.forEach(n => names.delete(n)) },
        matches: selector => names.has(selector.slice(1)),
      };
    });
    const layer = { childNodes, textContent: text, closest: () => page,
      querySelectorAll: selector => childNodes.filter(node => node.matches(selector)) };
    layers.push(layer);
    listeners["pdf-text-ready"](layer);
    return layer;
  };
  PR.search = (figures, query, cancelled = () => false) => PR.pdfFind.search(figures, PR.searchText(query), cancelled);
  return PR;
}
const pages = n => Array.from({length:n}, (_, i) => ({id: "orig-" + (i+1)}));
const active = layer => layer.querySelectorAll(".pdf-find-active").map(n => n.textContent).join("");

test("the optional broader search paints the original letters and can return to exact matches",async()=>{
  const PR=reader(), figures=pages(2);
  const text="ŹRÓDŁO — τύπος παραμένει — cœur";
  PR.state.pdfChars[1]=[[text]];
  PR.state.pdfChars[2]=[["zrodlo"]];
  const layer=PR.attach(figures[0],text);
  const all=await PR.search(figures,"zrodlo");
  assert.equal(all.length,1);
  assert.equal(all[0].block,figures[1]);
  for(const [word,want] of [["zrodlo","ŹRÓDŁO"],["τυπος παραμενει","τύποςπαραμένει"],["coeur","cœur"]]){
    const q=PR.searchText(word);
    assert.equal((await PR.search([figures[0]],q)).length,0);
    const hits=await PR.pdfFind.search([figures[0]],q,()=>false,true);
    assert.equal(hits.length,1);
    PR.pdfFind.paint(q,hits[0]);
    assert.equal(active(layer),want);
    PR.pdfFind.paint(q,null,false,false);
    assert.equal(layer.querySelectorAll(".pdf-find").length,0);
  }
  assert.equal(layer.childNodes.map(node=>node.textContent).join(""),text);
});

test("Amharic spelling alternatives keep the printed form and respect Tigrinya",async()=>{
  const PR=reader(), figures=pages(2);
  const first="በመጀመሪያው ገጽ ላይ ሥዕል አለ።";
  const q="ስዕል";
  PR.state.pdfChars[1]=[[first]];
  PR.state.pdfChars[2]=[["ኣብ ቀዳማይ ገጽ ሥዕል ኣሎ።"]];
  const layer=PR.attach(figures[0],first);
  assert.equal((await PR.search(figures,q)).length,0);
  assert.equal(PR.canTryPlainWord("ስዕ"),false);
  assert.equal(PR.canTryPlainWord(q),true);
  assert.equal(PR.plainWord("ሠሡሢሣሤሥሦ"),"ሰሱሲሳሴስሶ");
  const hits=await PR.pdfFind.search(figures,q,()=>false,true);
  assert.equal(hits.length,1);
  PR.pdfFind.paint(q,hits[0]);
  assert.equal(active(layer),"ሥዕል");
  PR.state.item={meta_override:{source_lang:"ti"}};
  assert.equal((await PR.pdfFind.search(figures,q,()=>false,true)).length,0);
  assert.equal((await PR.search(figures,"ሥዕል")).length,2);
});

test("Serbian Latin queries preserve Cyrillic letters and do not transliterate unrelated documents",async()=>{
  const PR=reader(), figures=pages(2);
  const text="Испод слике је кратко објашњење.";
  PR.state.pdfChars[1]=[[text]];
  PR.state.pdfChars[2]=[["Изображение здесь."]];
  const layer=PR.attach(figures[0],text);
  for (const q of ["kratko objašnjenje","kratko objasnjenje"]) {
    assert.ok(PR.canTryPlainWord(q));
    const hits=await PR.pdfFind.search(figures,q,()=>false,true);
    assert.equal(hits.length,1);
    PR.pdfFind.paint(q,hits[0],false);
    assert.equal(active(layer),"краткообјашњење");
  }
  assert.equal((await PR.pdfFind.search(figures,"izobrazenie",()=>false,true)).length,0);
  assert.equal(PR.plainWord("слово"),"слово");
  assert.equal(PR.plainWord("тоа е објаснување"),"тоа е објаснување");
});

test("word wrap and complete words on one offline page count once each in reading order", async () => {
  const PR = reader(), figures = pages(1);
  const value = "القِراءة 𞥑٢٣ 이름 이 \r\n  름 이름 이 름 例\n子 测\n试 読\nむ";
  PR.state.pdfChars[1] = [...value].map(c => [c,0,0,1,1]);
  const hits = await PR.search(figures, "이름");
  assert.equal(hits.length, 3);
  PR.pdfFind.paint("이름", hits[1], true);
  const layer = PR.attach(figures[0], value);
  assert.equal(active(layer), "이름");
  assert.equal(layer.querySelectorAll(".pdf-find").length, 6);
  assert.equal(layer.childNodes.indexOf(PR.centered), [...value.slice(0, value.indexOf("이 \r"))].length);
  for (const [query,expected] of [["이 름",2],["이름 이름 이름",1],["例子 测试",1],["読む",1],["القراءة",1],["123",1]]) {
    const results = await PR.search(figures, query);
    assert.equal(results.length, expected, query);
    PR.pdfFind.paint(query, results[0], true);
    assert.equal(PR.searchText(active(layer)), query.replaceAll(" ", ""));
  }
  PR.pdfFind.paint("", null);
  assert.equal(layer.querySelectorAll(".pdf-find").length, 0);
  assert.equal(active(layer), "");
  assert.equal(layer.childNodes.map(node=>node.textContent).join(""), value);
});

test("physical hyphenation can be read both ways while hard spaces, hyphens and join controls still matter", async () => {
  const PR = reader(), figures = pages(1);
  const value = "International inter-\nnational inter\u00adnational inter national inter-national " +
    "co‐\r\noperate co‐operate نـتيجة می\u200cخواهم شمس\nقمر 20-\n30";
  PR.state.pdfChars[1] = [[value]];
  const layer = PR.attach(figures[0], value);
  for (const [query,expected] of [["international",3],["inter-national",2],["inter national",1],
    ["inter-",2],["-",3],["cooperate",1],["co‐operate",2],["نتيجة",1],
    ["میخواهم",0],["می\u200cخواهم",1],["شمسقمر",0],["شمس قمر",1],["2030",0]]) {
    const hits = await PR.search(figures, query);
    assert.equal(hits.length, expected, query);
    if (query === "international") {
      PR.pdfFind.paint(query, hits[1], true);
      assert.equal(active(layer), "inter-national");
    }
  }
});

test("rapid queries share the first 32 pages and cancel the superseded request before continuing", async () => {
  const calls = [];
  let resume, stale = false;
  const gate = new Promise(resolve => { resume = resolve; });
  const PR = reader(async url => {
    assert.match(url, /^\/api\/p\/sample\/page-text\?pages=\d+(,\d+)*$/);
    const batch = url.split("=")[1].split(",").map(Number);
    calls.push(batch);
    await gate;
    return Object.fromEntries(batch.map(n => [n, "عربي "+n]));
  });
  const figures = pages(69);
  const first = PR.search(figures,"ع", () => stale);
  stale = true;
  const second = PR.search(figures,"عربي");
  resume();
  assert.equal((await first).length, 0);
  const result = await second;
  assert.equal(result.length, figures.length);
  assert.ok(result.every((hit,i) => hit.block === figures[i] && hit.pdf && hit.occurrence === 0));
  assert.equal((await PR.search(figures,"عربي ٦٩"))[0].block, figures[68]);
  assert.deepEqual(calls.map(batch => batch.length), [32,32,5]);
});

test("a failed or unprepared page can be retried separately and an empty query requests nothing", async () => {
  const calls = [];
  const PR = reader(async url => {
    calls.push(url.split("=")[1]);
    if (calls.length === 1) throw new Error("Offline");
    return calls.length === 2 ? {1:"page",3:""} : {2:"page"};
  });
  const figures = pages(3);
  assert.equal((await PR.search(figures,"page")).length, 0);
  assert.equal((await PR.search(figures,"page")).length, 1);
  assert.equal((await PR.search(figures,"page")).length, 2);
  assert.deepEqual(calls, ["1,2,3","1,2,3","2"]);
  assert.equal((await PR.search(pages(4),"  ")).length, 0);
  assert.equal(calls.length, 3);
});
