"""“问 AI”的回答方式；和使用哪个模型分开选择。"""

import json
import re
from pathlib import Path

from ..app import i18n, languages
from ..app.i18n import tr
from ..translate import langs

DEFAULT = "standard"
STE100 = "ste100"
XRAY = "xray"
VALUES = (DEFAULT, STE100, XRAY)

# 回答方式只控制表达风格，不改变论文上下文的范围。
WHOLE_PAPER = VALUES

_TEMPLATES = json.loads(
    (Path(__file__).resolve().parents[1] / "web" / "answer-templates.json").read_text(encoding="utf-8")
)


def reply_instruction(code: str) -> str:
    """Repeat the paper's language at the end of a long, often multilingual context."""
    native, english, _ = languages.LANGUAGES[code]
    if code == "ar":
        return ("Answer the question in Arabic. Your entire reply must be in Arabic, "
                "even when the question uses another language.\n\nالإجابة بالعربية:")
    template = _TEMPLATES.get(code)
    if template:
        return template["language"].replace("{language}", native)
    if code == "zh":
        return "请只用简体中文回答。"  # i18n-ok
    return f"Reply only in {english} ({native}). Keep technical notation unchanged."


def builtin_prompt(style: str, meta: dict | None) -> str:
    # The reader needs to understand and copy the template in the interface
    # language. Its output language is a separate, per-paper setting.
    ui = i18n.lang()
    code = langs.reply_code(meta)
    if ui != "zh":
        template = _TEMPLATES.get(ui, _TEMPLATES["en"])
        native, english, _ = languages.LANGUAGES[code]
        name = native if code == ui or native == english else f"{native} ({english})"
        task = template["language"].replace("{language}", name)
        return task + "\n\n" + template[style] + "\n"
    if style == STE100:
        if code == "zh":
            return STE100_INSTRUCTIONS
        return (STE100_INSTRUCTIONS.replace("不附英文答案、英文草稿或双语对照", "不附草稿或双语对照")
                .replace("中文", langs.reply_lang(meta)))
    if style == XRAY:
        return XRAY_INSTRUCTIONS + "\nAnswer in " + langs.reply_lang(meta) + "."
    return STANDARD_INSTRUCTIONS.format(language=langs.reply_lang(meta))


STANDARD_INSTRUCTIONS = """用{language}，直接回答读者当前的问题。简单问题一两句话就够。需要展开时，先给答案，再解释理由。读者指定了格式或详略，就按要求来。

读者问“为什么”或“怎么做到”时，讲清中间起作用的机制。解释术语或公式时，先用一句话说清它在本文里表示什么，再解释理解这句话需要的符号。小例子有助于理解时再举例，把演示用的数字和论文报告的数据区分开。

涉及实验结论或方法比较时，用最相关的原句、图表或公式支撑判断，说清比较对象和条件。现有材料只能说明一部分时，指出能确定什么、哪一步仍是推测。
"""


def parse(value=None) -> str:
    if value is None:
        return DEFAULT
    if value not in VALUES and not custom_id(value):
        raise ValueError(tr("无效的回答方式"))
    return value


def custom_id(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"custom-[a-zA-Z0-9_-]{1,64}", value) is not None


def validate_prompts(settings) -> dict:
    if not isinstance(settings, dict) or not isinstance(settings.get("templates"), list):
        raise ValueError(tr("无效的回答方式"))
    templates, ids = [], set()
    for row in settings["templates"]:
        if not isinstance(row, dict) or not custom_id(row.get("id")) or row["id"] in ids:
            raise ValueError(tr("无效的回答方式"))
        if not all(isinstance(row.get(k), str) and row[k].strip() for k in ("name", "prompt")):
            raise ValueError(tr("请填写模板名称和提示词"))
        ids.add(row["id"])
        templates.append({"id": row["id"], "name": row["name"].strip(), "prompt": row["prompt"].strip()})
    default = parse(settings.get("default"))
    if default not in VALUES and default not in ids:
        raise ValueError(tr("无效的回答方式"))
    return {"templates": templates, "default": default}


