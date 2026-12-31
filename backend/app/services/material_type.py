# 认材料类型：按文件名关键词、正文标题区和开头文字判断一份材料是审批表、合同还是验收报告等；起诉状、仲裁申请书归「未知」并注明，
# 签证、报价、结算资料单独归一类；标题写明的移交清单归「未知」并注明；签章平台的水印行先去掉再认。
# 纯规则，不读文件、不调 OCR / LLM；解析与扫描件首页 OCR 在 file_parser
from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NamedTuple

from app.services.doc_types import UNREAD_TYPE, DocType, PleadingKind
from app.services.pdf_segments import (
    CONTRACT_THEN_UNREAD,
    TRAILING_NOTE_RE,
    UNREAD_NAMES,
    head_lines,
    is_handover_head,
    is_unread_head,
    title_type,
)

# 文件名关键词 → 文件类型（简单规则，后续可升级为 LLM 判断）
# 顺序有意义（按插入顺序匹配）：《XX合同补充协议》《合同修改单》也含「合同」，须先判补充协议
_TYPE_KEYWORDS: dict[str, DocType] = {
    # 战略 / 框架合同排在补充协议前：《某集团战略协议补充协议七》是战略合同的补充，仲裁条款就在里面，
    # 不能当成本案合同的补充协议（律师新案例：一件买卖案）。
    # 标题区认战略 / 框架合同也用这几个词（`_STRATEGIC_TITLE` 从本表取）：按文件名、按标题区认，加词只改本表。
    # 合并 PDF 分段用的 `pdf_segments._TITLE_RULES` 按整行标题判断，不随本表变，加词时另看要不要一起改
    "战略合同": "战略合同",
    "战略合作": "战略合同",
    "战略协议": "战略合同",
    "框架合同": "战略合同",
    "框架协议": "战略合同",
    # 确认单（五）第 8 题：补充协议较常见，常见文件名《XXX补充协议》《合同修改单》《设备补协》。
    # 单独成一类：不当作合同去按需 OCR，只提醒律师并写「双方签订补充协议……」一句
    "补充协议": "补充协议",
    "补协": "补充协议",
    "修改单": "补充协议",
    "变更协议": "补充协议",
    "审批": "审批表",
    # 律师反馈：审批表常以「诉讼流程」命名，扫描件读不到正文时只能靠文件名
    "诉讼流程": "审批表",
    # 战略 / 框架合同（见本表开头）：律师反馈，主合同写「争议解决……按战略合同执行」，
    # 条款在另一份战略 / 框架合同里。单独成一类：不当主合同取当事人、签约日期、台数，只在主合同引用时去里面找条款
    "合同": "合同",
    "验收": "验收报告",
    # 实务中验收材料多为《电梯监督检验报告》（每台电梯一份），与验收报告归为同一类
    "检验": "验收报告",
}


# 文件名认不出时看正文开头（标题所在处）：审批表的文件名可能只有编号和公司名
# （「AH0000001某某公司.pdf」），正文标题才是「KA大客户收款不良合同诉讼审批表」。
# 顺序有意义：审批表正文里也有「合同」二字，须先判审批表。
_CONTENT_KEYWORDS: list[tuple[str, DocType]] = [
    ("审批表", "审批表"),
    ("检验报告", "验收报告"),
    ("验收报告", "验收报告"),
    ("合同", "合同"),
]
_CONTENT_HEAD_CHARS = 300  # 只看开头：正文后文提到「验收报告」「合同」不代表文件类型

# 标题区判战略 / 框架合同、补充协议用的关键词（`identify`）；水印单元不能含它们（`_is_watermark_line`），
# 也用来判断标题行，遇到就停止去水印（`without_watermark_lines`）
_STRATEGIC_TITLE = re.compile("|".join(re.escape(k) for k, t in _TYPE_KEYWORDS.items() if t == "战略合同"))
_SUPPLEMENT_TITLE = "补充协议"
_UNREAD_NAME_RE = re.compile(UNREAD_NAMES)
_CONTRACT_THEN_UNREAD_RE = re.compile(CONTRACT_THEN_UNREAD)
_WATERMARK_MIN_REPEATS = 3  # 完整的水印单元一行里至少出现几次
_HAS_WORD_CHAR = re.compile(r"[\u4e00-\u9fffA-Za-z]")


