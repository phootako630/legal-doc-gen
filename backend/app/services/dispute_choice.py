# 争议条款选项识别：只看争议条款原文，判断列了诉讼、仲裁几种方式时选的是哪一项（选中 / 明确没选先按诉讼 /
# 写了选择但定位不到 / 判断不了 / 不涉及），给出判管辖用的选中项范围与提示律师核对的说明。
# 不读字段字典：derived_fields 读出 dispute_clause_text 后调用这里，再据此判文书类型、管辖与仲裁机构。
# 律师定的结论见 docs/agents/complaint-rules.md「争议条款列了几种解决方式……」「争议条款列了诉讼、仲裁几种方式而明确没选」
# 两条（确认单（八）第 1 题）；认哪些写法（编号、选择、勾选、空格、套话白名单）在本文件，写法表见 tests/test_dispute_choice.py
# （新案卷核对；#167、#183 评审）。
from __future__ import annotations

import re
from typing import Literal

# 争议条款列了几种解决方式、写明了选哪一种：「任何一方可以按以下方式 1 解决：(1)向工程所在地法院提起诉讼；
# (2)向工程所在地仲裁委员会提请仲裁」。只按选中的那一项判管辖，没选中的不参与——否则列出来的仲裁选项
# 会把整篇改成仲裁申请书（新案卷核对：一件买卖案选的是方式 1 诉讼，系统误写成仲裁申请书）
# 选项编号常是手填在下划线空格里的（「按以下方式__1__解决」，OCR 成「方式_1解决」），下划线一并跳过；
# 编号也有写成「②」「【2】」的，选择也有写在选项列表之后的（「双方选择第(2)种方式」「本合同选定第(2)项」）
_LEAD_VERB = r"(?:按|按照|采用|选择|选用|选定)"
_LEAD_LIST = r"(?:以下|下列|如下)"
_NO_CHARS = "1-9１-９一二三四①②③④"  # 选择编号与选项编号共用
_PICK_NO = rf"[（(【]?([{_NO_CHARS}])[)）】]?"
_OPTION_PICK_RE = re.compile(
    rf"{_LEAD_VERB}{_LEAD_LIST}?第?[_＿]*"
    rf"(?:{_PICK_NO}[_＿]*种?(?:方式|项)"
    rf"|(?:方式|项)[_＿]*{_PICK_NO}[_＿]*)"
)
# 空格：下划线或空括号（去掉空白后「（  ）」成「（）」）
_BLANK = r"(?:[_＿]+|[（(][)）])"
_BLANK_RE = re.compile(_BLANK)
# 列选项的引导语：「按以下方式」「按下列第__种方式」「按以下第（  ）种方式」
_OPTION_LEAD_RE = re.compile(rf"{_LEAD_VERB}{_LEAD_LIST}第?{_BLANK}?种?(?:方式|项)")
# 选项编号：「(1)」「（一）」「①」「1、」「1.」「一、」（「1.5%」「第1.2条」「十一、」不算）
_OPTION_ITEM_RE = re.compile(
    rf"[（(]([{_NO_CHARS}])[)）]|([①②③④])"
    r"|(?<![\d.．０-９零〇一二三四五六七八九十])([1-9１-９一二三四])[、.．](?![\d０-９])"
)
_CN_DIGIT = {
    "一": "1", "二": "2", "三": "3", "四": "4", "①": "1", "②": "2", "③": "3", "④": "4",
    **{chr(0xFF10 + i): str(i) for i in range(1, 10)},
}
# 勾选框：☑ ✓ ✔ √ ■ 表示选中，按打勾的那项定位；☒ 有的合同表示选中、有的表示划掉，不据此定位，
# 只算「写了选择」（按原规则判断、提示律师核对）
_CHECKED = "☑✓✔√■"
_CHECKED_RE = re.compile(f"[{_CHECKED}]")
_CHOICE_TRACE_RE = re.compile(f"[{_CHECKED}☒]|选定")
# 引导语与第一项之间只有空格 / 「之一」/「解决」/ 括号里的说明（「方式____解决（签约时由甲方选择）：」）；
# 先按诉讼还须看到空格或「之一」（见 classify_choice）
_UNPICKED_GAP_RE = re.compile(rf"{_BLANK}?(?:之一)?(?:解决|处理)?(?:[（(][^（()）]*[)）])?[：:，,]?")
# 纯空格的空格：PDF 里画线留的空，抽出来只剩一串空格（「按以下方式    解决」「按以下第　　种方式」）。去掉空白前在原文里、
# 只在引导语那一段找，至少两个空格（单个全角空格是排版）
_SPACE_BLANK_RE = re.compile(
    rf"{_LEAD_VERB}\s*{_LEAD_LIST}\s*"
    r"(?:第[ \t\u3000]{2,}种\s*(?:方式|项)|(?:方式|项)[ \t\u3000]{2,}(?:解决|处理))"
)
# 最后一项之后只允许的套话（白名单，#183 第六轮评审）：「在争议审理期间，合同其他部分仍应继续履行」。
# 其他任何文字（「双方选择后者」「按前一种」「方式乙」「仲裁裁决是终局的」……）都可能是选择，不先按诉讼
_NO_CHOICE_CHARS = r"[^0-9０-９A-Za-z①②③④（(【选第前后甲乙丙丁仲诉法种项款]"
_NEUTRAL_TAIL_RE = re.compile(rf"[，,]?{_NO_CHOICE_CHARS}*继续履行{_NO_CHOICE_CHARS}*")
# 不分项写「可向……法院起诉，也可向……仲裁委员会申请仲裁」
_EITHER_COURT_RE = re.compile(r"(?:可|可以|或者?)(?:向|在|由)[^。；;]{0,25}法院[^。；;]{0,4}(?:起诉|诉讼)")

