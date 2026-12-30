"""Recognize explicit requests for annotations, independent of paper language.

A generic use of 'highlight' or a color in an article is not permission to
attach the reader's notes. Match the actual UI suggestions first. Free-form
requests use a smaller set of ownership phrases, with whole-word matches
where the script has word separators.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from ..app import i18n, languages

# Keep reader.json color IDs stable: the red pen is historically called pink.
COLOR_NAMES = {"yellow": "黄", "green": "绿", "blue": "蓝", "pink": "红"}  # i18n-ok
SINGLE = "我标{color}的那些地方，彼此有什么联系？"  # i18n-ok
ALL = "把我划过线的内容串成一条主线讲讲"  # i18n-ok
_VOWELS = re.compile("[\u0610-\u061a\u0640\u064b-\u065f\u0670\u06d6-\u06ed\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7]")
_ARABIC = str.maketrans("أإآٱى", "ااااي")
# A color alone never triggers a request. Include inflections of common
# color words that differ from the stand-alone label in the language menu.
_FORMS = {
    "红": "red|pink|أحمر|حمراء|الاحمر|الحمراء|قرمز|rojo|roja|rojos|rojas|rouge|rouges|roten|rot|rossi|rosso|rosse|vermelho|vermelhos|красным|красные|червоним|赤|빨간색|אדום|באדום|بالأحمر",  # i18n-ok
    "黄": "yellow|أصفر|صفراء|الأصفر|الصفراء|زرد|amarillo|amarilla|amarillos|amarillas|jaune|jaunes|gelben|gelb|giallo|gialli|amarelo|amarelos|жёлтым|желтым|жёлтые|жовтим|黄|黄色|노란색|צהוב|בצהוב|بالأصفر",  # i18n-ok
    "绿": "green|أخضر|خضراء|الأخضر|الخضراء|سبز|verde|verdi|verdes|vert|verts|grünen|grün|зелёным|зеленым|зелёные|зеленим|緑|초록색|ירוק|בירוק|بالأخضر",  # i18n-ok
    "蓝": "blue|أزرق|زرقاء|الأزرق|الزرقاء|آبی|azul|azules|azuis|bleu|bleus|blauen|blau|blu|синим|синие|синім|青|파란색|כחול|בכחול|بالأزرق",  # i18n-ok
}
_OWN = {
    "en": "my highlights|my highlighted passages|i highlighted|i've highlighted|i marked|i underlined|my annotations|my notes|my questions",
    "ar": "ملاحظاتي|تعليقاتي|تظليلاتي|تحديداتي|علاماتي|ميزتها|ظللته|ظللتها|ظللت|حددتها|حددته|لونتها|لونته|وضعت علامة|قمت بتظليلها",
    "fa": "یادداشت‌های من|یادداشت های من|یادداشت‌هایم|برجسته کردم|علامت زدم",
    "he": "ההערות שלי|ההדגשות שלי|שהדגשתי|שסימנתי|הערותיי",
    "es": "mis notas|mis anotaciones|mis subrayados|que subrayé|que resalté|que marqué",
    "fr": "mes notes|mes annotations|mes surlignages|j'ai surligné|j'ai surlignés|j'ai souligné",
    "de": "meine notizen|meine markierungen|ich markiert habe|ich hervorgehoben habe",
    "it": "i miei appunti|le mie note|le mie evidenziazioni|ho evidenziato|ho sottolineato",
    "pt": "minhas notas|minhas anotações|meus destaques|que destaquei|que marquei",
    "ru": "мои заметки|мои пометки|мои выделения|я выделил|я выделила|я отметил|я отметила",
    "uk": "мої нотатки|мої позначки|я виділив|я виділила",
    "tr": "notlarım|notlarımı|vurguladığım|işaretlediğim|altını çizdiğim",
    "ja": "私のメモ|自分のメモ|私のノート|ハイライトした|線を引いた|私のハイライト",
    "ko": "내 메모|내 노트|내가 강조한|내가 표시한|내 하이라이트",
    "vi": "ghi chú của tôi|tôi đã tô|tôi đã đánh dấu|tôi đã gạch chân",
    "th": "บันทึกของฉัน|ไฮไลต์ของฉัน|ที่ฉันไฮไลต์|ที่ฉันขีดเส้นใต้",
    "id": "catatan saya|sorotan saya|saya sorot|saya tandai",
    "ms": "nota saya|sorotan saya|saya tandakan",
    "hi": "मेरे नोट्स|मेरी टिप्पणियाँ|मैंने हाइलाइट|मेरे हाइलाइट",
    "bn": "আমার নোট|আমার হাইলাইট|আমি হাইলাইট করেছি",
    "ur": "میرے نوٹس|میرے نشانات|میں نے نمایاں",
    "pl": "moje notatki|moje zaznaczenia|zaznaczyłem|zaznaczyłam",
    "nl": "mijn notities|mijn markeringen|ik heb gemarkeerd",
    "sv": "mina anteckningar|mina markeringar|jag markerade",
    "da": "mine noter|mine markeringer|jeg fremhævede",
    "nb": "notatene mine|mine notater|mine markeringer|jeg uthevet",
    "fi": "muistiinpanoni|korostukseni|omat muistiinpanoni|jotka korostin",
    "ro": "notițele mele|evidențierile mele|am evidențiat",
    "cs": "moje poznámky|mé poznámky|moje zvýraznění|jsem zvýraznil|jsem zvýraznila",
    "el": "οι σημειώσεις μου|τις σημειώσεις μου|οι επισημάνσεις μου|που επισήμανα",
    "hu": "a jegyzeteim|jegyzeteimet|kiemeléseim|kiemeltem",
    "ca": "les meves notes|els meus subratllats|que he ressaltat",
    "hr": "moje bilješke|moje oznake|koje sam označio|koje sam označila",
    "sk": "moje poznámky|moje zvýraznenia|som zvýraznil|som zvýraznila",
    "bg": "моите бележки|бележките ми|които маркирах",
    "lt": "mano užrašai|mano pastabos|mano paryškinimai|kuriuos pažymėjau",
    "lv": "manas piezīmes|manus izcēlumus|mani izcēlumi|es iezīmēju",
    "et": "minu märkmed|mu märkmed|minu esiletõstud|mu esiletõstud",
    "sl": "moji zapiski|moji poudarki|sem označil|sem označila",
    "sw": "madokezo yangu|maelezo yangu niliyoandika|niliyoangazia|nilizoangazia",
    "fil": "mga tala ko|mga tala ko sa artikulo|mga highlight ko|minarkahan ko|na-highlight ko",
    "ta": "என் குறிப்புகள்|எனது குறிப்புகள்|நான் குறித்த|என் சிறப்பித்தல்கள்|நான் சிறப்பித்த|நிறத்தில் சிறப்பித்த",
    "te": "నా గమనికలు|నా నోట్స్|నేను గుర్తించిన|నా హైలైట్‌లు|నేను హైలైట్ చేసిన|నా {color} హైలైట్‌లు|నేను {color} రంగులో హైలైట్ చేసిన",
    "mr": "माझ्या नोंदी|माझ्या टिपा|मी अधोरेखित केलेले|मी ठळक केलेले|माझ्या {color} नोंदी|मी {color} रंगाने ठळक",
    "gu": "મારી નોંધો|મેં હાઇલાઇટ|મારી હાઇલાઇટ|મારા હાઇલાઇટ|મારી {color} નોંધો|મારા {color} હાઇલાઇટ|મેં {color} રંગથી હાઇલાઇટ",
    "pa": "ਮੇਰੇ ਨੋਟਸ|ਮੇਰੇ ਨੋਟ|ਮੇਰੀਆਂ ਟਿੱਪਣੀਆਂ|ਮੈਂ ਹਾਈਲਾਈਟ|ਮੇਰੀਆਂ ਹਾਈਲਾਈਟਾਂ|ਮੇਰੇ {color} ਨੋਟ|ਮੇਰੇ {color} ਹਾਈਲਾਈਟ|ਮੈਂ {color} ਰੰਗ ਨਾਲ ਹਾਈਲਾਈਟ",
    "ml": "എന്റെ കുറിപ്പുകൾ|ഞാൻ അടയാളപ്പെടുത്തിയ|എന്റെ ഹൈലൈറ്റുകൾ|ഞാൻ ഹൈലൈറ്റ് ചെയ്ത|എന്റെ {color} കുറിപ്പുകൾ|എന്റെ {color} ഹൈലൈറ്റുകൾ|ഞാൻ {color} നിറത്തിൽ ഹൈലൈറ്റ്",
    "ne": "मेरा टिपोटहरू|मेरा टिपोट|मेरा नोटहरू|मैले हाइलाइट|मेरा हाइलाइटहरू|मेरा {color} टिपोट|मेरा {color} हाइलाइटहरू|मैले {color} रङले हाइलाइट",
}
# Inflected adjectives used with a plural noun or an instrumental postposition.
_ADJECTIVES = {
    "mr": ("लाल", "पिवळ्या", "हिरव्या", "निळ्या"),
    "gu": ("લાલ", "પીળી", "લીલી", "વાદળી"),
    "pa": ("ਲਾਲ", "ਪੀਲੇ", "ਹਰੇ", "ਨੀਲੇ"),
    "ml": ("ചുവന്ന", "മഞ്ഞ", "പച്ച", "നീല"),
    "ne": ("राता", "पहेँला", "हरिया", "नीला"),
}
_HAN = re.compile(r"标[红黄绿蓝记了过的出注]|標[紅黃綠藍記了過的出註]|划线|劃線|畫線|划过|划的|画线|高亮|螢光筆|笔记|筆記|批注|註記|我的问题|我的問題")  # i18n-ok


def _norm(text):
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    text = _VOWELS.sub("", text).translate(_ARABIC)
    return " ".join(text.split()).strip(" .!?,:;؟。，！？；、")  # i18n-ok


def _includes(text, phrase):
    if not phrase or phrase not in text:
        return False
    if re.search(r"[\u3040-\u30ff\u3400-\u9fff\u0e00-\u0e7f]", phrase):
        return True
    if re.search(r"[\u0621-\u064a]", phrase):
        return re.search(r"(?<!\w)و?" + re.escape(phrase) + r"(?!\w)", text) is not None
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text) is not None


@lru_cache(maxsize=64)
def _terms(code):
    d = i18n.ui_dict(code)
    template = d.get(SINGLE, SINGLE)
    singles = {_norm(template.format(color=d.get(c, c))): c for c in COLOR_NAMES.values()}
    colors = {c: {_norm(d.get(c, c)), *map(_norm, forms.split("|"))} for c, forms in _FORMS.items()}
    local_colors = {_norm(d.get(c, c)) for c in COLOR_NAMES.values()}
    for pen, adjective in zip(("pink", "yellow", "green", "blue"), _ADJECTIVES.get(code, ())):
        value = _norm(adjective)
        colors[COLOR_NAMES[pen]].add(value)
        local_colors.add(value)
    own = tuple(_norm(phrase.format(color=color)) for phrase in _OWN.get(code, "").split("|")
                for color in (local_colors if "{color}" in phrase else ("",)))
    return singles, _norm(d.get(ALL, ALL)), colors, own


def wants_marks(text: str, target: str = "") -> tuple[bool, set[str] | None]:
    """Use exact localized suggestions, then explicit reader-owned phrases."""
    q = _norm(text or "")
    if not q:
        return False, None
    codes = dict.fromkeys((i18n.lang(), languages.resolve(target, languages.UI), "en", "ar"))
    matches = set()
    owned = False
    for code in filter(None, codes):
        singles, all_marks, colors, phrases = _terms(code)
        if q in singles:
            return True, {singles[q]}
        if q == all_marks:
            return True, None
        if any(_includes(q, phrase) for phrase in phrases):
            owned = True
        for color, forms in colors.items():
            if any(_includes(q, form) for form in forms):
                matches.add(color)
    if _HAN.search(q):
        owned = True
        simplified = q.translate(str.maketrans("紅黃綠藍", "红黄绿蓝"))  # i18n-ok
        for color in COLOR_NAMES.values():
            if re.search(color + "[色的]|[标標]" + color, simplified):  # i18n-ok
                matches.add(color)
    if matches and re.search(r"\b(?:red|pink|yellow|green|blue)\s+(?:highlights?|highlighted passages|annotations?)\b|تظليلاتي|المظللة|الملونة", q):
        owned = True
    return (True, matches or None) if owned else (False, None)
