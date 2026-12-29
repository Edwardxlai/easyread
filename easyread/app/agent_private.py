"""Explicit allowlists for saved reader content. No paths or linked resources are opened."""
from __future__ import annotations

import re

from . import agent_projection as view
from ..library.store import text_hash

OMITTED = '[媒体已省略]'
# Only strip complete, unambiguous inline images. For other media syntax
# with uncertain boundaries withhold the whole field, including any payload.
IMAGE = re.compile(r'!\[[^\[\]\\\n]*\]\([^()\\\n]*\)')
MEDIA = re.compile(
    r'!\[|<\s*(?:img|picture|audio|video|source|object|embed|iframe|svg)\b|'
    r'(?:data|file|blob|attachment|media|easyread-media)\s*:|'
    r'(?:chat-media|note-media|attachments?|figures|pages)[/\\]|/p/[0-9a-f]{12}/|'
    r'#(?:media|attachment)\b|(?:pr|easyread)-media\b', re.I)


def clean(text, warnings):
    value = IMAGE.sub(OMITTED, view.string(text))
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
