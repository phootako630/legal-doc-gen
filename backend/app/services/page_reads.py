# 系统读过上传材料的哪些页：审核工作区（#254）据此给缺失字段列出读过 / 没读过的材料页，按需 OCR 节点（agent/nodes.py）
# 据此判断目标条款是否已在重新识别的页里找到。
#
# 「读过」= 这一页有文字，且不是退回去用的扫描文字层（scan_layer：扫描仪识别的字，不算读过这份上传材料，#202）。
# 只要有字就算：文字版 PDF 的页字数再少也是原文（签章页、分隔页）。决定哪些页还要 OCR、页数上限用完时还有没有
# 没读的页、下「合同已全文读完」的结论时，known_pages 用更严的口径（至少 SCANNED_PAGE_TEXT_THRESHOLD 个字）：
# OCR 只回来页码、残句的页不能证明那页没有条款。按目录判「条款部分读完」（nodes._toc_clause_sections_read）
# 仍用本口径（没认全的页除外，is_fully_read）：分隔页 OCR 只有几个字，改严会让这条规则不再成立，
# 规则本身待律师确认，不随口径改。
# 空白页（页面上看不到字迹、没送识别，`nodes._ocr_pages` 标 blank）没有文字，但算读过，各处口径都一样（#570）。
# 有几份合同时，认本案合同识别的开头几页另存在 head_pages（services/case_contract.py，#369），也算已有文字的页。
# 没读过的常见原因：扫描页因 OCR 页数上限没识别、识别失败，文字版材料里零星的扫描页 / 乱码文字层页（上传解析时已清空）。
# 另有页码列表写进出处时的写法（format_page_ranges），以及合同哪几页没读到、为什么（page_failure_note / page_failures）。
from __future__ import annotations

import re

from app.config import SCANNED_PAGE_TEXT_THRESHOLD
from app.services.doc_types import UNREAD_TYPE


def is_read(page: dict) -> bool:
    """这一页读到了：有文字，且不是退回去用的扫描文字层；或是空白页。"""
    return bool(page.get("blank")) or bool((page.get("text") or "").strip()) and not page.get("scan_layer")


def is_fully_read(page: dict) -> bool:
    """读到了，而且不是只认出页码、页眉、残句（重新识别时标了 partial，`ocr_engine.page_under_read`）。"""
    return is_read(page) and not page.get("partial")


def text_pages(f: dict) -> list[dict]:
    """pages 加上认本案合同时识别、还没并进去的开头几页；同一页已有原文的用原文，只有扫描文字层的换成识别的。"""
    pages = f.get("pages") or []
    if not f.get("head_pages"):
        return pages
    read = {p["page"]: p for p in pages if is_read(p)}
    merged = {**{p["page"]: p for p in pages}, **{p["page"]: p for p in f["head_pages"]}, **read}
    return [merged[n] for n in sorted(merged)]


def read_and_unread(file: dict) -> tuple[list[int], list[int]]:
    """
    一份上传材料读过的页码与没读过的页码（各自升序）。页数没记时按 pages 里最大的页码算。
    不读的类型（#609）每页都算没读过。
    """
    pages = [p for p in text_pages(file) if isinstance(p, dict) and isinstance(p.get("page"), int)]
    total = file.get("page_count") or max((p["page"] for p in pages), default=0)
    read = {p["page"] for p in pages if is_fully_read(p) and file.get("identified_type") != UNREAD_TYPE}
    return (
        [n for n in range(1, total + 1) if n in read],
        [n for n in range(1, total + 1) if n not in read],
    )


def format_page_ranges(pages: list[int]) -> str:
    """页码写成连续区间，供出处里「第……页」用：[3, 21, 22, 23, 24, 25] →「3、21–25」，[7, 8] →「7–8」。"""
    runs: list[list[int]] = []
    for n in sorted(set(pages)):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return "、".join(str(a) if a == b else f"{a}–{b}" for a, b in runs)


def known_pages(f: dict) -> dict[int, dict]:
    """已有文字（文字层或已 OCR）的页与看过的空白页：页码 → 页。退回去用的扫描文字层页、没认全的页不算，仍要 OCR。"""
    return {
        p["page"]: p
        for p in text_pages(f)
        if (p.get("blank") or len((p.get("text") or "").strip()) >= SCANNED_PAGE_TEXT_THRESHOLD) and is_fully_read(p)
    }


def has_known_text(f: dict) -> bool:
    """至少有一页认出了正文（`known_pages` 的口径，空白页不算）：一页正文都没有，说明不了合同里有没有某条款。"""
    return any(not p.get("blank") for p in known_pages(f).values())


def fully_read(f: dict) -> bool:
    """
    扫描合同的每一页都已有文字（退回去用的扫描文字层页不算，空白页算读过，但不能全是空白页）。「有文字」按 `known_pages` 的严格口径：
    OCR 只回来「- 3 -」这类页码或残句的页不算读到，否则会误写「合同已全文读完」、管辖按未约定处理（宁缺勿造）。
    """
    total = f.get("page_count") or 0
    known = known_pages(f)
    return bool(total) and all(n in known for n in range(1, total + 1)) and has_known_text(f)


# 合同有页识别失败、或上传材料取不到而没读到时，没读到的字段出处里带这句（agent/nodes.py 用 page_failure_note 写入，#406）：
# 与页数用完一样不下「合同未约定」的结论，起诉状【待补充】后写明哪份合同（主合同还是战略合同）、哪几页。
# 文件名自带书名号（「《电梯安装合同》扫描件.pdf」）时，里层写成单书名号，免得外层提前收尾、整句读不出来
_PAGE_FAILURE_RE = re.compile(r"《[^》]*》(?:第[\d、–]+页|全部页)因(?:识别失败|上传材料取不到)没有读到")
_INNER_TITLE_MARKS = str.maketrans("《》", "〈〉")


def page_failure_note(filename: str, pages: list[int], lost: bool = False) -> str:
    """「《安装合同.pdf》第3–4页因识别失败没有读到」；lost 是上传材料取不到。页码不知道时写「全部页」。"""
    where = f"第{format_page_ranges(pages)}页" if pages else "全部页"
    name = filename.translate(_INNER_TITLE_MARKS)
    return f"《{name}》{where}因{'上传材料取不到' if lost else '识别失败'}没有读到"


def page_failures(src: object) -> str:
    """出处里写明的没读到的页与原因：「《安装合同.pdf》第3–4页因识别失败没有读到」，几份合同的以「；」相连；没有返回空串。"""
    return "；".join(_PAGE_FAILURE_RE.findall(str(src or "")))
