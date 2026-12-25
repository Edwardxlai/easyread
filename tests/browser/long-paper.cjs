const assert = require('node:assert/strict');

// Exercise the real reader with a synthetic long book served by the fixture.
module.exports = async function checkLongPaper(browser, url) {
  const page = await browser.newPage();
  try {
    await page.route('**/api/p/sample-paper/state', async route => {
      const response = await route.fetch();
      const state = await response.json();
      const pages = Array.from({length:700}, (_, i) => ({n:i + 1}));
      state.paper.meta.pages = pages;
      state.paper.meta.page_count = pages.length;
      state.paper.translation.done_pages = pages.map(page => page.n);
      state.paper.blocks = pages.map(({n}) => ({id:'section-' + n, type:'para', page:n,
        zh:'第 ' + n + ' 页。' + '这是用来测试长书分页加载的一段译文。'.repeat(6), en:'Observation on page ' + n}));
      state.reader = {};
      await route.fulfill({response, json:state});
    });
    await page.clock.install();
    await page.goto(new URL('/read/sample-paper', url).href);
    await page.locator('#b-section-1').waitFor();
    await page.clock.runFor(1600);
    assert(await page.locator('#paper > .blk').count() < 120, 'Idle reading must leave distant sections unmounted');
    await page.evaluate(() => PR.jumpTo('b-section-650', {instant:true}));
    await page.locator('#b-section-650').waitFor();
    assert(await page.locator('#paper > .blk').count() < 120, 'Jumping should only mount the destination area');
    await page.evaluate(() => window.dispatchEvent(new Event('beforeprint')));
    assert.equal(await page.locator('#paper > .blk').count(), 700);
  } finally {
    await page.close();
  }
};
