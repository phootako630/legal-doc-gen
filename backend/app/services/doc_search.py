# 文档内关键词检索：在（已 OCR 的）逐页文本里定位条款所在页与片段。
#
# 设计意图：
#   扫描合同逐页 OCR 后，用关键词定位付款/违约/争议三类条款出现在第几页，
#   供 agent 判断“是否已拿到该找的条款、可以停止继续 OCR”。纯函数、可单测。
#   另判断主合同的争议条款是不是转引战略 / 框架合同、转引的是争议还是其他事项（`refers_to_strategic`，#126、#554）：
#   抽取后的把关、派生规则、校验都用它定文书类型和法院看哪份合同。
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

# 三类条款的定位关键词（命中任一即认为该条款出现在此页）
CLAUSE_KEYWORDS: dict[str, list[str]] = {
    "payment": ["付款", "支付", "价款", "货款", "结算"],
    "breach": ["违约", "逾期", "利率", "滞纳", "赔偿"],
    "dispute": ["争议", "诉讼", "仲裁", "管辖", "纠纷"],
}

_SNIPPET_RADIUS = 30  # 命中片段前后各取的字符数


@dataclass(frozen=True)
class SearchHit:
    page: int | None
    keyword: str
    snippet: str


def search_in_docs(pages: list[dict], keywords: list[str]) -> list[SearchHit]:
    """
    在逐页文本里查找任一 keyword，返回命中列表（每页每关键词记首个命中）。

    pages: [{"page": int|None, "text": str}, ...]
    """
    hits: list[SearchHit] = []
    for pg in pages:
        text = pg.get("text") or ""
        page_no = pg.get("page")
        for kw in keywords:
            idx = text.find(kw)
            if idx == -1:
                continue
            start = max(0, idx - _SNIPPET_RADIUS)
            end = min(len(text), idx + len(kw) + _SNIPPET_RADIUS)
            snippet = text[start:end].replace("\n", " ").strip()
            hits.append(SearchHit(page=page_no, keyword=kw, snippet=snippet))
    return hits


def locate_clauses(
    pages: list[dict],
    clause_keywords: dict[str, list[str]] | None = None,
) -> set[str]:
    """返回在 pages 中已能定位到的条款名集合（payment / breach / dispute）。"""
    clause_keywords = clause_keywords or CLAUSE_KEYWORDS
    found: set[str] = set()
    for clause, kws in clause_keywords.items():
        if search_in_docs(pages, kws):
            found.add(clause)
    return found


# ── 按需 OCR 的「可以停了」判定：看条款正文特征，而不是关键词 ──────────────────────
# 关键词（付款/违约/争议）在目录页的章节标题里就会全部出现（实测 45 页合同在第 2 页目录即
# 误判"三条款已找到"而停止）。改用只在条款正文里出现的特征，并跳过目录页。
CLAUSE_BODY_PATTERNS: dict[str, re.Pattern[str]] = {
    # 付款：「支付（至）……价 / 款 / 金额 / 总额的 X%」，计价名词不限于「合同总价」（#116：真实合同常写
    # 「合同金额」「相应楼号设备价款」「需要安装楼号电梯总价」「该批次安装合同价」「结算总价」），比例可用全角
    # 「％」、「安装费（用）的X%」；或分项款名后跟冒号（「进度款：」）。比例后面紧跟违约金 / 赔偿 / 管理费 / 保函等
    # 的不算付款（「支付合同价款 10% 的违约金」「支付本合同价的 2% 作为管理费」「支付合同金额的10%，作为违约金」）：
    # 排除窗口跨过逗号、止于句号 / 分号；窗口只看比例后 8 个字，「支付30%，逾期支付的按日计违约金」不受影响
    "payment": re.compile(
        r"(?:支付至?|支付到|付至)[^。；;，,%％]{0,20}?(?:价款?|款|金额|总额|安装费用?)的?\s*\d+(?:\.\d+)?\s*[%％]"
        r"(?![^。；;\n]{0,8}?(?:违约|赔偿|罚|滞纳|利息|管理费|配合费|服务费|保函|保证金))"
        # 「按」只认「按合同总价的X%」：「违约金按合同价款的5%计算」也以「按」开头
        r"|按合同总价款?的?\s*\d+(?:\.\d+)?\s*[%％](?!\s*的?违约金)"
        r"|(?:进度款|验收款|预付款|质保金|尾款|动工款|提货款|到货款|安装款)\s*[:：]"
    ),
    # 违约：逾期付款对应的利息/违约金标准，或滞纳金
    "breach": re.compile(
        r"逾期(?:付款|支付)[^。；\n]{0,30}?(?:利息|违约金|万分之|%)|滞纳金"
    ),
    # 争议：向法院起诉 / 仲裁；或主合同把争议解决交给战略 / 框架合同（#126：找到这句也算争议条款已找到）
    "dispute": re.compile(
        r"法院[^。；\n]{0,6}?(?:提起诉讼|起诉|诉讼)|仲裁委员会|提交[^。；\n]{0,10}?仲裁"
        r"|争议[^。；;]{0,40}?按\s*[“\"「『]?\s*(?:战略|框架)(?:合同|协议)"
    ),
    # 质保期：质保金按日违约金的起算日 = 验收 + 质保期的次日（补充答复 Q6）
    "warranty": re.compile(
        r"(?:质保|保修)期[^。；\n]{0,15}?(?:[0-9]+|[一二两三四五六七八九十]+)\s*个?\s*(?:年|月)"
    ),
    # 签章页：签约日期与合同乙方以此页为准（律师确认单第 4 题、补充第 1 题）。
    # 认「（以下无正文）」「签订日期：」「甲方（盖章）」这类只在签章页出现的写法
    # OCR 常把签章栏识别成表格：「| 甲 方 | （盖章） |」「| 卖 方 (盖章) |」（#116 同因：认不出就一直读到
    # 最后一页），当事人称谓与括号之间允许空格 / 表格分隔符。表格里单独的「| 签订日期 |」不算：合同封面 /
    # 基本信息表也有这一栏，靠它停读会漏掉末页真正的签章页（#136 评审）；签章表同页总有盖章栏可认
    "signature": re.compile(
        r"以下无正文|(?:签订|签约|签署)日期\s*[:：]"
        r"|(?:甲|乙|买|卖|需|供)\s*方[\s|｜]*[（(]\s*(?:盖章|公章|签章)"
    ),
}
_CHAPTER_HEADING_RE = re.compile(r"第[一二三四五六七八九十百零〇\d]+章")


