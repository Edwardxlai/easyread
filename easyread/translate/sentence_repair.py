"""Reconcile already saved page openings. Model calls address one sentence at a time."""
from __future__ import annotations

import hashlib
import re
from copy import deepcopy

from ..app.i18n import tr
from ..app.log import log
from ..engines import engines, netcheck
from ..library.block_text import compact_text
from ..library.paperdata import add_discussion
from ..pdf import pdfwork
from . import instructions, langs, page_boundary, page_check, progress, sentences
from .translator_checks import journal


class PendingSentence(str):
    """The page body is saved. A retry should only settle its opening."""


class Uncertain(Exception):
    """Cannot safely identify the source or the corresponding translation."""


def _parts(block):
    """Keep source and translation together; never guess a translated substring."""
    en, zh = block.get("en", ""), block.get("zh", "")
    if not sentences.valid(block):
        # Some engines omit alignment markers. A single explicit stop on each
        # side still separates two simple sentences. Keep ambiguous text intact.
        breaks = sentences.split_en(en)
        stops = sorted(set(sentences.split_en(zh)) |
                       {m.end() for m in re.finditer(r"[。！？]+[”’」』）]*", zh) if zh[m.end():].strip()})
        if len(breaks) == len(stops) == 1 and zh.rstrip(' ”’」』）').endswith((".", "!", "?", "。", "！", "？")):
            a, b = breaks[0], stops[0]
            return [(en[:a], zh[:b]), (en[a:], zh[b:])]
        return [(en, zh)]
    raw = [s.encode("utf-16-le") for s in (en, zh)]
    start = [0, 0]
    parts = []
    for end in block["sents"]:
        parts.append(tuple(s[a*2:b*2].decode("utf-16-le") for s, a, b in zip(raw, start, end)))
        start = end
    return parts


def _write_parts(block, parts):
    block.pop("sents", None)
    for i, field in enumerate(("en", "zh")):
        if field in block or i == 0 or any(p[i] for p in parts):
            block[field] = "".join(p[i] for p in parts).lstrip()
    if len(parts) > 1 and all(en.strip() and zh.strip() for en, zh in parts):
        ends, en, zh = [], "", ""
        for a, b in parts:
            en, zh = (en + a).lstrip(), (zh + b).lstrip()
            ends.append([sentences.u16(en), sentences.u16(zh)])
        block["sents"] = ends


def _id(page, phrase):
    return f"boundary-{page}-" + hashlib.sha256(phrase.encode()).hexdigest()[:12]


def _prose(block):
    return block.get("type") == "para" and block.get("role") in (None, "", "abstract")


def _position(right, finding):
    """Locate the insertion relative to saved PDF blocks, including headings and captions."""
    printed = compact_text(finding.printed)
    start = printed.index(compact_text(finding.phrase))
    after = start + len(compact_text(finding.phrase))
    before_next = None
    for index, block in enumerate(right):
        text = compact_text(page_boundary._comparison_text(block))
        if not text:
            continue
        # A stored block may itself continue onto the next page.
        anchor = text[:64]
        if printed.count(anchor) != 1:
            continue
        at = printed.index(anchor)
        if at >= after:
            return index
        if at + len(text) <= start and printed.startswith(text, at):
            before_next = index + 1
        else:
            raise Uncertain()
    if before_next is None:
        raise Uncertain()
    return before_next


