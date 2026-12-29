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
#       cannot_open 出处写的材料在本案里、但材料面板打不开（暂存开关关闭时的文字版 PDF；Word 改为显示解析文字，#247）；no_page 其余（出处在这份材料
#       后面没写页码、页码超出材料页数、写的材料不在本案材料里或有同名的几份分不清）。
#   conflict（#255）—— 审核页显示「冲突」（确定性校验判的冲突，或出处文字写了冲突 / 不一致）：不给单一页，按来源列出
#       sources，材料面板分成小标签逐个切换。来源字段由 conflict_options.source_fields_of 给出（台数取审批表 / 合同 /
#       验收报告三个来源字段，其余取字段自身），与断点候选的结构化来源同一口径；每个来源按上面的口径单独定位
#       （值命中 → 命中页，原文未找到 → 出处写的页），定不到页的来源只给字段 key，材料面板显示它的出处文字。
# 律师确认过的字段不给定位，前端没有定位时显示「暂无可查看的材料页」。
# 派生字段、多份材料同等命中的字段（#256）由 locate_noted_fields 另给，见该函数。
# 能在材料面板查看的材料（is_viewable）：暂存了文件的扫描件；暂存开关 TEXT_PDF_STAGING_ENABLED（#245）打开时，另加
# 暂存了的文字版 PDF（#253）。开关关闭时文字版 PDF 打不开、不给定位，下载接口也取不到。Word 不在此列，见下。
# 扫描件的判断（按需 OCR 等）仍同时看 is_scanned 与暂存编号，不只凭暂存编号（文字版 PDF 暂存后也有暂存编号）。
# Word（#247）走独立分支（services/word_material）：值命中、原文未找到的定位带 word（材料面板显示解析出的文字，
# 值命中的标出位置），页码固定为 1；缺失字段的材料列表里 Word 带引用、标 word。is_viewable 不变（只管 PDF）。
# 高亮框由 material_highlight.add_boxes 另补（#252）：只给命中页的定位（normal / ocr_uncertain）搜框，文字页上逐字
# 搜得到坐标的给框（命中多处全部框出），扫描页只给页码（#249）。
from __future__ import annotations

import hashlib
from collections.abc import Iterable
from typing import Any

from app import config
from app.services.anchoring import field_value_kind
from app.services.complaint_renderer import _OPTIONAL_KEYS
from app.services.conflict_options import source_fields_of
from app.services.derived_fields import CITE_FIELD, RULE_SOURCE, derived_source
from app.services.extraction import model_cited_file, model_cited_src
from app.services.lawyer_source import is_lawyer_confirmed
from app.services.ocr_source import is_ocr_src
from app.services.page_reads import read_and_unread
from app.services.provenance import (
    cited_file_page,
    resolve_provenance,
    src_for_candidate,
)
from app.services.word_material import is_word, word_location, word_ref_of


def material_ref(run_id: str, file_id: str) -> str:
    """会话内的不透明材料引用；由暂存编号单向散列得出，反推不出暂存编号。"""
    return hashlib.sha256(f"{run_id}:{file_id}".encode()).hexdigest()[:32]


