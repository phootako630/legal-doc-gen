# 出处定位：把抽取值回原文逐页锚定，算出「来自哪个文件的第几页」，供律师回溯。
#
# 设计意图（对应 AGENTS.md「出处可追溯」）：
#   页码不信 LLM 自述，而是用确定性锚定（anchoring.anchor_value）逐页比对得出，
#   命中失败则页码为 None（配合 confidence 降权标「待核实」，不伪造页码）。
#   纯函数、可单测、不调用 LLM。
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from app.services.anchoring import AnchorQuality, ValueKind, anchor_value, document_for
from app.services.confidence import SourceChannel

# 从 src 文本里取出第一个《文件名》，用于优先在该来源文件内定位
_SRC_FILE_RE = re.compile(r"《([^》]+)》")
# src 里模型写的页码「第5页」：值在多页都能命中时优先这一页，出处文字与按钮页码才一致（#120）。
# 只认《文件名》之外的：文件名里也可能有「第2页」（#122 评审）
SRC_PAGE_RE = re.compile(r"第\s*(\d+)\s*页")
# 按《…》切开 src：奇数段是文件名引用，偶数段是位置描述
_SRC_SPLIT_RE = re.compile(r"(《[^》]*》)")
# src 位置描述里的签章类位置（#353）：「签章页」「盖章页」「签署页」「签字页」，以及「盖章处」「签章栏」这类写法
_SEAL_SPOT_RE = re.compile(r"(?:签章|盖章|签署|签字)[页处栏]")
# 命中页文字里的盖章字样（#353 维护者决定：「盖章」「签章」「（章）」）。去掉空白后找：OCR 常在字间插空格，
# 括号全角半角都认
_SEAL_WORD_RE = re.compile(r"盖章|签章|[（(]章[）)]")
_SPACE_RE = re.compile(r"\s+")

# 锚定质量排序：精确 > 模糊 > 未命中
_QUALITY_RANK: dict[str, int] = {"exact": 2, "fuzzy": 1, "none": 0}


@dataclass(frozen=True)
class Provenance:
    """单个字段值的出处定位结果。"""

    filename: str | None = None  # 命中所在文件名（None 表示未命中）
    page: int | None = None  # 命中所在页码（1 起；None 表示未命中或无分页信息）
    channel: SourceChannel = "text"  # 来源通道：命中于扫描件→ocr，否则 text
    anchor_quality: AnchorQuality = "none"
    matched_text: str | None = None  # 命中片段（用于前端高亮/反幻觉比对）
    # 命中片段是否按字面出现在原文里（AnchorResult.literal）；等价命中（金额、日期、台数、条款号）为 False
    anchor_literal: bool = False
    # 与最佳命中同等质量命中的全部文件（#150 评审）：不止一份时，选哪份是按模型写的 src 打破平局，
    # 不是原文核实出的来源
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Hit:
    """resolve_provenance 内部的一处命中：排序要用的几项 + 出处。"""

    quality: int  # 锚定质量（_QUALITY_RANK）
    is_preferred: int  # 是否 src 引用的文件
    file_idx: int  # 文件在排序后的位置（同名文件也分得开）
    sealed: bool  # 命中页有盖章字样（#353）
    prov: Provenance


def _src_filename(src: str | None) -> str | None:
    """从 src（如「《安装合同.pdf》第3条」）里取出被引用的文件名。"""
    if not src:
        return None
    m = _SRC_FILE_RE.search(src)
    return m.group(1) if m else None


def src_page(src: str | None) -> int | None:
    """src 里模型写的页码（「《合同.pdf》第5页盖章页」→ 5），不看文件名里的；没写返回 None。"""
    for i, part in enumerate(_SRC_SPLIT_RE.split(src or "")):
        if i % 2 == 0 and (m := SRC_PAGE_RE.search(part)):
            return int(m.group(1))
    return None


