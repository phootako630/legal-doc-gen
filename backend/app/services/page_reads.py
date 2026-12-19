# 系统读过上传材料的哪些页：按需 OCR 节点（agent/nodes.py）据此决定还要识别哪些页，审核工作区（#254）据此给缺失字段
# 列出读过 / 没读过的材料页，两处同一口径。
#
# 「读过」= 这一页有文字，且不是退回去用的扫描文字层（scan_layer：扫描仪识别的字，不算读过这份上传材料，#202）。
# 没读过的常见原因：扫描页因 OCR 页数上限没识别、识别失败，文字版材料里零星的扫描页 / 乱码文字层页（上传解析时已清空）。
# 另有页码列表写进出处时的写法（format_page_ranges）。
from __future__ import annotations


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
