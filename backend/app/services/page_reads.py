# 系统读过上传材料的哪些页：审核工作区（#254）据此给缺失字段列出读过 / 没读过的材料页，按需 OCR 节点（agent/nodes.py）
# 据此判断目标条款是否已在重新识别的页里找到。
#
# 「读过」= 这一页有文字，且不是退回去用的扫描文字层（scan_layer：扫描仪识别的字，不算读过这份上传材料，#202）。
# 只要有字就算：文字版 PDF 的页字数再少也是原文（签章页、分隔页）。决定哪些页还要 OCR、页数上限用完时还有没有
# 没读的页、下「合同已全文读完」的结论时，known_pages 用更严的口径（至少 SCANNED_PAGE_TEXT_THRESHOLD 个字）：
# OCR 只回来页码、残句的页不能证明那页没有条款。按目录判「条款部分读完」（nodes._toc_clause_sections_read）
# 仍用本口径：分隔页 OCR 只有几个字，改严会让这条规则不再成立，规则本身待律师确认，不随口径改。
# 没读过的常见原因：扫描页因 OCR 页数上限没识别、识别失败，文字版材料里零星的扫描页 / 乱码文字层页（上传解析时已清空）。
# 另有页码列表写进出处时的写法（format_page_ranges）。
from __future__ import annotations

from app.config import SCANNED_PAGE_TEXT_THRESHOLD


def is_read(page: dict) -> bool:
    """这一页读到了：有文字，且不是退回去用的扫描文字层。"""
    return bool((page.get("text") or "").strip()) and not page.get("scan_layer")


def read_and_unread(file: dict) -> tuple[list[int], list[int]]:
    """一份上传材料读过的页码与没读过的页码（各自升序）。页数没记时按 pages 里最大的页码算。"""
    pages = [p for p in file.get("pages") or [] if isinstance(p, dict) and isinstance(p.get("page"), int)]
    total = file.get("page_count") or max((p["page"] for p in pages), default=0)
    read = {p["page"] for p in pages if is_read(p)}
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
    """已有文字（文字层或已 OCR）的页：页码 → 页。退回去用的扫描文字层页不算，仍要 OCR。"""
    return {
        p["page"]: p
        for p in f.get("pages") or []
        if len((p.get("text") or "").strip()) >= SCANNED_PAGE_TEXT_THRESHOLD and not p.get("scan_layer")
    }


def fully_read(f: dict) -> bool:
    """
    扫描合同的每一页都已有文字（退回去用的扫描文字层页不算）。「有文字」按 `known_pages` 的严格口径：
    OCR 只回来「- 3 -」这类页码或残句的页不算读到，否则会误写「合同已全文读完」、管辖按未约定处理（宁缺勿造）。
    """
    total = f.get("page_count") or 0
    known = known_pages(f)
    return bool(total) and all(n in known for n in range(1, total + 1))
