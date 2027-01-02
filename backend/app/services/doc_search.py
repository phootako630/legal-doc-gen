# 文档内关键词检索：在（已 OCR 的）逐页文本里定位条款所在页与片段。
#
# 设计意图：
#   扫描合同逐页 OCR 后，用关键词定位付款/违约/争议三类条款出现在第几页，
#   供 agent 判断“是否已拿到该找的条款、可以停止继续 OCR”。纯函数、可单测。
#   另判断争议解决看主合同还是战略 / 框架合同，看不出的交给律师（`dispute_source`，#126、#554）：抽取后的把关、派生规则、
#   校验都用它定文书类型和法院。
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

# ── 争议解决看哪份合同（#554）：只认两头明确的，中间的一律留给律师 ──────────────────────────
# 提到战略 / 框架合同，连同名称的后半截（「战略合作协议》」）。「战略合作的原则」「战略合作精神」「战略合作伙伴」说的不是合同
STRATEGIC_MENTION_RE = re.compile(
    r"(?:战略|框架)(?:合同|协议|合作(?!(?:伙伴)?(?:关系)?的?(?:原则|精神|理念|宗旨|关系|基础|目的|诚意|意愿|伙伴)(?!协议|合同))(?:合同|协议)?)[”\"」』》]*"
)
# 说的是战略合同自己，不是转引：「因本战略合同引起的争议」「依据战略合同签订的各项目合同」「战略合同争议解决方式：」。争议条款
# 取自战略合同时，原文里就有这些说法。一句以「执行」收尾的（「按双方依据战略合同签订的补充协议执行」）仍是转引
_SELF_BEFORE_RE = re.compile(r"本[“\"「『《]?(?:电梯|设备|采购|集团)*$|因(?:本合同[与和及])?(?:履行|执行)?[“\"「『《]?$")
_SELF_AFTER_RE = re.compile(
    r"(?!.*(?:执行|办理|处理|为准)$)"
    r"(?:(?:项下)?所?(?:签订|订立|签署)(?:$|[^，,。；;]{0,12}?(?:合同|订单))|(?:双方)?(?:引起|产生|发生)|(?:的?争议|争议的?)(?:解决)?(?:方式)?$)"
)
_DISPUTE_RE = re.compile(r"争议|纠纷|争端|分歧")
# 说的是合同的全部争议（「因本合同引起的争议」「本合同争议」）；「质量争议」「价格争议」只是其中一类
_ANY_DISPUTE_RE = re.compile(r"(?:^|[，,\d.、条]|引起的?|产生的?|发生的?|有关的?|合同的?|协议的?|一切|任何|所有)(?:争议|纠纷)")
# 交给战略合同的明确是别的事：同一句里写了「其他事项」「未尽事宜」，或提到战略合同的那一分句点名了付款、违约等。「安装合同」说的
# 是合同名称，不算
_REST_MATTER_RE = re.compile(r"其他|其它|其余|未尽|未约定|未明确")
_NAMED_MATTER_RE = re.compile(
    r"付款|支付|结算|价款|价格|单价|违约|质保|保修|验收|交货|运输|包装|发票|保密|(?:安装|技术|服务)(?!合同|协议|项目|工程)"
)
# 「除争议解决外，其他事项按战略合同执行」里的「争议」不算；「除付款外的其他事项」可能含争议，不在内
_EXCEPT_DISPUTE_RE = re.compile(r"除[^，,。；;]{0,15}?(?:争议|纠纷)[^，,。；;]{0,15}?(?:以外|之外|外)的?")
# 写明不按战略合同的，不能换成它的条款
_NOT_APPLIED_RE = re.compile(
    r"不(?:再)?(?:适用|受|按|依|执行|采用|参照)[^，,。；;]{0,15}?(?:战略|框架)(?:合同|协议|合作)"
    r"|(?:战略|框架)(?:合同|协议|合作)[^，,。；;]{0,15}?不(?:再)?适用"
)
# 主合同自己约定了争议解决方式：除 `FORUM_RE` 外还认「起诉」。「起诉之日」「不得起诉」不算
_OWN_FORUM_RE = re.compile(rf"{FORUM_RE.pattern}|(?<!不得)(?<!不能)起诉(?!之日|期间|费|状)")
# 写明了由哪里的法院、哪个仲裁机构解决
_FORUM_NAMED_RE = re.compile(
    r"仲裁委员会|仲裁院|仲裁中心|(?:所在地|住所地|签订地|履行地|[区县市])[^，,。；;]{0,6}(?:法院|起诉|诉讼)"
)