def _names_a_type(text: str) -> bool:
    """
    文字里有认类型用的关键词（文件名、正文开头、标题区三处的关键词）：这种行可能就是标题，不当水印；
    也用来判断标题行，遇到就停止去水印。
    """
    return (
        any(k in text for k in _TYPE_KEYWORDS)
        or any(k in text for k, _ in _CONTENT_KEYWORDS)
        or bool(_STRATEGIC_TITLE.search(text))
        or _SUPPLEMENT_TITLE in text
        or bool(_UNREAD_NAME_RE.search(text))
    )


def _is_watermark_line(line: str) -> bool:
    """
    电子签章平台的水印行（#343）：一行按空白切成若干段，同一个短词（水印单元）重复，如
    「万象签   万象签   万象签」。文字层按版面换行，首尾两段可能被截断：「签   万象签   万象签   万象签   万象」也算。

    判定从严，以下都满足才算：
    - 第 2 段作水印单元，单元 2–10 字、含汉字或字母（「———— ———— ————」这类分隔线不算）；
    - 中间各段都等于单元；首段等于单元或是单元的后缀，末段等于单元或是单元的前缀（行首、行尾截断）；
    - 完整单元至少出现 `_WATERMARK_MIN_REPEATS` 次（「万象签 万象签」只有 2 次，不算）；
    - 单元不含任何认类型的关键词（「合同审批表 合同审批表 合同审批表」可能是标题，照留）。
    不按空白分段的「合同审批表合同审批表」、单独一行的「合同书」「电梯安装合同」都不是水印行；
    没有空格的水印、水印和正文在同一行的情况不处理。
    """
    segs = line.split()
    if len(segs) < _WATERMARK_MIN_REPEATS:
        return False
    unit = segs[1]
    if not 2 <= len(unit) <= 10 or not _HAS_WORD_CHAR.search(unit) or _names_a_type(unit):
        return False
    # 首段可以是单元的后缀、末段可以是单元的前缀（等于单元时 endswith / startswith 也成立）
    edges_ok = (
        all(seg == unit for seg in segs[1:-1])
        and unit.endswith(segs[0])
        and unit.startswith(segs[-1])
    )
    return edges_ok and sum(seg == unit for seg in segs) >= _WATERMARK_MIN_REPEATS


def without_watermark_lines(text: str) -> str:
    """
    去掉电子签章平台的水印行（`_is_watermark_line`），只给认类型用（#343）。文字版合同在签章平台盖过章，
    每页文字层开头是一行行「万象签   万象签   万象签」，几十处水印排在标题前，把标题挤出 `_title_lines` 的
    标题区和正文开头 `_CONTENT_HEAD_CHARS` 字，文件名又是「XX0000000-A_20240101000000.pdf」这类编号，
    就认成「未知」。

    只去标题前面的：从上往下看，遇到第一行含认类型关键词的行（`_names_a_type`，一般就是标题）就停，
    该行及以后的行原样保留；判断前先去空白（标题字间可能有空格，如「合 同 审 批 表」），与 `identify`
    看正文开头的口径一致。标题后面「同意 同意 同意」「合格 合格 合格」这类整行重复是表格里的正文，
    删了会让后面的行挤进标题区和正文开头，认成别的类型。也不能只去开头连续的水印行：水印前面可能还有
    页眉一类的行，第 1 行不是水印、水印从第 2 行开始。

    只影响认类型：`text` / `pages` 原样保留，出处定位照旧按原文。文字版、半扫描、扫描文字层、扫描件首页 OCR、
    Word 认类型都经 `identify`，在那里去一次即可。
    """
    kept: list[str] = []
    titled = False
    for line in text.splitlines():
        titled = titled or _names_a_type(re.sub(r"\s+", "", line))
        if titled or not _is_watermark_line(line):
            kept.append(line)
    return "\n".join(kept)