def cited_file_page(src: str | None) -> tuple[str | None, int | None]:
    """
    src 里第一个《文件名》和紧跟它的页码：页码只在这个文件名之后、下一个《之前的那段里找（「《甲.pdf》封面；
    《乙.pdf》第2页」→（甲.pdf，None）），不把后一份材料的页码算到前一份上。没有文件名返回 (None, None)。
    """
    parts = _SRC_SPLIT_RE.split(src or "")
    if len(parts) < 3:
        return None, None
    name = _src_filename(parts[1])
    m = SRC_PAGE_RE.search(parts[2])
    return name, int(m.group(1)) if m else None


def replace_src_page(src: str, page: int) -> str:
    """把 src 位置描述里的第一个「第N页」改成 page，文件名引用原样保留。"""
    parts = _SRC_SPLIT_RE.split(src)
    for i in range(0, len(parts), 2):
        if SRC_PAGE_RE.search(parts[i]):
            parts[i] = SRC_PAGE_RE.sub(f"第{page}页", parts[i], count=1)
            break
    return "".join(parts)


def cited_spots(src: str | None) -> str:
    """
    src 里说第一个《文件名》那份材料的位置描述：文件名前后那两段（「《合同.pdf》签章页；《审批表.pdf》第1页」→「签章页；」），
    没写文件名时是整段。后面的《文件名》及其位置说的是别的材料，不算（与 cited_file_page 同口径）。
    """
    parts = _SRC_SPLIT_RE.split(src or "")
    return parts[0] + (parts[2] if len(parts) >= 3 else "")


def _cites_seal_spot(src: str | None) -> bool:
    """
    src 的位置描述（cited_spots）是不是没写页码的签章类位置（「《合同.pdf》签章页」「盖章页甲方」，#353）：
    「《甲.pdf》封面；《乙.pdf》签章页」不算甲的签章页，文件名里的字样不算；「《合同.pdf》签章页；《审批表.pdf》第1页」
    的第 1 页说的是审批表，不算合同写了页码。
    """
    spots = cited_spots(src)
    return bool(_SEAL_SPOT_RE.search(spots)) and not SRC_PAGE_RE.search(spots)


def src_for_candidate(src: str | None, filename: str) -> str:
    """
    给同等命中的另一份候选材料 filename 重新锚定用的出处（material_location，#398 评审）：src 说的是别的那份材料，
    这里只借它的签章类位置（_cites_seal_spot），这一份照样按 #353 取有盖章字样的页，与锚定选中的那份同一口径；
    页码不借——那是 src 写的那一份的页码，不是这一份的。模型写的就是 filename 时直接用模型的出处，不经这里。
    """
    return f"《{filename}》{cited_spots(src) if _cites_seal_spot(src) else ''}"


def _has_seal_words(text: str) -> bool:
    """页文字里有没有盖章字样（「甲方（盖章）」「签章：」「（章）」）。"""
    return bool(_SEAL_WORD_RE.search(_SPACE_RE.sub("", text)))


def _file_pages(file: dict) -> list[dict]:
    """取文件的逐页文本；无 pages 时退化为整份文本作单页（页码未知→page=None）。"""
    pages = file.get("pages") or []
    if pages:
        return pages
    text = file.get("text") or ""
    return [{"page": None, "text": text}] if text else []


