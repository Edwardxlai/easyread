/* UI 规范静态检查：确保全站下拉框统一走 base.css 的 select.input，不出现双箭头或私自改写外观。 */
const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const path = require("node:path");

const WEB = path.join(__dirname, "..", "..", "easyread", "web");

function walk(dir, exts, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (["vendor", "dist", "node_modules"].includes(entry.name)) continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, exts, out);
    else if (exts.some((ext) => entry.name.endsWith(ext))) out.push(full);
  }
  return out;
}

test("base.css suppresses both native appearance and Chromium ::picker-icon on select.input", () => {
  const css = fs.readFileSync(path.join(WEB, "css", "base.css"), "utf8");
  assert.match(css, /select\.input:not\(\[multiple\]\):not\(\[size\]\)[\s\S]*?appearance:\s*none;/);
  assert.match(css, /select\.input:not\(\[multiple\]\):not\(\[size\]\)[\s\S]*?align-items:\s*center;[\s\S]*?line-height:\s*normal;/);
  assert.match(css, /select\.input:not\(\[multiple\]\):not\(\[size\]\)::picker-icon\s*\{\s*display:\s*none;\s*\}/);
});

test("all <select> elements in HTML and JS templates use the unified .input class", () => {
  const files = walk(WEB, [".html", ".js"]);
  const violations = [];
  for (const file of files) {
    const rel = path.relative(WEB, file).replace(/\\/g, "/");
    const lines = fs.readFileSync(file, "utf8").split(/\r?\n/);
    lines.forEach((line, idx) => {
      for (const m of line.matchAll(/<select\b([^>]*)>/gi)) {
        const attrs = m[1];
        const cls = attrs.match(/\bclass=\\?["']([^"'\\]+)\\?["']/i);
        if (!cls || !cls[1].split(/\s+/).includes("input")) {
          violations.push(`${rel}:${idx + 1}: ${m[0]}`);
        }
      }
    });
  }
  assert.deepEqual(violations, [], "发现未使用统一 .input 类的 <select>:\n" + violations.join("\n"));
});

test("non-base CSS files do not override select appearance or arrow background-image", () => {
  const files = walk(path.join(WEB, "css"), [".css"]).filter((f) => path.basename(f) !== "base.css");
  const violations = [];
  for (const file of files) {
    const rel = path.relative(WEB, file).replace(/\\/g, "/");
    const css = fs.readFileSync(file, "utf8");
    for (const m of css.matchAll(/([^{}]*\bselect\b[^{}]*)\{([^}]*)\}/gi)) {
      const [, selector, body] = m;
      if (/\b(?:appearance|-webkit-appearance|background-image|background)\s*:/i.test(body)) {
        violations.push(`${rel}: ${selector.trim()} { ${body.trim()} }`);
      }
    }
  }
  assert.deepEqual(violations, [], "禁止在 base.css 之外覆写 select 外观或箭头:\n" + violations.join("\n"));
});
