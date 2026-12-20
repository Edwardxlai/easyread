// Run on a freshly imported, multi-page native PDF with selectable text.
// Exercise the real selection bar and attachment pipeline without sending a message.
async page => {
  const check = (ok, message) => { if (!ok) throw Error(message); };
  const sheets = page.locator(".native-sheet");
  await sheets.first().waitFor();
  check(await sheets.count() >= 6, "Use a PDF with at least six pages");
  const target = page.locator("#b-pdf-1 .native-text span").filter({hasText: /\S{3}/}).first();
  await target.waitFor();
  check(await page.locator(".native-sheet canvas").count() < await sheets.count(), "Rendered every page");
  await target.evaluate(el => {
    const range = document.createRange();
    range.selectNodeContents(el);
    getSelection().removeAllRanges();
    getSelection().addRange(range);
    el.dispatchEvent(new MouseEvent("mouseup", {bubbles:true}));
  });
  await page.locator("#selbar [data-s=chat]").click();
  await page.locator(".ch-compose .chip-ctx").waitFor();
  await page.locator(".ch-compose [data-c=unref]").click();
  await page.locator("#b-pdf-1 [data-pdf-crop]").click();
  const rect = await sheets.first().boundingBox();
  await page.mouse.move(rect.x + 130, rect.y + 90);
  await page.mouse.down();
  await page.mouse.move(rect.x + 10, rect.y + 30, {steps: 4});
  await page.mouse.up();
  const image = page.locator(".ch-compose .ch-image img");
  await image.waitFor();
  check(await image.evaluate(img => img.naturalWidth > 0 && Math.abs(img.naturalWidth / img.naturalHeight - 2) < .1), "Wrong crop");
  await page.locator(".ch-compose [data-c=unimage]").click();
  await page.locator(".ch-compose [data-c=unref]").click();
  await sheets.last().scrollIntoViewIfNeeded();
  await sheets.last().locator("canvas").waitFor();
  await sheets.first().locator("canvas").waitFor({state:"detached"});
};
