const assert = require("node:assert/strict");
const {mkdtemp, writeFile, readFile, rm} = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const {replay} = require("../../electron/interactive-archive.cjs");

test("replay preserves the cached HTML and serves consistent bytes for document ranges", async t => {
  const dir = await mkdtemp(path.join(os.tmpdir(), "easyread-html-"));
  t.after(() => rm(dir, {recursive:true, force:true}));
  const documentURL = "https://example.org/guide";
  const firstFrame = '<iframe width="900" height="420" src="/chart"></iframe>';
  const img = '<IMG alt="中文" src="cover.png">';
  const original = '\uFEFF<!doctype html>\r\n<article>' + img + firstFrame +
    '<iframe width="900" height="420" loading="eager" src="/other"></iframe>' +
    '<iframe width="1" height="1" src="/helper"></iframe><iframe srcdoc="hello"></iframe>' +
    '<script>const example = \'<img src="literal">\';</script><template><img></template>' +
    '<div hidden>' + 'x'.repeat(70000) + '</div><svg/><img decoding="sync"><img src="later.png">' +
    '<iframe width="400" height="400" src="https://other.example/chart"></iframe>' +
    '</article><img src="outside"><!-- <img> -->';
  const expected = Buffer.from(original.replace(img, img.replace('<IMG','<IMG decoding="async"'))
    .replace(firstFrame, firstFrame.replace('<iframe','<iframe loading="lazy"'))
    .replace('<img src="later.png">','<img decoding="async" loading="lazy" src="later.png">'));
  const blob = "a".repeat(64);
  const file = path.join(dir, blob);
  await writeFile(file, original);
  let handle;
  const session = {enableNetworkEmulation(){}, protocol:{handle(scheme, fn){handle=fn;}}};
  replay(session, dir, {source:documentURL,files:{[documentURL]:{blob,headers:{"content-type":"text/html; charset=utf-8","content-security-policy":"default-src 'self'"}}}}, assert.fail);
  const get = (init) => handle(new Request(documentURL, init));
  const full = await get();
  assert.equal(full.status, 200);
  assert.equal(full.headers.get("content-security-policy"), "default-src 'self'");
  assert.deepEqual(Buffer.from(await full.arrayBuffer()), expected);
  const head = await get({method:"HEAD"});
  assert.equal(Number(head.headers.get("content-length")), expected.length);
  assert.equal(await head.text(), "");
  const range = await get({headers:{range:"bytes=7-90"}});
  assert.equal(range.status, 206);
  assert.equal(range.headers.get("content-range"), "bytes 7-90/"+expected.length);
  assert.deepEqual(Buffer.from(await range.arrayBuffer()), expected.subarray(7,91));
  assert.deepEqual(await readFile(file), Buffer.from(original));
});
