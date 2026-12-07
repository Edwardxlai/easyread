// Run on an isolated reader. No model calls or saved conversation edits are needed.
module.exports = async function readerDockReferences(page) {
  const assert = require('node:assert/strict');
  const original = await page.evaluate(() => {
    const keys = [...document.querySelectorAll('.dock-tab')].map(tab => tab.dataset.key);
    const side = PR.side;
    PR.openSide('pages'); PR.toggleChat(true);
    return { keys, side };
  });
  try {
    await page.waitForFunction(() => document.querySelector('#chatList .ch-empty, #chatList .cm'));
    const before = await page.evaluate(() => {
      const fixture = document.createElement('div');
      fixture.id = 'dock-reference-regression'; fixture.className = 'cm ai';
      fixture.innerHTML = PR.chatSources.body({ content: '查看式 [(2)](#eq:2)。' });
      document.querySelector('#chatList').append(fixture);
      const link = fixture.querySelector('a.xref');
      if (!link) throw new Error('The preview paper must contain equation 2');
      return [...document.querySelectorAll('.dock-tab')].map(tab => tab.dataset.key);
    });
    const drag = await page.evaluate(() => {
      const mime = 'application/x-easyread-panel', dock = document.querySelector('#readerDock');
      const linkData = new DataTransfer();
      document.querySelector('#dock-reference-regression a').dispatchEvent(
        new DragEvent('dragstart', { bubbles: true, dataTransfer: linkData }));
      const reference = { panel: linkData.types.includes(mime), dragging: dock.classList.contains('dragging') };
      document.dispatchEvent(new Event('dragend'));
      const tabData = new DataTransfer();
      document.querySelector('.dock-tab[data-key="chat"]').dispatchEvent(
        new DragEvent('dragstart', { bubbles: true, dataTransfer: tabData }));
      const tab = { key: tabData.getData(mime), dragging: dock.classList.contains('dragging') };
      document.dispatchEvent(new Event('dragend'));
      return { reference, tab };
    });
    await page.click('#dock-reference-regression a');
    await page.waitForFunction(() => location.hash === '#b-eq2');
    const after = await page.evaluate(() => ({
      keys: [...document.querySelectorAll('.dock-tab')].map(tab => tab.dataset.key),
      chat: PR.dockVisible('chat'),
    }));
    assert.deepEqual(after.keys, before, 'Clicking a reference must not create an empty tab');
    assert.equal(after.chat, true, 'The answer remains visible after jumping');
    assert.deepEqual(drag.reference, { panel: false, dragging: false }, 'A reference is not a draggable dock tab');
    assert.deepEqual(drag.tab, { key: 'chat', dragging: true }, 'Real tabs retain their drag behavior');
    await page.click('.dock-tab[data-key="pages"]');
    assert.equal(await page.evaluate(() => PR.dockVisible('pages')), true);
    await page.click('.dock-tab[data-key="chat"]');
    assert.equal(await page.evaluate(() => PR.dockVisible('chat')), true);
    return { equationJump: true, noExtraTabs: true, referenceDragIgnored: true, tabDragAndSwitch: true };
  } finally {
    await page.evaluate(({ keys, side }) => {
      document.querySelector('#dock-reference-regression')?.remove();
      for (const tab of [...document.querySelectorAll('.dock-tab')]) {
        if (!keys.includes(tab.dataset.key)) PR.closeDockTab(tab.dataset.key);
      }
      PR.openSide(side);
    }, original);
  }
};
