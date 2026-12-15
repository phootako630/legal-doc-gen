# 审核工作区的材料定位（#246，规格 #251「材料定位（后端）」）：律师点一个审核字段，右侧「材料」面板跳到哪份上传材料
# 的第几页；以及材料下载接口按会话内的不透明引用找回暂存的文件。
#
# 材料引用：由会话编号与暂存编号单向散列得出。URL 里只出现它，不出现文件名（nginx / uvicorn 访问日志记请求行，
# 文件名常含公司名），也不出现暂存编号——客户端拿不到暂存编号，也不能拿暂存编号来取文件；引用只在本会话的材料里
# 比对，借别的会话的引用对不上任何材料。
#
# 本片只给值回原文命中的字段定位：值回原文命中（verified）、只命中一份材料、有页码、出处是暂存了文件的扫描件。
# 能否定位按结构化出处判断；定位依据 reason 与审核页显示的状态对齐（#246 维护者决定）：扫描件来源的出处由系统补标
# 「（OCR识别，请核实）」，审核页显示「待核实」，这类字段照常跳页，reason 记 "ocr_uncertain"；审核页显示「正常」的
# 记 "normal"。显示什么提示留给 #254。
# 缺失、原文未找到、冲突、多份同等命中、派生、律师确认过的字段都不给定位，各由后续票补（#254–#256），
# 前端没有定位时显示「暂无可查看的材料页」。文字版材料（#245 暂存、#253 显示）同样暂不定位：扫描件的判断同时看
# is_scanned 与暂存编号，不只凭暂存编号（文字版 PDF 暂存后也有暂存编号）。
# 高亮框由 material_highlight.add_boxes 另补（#252）：文字页上逐字搜得到坐标的给框（命中多处全部框出），扫描页只给
# 页码（#249）。
from __future__ import annotations

import hashlib
from typing import Any

from app.services.lawyer_source import is_lawyer_confirmed
from app.services.ocr_source import is_ocr_src


def material_ref(run_id: str, file_id: str) -> str:
    """会话内的不透明材料引用；由暂存编号单向散列得出，反推不出暂存编号。"""
    return hashlib.sha256(f"{run_id}:{file_id}".encode()).hexdigest()[:32]


def _viewable(file: dict) -> bool:
    """能在材料面板查看的材料：扫描件且暂存了文件（条件同查看原件接口）。"""
    return bool(file.get("is_scanned") and file.get("file_id"))


def find_material(run_id: str, ref: str, files: list[dict]) -> str | None:
    """本会话材料里与引用对应的暂存编号；对不上任何能查看的材料返回 None。"""
    for f in files:
        if _viewable(f) and material_ref(run_id, f["file_id"]) == ref:
            return f["file_id"]
    return None


def _conflict_keys(validations: list[dict]) -> set[str]:
    """确定性校验判为冲突的字段（口径同前端 build-review-fields 的 collectConflictKeys）。"""
    keys: set[str] = set()
    for v in validations:
        if not isinstance(v, dict) or not v.get("is_conflict"):
            continue
        keys.update(v.get("related_fields") or [])
        if v.get("key") == "qty_consistency":
            keys.add("elevator_qty")
    return keys


def _locatable(node: Any) -> bool:
    """值回原文命中、出处唯一且有页码的字段（审核页显示「正常」或扫描件补标的「待核实」）。"""
    if not isinstance(node, dict) or node.get("derived") or is_lawyer_confirmed(node):
        return False
    src = str(node.get("src") or "")
    # 出处文字写了冲突的，审核页标冲突（同前端 inferStatus），留给 #255
    if "冲突" in src or "不一致" in src:
        return False
    page = node.get("page")
    return (
        node.get("verified") is True
        and bool(node.get("source_file"))
        and isinstance(page, int)
        and page >= 1
    )


def _reason(node: dict) -> str:
    """
    定位依据，与审核页显示的状态一致：口径同前端 build-review-fields 的 inferStatus——出处在《文件名》之外写了
    OCR / 扫描（ocr-source.isOcrSource ↔ is_ocr_src），或写了「待核实」，审核页显示「待核实」→ "ocr_uncertain"；
    其余显示「正常」→ "normal"。缺失、冲突的字段在 _locatable 已排除，不到这里。
    """
    src = str(node.get("src") or "")
    return "ocr_uncertain" if is_ocr_src(src) or "待核实" in src else "normal"


def locate_fields(
    run_id: str, fields: dict, files: list[dict], validations: list[dict]
) -> dict[str, dict]:
    """审核字段 key → 材料定位 {material, page, reason}；没有定位的字段不出现。"""
    by_name: dict[str, list[dict]] = {}
    for f in files:
        by_name.setdefault(f.get("filename") or "", []).append(f)
    conflicts = _conflict_keys(validations)
    out: dict[str, dict] = {}
    for key, node in fields.items():
        if key in conflicts or not _locatable(node):
            continue
        same_name = by_name.get(node["source_file"]) or []
        # 升级前的会话可能有同名材料：分不清是哪一份，不定位，免得律师核对错材料
        if len(same_name) != 1 or not _viewable(same_name[0]):
            continue
        out[key] = {
            "material": material_ref(run_id, same_name[0]["file_id"]),
            "page": node["page"],
            "reason": _reason(node),
        }
    return out
