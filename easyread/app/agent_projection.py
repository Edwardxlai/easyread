"""Read-only projections for agent v1. Never load reader data or repair old pages."""
from __future__ import annotations

import json
import re
from collections import Counter

from ..library.library import _year

ID = re.compile('[0-9a-f]{12}')
BUDGET = 16000
ACTIVE = ('queued', 'running', 'confirm')


class Unsupported(ValueError):
    pass


def require(condition):
    if not condition:
        raise Unsupported()


def obj(value):
    require(isinstance(value, dict))
    return value


def array(value):
    require(isinstance(value, list))
    return value


def records(data, key):
    rows = array(data.get(key, []))
    require(all(isinstance(row, dict) for row in rows))
    return rows


def string(value):
    require(isinstance(value, str))
    value.encode('utf-8')  # reject lone surrogates even when JSON-escaped on disk
    return value


def number(value):
    require(type(value) is int and value > 0)
    return value


def pages(value):
    return [number(n) for n in array(value)]


def paper_for(ws):
    paper = obj(ws.load('paper'))
    meta = obj(paper.get('meta'))
    require(meta.get('source_type', 'pdf') == 'pdf')
    return paper


def metadata(ws, paper, *, detail=False, item=None):
    meta = paper['meta'].copy()
    item = obj(ws.load('item')) if item is None else item
    override = obj(item.get('meta_override', {}))
    meta.update({k: v for k, v in override.items() if v or k == 'doi'})
    title = meta.get('display_title') or meta.get('title_zh') or meta.get('title_en')
    fields = dict(title=title, arxiv=meta.get('arxiv'), doi=meta.get('doi'))
    if detail:
        fields['authors'] = meta.get('authors')
    result = {'id': ws.id, **{k: string(v) if v is not None and v != '' else None for k, v in fields.items()}}
    if detail:
        year = meta.get('year') or _year(string(meta.get('date') or ''))
        require(type(year) in (int, str))
        result['year'] = year or None
    return result


def listing(lib, offset, limit, warnings):
    skipped = Counter()
    items = []
    seen = set()
    for ws in lib.all():
        if not ID.fullmatch(ws.id) or ws.root.parent != lib.root or ws.id in seen:
            skipped['UNSUPPORTED_ID'] += 1
            continue
        seen.add(ws.id)
        try:
            paper = obj(ws.load('paper'))
            if obj(paper.get('meta')).get('source_type', 'pdf') != 'pdf':
                skipped['UNSUPPORTED_SOURCE'] += 1
                continue
            items.append(metadata(ws, paper))
        except (ValueError, OSError, RecursionError):
            skipped['UNREADABLE_RECORD'] += 1
    warnings.extend({'code': code, 'count': n} for code, n in skipped.items())
    items.sort(key=lambda item: item['id'])
    end = offset + limit
    return {'items': items[offset:end], 'next_offset': end if end < len(items) else None}


def job_info(ws, job=None):
    job = obj(ws.load('job') if job is None else job)
    state, kind = job.get('state'), job.get('type')
    require(not job or state in (*ACTIVE, 'done', 'partial', 'error', 'cancelled'))
    require(kind in (None, 'translate', 'prepare', 'read', 'figure-images'))
    failed = obj(job.get('failed', {}))
    require(all(re.fullmatch('[1-9][0-9]{0,8}', k) for k in failed))
    info = dict(job_state=state, job_type=kind, failed_pages=sorted(map(int, failed)),
                boundary_failed=pages(job.get('boundary_failed', [])))
    if (kind == 'translate' and state == 'error' and job.get('agent_plan') is True
            and job.get('agent_plan_invalidated') is True):
        info['agent_plan_invalidated'] = True
    return info


def translation_info(paper):
    tr = obj(paper.get('translation', {}))
    numbers = [number(p.get('n')) for p in records(paper['meta'], 'pages')]
    require(len(numbers) == len(set(numbers)))
    return dict(pages=numbers,
                done_pages=pages(tr.get('done_pages', [])), en_pages=pages(tr.get('en_pages', [])),
                boundary_pending=pages(tr.get('boundary_pending', [])))


def unique_ids(entries):
    ids = [string(e.get('id')) for e in entries]
    require(all(i.strip() for i in ids) and len(set(ids)) == len(ids))


def summaries(ws, summary):
    entries = records(obj(ws.load('discussion')), 'entries')
    return [e for e in entries if all(e.get(k) == v for k, v in summary.items())]


def public_blocks(paper):
    return [b for b in records(paper, 'blocks') if b.get('type') != 'note']


def status(ws, paper, summary, *, job=None):
    return dict(metadata(ws, paper, detail=True), **translation_info(paper), **job_info(ws, job),
                block_count=len(public_blocks(paper)), reference_count=len(records(paper, 'references')),
                summary_present=bool(summaries(ws, summary)))


def fields(row, keys):
    result = {}
    for key in keys:
        if key not in row:
            continue
        value = row[key]
        if value is not None:
            if key in ('page', 'level'):
                number(value)
            elif key in ('appendix', 'cont'):
                require(isinstance(value, bool))
            elif key not in ('tag', 'num', 'id') or type(value) is not int:
                string(value)
        result[key] = value
    return result


def project(row, part):
    if part == 'references':
        return fields(row, ('id', 'text', 'page'))
    if part == 'summary':
        return {'body': string(row.get('body')), 'anchor': fields(row, ('anchor',)).get('anchor')}
    result = fields(row, ('id', 'page', 'type', 'en', 'zh', 'caption_en', 'caption_zh', 'image_en',
                          'image_zh', 'role', 'level', 'appendix', 'cont', 'tex', 'tag', 'num'))
    if row.get('type') == 'figure' or 'src' in row:
        result['has_src'] = bool(row.get('src'))
    if 'items' in row:
        result['items'] = [fields(item, ('en', 'zh')) for item in records(row, 'items')]
    for key in ('head', 'rows'):
        if key in row:
            result[key] = [[string(cell) for cell in array(line)] for line in array(row[key])]
    return result


def paginate(rows, args):
    part, start, char = args.part, args.offset, args.char_offset
    if char is not None and start >= len(rows):
        raise IndexError()
    items = []
    remaining = BUDGET
    for item in rows[start:start + args.limit]:
        encoded = json.dumps(item, ensure_ascii=False, separators=(',', ':'))
        if char is not None or (not items and len(encoded) > BUDGET):
            char = char or 0
            if char >= len(encoded):
                raise IndexError()
            end = char + BUDGET
            more = end < len(encoded)
            return dict(part=part, offset=start, fragment=encoded[char:end], next_char_offset=end if more else None,
                        next_offset=start + 1 if not more and start + 1 < len(rows) else None)
        if len(encoded) > remaining:
            break
        items.append(item)
        remaining -= len(encoded)
    end = start + len(items)
    return dict(part=part, items=items, next_offset=end if end < len(rows) else None)