def resolve_provenance(
    value: str | float | None,
    src: str | None,
    files: list[dict],
    kind: ValueKind = "text",
) -> Provenance:
    """
    在各文件逐页锚定 value，返回最佳命中的出处（文件名 + 页码 + 通道 + 质量）。

    命中排序：先按锚定质量（exact>fuzzy），同质量优先 src 引用的文件，其中再优先 src 写的
    那一页（值在封面和盖章页都出现时，模型说第 5 页就取第 5 页，#120），
    再按文件出现顺序、页码升序。src 没写文件名时，只有值仅出现在一份文件里（文件能唯一确定）
    才按 src 写的页优先；否则「第 5 页」说不清是哪份文件的，不据此挑页。
    src 没写页码、位置写的是「签章页」「盖章页」这类签章类位置时（_cites_seal_spot，#353），文件照上面选，
    页改按 _seal_page_hit 挑：有盖章字样的页优先，都没有取命中的最后一页，不取名称第一次出现的封面。
    kind 是值的种类（`anchoring.field_value_kind`，台数传 "qty"、条款位置传 "clause_no"、编号代码传 "code"、合同总价等四栏金额
    传 "amount_*"），原样交给 `anchor_value`；条款位置另把同一份文件的全文一并传过去。
    value 为空或全部未命中 → Provenance()（page/filename 皆 None，quality=none）。
    """
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return Provenance()

    preferred = _src_filename(src)
    cited_page = src_page(src)
    # 把 src 引用的文件排到最前，其余保持原序
    ordered = sorted(
        files,
        key=lambda f: 0 if preferred and f.get("filename") == preferred else 1,
    )

    # 先收集全部命中（文件少、逐页比对便宜），再按排序键挑：需要知道值出现在几份文件里
    hits: list[_Hit] = []
    for idx, file in enumerate(ordered):
        fname = file.get("filename")
        is_preferred = 1 if preferred and fname == preferred else 0
        channel: SourceChannel = "ocr" if file.get("is_scanned") else "text"
        pages = _file_pages(file)
        # 条款位置的上级条号、组合位置的后几段可以在同一份文件的别的页（见 clause_no.find_clause_parts）
        document = document_for(kind, pages)
        for pg in pages:
            text = pg.get("text", "")
            result = anchor_value(value, text, kind, document)
            if not result.hit:
                continue
            hits.append(_Hit(
                _QUALITY_RANK[result.quality],
                is_preferred,
                idx,
                _has_seal_words(text),
                Provenance(
                    filename=fname,
                    page=pg.get("page"),
                    channel=channel,
                    anchor_quality=result.quality,
                    matched_text=result.matched_text,
                    anchor_literal=result.literal,
                ),
            ))
    if not hits:
        return Provenance()

    single_file = len({h.prov.filename for h in hits}) == 1

    def on_cited(h: _Hit) -> int:
        if cited_page is None or h.prov.page != cited_page:
            return 0
        return 1 if h.is_preferred or (preferred is None and single_file) else 0

    # max 遇到并列取第一个：同等条件下仍按文件顺序、页码升序。选文件的键（_rank）与 _seal_page_hit 共用
    best = max(hits, key=lambda h: (*_rank(h), on_cited(h)))
    if _cites_seal_spot(src):
        best = _seal_page_hit(hits, best)
    tied = tuple(dict.fromkeys(h.prov.filename for h in hits if h.quality == best.quality and h.prov.filename))
    return replace(best.prov, candidates=tied)


def _rank(h: _Hit) -> tuple[int, int]:
    """
    选哪份文件的排序键：先锚定质量，再看是不是 src 引用的文件。resolve_provenance 的 max 在它后面再加挑页的键
    （on_cited：src 写的那一页）；_seal_page_hit 判断「同等命中」只用它，不看 on_cited——签章类位置没写页码，
    出处里别的材料的页码不是这一份的（_cites_seal_spot）。以后加选文件的键加在这里，两处一起变。
    """
    return h.quality, h.is_preferred


def _seal_page_hit(hits: list[_Hit], first: _Hit) -> _Hit:
    """
    出处写签章类位置、没写页码时（#353 维护者决定）：在 first 那份文件里与它同等（_rank 相同）的命中中，取有盖章字样的页；
    都没有时取命中的最后一页。文件仍按原排序选（first 所在的那份），只换页：名称常在封面「甲方：××」先出现，
    盖章所在的页在后面。有盖章字样的页不止一页时取最后一页（正文「双方签字盖章后生效」可能在前面的条款页）。
    """
    same = [h for h in hits if h.file_idx == first.file_idx and _rank(h) == _rank(first)]
    sealed = [h for h in same if h.sealed]
    return max(sealed or same, key=lambda h: h.prov.page or 0)