def _refers(part: str) -> bool:
    """这一分句提到战略合同，说的又不是它自己。"""
    return any(
        not _SELF_BEFORE_RE.search(part[: m.start()]) and not _SELF_AFTER_RE.match(part[m.end() :])
        for m in STRATEGIC_MENTION_RE.finditer(part)
    )


def _only_other_matters(parts: list[str]) -> bool:
    """
    转引战略合同的一句（按逗号分开、去掉主合同自己约定起诉或仲裁的分句）明确只把别的事交给它：点名了其他事项或付款、违约等，
    又没有提到争议、诉讼、仲裁。「除付款外……」可能含争议，不算。
    """
    sentence = "，".join(parts)
    if _DISPUTE_RE.search(sentence) or _OWN_FORUM_RE.search(sentence) or "除" in sentence:
        return False
    return bool(_REST_MATTER_RE.search(sentence)) or all(_NAMED_MATTER_RE.search(part) for part in parts if _refers(part))


def dispute_source(text: str | None) -> Literal["main", "strategic", "unclear"]:
    """
    争议解决看哪份合同（#554）。
    - strategic：提到战略合同，自己没写起诉、法院或仲裁，可以整条换成战略合同的；
    - main：没有提到战略合同，或说的都是战略合同自己；自己写了起诉、法院或仲裁，又明确只把其他事项交给战略合同（`_only_other_matters`）；或转引句之后
      另起一句，写明了合同的争议由哪里解决。模型常把主合同的转引句和战略合同的争议条款拼成一段（「……按战略合同执行。因本协议引起的
      争议，提交虚构仲裁委员会仲裁」），这样的不当作没读到；
    - unclear：其余自己写了、又提到战略合同的，和写明不按战略合同的。不猜哪份优先，留主合同原文交给律师。「争议按战略合同执行，
      协商不成的，可依法起诉」也在内：战略合同可能约定仲裁，两种写法都可能错。
    """
    compact = re.sub(r"\s+", "", text or "")
    first = STRATEGIC_MENTION_RE.search(compact)
    if not first:
        return "main"
    own, refs = False, []
    for sentence in re.split(r"[。；;：:（）()]", compact):
        parts = re.split("[，,]", _EXCEPT_DISPUTE_RE.sub("", sentence))
        mine = [part for part in parts if _OWN_FORUM_RE.search(part) and not _refers(part)]
        own = own or bool(mine)
        if any(map(_refers, parts)):
            refs.append([part for part in parts if part not in mine])
    if not own and not _OWN_FORUM_RE.search(_STRATEGIC_REF_SPAN_RE.sub("", compact)):
        return "unclear" if _NOT_APPLIED_RE.search(compact) else "strategic"
    if not refs:
        return "main"
    later = re.split(r"。|(?=因[^，,。；;]{0,20}争议)", compact[first.end() :])[1:]
    if any(_ANY_DISPUTE_RE.search(said) and _FORUM_NAMED_RE.search(said) and not _refers(said) for said in later):
        return "main"
    return "main" if all(map(_only_other_matters, refs)) else "unclear"


def refers_to_strategic(text: str | None) -> bool:
    """主合同的争议条款不能（或不能确定）按主合同自己的约定定文书类型和法院，见 `dispute_source`。"""
    return dispute_source(text) != "main"
