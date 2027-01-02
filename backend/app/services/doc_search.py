# 文档内关键词检索：在（已 OCR 的）逐页文本里定位条款所在页与片段。
#
# 设计意图：
#   扫描合同逐页 OCR 后，用关键词定位付款/违约/争议三类条款出现在第几页，
#   供 agent 判断“是否已拿到该找的条款、可以停止继续 OCR”。纯函数、可单测。
from __future__ import annotations

import re
from dataclasses import dataclass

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
# 引出战略合同的字，取离它最近的一个；「依法」的「依」不算
_REF_LEAD_RE = re.compile(r"按照?|依据|依照|依(?!法)|根据|参照|适用|遵照|以|见|同|与")
_DISPUTE_WORD_RE = re.compile(r"争议|纠纷|协商|仲裁|管辖|诉讼|起诉")
_OTHER_WORD = r"(?:其他|其它|其余|未尽|未约定|未明确)"
# 写明是别的事项：「其他事项」「未尽事宜」，或点名的付款、违约等条款
_OTHER_MATTER_RE = re.compile(
    rf"{_OTHER_WORD}|付款|支付|结算|价款|价格|单价|违约|质保|保修|验收|交货|运输|包装|发票|保密|安装|技术|服务"
)
# 转引的对象没写在这一句、要看前一句的写法：「……，均按战略合同执行」「……，双方同意按战略合同处理」
_NO_SUBJECT_RE = re.compile(r"(?:双方|甲乙|同意|均|都|应|则|并|也|一律|由|可以?)*")
# 说的是「争议之外的事项」，里面的「争议」不算转引的对象：「除争议解决外的其他事项」「与争议有关的其他事项」，以及
# 前一句没有标点、连在一起的「……起诉其他事项」。「争议等其他事项」「争议解决及其他事项」不在内，争议也转引了
_NOT_DISPUTE_RE = re.compile(
    r"除[^，,。；;]{0,20}?(?:以外|之外|外)的?"
    rf"|^.*(?:起诉|诉讼|仲裁|管辖|争议(?:的?解决)?(?:方式)?)(?:的|以外的|有关的|相关的)?(?={_OTHER_WORD})"
)
# 主合同自己约定了争议解决方式：除 `FORUM_RE` 外还认「起诉」。只在转引的不是争议时才看它；「起诉之日」「不得起诉」不算
_OWN_FORUM_RE = re.compile(rf"{FORUM_RE.pattern}|(?<!不得)(?<!不能)起诉(?!之日|期间|费|状)")
# 写明了在哪里解决：点名的仲裁机构，或哪里的法院。「可依法向人民法院起诉」没写明是哪里
_FORUM_NAMED = r"(?:仲裁委员会|仲裁院|仲裁中心|所在地|住所地|签订地|履行地|[区县市]人民法院)"
# 转引争议、同一句紧接着写明了在哪里解决：「争议按战略合同约定提交虚构仲裁委员会仲裁」。「按战略合同执行，协商不成的，……」
# 是两种说法并列，不算
_SPELLED_OUT_RE = re.compile(
    r"^[^，,。；;]*?(?:约定|规定|执行|办理|处理)的?(?:方式|条款)?[，,：:]?(?:均|应|可|即|并|由双方)?(?:提交|向|由)"
    rf"[^。；;]*?{_FORUM_NAMED}"
)


def _ref_object(parts: list[str], i: int, mention: re.Match[str]) -> str:
    """
    第 i 个分句里转引战略合同的是什么：争议（dispute）、别的事项（other）、看不出（unknown）。同时写了争议和别的事项的算
    争议。「因本合同引起的争议，按战略合同执行」这样对象写在前一个分句的，看前一句。
    没有「按、见、以」这类字引出来的不是转引，也算看不出：争议条款取自战略合同时，原文里就有「因本战略合同引起的争议」
    「依据战略合同签订的各项目合同发生争议的」「本合同与战略合同不一致的」。
    """
    before, after = parts[i][: mention.start()], parts[i][mention.end() :]
    leads = list(_REF_LEAD_RE.finditer(before))
    if not leads or before.endswith("本") or re.match("签订|订立|签署", after):
        return "unknown"
    if leads[-1][0] in "与同" and not re.search("一致|相同", after):
        return "unknown"
    subject = _NOT_DISPUTE_RE.sub("", before[: leads[-1].start()])
    # 「按战略合同关于争议解决的条款执行」「其他事项按战略合同执行，包括争议解决」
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
    if not i or not _NO_SUBJECT_RE.fullmatch(subject):
        return "unknown"
    previous = _NOT_DISPUTE_RE.sub("", parts[i - 1])
    if _DISPUTE_WORD_RE.search(previous):
        return "dispute"
    return "other" if _OTHER_MATTER_RE.search(previous) else "unknown"


def _forum_named_after(compact: str) -> bool:
    """
    转引争议的那句之后写明了在哪里解决。模型常把主合同的转引句和战略合同的争议条款拼成一段（「……按战略合同执行。因本协议
    引起的争议，提交虚构仲裁委员会仲裁」），另起一句写明的不再当作没读到战略合同。
    """
    for m in STRATEGIC_REF_RE.finditer(compact):
        rest = compact[m.end() :]
        if _SPELLED_OUT_RE.match(rest) or re.search(_FORUM_NAMED, rest.partition("。")[2]):
            return True
    return False


def refers_to_strategic(text: str | None) -> bool:
    """
    主合同的争议条款把争议解决交给了战略 / 框架合同，文书类型、法院要看战略合同才能定。看转引的对象（#554）：
    - 转引的是争议：算，哪怕同一句后面又写「协商不成的，可依法向人民法院起诉」：战略合同可能约定仲裁，不能据此写成
      起诉状。接着写明了在哪里解决的不算（`_forum_named_after`）；
    - 转引的是其他事项（「其他事项」「未尽事宜」、点名的付款、违约等）：主合同自己约定了起诉、法院或仲裁的不算，
      什么都没约定的仍算；
    - 看不出转引什么：转引段之外写了仲裁或法院的不算。只写「起诉」的仍算，拿不准留给律师。
    """
    # 转引句后面直接换行、没写句号的，也是另起一句
    compact = re.sub(r"\s+", "", re.sub(r"(?<=执行|办理|处理|为准)[ \t]*\n", "。", text or ""))
    if not STRATEGIC_REF_RE.search(compact):
        return False
    parts = _REF_PART_RE.findall(compact)
    found = [(i, _ref_object(parts, i, m)) for i, part in enumerate(parts) for m in STRATEGIC_REF_RE.finditer(part)]
    objects = {kind for _, kind in found}
    if "dispute" in objects:
        return not _forum_named_after(compact)
    if objects == {"other"}:
        # 转引所在的分句去掉，只留连在一起没加标点的前一句（「……起诉其他事项按战略合同执行」）
        own = [part for i, part in enumerate(parts) if i not in {i for i, _ in found}]
        own += [m[0] for i, _ in found if (m := _NOT_DISPUTE_RE.match(parts[i])) and not m[0].startswith("除")]
        return not any(_OWN_FORUM_RE.search(part) for part in own)
    return not FORUM_RE.search(_STRATEGIC_REF_SPAN_RE.sub("", compact))