DisputeChoice = Literal["picked", "default", "unlocated", "undetermined", "none"]
DEFAULT_LITIGATION_NOTE = (
    "合同争议条款列了诉讼和仲裁两种方式、但没写选哪一种，按律师规则（确认单（八）第 1 题）先按诉讼，"
    "请办案律师查看原件核对"
)
PICK_UNLOCATED_NOTE = (
    "合同争议条款写了选哪一种方式，但系统未能定位选中的那一项，按条款全文判断，请办案律师查看原件核对"
)
CHOICE_UNDETERMINED_NOTE = (
    "合同争议条款同时写了诉讼和仲裁，系统无法判断是否已选、选的哪一种，按条款全文判断，请办案律师查看原件核对"
    "（若合同确未选择，按律师规则（确认单（八）第 1 题）应先按诉讼）"
)
CHOICE_NOTES: dict[DisputeChoice, str] = {
    "default": DEFAULT_LITIGATION_NOTE,
    "unlocated": PICK_UNLOCATED_NOTE,
    "undetermined": CHOICE_UNDETERMINED_NOTE,
}


def _pick_number(m: re.Match) -> int:
    digit = next(g for g in m.groups() if g)
    return int(_CN_DIGIT.get(digit, digit))


def _option_spans(dispute: str) -> tuple[int, tuple[int, int], int] | None:
    """
    争议条款写明选第 N 种方式（列表前、列表后，或在选项前打勾）时，返回 (第一项起点, 选中项的 [起, 止), 最后一项止)；
    没写选哪项、选项编号对不上返回 None（不猜）。
    """
    m = _OPTION_PICK_RE.search(dispute)
    if m:
        # 选择写在列表之后（「……(2)提请仲裁。双方选择第(2)种方式」）：从列表的引导语开始找选项
        lead = _OPTION_LEAD_RE.search(dispute, 0, m.start())
        items = _option_items(dispute, m.end()) or (_option_items(dispute, lead.end()) if lead else None)
        pick = _pick_number(m)
        if items is None or pick > len(items[0]):
            return None
    else:
        lead = _OPTION_LEAD_RE.search(dispute)
        items = _option_items(dispute, lead.end()) if lead else None
        if items is None:
            return None
        checked = [i for i, a in enumerate(items[0]) if _CHECKED_RE.search(dispute[a : a + 6])]
        if len(checked) != 1:
            return None
        pick = checked[0] + 1
    starts, ends, last_end = items
    return starts[0], (starts[pick - 1], ends[pick - 1]), last_end


def _option_items(dispute: str, after: int) -> tuple[list[int], list[int], int] | None:
    """选项编号（见 _OPTION_ITEM_RE）的起止位置（须从 1 起连续编号、至少两项）与最后一项的止点；不成立返回 None。"""
    starts: list[int] = []
    for it in _OPTION_ITEM_RE.finditer(dispute, after):
        if _pick_number(it) != len(starts) + 1:
            break
        starts.append(it.start())
    if len(starts) < 2:
        return None
    last_end = dispute.find("。", starts[-1])
    last_end = len(dispute) if last_end < 0 else last_end
    return starts, starts[1:] + [last_end], last_end


def _mentions_litigation(text: str) -> bool:
    return "诉讼" in text or "法院" in text