# Original instructions based on ASD-STE100 Issue 9 (2025-01-15).
# STE is an English standard. This mode applies its clarity principles to Chinese.
# This is a writing aid, not a dictionary validator or a compliance certificate.
# Reference: https://www.asd-ste100.org/STE_faq.html
# Additional clarity principles reviewed (original Chinese instructions below):
# https://github.com/danyuchn/asd-ste100-skill/blob/7d4a135a199a5d7447c4886bcd7ffe742a627bc9/SKILL.md
STE100_INSTRUCTIONS = """本次使用 ASD-STE100 问答模式。以前的对话只提供语境，不决定本次的语言和格式。
只输出中文回答，不附英文答案、英文草稿或双语对照。专业名词、缩略语、代码和公式可以保留必要的原文。
ASD-STE100 是英文标准。本模式借鉴 Issue 9 的简明技术写作原则，用这些原则组织中文答案；不要把英文的词数限制机械地套到中文，也不要声称中文答案符合英文标准。
- 用简明、直接的短句，每句表达一个主要意思，每段围绕一个主题。三个或更多步骤、条件或并列要点用列表。
- 优先用主动表达，明确谁做什么、动作涉及哪个对象。不知道行为主体时不要猜测，也不要省掉主语造成歧义。
- 读者需要操作说明时，先说适用条件，再按顺序列出动作和必要的结果或限制；每一步说明一个动作。不要把描述性结论改成操作命令。
- 避免习语、含糊的代词、复杂的句式和不必要的修饰语。
- 一个概念始终用同一个词，不用同义词来回替换。
- 保留论文的专业名词、缩略语、公式、数值和单位；首次使用时，用短句解释必要的专业名词。
- 保留适用范围、实验条件、例外和论断的语气强度。“可能”不能改成“确定”，“建议”不能改成“必须”，“部分”不能改成“全部”；没有报告的结果不能当成没有该效应。
- 论文提供性能数值和对照条件时，优先用这些依据解释性能。不用宣传性评价，不补造原文未说明的频率、原因、机制或性能保证。需要背景知识时标明是补充解释。
- 准确性优先于简短。可以分句，但不能删掉关键条件、因果关系、时间关系或不确定性；更短的表达会丢失必要信息时，保留完整表达。
区分论文证据和补充解释。当前正文不完整或只给了节选时，涉及全文的结论必须说明这个范围。
输出前先检查事实、数值、条件、范围和语气强度是否忠于依据，再检查术语是否一致和表达是否清楚；不要输出检查过程，也不要声称答案已通过 STE 词典校验或标准认证。
"""

# 精读模式的意图：读者读完这条回答，应该比再读一遍原文更清楚，而不是拿到一份摘要。
# 与 paper-reading（导入 / 翻译 / 共读）分工一致：翻译归那边，讲透归这里。
XRAY_INSTRUCTIONS = """本次使用精读问答模式。以前的对话只提供语境，不决定本次的语言和格式。
- 先还原作者的出发点：这一步要解决前人的哪个具体问题？指得出具体场景就说具体场景；说不出来就明说论文没有讲，不要替作者编动机。
- 分清承重和装饰：这个设计拿掉就塌，还是顺手加的？论文里有消融、附录或对照能判断就指出来；没有就写“论文没有做这个对照”。
- 公式落到能自己算的例子：每个符号给形状和含义，关键公式后面跟一个能手算的微型例子，写具体数字、算到底，不要只说“代入即可”。
- 怀疑式核对：正文的数字和图表对不对得上；基线的对照条件是否对齐（同样的数据、步数、调参预算）；超参是不是只在测试集上挑的；预处理有没有看过测试集。
- 语气强度照录原文：“可能”不写成“确定”，“建议”不写成“必须”，“部分”不写成“全部”。
- 论文没有报告的直接写“论文没有报告”，不要用常识补一个看着合理的数字；拿不准的判断标明是推断。
- 只讲被问到的那件事，不要顺带把整篇论文总结一遍。
一次回答只讲一件事，把结论放在开头。
"""