def is_viewable(file: dict) -> bool:
    """
    能在页面上查看的材料（材料面板与材料下载接口共用这一个判断，#309）：暂存了文件的扫描件；暂存开关 TEXT_PDF_STAGING_ENABLED 打开时，另加暂存了的文字版 PDF
    （#253）。开关按当前值判断：开着时暂存过、后来关掉的文字版 PDF，文件虽还在，也不给查看、不给下载，与开关从未
    打开时一致。Word 不暂存（没有暂存编号），这里不认；材料面板显示它的解析文字，另由 services/word_material 判断（#247）。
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


def merged_materials(run_id: str, files: list[dict]) -> list[dict]:
    """
    从合并文件拆出的材料（services/pdf_split）与它们在合并文件里的位置。律师手里的是合并文件，核对时要按合并文件
    的页码翻；出处与材料面板仍按拆出的材料编页码，前端用这里的原页码换算。
    """
    return [
        {
            "name": f.get("filename") or "",
            "material": material_ref(run_id, f["file_id"]) if is_viewable(f) else None,
            "merged_name": origin["filename"],
            "pages": origin["pages"],
        }
        for f in files
        if (origin := f.get("origin"))
    ]


def _viewable_named(name: str | None, files: list[dict]) -> dict | None:
    """
    出处写的文件名对应的那一份上传材料，且能在材料面板查看（is_viewable）；没有、打不开、或同名的有几份时 None
    ——升级前的会话可能有同名材料，分不清是哪一份就不定位，免得律师核对错材料。
    """
    same_name = [f for f in files if (f.get("filename") or "") == (name or "")]
    if len(same_name) != 1 or not is_viewable(same_name[0]):
        return None
    return same_name[0]


def _page_within(file: dict, page: object, *, trust_unknown_count: bool) -> bool:
    """
    page 是不是这份材料里的页（1 起、不超过页数）。状态里页数为 0 表示没记下（旧会话；分析请求曾漏传 page_count）：
      trust_unknown_count=False —— 页码是模型在出处里写的（原文未找到跳页）：可能写错，页数不知道时无从核对，不给页；
      trust_unknown_count=True  —— 页码是值回原文锚定命中的页（多份材料同等命中、派生字段沿用上游出处），本就在材料
                                    之内：页数只在知道时核对，不知道时照样给。
    """
    if not isinstance(page, int) or page < 1:
        return False
    count = file.get("page_count") or 0
    if count == 0:
        return trust_unknown_count
    return page <= count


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
    审核页显示的状态里，本模块给定位的几种：missing / not_found / located（值命中）/ conflict（出处文字写了冲突）；
    其余（派生、律师确认过、出处说不清来源等）为 None。确定性校验判的冲突在调用方先排除。
    """
    if not isinstance(node, dict) or node.get("derived") or is_lawyer_confirmed(node):
        return None
    value = node.get("value")
    blank = isinstance(value, str) and value.strip() == ""
    # 空白串同缺失（起诉状写【待补充】）；可选句字段为空串是规则判定「不写这句」，不算缺失（同 inferStatus）
    if value is None or (blank and key not in _OPTIONAL_KEYS):
        return "missing"
    src = str(node.get("src") or "")
    # 出处文字写了冲突的，审核页标冲突（同前端 inferStatus）
    if "冲突" in src or "不一致" in src:
        return "conflict"
    return _hit_status(node, src)


def _hit_status(node: dict, src: str) -> str | None:
    """值有没有在原文里命中：not_found（原文未找到）/ located（命中、有页）/ None（说不清）。"""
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
        entry = {
            "name": f.get("filename") or "",
            "material": material_ref(run_id, f["file_id"]) if is_viewable(f) else None,
            "read": read,
            "unread": unread,
        }
        if word := word_ref_of(run_id, f, files):
            entry.update(material=word, word=True)  # Word：面板显示解析出的文字（#247）
        out.append(entry)
    return out