def is_toc_page(text: str) -> bool:
    """目录页：含「目录」，或不同章标题密集（实测正文页 ≤5 个、目录续页 ≥10 个，取 8 为界）。"""
    compact = re.sub(r"\s+", "", text or "")
    return "目录" in compact or len(set(_CHAPTER_HEADING_RE.findall(compact))) >= 8


def locate_clause_bodies(pages: list[dict]) -> set[str]:
    """返回在非目录页中已出现正文特征的目标集合（payment / breach / dispute / warranty / signature）。"""
    found: set[str] = set()
    for pg in pages:
        text = pg.get("text") or ""
        if is_toc_page(text):
            continue
        for clause, pattern in CLAUSE_BODY_PATTERNS.items():
            if pattern.search(text):
                found.add(clause)
    return found


# 主合同只写「争议的解决……按战略合同内相关条款执行」，本身没有约定仲裁 / 法院（律师反馈；#126）
STRATEGIC_REF_RE = re.compile(r"(?:战略|框架)(?:合同|协议|合作)")
# 「诉讼期间」「诉讼费用」这类套话不算主合同自己的约定
FORUM_RE = re.compile(r"仲裁(?!期间|费)|法院|诉讼(?!期间|费)|管辖")
# 主合同里把争议解决交给战略合同的那句（常写在「合同的组成及解释」列表里，不在争议解决章节）
# 文字版 PDF 长句会折行，中间允许换行
STRATEGIC_DISPUTE_REF_RE = re.compile(r"争议[^。；;\x00]{0,40}?按\s*[“\"「『]?\s*(?:战略|框架)(?:合同|协议)")


# 转引那一段本身（「按双方签订的《战略合作协议》约定执行」「按战略合同关于管辖的条款执行」）：
# 里面提到的「管辖 / 仲裁」说的是战略合同的条款，不是主合同自己的约定（#133 评审）
_STRATEGIC_REF_SPAN_RE = re.compile(
    r"(?:按|依|依据|按照|适用)[^。；;]{0,20}?(?:战略|框架)(?:合同|协议|合作)[^。；;]{0,30}?(?:执行|办理|处理|约定|为准)"
)

