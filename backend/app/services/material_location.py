# 审核工作区的材料定位（#246，规格 #251「材料定位（后端）」）：律师点一个审核字段，右侧「材料」面板跳到哪份上传材料
# 的第几页；以及材料下载接口按会话内的不透明引用找回暂存的文件。
#
# 材料引用：由会话编号与暂存编号单向散列得出。URL 里只出现它，不出现文件名（nginx / uvicorn 访问日志记请求行，
# 文件名常含公司名），也不出现暂存编号——客户端拿不到暂存编号，也不能拿暂存编号来取文件；引用只在本会话的材料里
# 比对，借别的会话的引用对不上任何材料。
#
# 给定位的字段，定位依据 reason 与审核页显示的状态对齐（口径同前端 build-review-fields 的 inferStatus）：
#   normal / ocr_uncertain —— 值回原文命中（verified）、只命中一份材料、有页码、出处是能在材料面板查看的材料（见下）：
#       跳到命中页。
#       扫描件来源的出处由系统补标「（OCR识别，请核实）」，审核页显示「待核实」，照常跳页，记 "ocr_uncertain"（#246）。
#   missing（#254）—— 审核页显示「缺失」：不给页码，附每份上传材料读过 / 没读过的页（口径见 page_reads），
#       能在材料面板查看的材料带材料引用，律师点页码跳过去；打不开的材料也列出，律师知道系统读没读过它。
#   not_found（#254）—— 值回原文没找到（出处「原文未找到，待核实」）：跳到模型在出处里写的那份材料、那一页，
#       不画框——这一页没有找到这个值，框不出任何东西。
#   not_found_unviewable（#254，PR #299 维护者决定第 3 点）—— 原文未找到、又没有可跳的页，按原因 cause 分开提示：
#       cannot_open 出处写的材料在本案里、但材料面板打不开（Word，或暂存开关关闭时的文字版 PDF）；no_page 其余（出处在这份材料
#       后面没写页码、页码超出材料页数、写的材料不在本案材料里或有同名的几份分不清）。
# 冲突、律师确认过的字段不给定位（冲突见 #255），前端没有定位时显示「暂无可查看的材料页」。
# 派生字段、多份材料同等命中的字段（#256）由 locate_noted_fields 另给，见该函数。
# 能在材料面板查看的材料（is_viewable）：暂存了文件的扫描件；暂存开关 TEXT_PDF_STAGING_ENABLED（#245）打开时，另加
# 暂存了的文字版 PDF（#253）。开关关闭时文字版 PDF 与 Word（#247）一样打不开、不给定位，下载接口也取不到。
# 扫描件的判断（按需 OCR 等）仍同时看 is_scanned 与暂存编号，不只凭暂存编号（文字版 PDF 暂存后也有暂存编号）。
# 高亮框由 material_highlight.add_boxes 另补（#252）：只给命中页的定位（normal / ocr_uncertain）搜框，文字页上逐字
# 搜得到坐标的给框（命中多处全部框出），扫描页只给页码（#249）。
from __future__ import annotations

import hashlib
from typing import Any

from app import config
from app.services.anchoring import field_value_kind
from app.services.complaint_renderer import _OPTIONAL_KEYS
from app.services.lawyer_source import is_lawyer_confirmed
from app.services.ocr_source import is_ocr_src
from app.services.page_reads import read_and_unread
from app.services.provenance import cited_file_page, resolve_provenance


def material_ref(run_id: str, file_id: str) -> str:
    """会话内的不透明材料引用；由暂存编号单向散列得出，反推不出暂存编号。"""
    return hashlib.sha256(f"{run_id}:{file_id}".encode()).hexdigest()[:32]


def is_viewable(file: dict) -> bool:
    """
    能在页面上查看的材料（材料面板、材料下载接口、「查看原件」接口与按钮共用这一个判断，#309）：暂存了文件的扫描件；暂存开关 TEXT_PDF_STAGING_ENABLED 打开时，另加暂存了的文字版 PDF
    （#253）。开关按当前值判断：开着时暂存过、后来关掉的文字版 PDF，文件虽还在，也不给查看、不给下载，与开关从未
    打开时一致。Word 不暂存（没有暂存编号），不论开关都打不开（#247）。
    这里只决定能不能查看，与按需 OCR 无关：OCR 仍只认扫描件（同时看 is_scanned 与暂存编号），文字版 PDF 不送 OCR。
    """
    if not file.get("file_id"):
        return False
    return bool(file.get("is_scanned")) or config.TEXT_PDF_STAGING_ENABLED


