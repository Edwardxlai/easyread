/* 文件夹树规则（最多 2 级：顶层文件夹 / 二级子文件夹）：
   - 顶层文件夹 depth 为 0，子文件夹以 "父/子" 表示，depth 为 1；再深层的历史路径压平到二级。
   - 展开顶层文件夹时先列子文件夹（depth 1），再列直接属于它的论文（depth 1）；展开子文件夹时列里面的论文（depth 2）。
   - 这里只放纯函数（不碰页面），侧栏、列表、详情、批量操作共用。 */
(function (PR) {
  "use strict";
  const T = {};

  T.MAX_NAME = 30;
  T.MAX_PATH = 120;
  T.MAX_DEPTH = 1;

  const segs = (c) => String(c || "").split("/").map((s) => s.trim()).filter(Boolean);
  const cleanSeg = (s) => String(s || "").replace(/\s*\/\s*/g, "\uff0f").trim().slice(0, T.MAX_NAME);

  T.parent = (c) => {
    const s = String(c || "");
    const i = s.indexOf("/");
    return i > 0 ? s.slice(0, i) : "";
  };
  T.leaf = (c) => {
    const s = String(c || "");
    const i = s.indexOf("/");
    return i > 0 ? s.slice(i + 1) : s;
  };
  T.depth = (c) => (T.parent(c) ? 1 : 0);
  T.under = (tag, c) => Boolean(c) && (tag === c || String(tag || "").startsWith(c + "/"));
  T.label = (c) => {
    const p = T.parent(c);
    return p ? p + " / " + T.leaf(c) : String(c || "");
  };

  /* 整理用户输入为合法的 1 级或 2 级文件夹路径：最多两段，多余斜杠转为全角斜杠 */
  T.clean = (s) => {
    const parts = segs(s);
    if (!parts.length) return "";
    if (parts.length === 1) return parts[0].slice(0, T.MAX_NAME);
    const head = parts[0].slice(0, T.MAX_NAME);
    const tail = parts.slice(1).join("\uff0f").slice(0, T.MAX_NAME);
    return tail ? (head + "/" + tail).slice(0, T.MAX_PATH) : head;
  };

  /* 在指定父文件夹下构造子文件夹路径（强制最多 2 级） */
  T.make = (parent, name) => {
    const p = cleanSeg(T.parent(parent) || parent);
    const leaf = cleanSeg(name);
    if (!leaf) return "";
    return p ? (p + "/" + leaf).slice(0, T.MAX_PATH) : leaf;
  };

  /* 补齐缺失的顶层父文件夹，并将子文件夹紧跟在各自父文件夹后面（保持相对顺序） */
  T.ordered = (list) => {
    const tops = [];
    const kids = new Map();
    const ensureTop = (p) => {
      if (!p || kids.has(p)) return;
      tops.push(p);
      kids.set(p, []);
    };
    (list || []).filter(Boolean).forEach((raw) => {
      const p = T.parent(raw);
      if (!p) {
        ensureTop(raw);
      } else {
        ensureTop(p);
        const arr = kids.get(p);
        if (!arr.includes(raw)) arr.push(raw);
      }
    });
    const out = [];
    tops.forEach((p) => {
      out.push(p);
      kids.get(p).forEach((c) => out.push(c));
    });
    return out;
  };

  T.children = (list, par) => {
    const order = T.ordered(list);
    return par ? order.filter((c) => T.parent(c) === par) : order.filter((c) => !T.parent(c));
  };
  T.hasChildren = (list, c) => Boolean(c) && !T.parent(c) && T.children(list, c).length > 0;
  T.direct = (items, c) => items.filter((i) => (i.tags || []).includes(c));

  /* 侧栏文件夹区要画的行：
     返回 {type:"cat", c, depth:0|1, kids, open} / {type:"paper", item, cat, depth:1|2} / {type:"more", cat, n, depth:1|2} */
  T.rows = function (cats, items, o) {
    const open = o.open || (() => false), skip = o.skip || (() => false), full = o.full || (() => false);
    const limit = o.limit || Infinity;
    const order = T.ordered(cats);
    const out = [];
    const pushPapers = (c, depth) => {
      const papers = T.direct(items, c);
      const shown = full(c) ? papers : papers.slice(0, limit);
      shown.forEach((item) => out.push({ type: "paper", item, cat: c, depth }));
      if (shown.length < papers.length) out.push({ type: "more", cat: c, n: papers.length - shown.length, depth });
    };
    T.children(order, "").forEach((top) => {
      if (skip(top)) return;
      const subcats = T.children(order, top).filter((sc) => !skip(sc));
      const directPapers = T.direct(items, top);
      const kids = subcats.length > 0 || directPapers.length > 0;
      const isOpen = kids && open(top);
      out.push({ type: "cat", c: top, depth: 0, kids, open: isOpen });
      if (!isOpen) return;
      subcats.forEach((sc) => {
        const subPapers = T.direct(items, sc);
        const subKids = subPapers.length > 0;
        const subOpen = subKids && open(sc);
        out.push({ type: "cat", c: sc, depth: 1, kids: subKids, open: subOpen });
        if (subOpen) pushPapers(sc, 2);
      });
      pushPapers(top, 1);
    });
    return out;
  };

  T.move = (tag, from, to) => {
    if (tag === from) return to;
    if (from && String(tag || "").startsWith(from + "/")) return to + String(tag).slice(from.length);
    return tag;
  };

  /* 同级上下微调顺序（移动顶层文件夹时连同其子文件夹一起移动） */
  T.shift = function (list, c, d) {
    const order = T.ordered(list);
    const par = T.parent(c);
    const sibs = T.children(order, par);
    const i = sibs.indexOf(c), j = i + d;
    if (i < 0 || j < 0 || j >= sibs.length) return order;
    const nextSibs = sibs.slice();
    [nextSibs[i], nextSibs[j]] = [nextSibs[j], nextSibs[i]];
    if (!par) {
      const out = [];
      nextSibs.forEach((p) => { out.push(p); T.children(order, p).forEach((k) => out.push(k)); });
      return out;
    }
    const out = [];
    T.children(order, "").forEach((p) => {
      out.push(p);
      (p === par ? nextSibs : T.children(order, p)).forEach((k) => out.push(k));
    });
    return out;
  };

  /* 同级拖拽排序：把 c 放到同级 target 的前面（before）或后面（after）；跨级移动由 L.reparentCat 处理 */
  T.place = function (list, c, target, where) {
    const order = T.ordered(list);
    if (!c || !target || c === target || !["before", "after"].includes(where)) return order;
    if (!order.includes(c) || !order.includes(target)) return order;
    const par = T.parent(c);
    if (T.parent(target) !== par) return order;
    const sibs = T.children(order, par);
    const rest = sibs.filter((x) => x !== c);
    const at = rest.indexOf(target);
    if (at < 0) return order;
    const idx = where === "before" ? at : at + 1;
    const nextSibs = rest.slice(0, idx).concat(c, rest.slice(idx));
    if (!par) {
      const out = [];
      nextSibs.forEach((p) => { out.push(p); T.children(order, p).forEach((k) => out.push(k)); });
      return out;
    }
    const out = [];
    T.children(order, "").forEach((p) => {
      out.push(p);
      (p === par ? nextSibs : T.children(order, p)).forEach((k) => out.push(k));
    });
    return out;
  };

  PR.catTree = T;
})(window.PR);
