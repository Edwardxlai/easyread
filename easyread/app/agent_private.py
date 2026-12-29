"""Explicit allowlists for saved reader content. No paths or linked resources are opened."""
from __future__ import annotations

import re

from . import agent_projection as view
from ..library.store import text_hash

OMITTED = '[媒体已省略]'
# Only strip complete, unambiguous inline links. For other media syntax
# with uncertain boundaries withhold the whole field, including any payload.
INLINE = re.compile(r'!?\[[^\[\]\\\n]*\]\([^()<>"\'\\\n]*\)')
MEDIA = re.compile(
    r'!\[|<\s*(?:img|picture|audio|video|source|object|embed|iframe|svg|a\s+[^>]*href)\b|'
    r'(?<![a-z0-9_])(?:data|file|blob|attachment|media|easyread-media)\s*:|'
    r'(?:chat-media|note-media|attachments?|figures|pages)[/\\]|/p/[0-9a-f]{12}/|'
    r'#(?:media|attachment)\b|(?:pr|easyread)-media\b|\[\[(?:attachment|media)\b|'
    r'\]\((?!#|https?://)|https?://[^\s)]*\.(?:png|jpe?g|webp|gif|svg|pdf|zip)\b', re.I)


def clean(text, warnings):
    def strip_media(match):
        link = match.group()
        return OMITTED if MEDIA.search(link) else link

    value = INLINE.sub(strip_media, view.string(text))
    if MEDIA.search(value):
        value = OMITTED
    if value != text and {'code': 'MEDIA_OMITTED'} not in warnings:
        warnings.append({'code': 'MEDIA_OMITTED'})
    return value


def editable(block):
    """Yield (key, model translation, original) in render.js blockKeys order."""
    bid, kind = block['id'], block.get('type')
    view.require('#' not in bid)

    def pair(key, row, prefix=''):
        zh, en = row.get(prefix + 'zh'), row.get(prefix + 'en')
        return key, view.string(zh) if zh is not None else '', view.string(en) if en is not None else ''

    if kind in ('para', 'heading'):
        yield pair(bid, block)
    elif kind == 'list':
        for i, row in enumerate(view.records(block, 'items')):
            yield pair(f'{bid}#{i}', row)
    elif kind in ('table', 'figure'):
        yield pair(bid + '#caption', block, 'caption_')
        if kind == 'figure' and (block.get('image_zh') or block.get('image_en')):
            yield pair(bid + '#image', block, 'image_')
    else:
        view.require(kind in ('math', 'references', 'note'))


def effective(field, edits, warnings):
    key, zh, en = field
    edit = view.obj(edits.get(key, {}))
    if edit.get('zh') is not None:
        base = view.string(edit.get('base', ''))
        return dict(key=key, text=clean(edit['zh'], warnings), origin='user',
                    stale=bool(base and base != text_hash(zh or en)))
    return dict(key=key, text=zh or en, origin='translation' if zh else 'original' if en else 'missing', stale=False)


def edited_blocks(blocks, reader, scope, warnings):
    edits = view.obj(reader.get('edits', {}))
    anchor = scope.get('anchor')
    rows = []
    keys = set()
    for bid in ([anchor] if anchor else blocks):
        block = blocks[bid]
        fields = [effective(field, edits, warnings) for field in editable(block)]
        # A malformed block named e.g. "l#0" would share the same reader.edits slot.
        view.require(all(f['key'] == bid or f['key'] not in blocks for f in fields))
        keys.update(f['key'] for f in fields)
        if scope['part'] == 'edits':
            rows.extend(dict(key=f['key'], anchor=bid, text=f['text'], stale=f['stale'])
                        for f in fields if f['origin'] == 'user')
        else:
            rows.append(dict(view.project(block, 'blocks'), fields=fields))
    if not anchor:
        lost = sum(view.obj(edits[k]).get('zh') is not None for k in edits.keys() - keys)
        if lost:
            warnings.append({'code': 'ORPHAN_EDIT', 'count': lost})
    return rows


KINDS = {'annotations': 'note', 'highlights': 'highlight', 'questions': 'question'}
EXCERPT = ('anchor', 'key', 'quote', 'side')


def strings(row, keys, warnings):
    result = {}
    for key in keys:
        if key in row:
            if row[key] is None and key in ('anchor', 'reply_to', 'title', 'q'):
                result[key] = None
                continue
            value = view.string(row[key])
            if key in ('body', 'quote', 'title', 'q'):
                value = clean(value, warnings)
            result[key] = value
    return result


def paper_note(reader, warnings):
    body = view.string(view.obj(reader.get('paper_note', {})).get('body', ''))
    return [{'body': clean(body, warnings)}] if body.strip() else []


def replies(entries):
    view.unique_ids(entries)
    return {view.string(e['reply_to']) for e in entries if e.get('reply_to') is not None}


def notes(reader, entries, scope, warnings):
    saved = view.obj(reader.get('notes', {}))
    kind = KINDS[scope['part']]
    answered = replies(entries) if kind == 'question' else set()
    anchor = scope.get('anchor')
    result = []
    for nid in sorted(saved):
        row = view.obj(saved[nid])
        view.require(nid.strip() and row.get('id') == nid)
        if 'note_id' in scope and nid != scope['note_id']:
            continue
        view.require(type(row.get('deleted', False)) is bool)
        if row.get('deleted'):
            continue
        view.require(row.get('kind') in KINDS.values())
        if row['kind'] != kind or (scope.get('unanswered') and nid in answered):
            continue
        parts = view.records(row, 'parts')
        if anchor and row.get('anchor') != anchor and not any(p.get('anchor') == anchor for p in parts):
            continue
        keys = ('id', 'kind', 'body', *EXCERPT)
        if kind == 'highlight':
            keys += ('color', 'style')
        item = strings(row, keys, warnings)
        if 'parts' in row:
            item['parts'] = [strings(p, EXCERPT, warnings) for p in parts]
        if kind == 'question':
            item['answered'] = nid in answered
        result.append(item)
    return result


def discussions(entries, scope, warnings):
    view.unique_ids(entries)
    keys = ('id', 'kind', 'anchor', 'reply_to', 'title', 'q', 'body')
    return [strings(e, keys, warnings) for e in entries
            if all(e.get(k) == scope[k] for k in ('anchor', 'reply_to') if k in scope)]
