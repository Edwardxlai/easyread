// Run on the isolated preview with its deterministic local chat model.
module.exports = async function chatComposer(page) {
  const assert = require('node:assert/strict');
  await page.evaluate(() => PR.toggleChat(true));
  await page.waitForSelector('#chatInput');
  const paste = async text => {
    await page.press('#chatInput', 'ControlOrMeta+End');
    await page.evaluate(text => {
      const data = new DataTransfer(); data.setData('text/plain', text);
      document.getElementById('chatInput').dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: data }));
    }, text);
  };
  await page.press('#chatInput', 'ControlOrMeta+a');
  await page.press('#chatInput', 'Backspace');
  const placeholder = () => page.evaluate(() => getComputedStyle(document.getElementById('chatInput'), '::before').content);
  const emptyHint = await placeholder();
  assert.match(emptyHint, /输入问题/);
  for (const line of ['第一行', '第二行', '第三行']) {
    if (line !== '第一行') await page.press('#chatInput', 'Shift+Enter');
    await page.keyboard.insertText(line);
    assert.equal(await placeholder(), 'none', 'No placeholder over ' + line);
  }
  await page.press('#chatInput', 'ControlOrMeta+a');
  await page.press('#chatInput', 'Backspace');
  assert.equal(await placeholder(), emptyHint);
  await paste(String.raw`请解释 $\frac{a+b}{c}$ 和 \(\alpha_i^2\)。`);
  assert.equal(await page.evaluate(() => document.querySelectorAll('#chatInput .katex').length), 2);
  const copied = await page.evaluate(() => {
    const host = document.querySelector('#paper .math-body');
    const before = PR.fullText(host), range = document.createRange(); range.selectNodeContents(host);
    getSelection().removeAllRanges(); getSelection().addRange(range);
    const data = new DataTransfer();
    host.dispatchEvent(new ClipboardEvent('copy', { bubbles: true, cancelable: true, clipboardData: data }));
    getSelection().removeAllRanges();
    return { text: data.getData('text/plain'), unchanged: before === PR.fullText(host) };
  });
  assert.ok(copied.text.includes('$$'), 'Copy preserves the source equation delimiters');
  assert.equal(copied.unchanged, true, 'Copy must not change highlight text/offsets');
  await paste('\n\n' + copied.text);
  assert.ok(await page.evaluate(() => !!document.querySelector('#chatInput [data-type="block-math"] .katex')));
  await page.click('#chatInput [data-type="inline-math"] >> nth=0');
  await page.fill('#chatInput .ch-math-source', String.raw`\unknowncommand{x}`);
  await page.click('#chatpanel .ch-head');
  assert.equal(await page.evaluate(() => document.querySelector('#chatInput .ch-math-source')?.value), String.raw`\unknowncommand{x}`);
  assert.equal(await page.evaluate(() => document.querySelectorAll('#chatInput .katex-error').length), 0);
  assert.equal(await page.evaluate(() => document.querySelector('.ch-formula-editor')), null);
  await page.fill('#chatInput .ch-math-source', String.raw`\beta_i^2`);
  await page.click('#chatpanel .ch-head');
  assert.equal(await page.evaluate(() => document.querySelectorAll('#chatInput .ch-math-source').length), 0);
  assert.ok(await page.evaluate(() => [...document.querySelectorAll('#chatInput [data-latex]')].some(node => node.dataset.latex === String.raw`\beta_i^2`)));
  await page.click('#chatInput [data-type="inline-math"] >> nth=1');
  await page.fill('#chatInput .ch-math-source', String.raw`\unknowncommand{x}`);
  await page.click('#chatpanel .ch-head');
  await page.click('#chatInput [data-type="block-math"]');
  await page.fill('#chatInput textarea.ch-math-source', String.raw`E=\sum_{i=1}^{n} x_i^2`);
  await page.press('#chatInput textarea.ch-math-source', 'Enter');
  assert.ok(await page.evaluate(() => !!document.querySelector('#chatInput [data-type="block-math"] .katex')));
  await page.evaluate(() => {
    window.composerTestFetch = window.fetch;
    window.composerTestRequests = [];
    window.fetch = (...args) => {
      if (String(args[0]).endsWith('/chat') && args[1]?.method === 'POST') {
        const { text, refs } = JSON.parse(args[1].body);
        window.composerTestRequests.push({ text, refs });
      }
      return window.composerTestFetch(...args);
    };
  });
  try {
    await page.press('#chatInput', 'Enter');
    await page.waitForFunction(() => document.querySelector('#chatList .cm.ai:last-child .acts'));
    const sent = await page.evaluate(() => window.composerTestRequests[0].text);
    assert.ok(sent.includes(String.raw`\beta_i^2`) && sent.includes('unknowncommand') && sent.includes('$$'));
    await paste('继续这个问题，保留我的草稿。');
    const readingTop = await page.evaluate(() => {
      const answer = document.createElement('div'); answer.className = 'cm ai'; answer.id = 'composer-test-answer';
      answer.innerHTML = '<div class="body">' + PR.chatSources.body({ content: '这是需要追问的回答，公式为 $e^x$。' }) + '</div>';
      const list = document.getElementById('chatList');
      answer.style.paddingBlock = '100vh';
      list.append(answer);
      answer.querySelector('.body').scrollIntoView({ block: 'center', behavior: 'instant' });
      const range = document.createRange(); range.selectNodeContents(answer.querySelector('.body'));
      getSelection().removeAllRanges(); getSelection().addRange(range); PR.showSelectionBar();
      return list.scrollTop;
    });
    assert.ok(readingTop > 0);
    await page.click('#selbar [data-s="chat-reply"]');
    await page.waitForFunction(() => document.activeElement.id === 'chatInput');
    const scrollTop = () => page.evaluate(() => document.getElementById('chatList').scrollTop);
    assert.equal(await scrollTop(), readingTop, 'Quoting an answer must preserve the reading position');
    const quoted = await page.evaluate(() => ({
      text: document.getElementById('chatInput').innerText,
      chips: [...document.querySelectorAll('#chatpanel .chip-ctx')].map(node => ({ text: node.textContent, quote: node.title })),
    }));
    assert.equal(quoted.text.trim(), '继续这个问题，保留我的草稿。');
    assert.equal(quoted.chips.length, 1);
    assert.ok(quoted.chips[0].text.includes('引用 AI 回答：') && quoted.chips[0].quote.includes('$e^x$'));
    await page.evaluate(() => PR.chatQuote('这是需要追问的回答，公式为 $e^x$。'));
    assert.equal(await page.evaluate(() => document.querySelectorAll('#chatpanel .chip-ctx').length), 1, 'Repeated quotes are deduplicated');
    await page.click('#chatpanel [data-c="unref"]');
    assert.equal(await scrollTop(), readingTop, 'Removing a quote must preserve the reading position');
    assert.equal(await page.evaluate(() => document.querySelectorAll('#chatpanel .chip-ctx').length), 0);
    assert.equal(await page.evaluate(() => document.getElementById('chatInput').innerText.trim()), '继续这个问题，保留我的草稿。');
    await page.evaluate(() => PR.chatQuote('这是需要追问的回答，公式为 $e^x$。'));
    await page.click('#chatpanel [data-c="menu"]');
    await page.click('#chatpanel [data-c="menu"]');
    assert.ok(await page.evaluate(() => document.getElementById('chatInput').innerText.includes('保留我的草稿')));
    await page.evaluate(() => document.getElementById('chatInput').dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true })));
    assert.equal(await page.evaluate(() => window.composerTestRequests.length), 1, 'IME confirmation must not send');
    await page.press('#chatInput', 'Shift+Enter');
    assert.equal(await page.evaluate(() => window.composerTestRequests.length), 1, 'Shift+Enter must keep editing');
    await page.click('#chatpanel [data-c="send"]');
    await page.waitForFunction(() => document.querySelector('#chatList .cm.ai:last-child .acts'));
    const request = await page.evaluate(() => window.composerTestRequests[1]);
    assert.ok(request.text.includes('保留我的草稿') && request.text.includes('$e^x$'));
    assert.deepEqual(request.refs, [], 'AI quotes are not paper evidence anchors');
    assert.equal(await page.evaluate(() => document.querySelectorAll('#chatpanel .chip-ctx').length), 0, 'Successful sends clear answer quote chips');
    const dropped = await page.evaluate(() => {
      const input = document.getElementById('chatInput'), box = input.getBoundingClientRect();
      const anchor = Object.keys(PR.blockById).find(id => PR.blockById[id].type === 'para');
      PR.beginChatDrag({ anchor, quote: '正文拖入引用测试' });
      const data = new DataTransfer(); data.setData('text/plain', '正文拖入引用测试');
      input.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: data,
        clientX: box.x + 20, clientY: box.y + 10 }));
      return { text: document.getElementById('chatInput').innerText, refs: document.querySelectorAll('#chatpanel .chip-ctx').length };
    });
    assert.equal(dropped.refs, 1);
    assert.ok(!dropped.text.includes('正文拖入引用测试'), 'A paper reference must not also insert text');
    await page.click('#chatpanel [data-c="unref"]');
    await page.evaluate(() => {
      const bytes = atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jU1sAAAAASUVORK5CYII=');
      const data = new DataTransfer();
      data.items.add(new File([Uint8Array.from(bytes, c => c.charCodeAt(0))], 'test.png', { type: 'image/png' }));
      document.getElementById('chatInput').dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: data }));
    });
    await page.waitForSelector('#chatpanel .ch-images img');
    assert.equal(await page.evaluate(() => document.querySelectorAll('#chatInput img').length), 0);
    assert.equal(await page.evaluate(() => document.getElementById('chatInput').dataset.placeholder), '补充问题，或直接发送图片…');
    await page.click('#chatpanel [data-c="unimage"]');
    await page.press('#chatInput', 'Escape');
    assert.ok(await page.evaluate(() => document.activeElement.id !== 'chatInput'));
    return { pastedMath: true, sourceCopy: true, editingAndCodeFallback: true, aiQuote: true, draftAndIme: true,
      sentTex: true, paperDrop: true, imagePaste: true };
  } finally {
    await page.evaluate(() => {
      window.fetch = window.composerTestFetch;
      delete window.composerTestFetch; delete window.composerTestRequests;
      document.getElementById('composer-test-answer')?.remove();
    });
  }
};
