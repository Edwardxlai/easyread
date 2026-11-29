const fs = require('node:fs/promises');
const {setImmediate: yieldToWindow} = require('node:timers/promises');
const {finished} = require('node:stream/promises');

async function readingDocument(file, source) {
  const bytes = await fs.readFile(file);
  // Preserve the original encoding, including its BOM. Other encodings use the raw archive.
  let html;
  try { html = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes); }
  catch { return null; }
  const {SAXParser} = await import('parse5-sax-parser');
  const parser = new SAXParser({sourceCodeLocationInfo:true});
  const parts = [];
  const origin = new URL(source).origin;
  let base, through = 0, article = 0, inert = 0, images = 0;
  parser.on('startTag', ({tagName, attrs, selfClosing, sourceCodeLocation}) => {
    if (tagName === 'template' || (!selfClosing && (tagName === 'svg' || tagName === 'math'))) inert++;
    if (inert) return;
    if (tagName === 'base' && !base) {
      const href = attrs.find(a => a.name === 'href')?.value;
      if (href && URL.canParse(href, source)) base = new URL(href, source).href;
    }
    if (tagName === 'main' || tagName === 'article' || tagName === 'd-article') article++;
    if (!article || (tagName !== 'img' && tagName !== 'iframe')) return;
    const attr = new Map(attrs.map(a => [a.name, a.value]));
    if (attr.has('hidden') || attr.get('fetchpriority') === 'high') return;
    let hint = '';
    if (tagName === 'img') {
      if (!attr.has('decoding')) hint = ' decoding="async"';
      // Keep the initial illustrations eager. Chromium requests later images as
      // they approach the viewport, and preserves explicit author choices.
      if (++images > 2 && !attr.has('loading')) hint += ' loading="lazy"';
    }
    if (tagName === 'iframe' && !attr.has('loading') && !attr.has('srcdoc') &&
        Number.parseFloat(attr.get('width')) >= 100 && Number.parseFloat(attr.get('height')) >= 100 &&
        attr.get('src') && URL.canParse(attr.get('src'), base || source) &&
        new URL(attr.get('src'), base || source).origin === origin) hint = ' loading="lazy"';
    if (!hint) return;
    const offset = sourceCodeLocation.startOffset + 1 + tagName.length;
    parts.push(html.slice(through, offset), hint);
    through = offset;
  });
  parser.on('endTag', ({tagName}) => {
    if (tagName === 'template' || tagName === 'svg' || tagName === 'math') inert = Math.max(0, inert-1);
    else if (!inert && (tagName === 'main' || tagName === 'article' || tagName === 'd-article')) article = Math.max(0, article-1);
  });
  const done = finished(parser);
  for (let at = 0; at < html.length; at += 32768) {
    parser.write(html.slice(at, at+32768));
    await yieldToWindow();
  }
  parser.end();
  await done;
  if (!parts.length) return null;
  parts.push(html.slice(through));
  return Buffer.from(parts.join(''));
}

module.exports = {readingDocument};