def locate_fields(
    run_id: str,
    fields: dict,
    files: list[dict],
    validations: list[dict],
    candidate_keys: Iterable[str] = (),
) -> dict[str, dict]:
    """
    审核字段 key → 材料定位：值命中或原文未找到的为 {material, page, reason}，缺失的为
    {reason: "missing", materials}，原文未找到又没有可跳页的为 {reason: "not_found_unviewable", cause}，
    冲突的为 {reason: "conflict", sources}；没有定位的字段不出现。
    candidate_keys 是当前断点里带候选的字段：同样按来源列出（如台数确认断点停在校验之前，台数还没被校验判为
    冲突），断点界面按候选的 source_fields 取来源（PR #310 维护者决定第 1 点）。
    """
    by_name: dict[str, list[dict]] = {}
    for f in files:
        by_name.setdefault(f.get("filename") or "", []).append(f)

    def page_of(status: str | None, node: dict) -> dict | None:
        """值命中或原文未找到的字段跳到哪一页；原文未找到又没有可跳页的给原因；其余 None。"""
        if status == "not_found":
            # 模型在出处里写的材料与页码：值没在原文找到，只能把律师带到模型说的那一页
            # 文件名与页码按同一处引用取：出处引了几份材料时，页码只认紧跟第一份后面写的（PR #299 Codex 评审）
            name, page = cited_file_page(str(node.get("src") or ""))
            cited = by_name.get(name or "") or []
            if len(cited) == 1 and is_word(cited[0]):
                # Word 只有一「页」（整份解析文字），出处写的页码不用核对（#247）
                return {**word_location(run_id, cited[0], files, node, "not_found"), "name": name}
            if len(cited) == 1 and not is_viewable(cited[0]):
                return {"reason": "not_found_unviewable", "cause": "cannot_open"}
            # 页码是模型写的：页数不知道时无从核对，不跳（见 _page_within）
            if (file := _viewable_named(name, files)) and _page_within(
                file, page, trust_unknown_count=False
            ):
                return {
                    "material": material_ref(run_id, file["file_id"]),
                    "page": page,
                    "reason": "not_found",
                    "name": name,
                }
            return {"reason": "not_found_unviewable", "cause": "no_page"}
        if status == "located":
            file = _viewable_named(node["source_file"], files)
            same_name = by_name.get(node["source_file"]) or []
            if not file and len(same_name) == 1 and is_word(same_name[0]):
                word = word_location(run_id, same_name[0], files, node, _reason(node))
                return {**word, "name": node["source_file"]}
            if file:
                return {
                    "material": material_ref(run_id, file["file_id"]),
                    "page": node["page"],
                    "reason": _reason(node),
                    "name": node["source_file"],
                }
        return None

    def conflict_sources(key: str) -> list[dict]:
        """冲突字段的各个来源：能跳页的带材料、页码，定不到页的只给字段 key；没有值的来源不列。"""
        sources: list[dict] = []
        for source_key in source_fields_of(key):
            node = fields.get(source_key)
            if not isinstance(node, dict) or _status(source_key, node) == "missing":
                continue
            # 来源字段自己也可能是冲突字段（台数三个来源都在台数校验里）：按值有没有命中定位，不看冲突
            hit = (
                None
                if node.get("derived") or is_lawyer_confirmed(node)
                else page_of(_hit_status(node, str(node.get("src") or "")), node)
            )
            sources.append(
                {"field": source_key, **hit}
                if hit and "page" in hit
                else {"field": source_key}
            )
        return sources

    conflicts = _conflict_keys(validations) | set(candidate_keys)
    reads: list[dict] | None = None
    out: dict[str, dict] = {}
    for key in [*fields, *(k for k in conflicts if k not in fields)]:
        node = fields.get(key)
        status = "conflict" if key in conflicts else _status(key, node)
        if status == "conflict":
            out[key] = {"reason": "conflict", "sources": conflict_sources(key)}
        elif status == "missing":
            reads = reads if reads is not None else _material_reads(run_id, files)
            out[key] = {"reason": "missing", "materials": reads}
        elif loc := page_of(status, node):
            # 单一定位不带材料名：律师看的是字段自己的出处；冲突来源的名字给小标签用
            loc.pop("name", None)
            out[key] = loc
    return out


def _hit_several(node: Any) -> bool:
    """值同等质量地命中几份材料、系统说不清来源（锚定写回 source_file 为 None、source_candidates 不止一份，见 extraction.enrich_provenance）。"""
    return (
        isinstance(node, dict)
        and node.get("verified") is True
        and not node.get("source_file")
        and len(node.get("source_candidates") or []) > 1
    )


def _is_same_hit(node: Any) -> bool:
    """
    按「多份同等命中」显示的字段（_hit_several）。出处写了冲突、律师确认过、派生、值为空的不算（各有各的显示）。
    """
    if not _hit_several(node) or node.get("derived") or is_lawyer_confirmed(node):
        return False
    value = node.get("value")
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return False
    src = str(node.get("src") or "")
    return "冲突" not in src and "不一致" not in src


