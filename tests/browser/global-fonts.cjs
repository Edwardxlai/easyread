/* Optional host-dependent check. Run global-reading.cjs first to make atlas.html.
   A missing language font is a finding for this machine, not a layout regression. */
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const catalog = require("../../easyread/web/languages.json");
const out = path.resolve(process.env.GLOBAL_OUT || "outputs/global-preview");

async function inspect(page) {
  await page.goto(pathToFileURL(path.join(out, "atlas.html")).href);
  await page.waitForFunction(() => window.PR?.webContentWindow?.()?.document.querySelector("p [data-easyread-side]"));
  await page.evaluate(() => { PR.setView("both"); PR.setBiOrder("original"); });
  await page.click('#bar [data-web-layout="reader"]');
  await page.locator("#paper .blk-para .en").first().waitFor();
  const samples = await page.evaluate(async () => {
    PR.finishPaperChunks?.();
    await document.fonts.ready;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 112;
    const ctx = canvas.getContext("2d", {willReadFrequently: true});
    const glyph = ch => {
      ctx.clearRect(0, 0, 112, 112);
      ctx.fillText(ch, 32, 68);
      return canvas.toDataURL();
    };
    // Compare the rasterized letters to the browser's missing-glyph forms.
    // Combining marks and controls need their surrounding context, so the
    // separate selection and copy checks verify those in whole sentences.
    const result = [];
    for (const el of document.querySelectorAll("#paper .blk-para .en, #paper .blk-para .zh")) {
      const style = getComputedStyle(el);
      canvas.lang = el.lang;
      ctx.lang = el.lang;
      ctx.font = "32px " + style.fontFamily;
      ctx.direction = style.direction;
      ctx.textAlign = "left";
      const unknown = new Set(["\u0378", "\u{10ffff}", "\uffff", "\ufffe", " "].map(glyph));
      const letters = Array.from(new Set(el.textContent.match(/\p{L}/gu) || []));
      result.push({lang: el.lang, text: el.innerText, dir: style.direction, letters: letters.length,
        missing: letters.filter(ch => unknown.has(glyph(ch)))});
    }
    return result;
  });
  const fonts = {};
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("DOM.enable");
  await cdp.send("CSS.enable");
  const {root} = await cdp.send("DOM.getDocument");
  for (const {lang} of samples) {
    if (fonts[lang]) continue;
    const selector = '#paper .blk-para :is(.en,.zh)[lang="' + lang + '"]';
    const {nodeId} = await cdp.send("DOM.querySelector", {nodeId:root.nodeId, selector});
    assert.ok(nodeId, lang);
    await page.locator(selector).first().evaluate(el => {
      el.scrollIntoView({behavior: "instant", block: "center"});
      return new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
    });
    const use = await cdp.send("CSS.getPlatformFontsForNode", {nodeId});
    fonts[lang] = use.fonts.filter(f => f.glyphCount).map(f => ({family:f.familyName, count:f.glyphCount}));
  }
  await cdp.detach();
  return {samples, fonts};
}

(async () => {
  const browser = await chromium.launch({headless: true, channel:process.env.BROWSER_CHANNEL || undefined});
  try {
    const page = await browser.newPage({viewport:{width:1280,height:860}, offline:true});
    const {samples, fonts} = await inspect(page);
    await fs.writeFile(path.join(out, "glyph-report.json"), JSON.stringify(samples, null, 2));
    await fs.writeFile(path.join(out, "platform-fonts.json"), JSON.stringify(fonts, null, 2));
    const missing = samples.filter(s => !s.letters || s.missing.length).map(s => [s.lang, s.missing]);
    const noFace = Object.entries(fonts).filter(([, faces]) => !faces.length).map(([tag]) => tag);
    const normalize = tag => tag === "zh-CN" ? "zh" : tag;
    assert.deepEqual(Object.keys(fonts).map(normalize).sort(), Object.keys(catalog.languages).sort());
    assert.deepEqual(missing, [], "Check local fonts for " + JSON.stringify(missing));
    assert.deepEqual(noFace, [], "No platform glyphs reported for " + noFace.join(", "));
    console.log("PASS: checked " + samples.length + " paragraph sides in " +
      Object.keys(fonts).length + " languages/variants. No missing sample letters detected on this host.");
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
