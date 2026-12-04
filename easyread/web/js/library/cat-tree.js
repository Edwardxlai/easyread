/* 文件夹列表规则（单层扁平结构，不支持子文件夹）：
   - 每个文件夹是顶层平级项（depth 恒为 0）；展开文件夹时直接列出里面的论文（depth 为 1）。
   - 这里只放纯函数（不碰页面），侧栏、列表、详情、批量操作共用。 */
(function (PR) {
  "use strict";
  const T = {};

  T.MAX_NAME = 30;
  T.MAX_PATH = 120;
  T.leaf = (c) => String(c || "");
  T.parent = () => "";
  T.depth = () => 0;
  T.under = (tag, c) => tag === c;
  T.label = (c) => String(c || "");

  /* 用户输入的名称整理成单层文件夹名：去掉首尾空格，斜杠转为全角斜杠避免拆层，截断到 MAX_NAME */
  T.clean = (s) => String(s || "").replace(/\s*\/\s*/g, "\uff0f").trim().slice(0, T.MAX_NAME);

  /* 按既有先后去重保序 */
  T.ordered = (list) => Array.from(new Set((list || []).filter(Boolean)));
  T.children = (list, par) => (par ? [] : T.ordered(list));
  T.hasChildren = () => false;
  T.direct = (items, c) => items.filter((i) => (i.tags || []).includes(c));

  /* 侧栏文件夹区要画的行：展开一个文件夹时直接列出属于它的论文。
     返回 {type:"cat", c, depth:0, kids, open} / {type:"paper", item, cat, depth:1} / {type:"more", cat, n, depth:1} */
  T.rows = function (cats, items, o) {
    const open = o.open || (() => false), skip = o.skip || (() => false), full = o.full || (() => false);
    const limit = o.limit || Infinity;
    const out = [];
    T.ordered(cats).forEach((c) => {
      if (skip(c)) return;
      const papers = T.direct(items, c);
      const kids = papers.length > 0, isOpen = kids && open(c);
      out.push({ type: "cat", c, depth: 0, kids, open: isOpen });
      if (!isOpen) return;
      const shown = full(c) ? papers : papers.slice(0, limit);
      shown.forEach((item) => out.push({ type: "paper", item, cat: c, depth: 1 }));
      if (shown.length < papers.length) out.push({ type: "more", cat: c, n: papers.length - shown.length, depth: 1 });
    });
    return out;
  };

  T.move = (tag, from, to) => (tag === from ? to : tag);

  T.shift = function (list, c, d) {
    const order = T.ordered(list);
    const i = order.indexOf(c), j = i + d;
    if (i < 0 || j < 0 || j >= order.length) return order;
    const next = order.slice();
    [next[i], next[j]] = [next[j], next[i]];
    return next;
  };

  /* 拖拽排序：把 c 放到 target 的前面（before）或后面（after），不支持嵌套子文件夹 */
  T.place = function (list, c, target, where) {
    const order = T.ordered(list);
    if (!c || !target || c === target || !["before", "after"].includes(where)) return order;
    if (!order.includes(c) || !order.includes(target)) return order;
    const rest = order.filter((x) => x !== c);
    const at = rest.indexOf(target);
    if (at < 0) return order;
    const idx = where === "before" ? at : at + 1;
    return rest.slice(0, idx).concat(c, rest.slice(idx));
  };

  PR.catTree = T;
})(window.PR);