def _same_hit_candidates(run_id: str, key: str, node: dict, files: list[dict]) -> list[dict]:
    """
    同等命中的各份材料（Word 带 word，显示解析文字并标出位置，#247）。模型原本在出处里写的那份（extraction.model_cited_file，
    出处被锚定改写过也认得出）在候选里时排第一、标 chosen；不在候选里、没写文件、或升级前的节点认不出时没有 chosen，
    全部按候选顺序（其余按上传顺序）。chosen 的那份不是出处现在写的那份时（补读后才命中、出处没改回，PR #434 维护者决定）
    另带 cited_at_extraction：材料面板标「最初所写」，不标「系统所选」——审核页出处写的是另一份。
    页码与命中片段：chosen 就是出处现在写的那份时用字段自己的（锚定按模型的出处打破平局选中的）；其余在各自那份材料里
    重新锚定一次（与抽取时同一口径）——模型写的那份补读后才命中、出处仍是第一次锚定改写的那份时（PR #434 维护者决定，
    选 A：出处不改回），按模型原本写的出处（model_cited_src，含「第5页」「签章页」）取页；别的候选只借签章类位置，
    照样取盖章页（provenance.src_for_candidate）。
    每份附内部用的 anchor / anchor_literal，交给 material_highlight 搜框后去掉，不进响应。
    """
    names = list(dict.fromkeys(node["source_candidates"]))
    chosen = model_cited_file(node)
    if chosen in names:
        names.remove(chosen)
        names.insert(0, chosen)
    own, _ = cited_file_page(str(node.get("src") or ""))
    cited_src = model_cited_src(node)
    by_name: dict[str, list[dict]] = {}
    for f in files:
        by_name.setdefault(f.get("filename") or "", []).append(f)
    out: list[dict] = []
    for name in names:
        is_chosen = name == chosen
        base: dict = {"name": name, "chosen": is_chosen}
        if is_chosen and name != own:
            base["cited_at_extraction"] = True  # 模型写的那份不是出处现在写的那份：材料面板标「最初所写」
        same_name = by_name.get(name) or []
        file = same_name[0] if len(same_name) == 1 else None
        word = file is not None and is_word(file)
        if file is None or not (word or is_viewable(file)):
            out.append(base)  # 打不开、或同名分不清是哪一份：只列名字
            continue
        if is_chosen and name == own:
            page, anchor, literal = node.get("page"), node.get("anchor"), node.get("anchor_literal")
        else:
            at = cited_src if is_chosen else src_for_candidate(cited_src, name)
            prov = resolve_provenance(node["value"], at, [file], field_value_kind(key))
            page, anchor, literal = prov.page, prov.matched_text, prov.anchor_literal
        if word:
            # Word（#247）：显示解析文字、标出这一份里的命中位置，口径同单一定位
            hit = {"anchor": anchor, "anchor_literal": literal}
            loc = word_location(run_id, file, files, hit, "normal") or {}
            out.append({**base, "material": loc.get("material"), "page": 1, "word": loc.get("word")})
            continue
        item: dict = {**base, "material": material_ref(run_id, file["file_id"])}
        if _page_within(file, page, trust_unknown_count=True):  # 页码是锚定命中的页
            item.update(page=page, anchor=anchor, anchor_literal=literal)
        out.append(item)
    return out