def find_material(run_id: str, ref: str, files: list[dict]) -> str | None:
    """本会话材料里与引用对应的暂存编号；对不上任何能查看的材料返回 None。"""
    for f in files:
        if is_viewable(f) and material_ref(run_id, f["file_id"]) == ref:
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


def _status(key: str, node: Any) -> str | None:
    """
    审核页显示的状态里，本模块给定位的几种：missing / not_found / located（值命中）；其余（冲突、派生、
    律师确认过、出处说不清来源等）为 None。确定性校验判的冲突在调用方先排除。
    """
    if not isinstance(node, dict) or node.get("derived") or is_lawyer_confirmed(node):
        return None
    value = node.get("value")
    blank = isinstance(value, str) and value.strip() == ""
    # 空白串同缺失（起诉状写【待补充】）；可选句字段为空串是规则判定「不写这句」，不算缺失（同 inferStatus）
    if value is None or (blank and key not in _OPTIONAL_KEYS):
        return "missing"
    src = str(node.get("src") or "")
    # 出处文字写了冲突的，审核页标冲突（同前端 inferStatus），留给 #255
    if "冲突" in src or "不一致" in src:
        return None
    # 原文未找到：verified 为 False，且出处写着「原文未找到」——审核页按出处文字显示「待核实」，两样都在才提示核对，
    # 免得出处被别的规则改写后，面板说「请核对」而字段表显示「正常」
    if node.get("verified") is False and "原文未找到" in src:
        return "not_found"
    page = node.get("page")
    if (
        node.get("verified") is True
        and bool(node.get("source_file"))
        and isinstance(page, int)
        and page >= 1
    ):
        return "located"
    return None


def _reason(node: dict) -> str:
    """
    值命中的字段的定位依据，与审核页显示的状态一致：口径同前端 build-review-fields 的 inferStatus——出处在《文件名》
    之外写了 OCR / 扫描（ocr-source.isOcrSource ↔ is_ocr_src），或写了「待核实」，审核页显示「待核实」→
    "ocr_uncertain"；其余显示「正常」→ "normal"。
    """
    src = str(node.get("src") or "")
    return "ocr_uncertain" if is_ocr_src(src) or "待核实" in src else "normal"


def _material_reads(run_id: str, files: list[dict]) -> list[dict]:
    """缺失字段附的每份上传材料读过 / 没读过的页；能在材料面板查看的带材料引用，其余为 None。"""
    out: list[dict] = []
    for f in files:
        read, unread = read_and_unread(f)
        out.append(
            {
                "name": f.get("filename") or "",
                "material": material_ref(run_id, f["file_id"]) if is_viewable(f) else None,
                "read": read,
                "unread": unread,
            }
        )
    return out


def locate_fields(
    run_id: str, fields: dict, files: list[dict], validations: list[dict]
) -> dict[str, dict]:
    """
    审核字段 key → 材料定位：值命中或原文未找到的为 {material, page, reason}，缺失的为
    {reason: "missing", materials}，原文未找到又没有可跳页的为 {reason: "not_found_unviewable", cause}；
    没有定位的字段不出现。
    """
    by_name: dict[str, list[dict]] = {}
    for f in files:
        by_name.setdefault(f.get("filename") or "", []).append(f)

    def viewable_named(name: str | None) -> dict | None:
        same_name = by_name.get(name or "") or []
        # 升级前的会话可能有同名材料：分不清是哪一份，不定位，免得律师核对错材料
        if len(same_name) != 1 or not is_viewable(same_name[0]):
            return None
        return same_name[0]

    conflicts = _conflict_keys(validations)
    reads: list[dict] | None = None
    out: dict[str, dict] = {}
    for key, node in fields.items():
        status = None if key in conflicts else _status(key, node)
        if status == "missing":
            reads = reads if reads is not None else _material_reads(run_id, files)
            out[key] = {"reason": "missing", "materials": reads}
        elif status == "not_found":
            # 模型在出处里写的材料与页码：值没在原文找到，只能把律师带到模型说的那一页
            # 文件名与页码按同一处引用取：出处引了几份材料时，页码只认紧跟第一份后面写的（PR #299 Codex 评审）
            name, page = cited_file_page(str(node.get("src") or ""))
            cited = by_name.get(name or "") or []
            if len(cited) == 1 and not is_viewable(cited[0]):
                out[key] = {"reason": "not_found_unviewable", "cause": "cannot_open"}
            elif (file := viewable_named(name)) and page is not None and (
                1 <= page <= (file.get("page_count") or 0)
            ):
                out[key] = {
                    "material": material_ref(run_id, file["file_id"]),
                    "page": page,
                    "reason": "not_found",
                }
            else:
                out[key] = {"reason": "not_found_unviewable", "cause": "no_page"}
        elif status == "located":
            file = viewable_named(node["source_file"])
            if file:
                out[key] = {
                    "material": material_ref(run_id, file["file_id"]),
                    "page": node["page"],
                    "reason": _reason(node),
                }
    return out