def _repair(ws, paper, pair, f, cfg, cancel, meter, quota):
    left = [b for b in pair if b["page"] < f.page]
    right = pair[len(left):]
    last = next((b for b in reversed(left) if not b.get("role") or _prose(b)), {})
    original_only = paper["translation"].get("en_pages", [])
    owner = f.page if f.independent else f.page - 1
    phrase = f.phrase
    key = compact_text(phrase)

    def translated(source, context=""):
        if owner in original_only:
            return ""
        if quota:
            raise engines.EngineError(quota)
        target = langs.prompt_name(langs.of_paper(paper.get("meta"), cfg))
        prompt = (f"把这一句译成{target}。保留原文中的数学和引用。只输出 JSON 对象，zh 字段为译文。\n"
                  + context + f"待译原文：\n{source}")
        data = engines.parse_json(engines.run(cfg, instructions.apply(prompt, cfg), ws.root, None, cancel, meter))
        zh = data.get("zh") if isinstance(data, dict) else None
        if not isinstance(zh, str) or not zh.strip():
            raise engines.EngineError(tr("单句补译未返回译文"))
        return zh.strip()

    if f.copies:
        if (f.page in original_only) != (f.page - 1 in original_only):
            raise Uncertain()  # Preserve the only translated copy in a mixed read/translate selection.
        # Remove only an exact, aligned extra copy. A continuation belongs on the left.
        correct, other = (right, left) if f.independent else (left, right)
        kept = any(key in compact_text(page_boundary._comparison_text(b)) for b in correct)
        candidates = other if any(key in compact_text(page_boundary._comparison_text(b)) for b in other) else correct
        owner_text = [part[0].strip() for b in correct if _prose(b) for part in _parts(b)]
        occurrences = [(b, i, part) for b in candidates if _prose(b)
                       for i, part in enumerate(_parts(b)) if part[0].strip() == phrase or
                       (b in other and part[0].rstrip().endswith(phrase) and part[0].strip() in owner_text)]
        if not occurrences:
            raise Uncertain()
        b, i, part = occurrences[-1]
        parts = _parts(b)
        if not kept and f.independent:
            slot = _position(right, f)
            if len(parts) == 1:
                pair.remove(b)
                b["page"] = f.page
                pair.insert(len(left) - 1 + slot, b)
                return
            bid = _id(f.page, phrase)
            if any(item.get("id") == bid for item in paper["blocks"]):
                raise Uncertain()
            moved = {"type": "para", "id": bid, "page": f.page, "en": part[0].strip()}
            if part[1].strip():
                moved["zh"] = part[1].strip()
            pair.insert(len(left) + slot, moved)
        elif not kept:
            # Right worker returned just the tail. Complete the left sentence and remove
            # the redundant right fragment in the same paper.json transaction.
            _complete(last, f, translated, existing_tail=part[1].strip() or None)
        parts.pop(i)
        if parts:
            _write_parts(b, parts)
        else:
            pair.remove(b)
        return

    # A mismatch in normalized spellings or PDF reading order is not proof of a gap.
    words = phrase.split()
    stored = " ".join(compact_text(page_boundary._comparison_text(b)) for b in pair)
    window = max(4, len(words) // 2)
    if len(words) >= 5 and any(compact_text(" ".join(words[i:i + window])) in stored
                               for i in range(len(words) - window + 1)):
        raise Uncertain()
    if not f.independent:
        _complete(last, f, translated)
        return
    slot = _position(right, f)
    bid = _id(f.page, phrase)
    if any(b.get("id") == bid for b in paper["blocks"]):
        raise Uncertain()
    block = {"id": bid, "page": f.page, "type": "para", "en": phrase}
    if zh := translated(phrase):
        block["zh"] = zh
    pair.insert(len(left) + slot, block)


def _complete(last, f, translate, existing_tail=None):
    if not _prose(last) or not f.phrase[:1].islower():
        raise Uncertain()
    parts = _parts(last)
    en, zh = parts[-1]
    if not compact_text(en).endswith(compact_text(f.left_source)[-24:]) or en.rstrip().endswith((".", "!", "?")):
        raise Uncertain()
    join = "" if en.endswith("-") else " "
    # An aligned last sentence can be translated as one grammatical unit. When older
    # text has no alignment, append only the missing translation, preserving the rest.
    cuts = sentences.split_en(en)
    if zh and (existing_tail or cuts):
        addition = existing_tail
        if addition is None:
            context = (f"前半句原文（仅供理解）：{en[cuts[-1]:].strip()}\n已有译文结尾：{zh[-160:]}\n"
                       "只翻译下面缺少的后半句，使它能接在已有译文后面。\n")
            addition = translate(f.phrase, context)
        space = " " if zh[-1:].isascii() and addition[:1].isascii() else ""
        merged_zh = zh + space + addition if addition else zh
    else:
        merged_zh = translate(en.strip() + join + f.phrase)
        if zh and zh[0].isspace():
            merged_zh = zh[:len(zh)-len(zh.lstrip())] + merged_zh
    parts[-1] = (en + join + f.phrase, merged_zh)
    _write_parts(last, parts)


def _protected(ws, ids):
    reader = ws.load("reader")
    return (any(k.partition("#")[0] in ids for k in reader.get("edits", {}))
            or any(n.get("anchor") in ids for n in reader.get("notes", {}).values() if not n.get("deleted"))
            or any(d.get("anchor") in ids for d in ws.load("discussion").get("entries", [])))


def _review(ws, page, phrase, pair):
    anchor = next((b["id"] for b in pair if b["page"] == page), None)
    add_discussion(ws, {"id": _id(page, phrase) + "-check", "anchor": anchor, "kind": "check",
                        "by": "translator", "title": tr("跨页原文待核对"),
                        "body": tr("请对照原文第 {page} 页的开头：{quote}", page=page, quote=phrase)})


def settle(ws, cfg, edges, cancel, meter, quota=""):
    paper = ws.load("paper")
    due = sorted(set(edges).intersection(paper.get("translation", {}).get("boundary_pending", [])))
    tracker = progress.of(meter)
    if tracker is not None:
        tracker.refresh_pages(paper)
    failed, settled = {}, {}
    changed = False
    try:
        for page in due:
            if cancel.is_set():
                raise engines.Cancelled()
            pages = (page - 1, page)
            if tracker is not None:
                tracker.set_phase("checking_boundaries", [p for p in pages if p > 0])
            def adjacent(p):
                return [b for b in p["blocks"] if b.get("page") in pages]
            pair = adjacent(paper)
            try:
                if page_check.displaced_heading(ws, pages, pair, opening=page) in pages:
                    _review(ws, page, tr("分页处的章节标题和后续正文"), pair)
                issues = page_boundary.findings(ws, pages, pair, paper.get("references", []),
                                                only_page=page, paper=paper, ownership=True)
                for f in issues:
                    if cancel.is_set():
                        raise engines.Cancelled()
                    updated = deepcopy(pair)
                    try:
                        _repair(ws, paper, updated, f, cfg, cancel, meter, quota)
                        by_id = {b["id"]: b for b in updated}
                        touched = {b["id"] for b in pair if b != by_id.get(b["id"])}
                        def apply(current):
                            if adjacent(current) != pair:
                                raise engines.EngineError(tr("正文已变更，请重试单句补译"))
                            if _protected(ws, touched):
                                raise Uncertain()
                            blocks = current["blocks"]
                            start = blocks.index(pair[0])
                            if blocks[start:start + len(pair)] != pair:
                                raise Uncertain()
                            blocks[start:start + len(pair)] = updated
                        if cancel.is_set():
                            raise engines.Cancelled()
                        ws.update("paper", apply)
                        changed = True
                        paper = ws.load("paper")
                        pair = adjacent(paper)
                        if page - 1 in settled:
                            settled[page - 1] = [b for b in paper["blocks"] if b.get("page") in (page - 2, page - 1)]
                    except Uncertain:
                        _review(ws, page, f.phrase, pair)
                settled[page] = pair
            except engines.Cancelled:
                raise
            except Exception as exc:
                if cancel.is_set():
                    raise engines.Cancelled() from exc
                failed[page] = PendingSentence(str(exc)[:300])
                journal(ws, tr("第 {page} 页单句补译未完成：{err}", page=page, err=failed[page]))
                if netcheck.cannot_continue(str(exc)):
                    quota = str(exc)
        if settled:
            def finish(current):
                old_pending = set(current["translation"].get("boundary_pending", []))
                pending = set(old_pending)
                for page, pair in settled.items():
                    if [b for b in current["blocks"] if b.get("page") in (page - 1, page)] == pair:
                        pending.discard(page)
                current["translation"]["boundary_pending"] = sorted(pending)
                starts = current["translation"].get("boundary_starts", [])
                current["translation"]["boundary_starts"] = sorted(pending.intersection(starts))
                return len(old_pending) - len(pending)
            cleared = ws.update("paper", finish)
            if cleared > 0:
                progress.record(meter)
    finally:
        if due and tracker is not None:
            tracker.set_phase("finalizing", ())
    if changed:
        try:
            pdfwork.locate(ws.root)
        except Exception:
            log.exception("Sentence repair: could not refresh PDF locations %s", ws.id)
    return failed