# ── 转引的对象（#554）：转引「争议」的留给律师，转引「其他事项」的看主合同自己怎么约定 ──────────────
# 分句：标点、冒号（「争议解决：」是小标题）、括号都隔开
_REF_PART_RE = re.compile(r"[^。；;，,：:（）()]+")
# 战略合同的名称连同后半截（「战略合作协议》」），好看它前后各写了什么
_MENTION_RE = re.compile(rf"{STRATEGIC_REF_RE.pattern}(?:合同|协议)?[”\"」』》]*")
# 说的是战略合同自己，不是转引：「因本战略合同引起的争议」「依据战略合同签订的各项目合同」「与战略合同不一致的」。争议条款取自
# 战略合同时，原文里就有这些说法
_SELF_BEFORE_RE = re.compile(r"本[“\"「『《]?(?:电梯|设备|采购|集团)*$|因(?:履行|执行)?[“\"「『《]?$")
_SELF_AFTER_RE = re.compile(
    r"(?:项下)?所?(?:签订|订立|签署)"
    r"|(?:(?!执行|办理|处理|约定|规定|为准)[^，,。；;]){0,8}?(?:引起|产生|发生|不一致|冲突|抵触|有关的(?:一切|任何|所有)?(?:争议|纠纷))"
)
# 只认「争议、纠纷」：「双方协商解决或按战略合同执行」「诉讼期间继续按战略合同执行」说的是别的事
_DISPUTE_WORD_RE = re.compile(r"(?:争议|纠纷)(?![^，,。；;]{0,4}期间)")
_OTHER_WORD = r"(?:其他|其它|其余|未尽|未约定|未明确)"
# 写明是别的事项：「其他事项」「未尽事宜」，或点名的付款、违约等条款
_OTHER_MATTER_RE = re.compile(
    rf"{_OTHER_WORD}|付款|支付|结算|价款|价格|单价|违约|质保|保修|验收|交货|运输|包装|发票|保密|安装|技术|服务"
)
# 说的是「争议之外的事项」，里面的「争议」不算转引的对象：「除争议解决外的其他事项」「与争议有关的其他事项」，以及
# 前一句没有标点、连在一起的「……起诉其他事项」。「争议等其他事项」「争议解决及其他事项」不在内，争议也转引了
_NOT_DISPUTE_RE = re.compile(
    r"除[^，,。；;]{0,20}?(?:以外|之外|外)的?"
    rf"|^.*(?:起诉|诉讼|仲裁|管辖|争议(?:的?解决)?(?:方式)?)(?:的|以外的|有关的|相关的)?(?={_OTHER_WORD})"
)
# 主合同自己约定了争议解决方式：除 `FORUM_RE` 外还认「起诉」。只在转引的不是争议时才看它；「起诉之日」「不得起诉」不算
_OWN_FORUM_RE = re.compile(rf"{FORUM_RE.pattern}|(?<!不得)(?<!不能)起诉(?!之日|期间|费|状)")
# 写明了在哪里解决：点名的仲裁机构，或哪里的法院。「可依法向人民法院起诉」没写明是哪里；只写「合同履行地为……」的不是在讲怎么
# 解决争议，同一分句还要有起诉、仲裁这类字（`_names_forum`）
_FORUM_NAMED_RE = re.compile(r"仲裁委员会|仲裁院|仲裁中心|所在地|住所地|签订地|履行地|[区县市]人民法院")
_FORUM_ACTION_RE = re.compile(r"起诉|诉讼|法院|仲裁|管辖")
# 转引争议、紧接着写在哪里解决：「争议按战略合同约定提交虚构仲裁委员会仲裁」。「按战略合同执行，协商不成的，……」是两种说法
# 并列，不算
_SPELLED_OUT_RE = re.compile(
    r"^[^，,。；;]*?(?:约定|规定|执行|办理|处理)的?(?:争议解决)?(?:方式|条款)?[，,：:]?(?:均|应|可|即|并|由双方)?"
    r"((?:提交|向|由)[^，,。；;]*)"
)


def _names_forum(part: str) -> bool:
    """这一分句写明了由哪里的法院、哪个仲裁机构解决。"""
    return bool(_FORUM_NAMED_RE.search(part) and _FORUM_ACTION_RE.search(part))


def _ref_object(parts: list[str], i: int, mention: re.Match[str]) -> str:
    """
    第 i 个分句提到战略合同：说的是战略合同自己（self），或转引给它的是争议（dispute）、别的事项（other）、看不出（unknown）。
    不看用什么字引出来：「按、见、遵循、同、由战略合同约定」都是转引，只看对象。同时写了争议和别的事项的算争议。
    这一分句看不出对象的看前一句：「发生争议时，双方应当严格按战略合同执行」；前一句已经写了自己的起诉、法院的不算。
    """
    subject, after = parts[i][: mention.start()], parts[i][mention.end() :]
    if _SELF_BEFORE_RE.search(subject) or _SELF_AFTER_RE.match(after):
        return "self"
    subject = _NOT_DISPUTE_RE.sub("", subject)
    # 「按战略合同关于争议解决的条款执行」「其他事项按战略合同执行，包括争议解决」。开头就是「战略合同争议解决方式：」的是
    # 战略合同自己的小标题
    if not parts[i][: mention.start()] and re.search("争议|纠纷", after) and not re.search("执行|办理|处理|约定|规定|适用|为准", after):
        return "self"
    if i + 1 < len(parts) and re.match("包括|包含|含|其中", parts[i + 1]):
        after += parts[i + 1]
    if _DISPUTE_WORD_RE.search(subject + after):
        return "dispute"
    if _OTHER_MATTER_RE.search(subject):
        # 用逗号列的「争议，付款，违约均按战略合同执行」：往前看紧挨着的几项
        for part in reversed(parts[:i]):
            if re.fullmatch(r"[^，,]{0,12}?(?<!解决)(?<!发生)(?:争议|纠纷)的?(?:解决|处理)?(?:方式|办法)?", part):
                return "dispute" if not re.search(_OTHER_WORD, subject) else "other"
            if len(part) > 6 or not _OTHER_MATTER_RE.search(part):
                break
        return "other"
    previous = _NOT_DISPUTE_RE.sub("", parts[i - 1]) if i else ""
    if _DISPUTE_WORD_RE.search(previous) and not _OWN_FORUM_RE.search(previous):
        return "dispute"
    return "other" if _OTHER_MATTER_RE.search(previous) else "unknown"