def _title_lines(text: str) -> str:
    """
    标题区：开头最多 3 个非空短行，遇到「甲方：」这类当事人行或「第一条」就停。补充协议只按标题
    判断——主合同正文写「未尽事宜，双方另行签订补充协议」不能把整份合同当成补充协议（#53 复审）。
    """
    title = []
    for line in (ln.strip() for ln in text.splitlines()):
        if not line:
            continue
        if len(title) >= 3 or len(line) > 40 or re.search(r"[:：]|^第[一二三四五六七八九十\d]+[条章]", line):
            break
        title.append(line)
    return "".join(title)


# 起诉状、仲裁申请书是律师写的文书，不是案件材料（#572）。「上诉状」「反诉状」不是起诉状，不认
_PLEADING_WORDS: list[tuple[str, PleadingKind]] = [
    (r"(?<![上反])诉状", "起诉状"),
    ("仲裁申请书", "仲裁申请书"),
]
# 文件名「起诉状附件2-安装合同.pdf」「起诉状-证据一.pdf」说的是随诉状提交的材料，不是诉状本身
_PLEADING_ENCLOSURE = r"(?![-—_－、（()）]*[及和与]?的?(?:附件|证据))"
_CAUSE = re.compile(r"(?:合同|协议)纠纷")  # 案由，不是材料名
_APPROVAL_FILENAME = re.compile(r"审批|诉讼流程")


def _pleading_in_filename(filename: str) -> PleadingKind | None:
    name = re.sub(r"\s+", "", filename)
    return next((k for word, k in _PLEADING_WORDS if re.search(word + _PLEADING_ENCLOSURE, name)), None)


def _pleading_in_title(head: list[str]) -> PleadingKind | None:
    """
    开头几行（`head_lines`）里有没有整行就是起诉状 / 仲裁申请书的标题：「民事起诉状」「民 事 起 诉 状」
    「民事起诉状：」。不像 `_title_lines` 遇到冒号就停：「案号：」「合同编号：」这样的栏目行常排在标题前面。
    「附件：起诉状」这样冒号后面还有字的是栏目，不是标题。
    """
    for line in head:
        title = TRAILING_NOTE_RE.sub("", line.rstrip(":："))
        if len(title) > 40 or re.search(r"[:：]", title):
            continue
        for word, kind in _PLEADING_WORDS:
            if re.search(word + "$", title):
                return kind
    return None


class Identified(NamedTuple):
    """
    认出的材料类型。pleading：看着是律师写的文书，类型归「未知」，上传页据此提醒律师移除。is_handover_list：标题写明是移交
    清单，类型归「未知」；不可能是本案合同，分析时不当成「类型不明的材料」提醒（`clause_source.mark_unknown_materials`，#621）。
    """

    type: DocType
    pleading: PleadingKind | None = None
    is_handover_list: bool = False


def _names_another_material(filename: str) -> bool:
    """
    写着「诉状」的文件名，是不是还写着别的材料。这里「协议」也算（「起诉状附安装协议.pdf」）；`_TYPE_KEYWORDS`
    不收单独的「协议」，认类型时仍不认。
    """
    rest = _CAUSE.sub("", filename)
    return "协议" in rest or _names_a_type(rest)


def title_decides(filename: str) -> bool:
    """文件名写成「某某安装合同结算书」：可能是合同，也可能是结算书，要看标题；标题看不出的归合同（#609）。"""
    return bool(_CONTRACT_THEN_UNREAD_RE.search(re.sub(r"\s+", "", filename)))


def _is_unread_material(filename: str, title: bool | None) -> bool:
    """
    是不是签证、报价、结算资料（#609）。标题（title，见 `is_unread_head`）写明的按标题，看不出、说不准的看文件名，文件名
    只写着这一类的才算；其余都不算：认错会把真合同整份排除，比多认一份合同严重。
    文件名写着别的材料的按文件名，只有「某某安装合同结算书」（`title_decides`）标题写明了才算。
    """
    name = re.sub(r"\s+", "", filename)
    other = next((t for k, t in _TYPE_KEYWORDS.items() if k in name), None)
    if other or "协议" in name:
        return bool(title) and other in (None, "合同") and title_decides(name)
    return bool(title) or (title is None and bool(_UNREAD_NAME_RE.search(name)))