def _derived_page(run_id: str, node: dict, files: list[dict]) -> dict:
    """
    派生字段沿用的上游出处那一页。适用于 derived_fields._with_cite 写出处的字段：被告名称、原告名称等「以合同为准」
    的值，以及沿用违约条款出处的逾期利息计算标准（interest_rate_basis）。这类出处开头是「《合同.pdf》第3页；」并带
    锚定页码；上游出处只写「签章页」「封面」等、没写页码时，_CITE_RE 只留文件名，开头是「《合同.pdf》；」。

    给 {material, page}（材料面板跳到这一页，注明按规则取自这里），须同时满足：
      - 出处写的材料只有一份、能在材料面板查看；
      - 出处写了页码时，与锚定页一致；
      - 知道页数时，锚定页在页数之内。
    另给 page_from_anchor：出处没写页码，页码来自上游值回原文锚定命中的页，即名称、违约条款原文在材料中出现的页
    （同等命中的多处取页码最前的；出处写签章类位置的取有盖章字样的页、都没有取最后一页，见
    provenance._seal_page_hit），不一定是出处说的签章页、条款位置；材料面板据此换一句提示。
    给空（不跳页，只显示提示）：出处没写材料（如律师在断点改过上游值）、没有锚定页、页码与出处不一致、超出页数、
    材料打不开、同名材料有几份分不清、Word（没有分页）。
    只跳页不画框：派生值不一定与原文逐字相同。
    上游值同等命中几份材料时不走这里，按上游列出全部候选（见 locate_noted_fields）。
    """
    page = node.get("page")
    name, cited = cited_file_page(str(node.get("src") or ""))
    # 出处常只写「《合同》签章页」不写页码：页码来自锚定命中，锚定时出处的文件名已改成命中的那份
    # （extraction._with_verified_source），照样可用；出处写了页码却与锚定页不同的不给
    if not isinstance(page, int) or (cited is not None and cited != page):
        return {}
    if name is None:  # 出处没写材料（如律师在断点改过上游值）不跳页
        return {}
    file = _viewable_named(name, files)
    # 页码来自上游字段回原文锚定命中的页，本就在材料之内：页数只在知道时核对（见 _page_within）
    if not file or not _page_within(file, page, trust_unknown_count=True):
        return {}
    out: dict = {"material": material_ref(run_id, file["file_id"]), "page": page}
    if cited is None:
        out["page_from_anchor"] = True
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
      derived  —— 派生字段：带值从哪来 source（按规则推出 / 原告信息表 / 律师给定的固定值，
                  见 derived_fields.DERIVED_SOURCES）。出处沿用了上游字段的材料与页码（_derived_page）时另带
                  material、page（出处没写页码、按锚定页跳时再带 page_from_anchor），材料面板跳到那一页并注明
                  按规则取自这里；其余不跳页，按来源提示在预览页核对（没有填值的提示看来源）。
                  律师确认过的派生字段不算（出处已是律师写的）。
      same_hit —— 值同等质量地命中几份材料：系统按模型的出处选了一份，不是原文核实出来的；列出各份候选材料
                  {reason: "same_hit", candidates: [{name, chosen, material, page, anchor, anchor_literal}]}，律师逐份切换查看。
                  派生字段沿用出处的上游字段（derived_fields.CITE_FIELD）在这里列为 same_hit 时，派生字段同样列上游的
                  候选，另带 source（#354，只有按规则推出的 rule 会走到）：出处前缀写的那份是锚定按模型出处或上传顺序挑的，不跳到它。上游同样多份
                  同等命中、却按冲突显示（校验判冲突、出处写了冲突、断点候选已给定位）时，派生字段也不跳到那一份，
                  只给 derived 与 source，不另列候选（与上游显示的冲突来源不一致）。
    确定性校验判为冲突的字段两种都不给（冲突来源见 #255）。
    """
    conflicts = _conflict_keys(validations)

    def same_hit(key: object) -> dict | None:
        node = fields.get(key) if isinstance(key, str) else None
        if key in located or key in conflicts or not _is_same_hit(node):
            return None
        return {"reason": "same_hit", "candidates": _same_hit_candidates(run_id, key, node, files)}

    out: dict[str, dict] = {}
    for key, node in fields.items():
        if key in located or key in conflicts or not isinstance(node, dict):
            continue
        if node.get("derived") and not is_lawyer_confirmed(node):
            source = derived_source(key)
            upstream_key = node.get(CITE_FIELD)
            # 沿用上游出处的只有按规则推出的（_with_cite）；SameHitLocation.source 也只认 rule
            if source == RULE_SOURCE and (upstream := same_hit(upstream_key)):
                out[key] = {**upstream, "source": source}
            elif isinstance(upstream_key, str) and _hit_several(fields.get(upstream_key)):
                out[key] = {"reason": "derived", "source": source}
            else:
                out[key] = {"reason": "derived", "source": source, **_derived_page(run_id, node, files)}
        elif loc := same_hit(key):
            out[key] = loc
    return out