def _is_same_hit(node: Any) -> bool:
    """
    值同等质量地命中几份材料、系统说不清来源的字段（锚定写回 source_file 为 None、source_candidates 不止一份，
    见 extraction.enrich_provenance）。出处写了冲突、律师确认过、派生、值为空的不算（各有各的显示）。
    """
    if not isinstance(node, dict) or node.get("derived") or is_lawyer_confirmed(node):
        return False
    value = node.get("value")
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return False
    src = str(node.get("src") or "")
    return (
        node.get("verified") is True
        and not node.get("source_file")
        and len(node.get("source_candidates") or []) > 1
        and "冲突" not in src
        and "不一致" not in src
    )


def _same_hit_candidates(run_id: str, key: str, node: dict, files: list[dict]) -> list[dict]:
    """
    同等命中的各份材料：出处文字写了其中一份时它排第一、标 chosen（锚定按模型的出处打破平局选中的，页码与命中
    片段就是字段自己的）；出处里认不出是哪一份时没有 chosen，全部按候选顺序。其余按上传顺序，在各自那份材料里重新锚定一次得出命中页与命中片段（与抽取时同一口径）。
    每份附内部用的 anchor / anchor_literal，交给 material_highlight 搜框后去掉，不进响应。
    """
    names = list(dict.fromkeys(node["source_candidates"]))
    chosen, _ = cited_file_page(str(node.get("src") or ""))
    if chosen in names:
        names.remove(chosen)
        names.insert(0, chosen)
    by_name: dict[str, list[dict]] = {}
    for f in files:
        by_name.setdefault(f.get("filename") or "", []).append(f)
    out: list[dict] = []
    for name in names:
        is_chosen = name == chosen
        same_name = by_name.get(name) or []
        file = same_name[0] if len(same_name) == 1 else None
        if file is None or not is_viewable(file):
            out.append({"name": name, "chosen": is_chosen})  # 打不开、或同名分不清是哪一份：只列名字
            continue
        if is_chosen:
            page, anchor, literal = node.get("page"), node.get("anchor"), node.get("anchor_literal")
        else:
            prov = resolve_provenance(node["value"], f"《{name}》", [file], field_value_kind(key))
            page, anchor, literal = prov.page, prov.matched_text, prov.anchor_literal
        item: dict = {
            "name": name,
            "chosen": is_chosen,
            "material": material_ref(run_id, file["file_id"]),
        }
        if isinstance(page, int) and 1 <= page <= (file.get("page_count") or page):
            item.update(page=page, anchor=anchor, anchor_literal=literal)
        out.append(item)
    return out


def locate_noted_fields(
    run_id: str,
    fields: dict,
    files: list[dict],
    validations: list[dict],
    located: set[str],
) -> dict[str, dict]:
    """
    审核工作区里附说明的两种字段的材料定位（#256）；located 是已有定位的字段（locate_fields 的结果），不再给：
      derived  —— 派生字段（违约金、起算日、管辖法院等，按律师确认的规则推出）：不跳页，材料面板提示在预览页核对。
                  律师确认过的派生字段不算（出处已是律师写的）。
      same_hit —— 值同等质量地命中几份材料：系统按模型的出处选了一份，不是原文核实出来的；列出各份候选材料
                  {reason: "same_hit", candidates: [{name, chosen, material, page, anchor, anchor_literal}]}，律师逐份切换查看。
    确定性校验判为冲突的字段两种都不给（冲突来源见 #255）。
    """
    conflicts = _conflict_keys(validations)
    out: dict[str, dict] = {}
    for key, node in fields.items():
        if key in located or key in conflicts or not isinstance(node, dict):
            continue
        if node.get("derived") and not is_lawyer_confirmed(node):
            out[key] = {"reason": "derived"}
        elif _is_same_hit(node):
            out[key] = {
                "reason": "same_hit",
                "candidates": _same_hit_candidates(run_id, key, node, files),
            }
    return out