def _forum_named_after(compact: str) -> bool:
    """
    转引争议之后，又完整写明了争议在哪里解决。模型常把主合同的转引句和战略合同的争议条款拼成一段（「……按战略合同执行。因本协议
    引起的争议，提交虚构仲裁委员会仲裁」），这样的不再当作没读到战略合同。另起的那一句要自己写了「争议」：「……按战略合同执行。
    协商不成的，向甲方所在地人民法院起诉」是接着上一句说的，和写成逗号一样留给律师。
    """
    for m in STRATEGIC_REF_RE.finditer(compact):
        rest = compact[m.end() :]
        if (spelled := _SPELLED_OUT_RE.match(rest)) and _names_forum(spelled[1]):
            return True
        for sentence in re.split(r"。|(?<=执行|办理|处理|为准)(?=[\d.、]*因)", rest)[1:]:
            if re.search("争议|纠纷", sentence) and any(map(_names_forum, _REF_PART_RE.findall(sentence))):
                return True
    return False


def dispute_source(text: str | None) -> Literal["main", "strategic", "unclear"]:
    """
    争议解决看哪份合同（#554）。main：主合同自己约定了，或没提战略合同。strategic：交给了战略合同，可以整条换成它的。
    unclear：主合同自己写了起诉、法院或仲裁，又提到战略合同，看不出争议是不是也转引：两边都不采用，留主合同原文交给律师。
    - 转引的是争议：strategic，哪怕后面又写「协商不成的，可依法向人民法院起诉」，战略合同可能约定仲裁。自己的约定写在转引之前的
      是 unclear；另有一句完整写明在哪里解决的是 main（`_forum_named_after`）；
    - 转引的是其他事项（「其他事项」「未尽事宜」、点名的付款、违约等）：自己有约定的是 main；
    - 看不出转引什么：写明了哪里的法院、哪个仲裁机构的是 main，只写了起诉的是 unclear；
    - 自己什么都没约定的都是 strategic。提到战略合同、说的都是它自己的（`_ref_object` 的 self），写了仲裁或法院就是 main。
    """
    compact = re.sub(r"\s+", "", text or "")
    if not STRATEGIC_REF_RE.search(compact):
        return "main"
    parts = _REF_PART_RE.findall(compact)
    found = {i: kind for i, part in enumerate(parts) for m in _MENTION_RE.finditer(part)
             if (kind := _ref_object(parts, i, m)) != "self"}
    if not found:
        return "main" if FORUM_RE.search(_STRATEGIC_REF_SPAN_RE.sub("", compact)) else "strategic"
    if _forum_named_after(compact):
        return "main"
    # 转引所在的分句去掉，只留连在一起没加标点的前一句（「……起诉其他事项按战略合同执行」）
    own = {i: part for i, part in enumerate(parts) if i not in found}
    own |= {i: m[0] for i in found if (m := _NOT_DISPUTE_RE.match(parts[i])) and not m[0].startswith("除")}
    forums = [i for i, part in own.items() if _OWN_FORUM_RE.search(part)]
    if not forums:
        return "strategic"
    if set(found.values()) == {"other"}:
        return "main"
    before = [i for i in forums if i <= min(found)]
    if "dispute" in found.values():
        return "unclear" if before else "strategic"
    # 转引那一分句提到仲裁、管辖、协商的（「仲裁按战略合同执行」「协商不成的，按战略合同执行」），不能排除转引的就是争议
    doubtful = any(_OWN_FORUM_RE.search(parts[i]) or "协商" in "".join(parts[max(i - 1, 0) : i + 1]) for i in found)
    return "main" if not doubtful and any(map(_names_forum, own.values())) else "unclear"


def refers_to_strategic(text: str | None) -> bool:
    """主合同的争议条款不能（或不能确定）按主合同自己的约定定文书类型和法院，见 `dispute_source`。"""
    return dispute_source(text) != "main"
