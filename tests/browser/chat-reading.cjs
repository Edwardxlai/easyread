// Run on a freshly loaded isolated PDF reader. All chat traffic stays in the page.
module.exports = async function chatReading(page) {
  const assert = require("node:assert/strict");
  const openReader = () => page.evaluate(() => {
    const api = PR.api, fetch = window.fetch;
    const threads = [9, 3].map((count, k) => ({
      id: "reading-test-" + k, title: "PPO " + k,
      messages: Array.from({length: count}, (_, i) => [
        {role: "user", content: "为什么要裁剪概率比？ " + (i + 1)},
        {role: "assistant", id: "a" + i, model: "Test", content: "这是用来检查阅读位置的一个段落。\n\n".repeat(8)}
      ]).flat()
    }));
    PR.api = async (url, ...args) => {
      if (url.endsWith("/chat")) return {threads, models: [{id: "test", label: "Test"}], default: "test"};
      return api(url, ...args);
    };
    window.fetch = (url, options) => {
      if (!String(url).endsWith("/chat")) return fetch(url, options);
      return new Response(new ReadableStream({start(controller) {
        window.writeAnswer = (count, done) => {
          const send = data => controller.enqueue(new TextEncoder().encode(JSON.stringify(data) + "\n"));
          send({t: "逐段生成的回答。\n\n".repeat(count)});
          if (done) { send({done: true, id: "finished"}); controller.close(); }
        };
      }}));
    };
    PR.openSide("pages"); PR.toggleChat(true);
  });
  const choose = i => page.evaluate(i => {
    document.querySelector(".ch-title").click();
    document.querySelector('[data-t="reading-test-' + i + '"]').click();
  }, i);
  const scroll = () => page.evaluate(() => document.querySelector("#chatList").scrollTop);
  const send = async () => {
    await page.evaluate(() => { delete window.writeAnswer; PR.chatAsk({text: "举个例子。"}); });
    await page.waitForFunction(() => !!window.writeAnswer);
  };
  const finish = async () => {
    await page.evaluate(() => window.writeAnswer(50, true));
    await page.waitForFunction(() => !document.querySelector(".ch-send.stop"));
  };
  try {
    await openReader();
    await page.waitForSelector("#chatList .ch-empty, #chatList .cm");
    await choose(0);
    const before = await page.evaluate(() => {
      const box = document.querySelector("#chatList");
      box.scrollTop = 720;
      const y = box.scrollTop;
      PR.openSide("pages"); PR.toggleChat(true);
      return y;
    });
    assert.equal(await scroll(), before);
    await choose(1);
    assert.equal(await page.evaluate(() => document.querySelectorAll("#chatList .cm.user").length), 3);
    await choose(0);
    assert.equal(await scroll(), before);
    await page.reload();
    await page.waitForFunction(() => window.PR?.state?.paper);
    await openReader();
    await page.waitForSelector("#chatList .cm.user");
    assert.equal(await scroll(), before);
    const hiddenAt = await page.evaluate(() => {
      const box = document.querySelector("#chatList");
      box.scrollTop += 100;
      const y = box.scrollTop;
      PR.toggleDock(); PR.toggleDock();
      return y;
    });
    assert.equal(await scroll(), hiddenAt);
    await send();
    await page.evaluate(() => window.writeAnswer(50, false));
    await page.waitForFunction(() => document.querySelectorAll("#chatList .cm:last-child .body p").length >= 50);
    const atQuestion = await scroll();
    assert.ok(await page.evaluate(() => {
      const box = document.querySelector("#chatList"), qs = box.querySelectorAll(".cm.user");
      return Math.abs(qs[qs.length - 1].offsetTop - qs[0].offsetTop - box.scrollTop) < 2;
    }));
    // A completion event alone used to redraw the list at the bottom.
    await page.evaluate(() => window.writeAnswer(0, true));
    await page.waitForFunction(() => !document.querySelector(".ch-send.stop"));
    assert.equal(await scroll(), atQuestion);
    await send();
    const manual = await page.evaluate(() => {
      const box = document.querySelector("#chatList");
      box.dispatchEvent(new WheelEvent("wheel"));
      box.scrollTop -= 100;
      return box.scrollTop;
    });
    await finish();
    assert.equal(await scroll(), manual);
    await send();
    const left = await scroll();
    await page.evaluate(() => PR.openSide("pages"));
    await finish();
    await page.evaluate(() => document.querySelector('.dock-tab[data-key="chat"]').click());
    assert.equal(await scroll(), left);
    await send();
    await page.evaluate(() => window.writeAnswer(1, true));
    await page.waitForFunction(() => !document.querySelector(".ch-send.stop"));
    assert.ok(await page.evaluate(() => {
      const box = document.querySelector("#chatList");
      return !box.style.paddingBottom && Math.abs(box.scrollHeight - box.clientHeight - box.scrollTop) < 2;
    }), "A short answer does not create extra blank space");
    // Reopening in a taller panel should keep a deliberately top-aligned question in place.
    const last = await page.evaluate(() => {
      const box = document.querySelector("#chatList"), qs = box.querySelectorAll(".cm.user");
      box.style.maxHeight = "90px";
      const target = qs[qs.length - 1].offsetTop - qs[0].offsetTop - 1; // Last pixel of a smooth scroll.
      box.scrollTop = target;
      return target;
    });
    assert.equal(await scroll(), last);
    await page.evaluate(() => { PR.toggleChat(false); PR.toggleChat(true); });
    assert.equal(await scroll(), last);
  } finally {
    await page.reload();
  }
};