def _is_litigation_option(option: str) -> bool:
    return _mentions_litigation(option) and "仲裁" not in option


def compact(text: str) -> str:
    """去掉条款里的全部空白；classify_choice 返回的选中项下标都以它的结果为准（调用方截取选中项须先经它）。"""
    return re.sub(r"\s+", "", text)


def classify_choice(original: str) -> tuple[DisputeChoice, tuple[int, int] | None]:
    """
    争议条款的选项情况，返回 (情况, 用于判管辖的那一项在 compact(original) 上的范围 [起, 止))：
    picked 写明了选哪项、定位到了；
    default 列了诉讼和仲裁、明确没选：引导语处看得到空格（「方式____」「第（  ）种」，或原文引导语处的一串空格）
      或「之一」，引导语与第一项之间没有别的字，最后一项之后只有白名单里的套话（_NEUTRAL_TAIL_RE），且只有
      一项诉讼 → 按诉讼那项（确认单（八）第 1 题「合同未选择时」）；
    unlocated 列了诉讼和仲裁、选项附近有认得的选择痕迹（「选择第(N)种」「选定」、勾选框）却定位不到选中项；
    undetermined 同时写了诉讼和仲裁、但不属于上面几种（没有空格、最后一项之后有套话以外的文字、两项诉讼、
      编号认不出、不分项写「可向法院起诉，也可向仲裁委员会申请仲裁」）；
    none 其他。
    认不准的一律不先按诉讼：unlocated / undetermined 都按条款全文照原规则判断、如实提示律师核对——
    已选仲裁的条款不能被改判为诉讼（#183 第四～六轮评审）。管辖、文书类型、仲裁机构都按这一个结论判断。
    """
    raw = compact(original)
    spans = _option_spans(raw)
    if spans:
        return "picked", spans[1]
    lead = _OPTION_LEAD_RE.search(raw)
    if not lead:
        return ("undetermined", None) if "仲裁" in raw and _EITHER_COURT_RE.search(raw) else ("none", None)
    items = _option_items(raw, lead.end())
    if not items:
        # 选项用字母 / 罗马数字编号等认不出的写法：诉讼、仲裁都写了就提示
        tail = raw[lead.end() :]
        both = "仲裁" in tail and _mentions_litigation(tail)
        return ("undetermined", None) if both else ("none", None)
    starts, ends, last_end = items
    options = [raw[a:b] for a, b in zip(starts, ends)]
    litigation = [i for i, o in enumerate(options) if _is_litigation_option(o)]
    if not litigation or not any("仲裁" in o for o in options):
        return "none", None
    # 认得的选择痕迹只在引导语到列表后那一句之间找（定位不到时说「写了选择」）：条款别处的「按本合同约定第8条」不算
    after_end = raw.find("。", last_end + 1)
    region = raw[lead.start() : len(raw) if after_end < 0 else after_end]
    if _OPTION_PICK_RE.search(region) or _CHOICE_TRACE_RE.search(region):
        return "unlocated", None
    gap = raw[lead.end() : starts[0]]
    blank_seen = bool(_BLANK_RE.search(lead.group(0) + gap) or _SPACE_BLANK_RE.search(original)) or "之一" in gap
    # 最后一项本身到第一个标点为止；之后（含同一句里分号、逗号接着写的「双方选择后者」）只允许套话
    item_end = re.search(r"[；;，,。]|$", raw[starts[-1] :]).start() + starts[-1]
    tail_ok = all(_NEUTRAL_TAIL_RE.fullmatch(f) for f in re.split(r"[；;。]", raw[item_end:]) if f.strip("，,"))
    if len(litigation) == 1 and blank_seen and _UNPICKED_GAP_RE.fullmatch(gap) and tail_ok:
        i = litigation[0]
        return "default", (starts[i], ends[i])
    return "undetermined", None


def choice_note(choice: DisputeChoice) -> str | None:
    """该情况需要提示律师核对时的说明（default / unlocated / undetermined），picked / none 返回 None。"""
    return CHOICE_NOTES.get(choice)


def selected_dispute_option(dispute: str) -> str:
    """
    争议条款写明「按以下第 N 种方式」时，去掉没选中的选项，返回只含选中项的条款（前后文保留）；
    没写选哪项、选项编号对不上，原样返回（不猜）。传入的是去掉空白后的条款。
    目前只有测试调用：起诉状引用的争议条款照抄原文全文，不经这里删选项。
    """
    spans = _option_spans(dispute)
    if not spans:
        return dispute
    first, (a, b), last_end = spans
    return dispute[:first] + dispute[a:b] + dispute[last_end:]
