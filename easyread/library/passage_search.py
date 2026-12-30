"""Incremental, in-memory full-text index of passages in the active library."""
import math
import re
import threading
import unicodedata
from collections import Counter
from dataclasses import dataclass

from ..translate.prompts import _block_text
from .store import DataReadError, file_version

# Unicode 17.0, table 12-42. Match the reader without removing unrelated joiners.
_CHILLU = dict(zip("ണനരലള", "ൺൻർൽൾ"))

_SKIP = re.compile(r"[\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7\u0610-\u061a\u0640\u064b-\u0652\u0670\u06d6-\u06dc\u06df-\u06e4\u06e7\u06e8\u06ea-\u06ed\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_CONTINUOUS = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\U00020000-\U000323af]")
_STOP = set("a an and are as at be by do for from how in is it of on or that the this to what which with".split())


def terms(text):
    # Grapheme bases and their combining marks stay together, including
    # Indic vowel signs. Tokenization never changes returned passages.
    raw = unicodedata.normalize("NFKC", text).casefold().replace("i\u0307", "i")
    word, continuous = [], False
    normalized = _SKIP.sub("", raw).replace("ه\u0654", "ه").replace("ۀ", "ه")
    normalized = re.sub(r"[ണനരലള]\u0d4d\u200d", lambda m: _CHILLU[m[0][0]], normalized)
    normalized = normalized.replace("ന\u0d4dറ", "ൻ\u0d4dറ")
    normalized = re.sub("[‘’ʻʼ]", "'", normalized)
    for c in normalized + " ":
        if c.isdecimal():
            c = str(unicodedata.decimal(c))
        if word and unicodedata.category(c).startswith("M"):
            word[-1] += c
            continue
        adjacent = bool(_CONTINUOUS.fullmatch(c))
        if word and (not c.isalnum() or continuous != adjacent):
            if continuous:
                yield from ("".join(word[i:i + 2]) for i in range(max(1, len(word) - 1)))
            elif (token := "".join(word)) not in _STOP:
                yield token
            word = []
        if c.isalnum():
            word.append(c)
            continuous = adjacent


@dataclass
class Passage:
    paper: str
    title: str
    anchor: str
    text: str
    words: Counter

    def source(self):
        return dict(paper=self.paper, title=self.title, anchor=self.anchor, text=self.text)


def passages(ws):
    paper = ws.load("paper") or {}
    meta = paper.get("meta") or {}
    title = meta.get("display_title") or meta.get("title_zh") or meta.get("title_en") or ws.id
    edits = (ws.load("reader") or {}).get("edits") or {}
    for block in paper.get("blocks") or []:
        anchor = block.get("id")
        if not anchor or block.get("type") in {"heading", "reference"}:
            continue
        source = block.get("en") or block.get("caption_en") or ""
        if block.get("type") == "list":
            source = "\n".join(it.get("en", "") for it in block.get("items", []))
        translated = edits.get(anchor, {}).get("zh", _block_text(block))
        for text in dict.fromkeys([source, translated]):
            for start in range(0, len(text or ""), 900):
                excerpt = text[start:start + 900].strip()
                if excerpt:
                    yield Passage(ws.id, title, anchor, excerpt, Counter(terms(excerpt)))


class PassageIndex:
    def __init__(self):
        self._papers = {}
        self._lock = threading.Lock()

    def snapshot(self, library, allowed=None):
        with self._lock:
            workspaces = library.all()
            ids = {ws.id for ws in workspaces}
            self._papers = {key: value for key, value in self._papers.items() if key in ids}
            live = {}
            for ws in workspaces:
                if allowed is not None and ws.id not in allowed:
                    continue
                version = (file_version(ws.paper_path), file_version(ws.reader_path))
                old = self._papers.get(ws.id)
                if old and old[0] == version:
                    live[ws.id] = old
                    continue
                try:
                    live[ws.id] = (version, list(passages(ws)))
                except (DataReadError, FileNotFoundError):
                    continue
            self._papers.update(live)
            return ([row for _, rows in live.values() for row in rows],
                    sum(not rows for _, rows in live.values()))


def rank(rows, query, limit=8):
    keys = set(terms(query))
    freq = Counter(key for row in rows for key in keys.intersection(row.words))
    weights = {key: math.log1p((len(rows) - count + .5) / (count + .5)) for key, count in freq.items()}
    scored = []
    for row in rows:
        score = sum(weights[key] * row.words[key] / (1 + row.words[key])
                    for key in keys.intersection(row.words))
        if score:
            scored.append((score, row))
    best = sorted(scored, key=lambda pair: -pair[0])
    # Give distinct papers a place, then fill the remaining budget with supporting passages.
    chosen, papers, anchors = [], set(), set()
    for distinct in (True, False):
        for _, row in best:
            anchor = (row.paper, row.anchor)
            if anchor in anchors or (distinct and row.paper in papers):
                continue
            chosen.append(row.source())
            anchors.add(anchor)
            papers.add(row.paper)
            if len(chosen) == limit:
                return chosen
    return chosen