def identify(
    filename: str,
    text: str = "",
    *,
    first_page: str | None = None,
    first_page_unread: bool = False,
    later_pages: Sequence[str | None] = (),
    paged: bool = True,
) -> Identified:
    """
    text 是整份文字；first_page 是第一个非空白页的文字，text 本来就是一页的不传；later_pages 是后面各页的，看不到内容的
    （扫描图、乱码）给 None；Word 没有页边界，paged 为假。这几个只用来认签证、报价、结算资料和移交清单的标题，这两种标题
    只看首页：第 1 页是合同封面、第 2 页是「报价单」的，两页连着看会当成「合同名 + 结算书」；移交清单后面可能附着别的材料时
    不算移交清单。首页没有文字、或只有签章水印的，看不出标题，不拿后面页的顶替。

    先认起诉状、仲裁申请书，归「未知」（#572）：文件名常带案由「安装合同纠纷」，正文开头也写着合同名，按下面的
    关键词会认成合同。认错会劝律师移除真正的材料，所以：
    - 文件名写明是审批表的不看这一步；
    - 开头几行里有别的材料标题（整行才算，`pdf_segments.title_type`）时一律不算诉状，文件名写着「诉状」的也以标题
      为准：「安装合同-附起诉状.pdf」里是合同，审批表标题前后的表格里会列「起诉状」；
    - 文件名除了「诉状」还写着别的材料（「起诉状及安装合同.pdf」），标题又看不出时，只归「未知」，不说像诉状；
    - 第一页是没有文字的扫描图（first_page_unread）时，text 开头其实是后面页的，前面的扫描页可能是合同：不凭这个标题
      认诉状；文件名写着「诉状」的只归「未知」，也不说像诉状。
    再认签证、报价、结算资料（`_is_unread_material`），然后按文件名关键词（`_TYPE_KEYWORDS`），认不出时看
    正文标题区：标题写战略 / 框架合同的归战略合同，写「补充协议」的归补充协议（先判战略合同，同
    `_TYPE_KEYWORDS` 的顺序），再看正文开头。
    标题写明是移交清单的（`is_handover_head`，#621），文件名没写别的材料就归「未知」：标题下面列着的材料名称不用来认类型。
    看正文前先去掉签章平台的水印行（`without_watermark_lines`），免得水印把标题挤出标题区和正文开头。
    """
    text = without_watermark_lines(text)
    lines = head_lines(text)
    first_lines = lines if first_page is None else head_lines(without_watermark_lines(first_page))
    handover = is_handover_head(first_lines, later_pages, paged=paged)
    if not _APPROVAL_FILENAME.search(filename):
        head = lines[:3]
        material = next((found for line in head if (found := title_type(line))), None)
        named = _pleading_in_filename(filename)
        if not (first_page_unread or handover) and material is None and (titled := _pleading_in_title(head)):
            return Identified("未知", titled)
        if named and material:
            return Identified(material)
        if named:
            unsure = first_page_unread or _names_another_material(filename)
            return Identified("未知", None if unsure else named)
    # 移交清单里列着的「报价单」「安装合同」不是标题，只看文件名
    unread_title = None if handover else is_unread_head(first_lines, paged=paged)
    if unread_title is None and not handover and is_unread_head(lines) is False:  # 首页看不出：后面页的标题只用来排除
        unread_title = False
    if _is_unread_material(filename, unread_title):
        return Identified(UNREAD_TYPE)
    for keyword, doc_type in _TYPE_KEYWORDS.items():
        if keyword in filename:
            return Identified(doc_type)
    if handover:
        return Identified("未知", is_handover_list=True)
    title = _title_lines(text)
    if _STRATEGIC_TITLE.search(title):
        return Identified("战略合同")
    if _SUPPLEMENT_TITLE in title:
        return Identified("补充协议")
    head = re.sub(r"\s+", "", text)[:_CONTENT_HEAD_CHARS]
    for keyword, doc_type in _CONTENT_KEYWORDS:
        if keyword in head:
            return Identified(doc_type)
    return Identified("未知")


def identify_type(filename: str, text: str = "") -> DocType:
    """只要材料类型时用，口径见 `identify`。"""
    return identify(filename, text).type
