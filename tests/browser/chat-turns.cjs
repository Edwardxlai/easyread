// Run on a freshly loaded isolated reader. The questions never leave the page.
module.exports = async function chatTurns(page) {
  const assert = require("node:assert/strict");
  const choose = i => page.evaluate(i => {
    document.querySelector(".ch-title").click();
    document.querySelector('[data-t="turns-' + i + '"]').click();
  }, i);
  const button = i => ".ch-turns button:nth-child(" + i + ")";
  const at = i => page.waitForFunction(i => {
    const box = document.querySelector("#chatList"), qs = box.querySelectorAll(".cm.user");
    return document.querySelector(".ch-turns button:nth-child(" + i + ")[aria-current]") &&
      Math.abs(qs[i - 1].offsetTop - qs[0].offsetTop - box.scrollTop) < 2;
  }, i);
  try {
    await page.evaluate(() => {
      const api = PR.api;
      const threads = [1, 9, 80].map((count, k) => ({
        id: "turns-" + k, title: "Test " + k,
        messages: Array.from({length: count}, (_, i) => [
          {role: "user", content: "为什么要裁剪概率比？ " + (i + 1)},
          {role: "assistant", id: "a" + i, content: "测试回答。\n\n".repeat(i === count - 1 ? 1 : 8)}
        ]).flat()
      }));
      PR.api = (url, ...args) => url.endsWith("/chat") ? {threads, models: []} : api(url, ...args);
      PR.toggleChat(true);
    });
    await page.waitForSelector("#chatList .ch-empty, #chatList .cm");
    await choose(0);
    assert.equal(await page.locator(".ch-turns").count(), 0);
    await choose(1);
    assert.equal(await page.locator(".ch-turns button").count(), 9);
    await page.hover(button(4));
    assert.match(await page.innerText(".ch-preview"), /为什么要裁剪概率比？ 4/);
    await page.click(button(4));
    await at(4);
    await page.press(button(4), "ArrowDown");
    assert.equal(await page.evaluate(() => document.activeElement.matches(".ch-turns button:nth-child(5)")), true);
    await page.keyboard.press("Enter");
    await at(5);
    await page.click(button(9));
    await at(9);
    await choose(2);
    assert.equal(await page.locator(".ch-turns button").count(), 80);
    await page.evaluate(() => { document.querySelector("#chatList").scrollTop = 0; });
    await at(1);
    await page.waitForFunction(() => document.querySelector(".ch-turns").scrollTop === 0);
    await page.click(button(2));
    await at(2);
  } finally {
    await page.reload();
  }
};
