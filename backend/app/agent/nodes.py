# Agent 节点：清点 → 抽取 → 校验（含冲突 interrupt）。框架无关工具由 services/ 提供。
#
# 节点为 async（含 LLM 调用），返回对 GraphState 的部分更新。
# 校验节点在发现确定性冲突时通过 LangGraph interrupt 暂停，把决策抛给律师；
# 律师 resume 后节点从头重跑，interrupt() 直接返回决定值，据此改字段再复核。
from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
import statistics
import time

from langgraph.types import interrupt

from app.agent.state import GraphState
from app.config import (
    AGENT_MAX_APPROVAL_OCR_PAGES,
    AGENT_MAX_OCR_PAGES,
    AGENT_MAX_ORDER_OCR_PAGES,
    AGENT_MAX_REPORT_OCR_PAGES,
    AGENT_MAX_STRATEGIC_OCR_PAGES,
    AGENT_MAX_TOTAL_OCR_PAGES,
    OCR_MAX_CONCURRENCY,
    PLAINTIFF_HQ_NAME,
)
from app.services import file_store, llm_progress, run_log
from app.services.acceptance_report import (
    count_distinct_reports,
    doubtful_duplicates,
    first_install_address,
    first_pages_without_date,
    latest_approved_date,
    report_first_page_ids,
)
from app.services.case_contract import (
    approval_numbers,
    case_files,
    mark_case_contract,
    pick_case_contract,
    unclear_reason,
    unread_head_pages,
)
from app.services.clause_absence import (
    BREACH_KEYS,
    mark_breach_absent,
    mark_dispute_absent,
)
from app.services.clause_location import refine_clause_locations
from app.services.clause_source import (
    DISPUTE_KEYS,
    barred_from_strategic,
    drop_quoted_clauses,
    is_quoted,
    mark_contract_unclear,
    mark_unknown_materials,
    reread_keys,
)
from app.services.complaint_readiness import readiness
from app.services.conflict_options import conflict_options, qty_confirm_options
from app.services.contract_choice import (
    CONTRACT_CHOICE_KEY,
    apply_answer,
    contract_pending,
)
from app.services.contract_toc import toc_priority_pages
from app.services.derived_fields import (
    CONTRACT_UNCLEAR_HINT,
    OCR_BUDGET_HINT,
    PAYABLE_FROM_STAGES,
    TOC_CLAUSES_READ_NOTE,
    apply_derived_fields,
    needs_warranty_period,
    parse_percent,
    payable_ratio_field,
    payable_ratio_options,
    plaintiff_rate_extracted,
    retention_is_guarantee,
)
from app.services.doc_search import CLAUSE_BODY_PATTERNS, locate_clause_bodies
from app.services.equipment_list import count_vge_units
from app.services.error_category import (
    OCR_RATE_LIMIT,
    OCR_TIMEOUT,
    categorize,
    lawyer_reason,
)
from app.services.extraction import (
    CODE_COUNT_MARK,
    DOUBTFUL_DUPLICATE_NOTE,
    STRATEGIC_CLAUSE_KEYS,
    STRATEGIC_LABEL,
    apply_acceptance_count,
    apply_acceptance_date,
    apply_dual_contract_amounts,
    apply_integrated_contract_amounts,
    apply_registry_source_guard,
    apply_rule_guards,
    apply_strategic_dispute_ref,
    apply_strategic_guards,
    build_combined_text,
    count_acceptance_units,
    enrich_provenance,
    from_files,
    incomplete_tail,
    is_strategic_supplement,
    mark_ocr_fields,
    mark_strategic_supplement,
    mark_supplement_agreements,
    pop_uncounted_hint,
    prefer_strategic_original,
    report_gap_note,
    single_incomplete_note,
    src_with_piece_types,
    unread_scan_note,
)
from app.services.extraction import (
    is_missing as _is_missing,
)
from app.services.lawyer_source import is_lawyer_confirmed
from app.services.llm_client import chat
from app.services.materials import material_prompt_note, material_status
from app.services.ocr_engine import (
    ocr_page,
    ocr_signature_page,
    page_under_read,
    pdf_page_count,
)
from app.services.ocr_reuse import (
    DonePages,
    cost,
    count_pages,
    done_pages,
    within_budget,
)
from app.services.ocr_source import has_ocr_mark
from app.services.order_totals import (
    drop_main_contract_totals,
    order_reading,
    order_text,
    unread_order,
    unread_reading,
)
from app.services.page_reads import (
    fully_read,
    has_known_text,
    is_fully_read,
    is_read,
    known_pages,
    page_failure_note,
)
from app.services.prompt_loader import load_prompt
from app.services.report_reads import (
    BLANK,
    LOST,
    UNAVAILABLE,
    UNAVAILABLE_SRC,
    mark_counted,
    read_reports,
    record_lost,
    record_unread,
    unread_reasons,
    unread_reports_note,
)
from app.services.review_checks import case_checks
from app.services.strategic_clauses import (
    InitialStrategicClauses,
    SupplementDispute,
    make_room,
    snapshot,
    written_keys,
)
from app.services.text_report_ids import read_text_reports
from app.services.validators import (
    ValidationCheck,
    check_to_dict,
    parse_date,
    parse_qty,
)

logger = logging.getLogger(__name__)

# 三类条款字段（按需 OCR 的目标）：indicator 为“该条款是否已拿到”的判定字段
_CLAUSE_INDICATOR = {
    "payment": "payment_clause_text",
    "breach": "breach_interest_rate_text",
    "dispute": "dispute_clause_text",
}
_ALL_CLAUSE_KEYS = [
    "payment_clause_location",
    "payment_clause_text",
    "breach_interest_clause_location",
    "breach_interest_rate_text",
    "breach_clause_text",  # 第三轮第 4 题：约定违约金时引用条款原文
    "dispute_clause_location",
    "dispute_clause_text",
    "delivery_place",  # 第三轮第 9 题：约定交货地法院时取交货地点
    "warranty_period",  # 补充答复 Q6：质保金按日违约金的起算日 = 验收 + 质保期的次日
    "payment_clause_summary",
    "retention_ratio",
    "retention_clause_text",
    "arbitration_institution",
    "defendant_address_ref",  # 合同盖章页甲方地址：审核页参考，不推断法院（确认单（九）第 2 题）
    "contract_sign_place",  # 合同盖章页「合同签订地」：约定签订地法院时推断法院用
    "contract_sign_place_cover",  # 确认单（五）第 15 题：封面「合同订立地点」，与盖章页不一致时交律师
    "handover_clause_text",  # 确认单（五）第 6 题：约定移交物业才写「移交物业」
    "contract_total_in_contract",  # 确认单（五）第 8 题：有补充协议时写原合同总价
]
# 以合同为准的字段：律师取合同盖章页/封面/协议书（签约日期、合同名称、合同台数、安装地址）。
# OCR 合同后若取得这些值，覆盖此前从审批表/验收报告推测的值。
_CONTRACT_AUTHORITATIVE_KEYS = [
    # 律师规则：签约日期以合同盖章页为准（确认单第 4 题）。另两条兜底由抽取提示词（prompt-a-extract.md /
    # prompt-a-clauses.md）落实，律师都未明确：盖章页没写日期时取封面写到年月日的「签订日期」、只写到年月的
    # 「合同订立时间」不取（待确认单（十一）第 12 题）；扫描合同还没识别出盖章页日期时暂取审批表「签约时间」，
    # 取自文字版审批表的出处不带 OCR、不标待核实（待确认单（十一）第 13 题）。答复不同时改提示词与这里
    "contract_sign_date",
    "contract_title",
    "contract_party_b",  # 确认单（五）第 1 题：安装合同原告以合同盖章页乙方为准
    "contract_party_a",  # 律师反馈：被告名称以合同盖章页甲方 / 买方为准
    "elevator_qty_by_contract",
    "project_site",
]
# 几份合同里认不准本案那一份时要写明原因的字段（#369）；被告名称、合同编号一般取自审批表，模型也可能取自合同
_CONTRACT_KEYS = [*_ALL_CLAUSE_KEYS, *_CONTRACT_AUTHORITATIVE_KEYS, "defendant_name", "contract_no"]


def _build_conflict_pending(conflicts: list[ValidationCheck], fields: dict) -> dict:
    """把确定性冲突汇成一个待决断点（field_keys 去重保序），附各字段的候选值与来源。"""
    field_keys: list[str] = []
    msgs: list[str] = []
    for c in conflicts:
        related = list(c.related_fields)
        if c.key == "qty_consistency":
            related.append("elevator_qty")
        field_keys.extend(related)
        msgs.append(c.message)
    seen: set[str] = set()
    deduped = [k for k in field_keys if not (k in seen or seen.add(k))]
    return {
        "kind": "conflict",
        "question": "以下内容对不上，请核实后确定：\n" + "；".join(msgs),
        "options": [],
        "field_keys": deduped,
        # 各字段的候选值（{key: [{value, source}]}），前端逐字段显示成可点选的按钮
        "field_options": conflict_options(conflicts, fields),
    }


def _apply_decisions(fields: dict, decisions: dict) -> dict:
    """把律师在断点处给出的取值写回字段（src 标记为人工确认；留空的写明是律师留空的）。"""
    for key, value in (decisions or {}).items():
        blank = value is None or not str(value).strip()
        src = "律师确认修改：冲突确认时留空" if blank else "律师确认修改"
        node = fields.get(key)
        if isinstance(node, dict):
            node["value"] = value
            node["src"] = src
        else:
            fields[key] = {"value": value, "src": src}
    return fields


# ── 节点 ──────────────────────────────────────────────────────────────────────
async def approval_ocr_node(state: GraphState) -> dict:
    """
    扫描审批表整份 OCR（上限 AGENT_MAX_APPROVAL_OCR_PAGES 页）：审批表是金额、合同类型、联系人的主数据源，
    律师反馈的两件山东案件审批表是截图转的 PDF，没有文字层，不读就全缺。放在清点之前，清点和抽取都能看到。
    """
    files = copy.deepcopy(state.get("files", []))
    used = state.get("ocr_pages_used") or 0
    # 整个案件共用（多份审批表不成倍放大费用，#79 评审），且不超过全案 OCR 总上限
    budget = min(AGENT_MAX_APPROVAL_OCR_PAGES, _total_left(used))
    did = False
    for f in files:
        if not (f.get("identified_type") == "审批表" and f.get("is_scanned")):
            continue
        pdf = file_store.get(f.get("file_id")) if f.get("file_id") else None
        got: list[dict] = []
        if pdf is not None:
            unread = _unread_pages(f, pdf)
            reused = done_pages(state.get("ocr_done"), f)
            todo = within_budget(unread, reused, budget)
            if len(todo) < len(unread):
                run_log.log_event("approval_ocr_truncated", unread=len(unread), read=len(todo))
            got = await _ocr_in_batches(pdf, todo, reused)
            budget -= cost(todo, reused)
            used += cost(todo, reused)
        # 最终没读到的扫描文字层页（页数上限、识别失败、原件缺失）退回去用：审批表是主数据源，不能整份没有文字
        rest = _scan_layer_rest(f, {p["page"] for p in got})
        if got or rest:
            _merge_pages(f, [*rest, *got])
            did = True
    if did:
        return {"files": files, "ocr_pages_used": used}
    return {"ocr_pages_used": used} if used != (state.get("ocr_pages_used") or 0) else {}


def _total_left(used: int) -> int:
    """全案 OCR 总上限还剩多少页（AGENT_MAX_TOTAL_OCR_PAGES，各 OCR 节点共用）。"""
    return max(AGENT_MAX_TOTAL_OCR_PAGES - used, 0)


def _unread_pages(f: dict, pdf: bytes | None) -> list[int]:
    """还没有文字的页码；pdf 为空（原件取不到）时只按记着的页数算。部分扫描的文件 text 不为空，不能拿 text 是否为空判断读没读完（#79 评审）。"""
    known = known_pages(f)
    total = f.get("page_count") or (pdf_page_count(pdf) if pdf else 0)
    return [n for n in range(1, total + 1) if n not in known]


def _read_all_pages(f: dict) -> bool:
    """原件取不到时判断这份扫描件是否已经读完：页数已知且每页都有文字（扫描文字层兜底页不算）。页数未知按没读完。"""
    total = f.get("page_count")
    known = known_pages(f)
    return bool(total) and all(n in known for n in range(1, total + 1))


def _merge_report_pages(f: dict, pages: list[dict]) -> bool:
    """把这次读到的页并进这份扫描报告，没读到的扫描文字层页退回去用（#202；页数上限、识别失败都一样）；两样都没有的返回 False。"""
    rest = _scan_layer_rest(f, {p["page"] for p in pages})
    if not pages and not rest:
        return False
    _merge_pages(f, [*rest, *pages])  # 文字层的页一起参与日期 / 台数 / 安装地点汇总
    return True


def _merge_pages(f: dict, new_pages: list[dict]) -> None:
    """把新读到的页与已有文字页按页码合并，回填 pages / text。已退回去用的扫描文字层页保留，同页读到 OCR 就被替换。"""
    fallback = {p["page"]: p for p in f.get("pages") or [] if p.get("scan_layer")}
    merged = {**fallback, **known_pages(f), **{p["page"]: p for p in new_pages}}
    f["pages"] = [merged[n] for n in sorted(merged)]
    f["text"] = "\n\n".join(p["text"] for p in f["pages"] if p["text"])


def _scan_layer_rest(f: dict, read: set[int] | None = None) -> list[dict]:
    """
    最终没能重新识别的扫描文字层页，不论原因是页数上限、OCR 失败还是原件字节缺失（#202 决定：退回去用扫描文字层，
    不留空；PR #204 评审）。带 scan_layer 标记：不算读过原件（`page_reads.is_read`），之后还有预算时照样 OCR；文件是扫描件，
    出处照样标 OCR 待核实。read 是调用方这次已有的页码（刚读到、还没并进 pages 的也算）；已在 pages 里的兜底页不重复给。
    """
    already = {p["page"] for p in f.get("pages") or [] if p.get("scan_layer")}
    done = set(known_pages(f)) | (read or set()) | already
    return [
        {"page": p["page"], "text": p["text"], "scan_layer": True}
        for p in f.get("scan_layer_pages") or []
        if p["page"] not in done
    ]


async def _ocr_in_batches(pdf: bytes, page_nums: list[int], reused: dict[int, dict]) -> list[dict]:
    """按 OCR_MAX_CONCURRENCY 分批 OCR；整批失败即停（OCR 不可用，优雅降级）。reused 同 _ocr_batch。"""
    pages: list[dict] = []
    for start in range(0, len(page_nums), OCR_MAX_CONCURRENCY):
        got = await _ocr_batch(pdf, page_nums[start : start + OCR_MAX_CONCURRENCY], reused)
        if not got:
            break
        pages.extend(got)
    return pages


async def checklist_node(state: GraphState) -> dict:
    """材料清点：按律师在上传页确认的文件类型用代码判定齐全与否（不调 LLM，#69）。

    不终止、不暂停：律师在上传页已看到缺什么，点了「材料不全，仍然分析」就照常继续，
    缺的字段留【待补充】，缺材料的提醒放进「需处理」清单的「请留意」（#70）。
    """
    llm_progress.start_stage("材料清点", 1)
    files = state.get("files", [])
    status = material_status(f.get("identified_type", "未知") for f in files)
    present = {f.get("identified_type") for f in files}
    # 结构与旧版 LLM 清点结果一致：抽取提示词的「材料清点结果」不用改。整个 dict 会写进抽取提示词，
    # 键、顺序、文字都不能随意改，否则 eval 缓存对不上（#349）；给律师看的说明在 review_checks 里另写
    checklist = {
        "has_approval": "审批表" in present,
        "has_contract": "合同" in present,
        "has_acceptance": "验收报告" in present,
        "can_proceed": status.can_proceed,
        "missing": status.missing,
        "notes": material_prompt_note(status),
    }
    return {"checklist": checklist}


async def case_contract_node(state: GraphState) -> dict:
    """
    有几份合同、其中有扫描件时，识别各份扫描合同开头几页，按合同编号认本案合同（#369，services/case_contract.py）。放在抽取
    之前：认出后抽取和之后各步只看本案合同（`case_files`）。审批表没读到编号、或写了几个编号时必然认不准，不识别；页数不够、
    识别失败都不中断，按认不准处理。识别到的页另存在 head_pages：初次抽取看到的与只上传本案合同时一样（没有这几页），按需读条款时直接用。
    """
    contracts = [f for f in state.get("files", []) if f.get("identified_type") == "合同"]
    if len(contracts) < 2 or not any(f.get("is_scanned") for f in contracts):
        return {}
    files = copy.deepcopy(state["files"])
    used = state.get("ocr_pages_used") or 0
    short = False
    for f in files if len(approval_numbers(files)) == 1 else []:
        scanned = f.get("identified_type") == "合同" and f.get("is_scanned") and f.get("file_id")
        pdf = file_store.get(f["file_id"]) if scanned else None
        if pdf is None:
            continue
        f["page_count"] = f.get("page_count") or pdf_page_count(pdf)
        unread = unread_head_pages(f)
        reused = done_pages(state.get("ocr_done"), f)
        todo = within_budget(unread, reused, _total_left(used))
        short = short or len(todo) < len(unread)
        f["head_pages"] = await _ocr_in_batches(pdf, todo, reused)
        used += cost(todo, reused)
    mark_case_contract(files, f"，{OCR_BUDGET_HINT}" if short else "")
    return {"files": files, "ocr_pages_used": used}


async def contract_choice_node(state: GraphState) -> dict:
    """
    几份合同按编号认不准本案那一份时，抽取之前停下来问律师（#635，services/contract_choice.py）。识别开头几页在上一个节点，
    不放在这里：断点恢复时节点会从头重跑。答案在恢复之前已经校验过（runner._answer），不合要求的到不了这里。
    """
    pending = contract_pending(state.get("files", []), state.get("source_ids"), state.get("chosen_contracts"))
    if pending is None:
        return {}
    decisions = interrupt({"pending": pending})
    files = copy.deepcopy(state["files"])
    apply_answer(files, decisions[CONTRACT_CHOICE_KEY])
    return {"files": files}


async def order_node(state: GraphState) -> dict:
    """
    律师指定了主合同和订单的（#635），读出各份订单的台数、金额，记在材料上，校验时与审批表比对。扫描的订单先识别还没读的页；
    有页没读到、模型出错的，记下没读到的原因，不中断分析。排在抽取之前：每份只有几页，验收报告多时不至于轮不到。
    """
    if not any(f.get("order") for f in state.get("files", [])):
        return {}
    files = copy.deepcopy(state["files"])
    used = state.get("ocr_pages_used") or 0
    left = AGENT_MAX_ORDER_OCR_PAGES
    for f in files:
        if not f.get("order"):
            continue
        pdf = file_store.get(f["file_id"]) if f.get("is_scanned") and f.get("file_id") else None
        over_limit: list[int] = []
        if pdf is not None:
            f["page_count"] = f.get("page_count") or pdf_page_count(pdf)
            reused = done_pages(state.get("ocr_done"), f)
            unread = _unread_pages(f, pdf)
            todo = within_budget(unread, reused, min(left, _total_left(used)))
            over_limit = [n for n in unread if n not in todo]
            _merge_pages(f, await _ocr_in_batches(pdf, todo, reused))
            left -= cost(todo, reused)
            used += cost(todo, reused)
        f["order_read"] = unread_order(f, over_limit, lost=bool(f.get("is_scanned")) and pdf is None) or await _read_order(f)
    return {"files": files, "ocr_pages_used": used}


async def _read_order(f: dict) -> dict:
    """模型抄出一份订单的台数、金额，由代码核对、合计。"""
    prompt = load_prompt("prompt-a-order.md", {"order_filename": f.get("filename", "订单"), "order_text": order_text(f)})
    try:
        extracted = await chat([{"role": "user", "content": prompt}], json_mode=True)
    except RuntimeError as exc:
        run_log.log_event("order_read_failed", error=type(exc).__name__)
        return unread_reading(lawyer_reason(exc) or "系统读取时出错")
    return order_reading(f, extracted)


async def extract_node(state: GraphState) -> dict:
    """字段抽取：结构化输出 + 代码层补全 OCR 标记。"""
    llm_progress.start_stage("字段抽取", 2)
    files = case_files(state["files"])
    combined = build_combined_text(files)
    checklist_summary = json.dumps(
        state.get("checklist", {}), ensure_ascii=False, indent=2
    )
    prompt = load_prompt(
        "prompt-a-extract.md",
        {
            "files_text": combined,
            "material_checklist": checklist_summary,
            "internet_allowed": str(state.get("internet_allowed", True)),
        },
    )
    fields: dict = await chat(  # type: ignore[assignment]
        [{"role": "user", "content": prompt}], json_mode=True
    )
    mark_ocr_fields(fields, set(state.get("scanned_filenames", [])))
    # 验收口径台数由代码数报告里的设备代码，不信 LLM 数数（实测会数错）
    apply_acceptance_count(fields, files)
    # 多份文字版报告的最晚批准日期也由代码取（LLM 常只看第一份）
    apply_acceptance_date(fields, files)
    # 确认单（五）第 8 题：有补充协议时记下，起诉状加一句并提醒律师
    mark_supplement_agreements(fields, files)
    # 一张审批表同时列买卖、安装两份合同：按本案合同取对应一栏的金额（律师新案例第二批，PR #80）
    apply_dual_contract_amounts(fields, files)
    # 争议条款没抽到、主合同里写着「争议……按战略合同执行」：代码补上这句及条款位置（#126）
    apply_strategic_dispute_ref(fields, files)
    # 律师规则把关：合同当事人只取合同、AI 归纳的付款条款标待核实等
    apply_rule_guards(fields, files)
    # 战略 / 框架合同只提供条款；主合同争议条款只转引战略合同时，留给按需读取去战略合同找
    apply_strategic_guards(fields, files)
    # 值回原文逐页锚定：补充已验证页码 + 命中片段 + 通道 + confidence（出处可追溯）
    enrich_provenance(fields, files)
    # 锚定可能把出处改成实际命中的战略合同：按实际来源再把关一次（#56 评审）
    apply_strategic_guards(fields, files)
    # 被告住址 / 法定代表人只用工商登记信息：锚定之后按值实际出现在哪份材料里判断（确认单第 5 题）
    apply_registry_source_guard(fields, files)
    # 争议条款取自战略合作协议的补充协议、原文也上传了：清空，按需读取先读原文（#141）
    prefer_strategic_original(fields, files)
    # 合同条款取自审批表等材料的引述：清空或标待核实，按需读取从合同里重新取（#366）
    drop_quoted_clauses(fields, files)
    # 律师指定了主合同和订单的：主合同写的总价、台数不当本案的（#635）
    drop_main_contract_totals(fields, files)
    return {"extracted_fields": fields}


def _all_checks(state: GraphState, fields: dict) -> list[ValidationCheck]:
    """字段校验 + 读材料原文的提醒 + 材料是否齐全；与审核页改字段后重算（/api/validate）同一组（#216）。"""
    return case_checks(fields, state.get("files", []), state.get("checklist"))


async def validate_node(state: GraphState) -> dict:
    """确定性校验：有冲突则 interrupt 问律师，resume 后应用决定并复核。有几份合同时只看本案那一份（#369）。"""
    llm_progress.start_stage("校验高亮", 3)
    fields = copy.deepcopy(state["extracted_fields"])
    files = case_files(state.get("files", []))
    # 条款号写法兜底：「第十二条」→ 原文前子项「第12.1条」、合同用阿拉伯数字时「第六条」→「第6条」（#142）
    refine_clause_locations(fields, files)
    # 一体化合同的设备款 / 安装款：等按需 OCR 补读完合同各页再从价格表读（#140）
    # 认不准本案合同时不读任何一份的价格表；主合同的价格表不是本案几张订单的，也不读（#635）
    unclear = unclear_reason(files)
    apply_integrated_contract_amounts(
        fields,
        [f for f in files if not (f.get("identified_type") == "合同" and (unclear or f.get("main_contract")))],
    )
    # 争议条款最终取自战略合作协议的补充协议：提醒上传原文（#141）
    mark_strategic_supplement(fields, files)
    # 合同全文读完仍没有争议条款：写明，派生规则才按「未约定」定管辖（#176）
    mark_dispute_absent(fields, files)
    # 派生字段（逾期利息标准、管辖法院辖区）进审核页，律师可见可改
    apply_derived_fields(fields)
    checks = _all_checks(state, fields)
    conflicts = [c for c in checks if c.is_conflict]

    if conflicts:
        payload = {
            "pending": _build_conflict_pending(conflicts, fields),
            "validations": [check_to_dict(c) for c in checks],
            "readiness": readiness(fields, checks),
        }
        # 暂停，把决策抛给前端；resume 时返回 {field_key: value}
        decisions = interrupt(payload)
        fields = _apply_decisions(fields, decisions or {})
        apply_derived_fields(fields)  # 律师改了工程地点等依赖字段时刷新推定
        checks = _all_checks(state, fields)

    return {
        "extracted_fields": fields,
        "validations": [check_to_dict(c) for c in checks],
        "readiness": readiness(fields, checks),
        "pending": None,
    }


def _clause_ocr_targets(files: list[dict]) -> list[dict]:
    """
    按需读条款的文件：扫描主合同在前，战略 / 框架合同（扫描件或文字版）排在后面——主合同找不全条款，
    或争议条款只写「按战略合同执行」时才读到它（律师反馈，PR #56）。战略合作合同原文排在其补充协议前
    （确认单（六）第 5 题）。补充协议、审批表等不在内：补充协议不当合同读（确认单（五）第 8 题）。
    """
    scanned = [f for f in files if f.get("is_scanned") and f.get("file_id")]
    # 文字版战略合同不用 OCR，但主合同转引它时也要定向读一遍条款
    strategic = [
        f
        for f in files
        if f.get("identified_type") == "战略合同"
        and ((f.get("is_scanned") and f.get("file_id")) or (not f.get("is_scanned") and f.get("text")))
    ]
    return [f for f in scanned if f.get("identified_type") == "合同"] + sorted(strategic, key=is_strategic_supplement)


def _text_contracts_to_reread(files: list[dict]) -> list[dict]:
    """
    条款取自审批表引述（#366），或初次抽取就取自战略合同（#285）时，文字版主合同也要定向读一遍；扫描主合同本来就在
    `_clause_ocr_targets` 里。
    """
    return [
        f for f in files
        if f.get("identified_type") == "合同" and not f.get("is_scanned") and (f.get("text") or "").strip()
    ]


def _mark_ocr_src(node: dict, filename: str) -> dict:
    """
    按需 OCR 补出的字段必然来自扫描件：确保 src 以《文件名》开头并带 OCR 标记。
    审核页状态与起诉状「⚠️ 待核实」标注都靠 src 里的 OCR 字样判定，
    不能依赖 LLM 是否按要求写出文件名（否则 mark_ocr_fields 匹配不到）。
    """
    node = dict(node)
    src = (node.get("src") or "").strip() or f"《{filename}》"
    if not has_ocr_mark(src):  # 文件名本身带「(OCR)」不算已标（#205）
        src = f"{src}（OCR识别，请核实）"
    node["src"] = src
    return node


async def _extract_clauses(file: dict) -> dict:
    """据某扫描合同已 OCR 的逐页文本，定向抽取条款字段 + 以合同为准的字段（结构化 JSON）。"""
    text = "\n\n".join(
        f"【第{p['page']}页】\n{p['text']}"
        for p in file.get("pages", [])
        if p.get("text")
    )
    prompt = load_prompt(
        "prompt-a-clauses.md",
        {"contract_filename": file.get("filename", "合同"), "contract_text": text},
    )
    result = await chat([{"role": "user", "content": prompt}], json_mode=True)
    return result if isinstance(result, dict) else {}


async def _timed_ocr(pdf: bytes, page_num: int) -> tuple[str | BaseException, float]:
    """单页 OCR 并计时（毫秒）；异常作为结果返回，由调用方决定跳过还是抛出。"""
    t0 = time.monotonic()
    try:
        res: str | BaseException = await ocr_page(pdf, page_num)
    except Exception as exc:  # noqa: BLE001 — 交给 _ocr_pages 分类处理
        res = exc
    return res, (time.monotonic() - t0) * 1000


async def _ocr_unread(pdf: bytes, page_num: int, res: str | BaseException) -> bool:
    """这一页没读到：超时、识别出错，或没认全（`page_under_read`）。程序出错的异常不归这里管，由 `_ocr_pages` 照原样抛出。"""
    if isinstance(res, BaseException):
        return isinstance(res, (RuntimeError, TimeoutError))
    return await page_under_read(pdf, page_num, res)


async def _ocr_batch(pdf: bytes, page_nums: list[int], reused: dict[int, dict] | None = None) -> list[dict]:
    """并发 OCR 同一份文件的一批页，返回成功的页；重试与标记见 `_ocr_pages`。reused 是这份里可以复用的页（ocr_reuse.done_pages）。"""
    done = [(reused or {}).get(n) for n in page_nums]
    return [p for p in await _ocr_pages([(pdf, n) for n in page_nums], done) if p]


async def _ocr_pages(targets: list[tuple[bytes, int]], reused: list[dict | None]) -> list[dict | None]:
    """
    并发 OCR 一批页（每项是哪份文件、第几页，可以来自几份文件），结果与 targets 逐项对应。没读到的页（`_ocr_unread`）
    自动重试一次，仍超时 / 出错的为 None（实测密集表格页偶发超时），仍没认全的带 partial 标记返回；空白页没送识别
    （`ocr_page`）、不重试，带 blank 标记返回（#570）。
    一批里有多页且全都抛错的不重试：识别服务多半不可用，再等也没用。重试不另占页数预算：调用方按 targets 计。
    reused 与 targets 逐项对应：补充材料之前识别过的页（ocr_reuse），不送识别，当作这次识别成功；没有的为 None。
    """
    send = [i for i, page in enumerate(reused) if page is None]
    results: list[str | BaseException] = [page["text"] if page else "" for page in reused]
    durations: list[float] = []
    for i, (res, ms) in zip(send, await asyncio.gather(*(_timed_ocr(*targets[i]) for i in send))):
        results[i] = res
        durations.append(ms)
    unread = {i for i in send if await _ocr_unread(*targets[i], results[i])}
    dead = len(results) > 1 and all(isinstance(res, BaseException) for res in results)
    retry = [] if dead else sorted(unread)
    for i, (res, ms) in zip(retry, await asyncio.gather(*(_timed_ocr(*targets[i]) for i in retry))):
        durations.append(ms)
        first = results[i]
        # 第一次认出过几个字、重试反而抛错或更少的，留第一次的
        if isinstance(first, BaseException) or isinstance(res, str) and len(res) > len(first):
            results[i] = res
            if not await _ocr_unread(*targets[i], res):
                unread.discard(i)
    pages: list[dict | None] = []
    failed: list[str] = []
    for i, res in enumerate(results):
        if done := reused[i]:
            pages.append(dict(done))
            continue
        if isinstance(res, (RuntimeError, TimeoutError)):
            failed.append(categorize(res))
            pages.append(None)
            continue
        if isinstance(res, BaseException):
            raise res
        page: dict = {"page": targets[i][1], "text": res}
        if i in unread:
            page["partial"] = True
        elif not res.strip():
            page["blank"] = True
        pages.append(page)
    # OCR 是主要成本项：记请求页数与成功页数，以及单页耗时分布、超时 / 限流页数（#75）；失败按重试后的算，重试页数另记
    # requested 起各项只算真正送识别的，复用的页数另记
    durations.sort()
    count_pages(sent=len(send), reused=len(targets) - len(send))
    run_log.log_event(
        "ocr_batch",
        requested=len(send),
        ok=len(send) - len(failed),
        blank=sum("blank" in pages[i] for i in send if pages[i]),
        p50_ms=round(statistics.median(durations)) if durations else None,
        max_ms=round(durations[-1]) if durations else None,
        timeouts=failed.count(OCR_TIMEOUT),
        rate_limited=failed.count(OCR_RATE_LIMIT),
        failed=len(failed),
        retried=len(retry),
        **({"reused": len(targets) - len(send)} if len(send) < len(targets) else {}),
    )
    return pages


def _needs_signature_page(fields: dict, files: list[dict]) -> bool:
    """
    签约日期还是审批表的（或缺失）、合同乙方还没读到 → 需要读到合同签章页：二者以合同盖章页为准（确认单第 4 题、
    确认单（五）第 1 题 / 补充确认单第 1 题），OCR 读到签章页后由 `_CONTRACT_AUTHORITATIVE_KEYS` 覆盖；
    没读到时签约日期怎么取见该列表注释（待确认单（十一）第 13 题）。
    签约日期出自哪份文件按结构化出处判断（#60）：锚定命中的文件类型是审批表；
    文件不在材料里（旧数据、刚抽出还没锚定）时才看 src 文字。
    """
    sign = fields.get("contract_sign_date")
    if not isinstance(sign, dict) or _is_missing(fields, "contract_sign_date"):
        return True
    if "source_file" in sign:
        # 锚定过：原文没命中（候选为空）→ 继续找签章页；命中的文件都是审批表 → 也要找（#150 评审）
        types = {f.get("filename"): f.get("identified_type") for f in files}
        candidates = sign.get("source_candidates") or ([sign["source_file"]] if sign["source_file"] else [])
        sign_from_approval = not candidates or all(types.get(c) == "审批表" for c in candidates)
    else:
        # 旧数据 / 刚抽出还没锚定：看 src 文字
        sign_from_approval = "审批表" in src_with_piece_types(sign.get("src"), files)
    return sign_from_approval or _is_missing(fields, "contract_party_b")


def _mark_file_src(node: dict, filename: str) -> dict:
    """文字版文件定向抽取的字段：确保 src 带《文件名》（不加 OCR 标记）。"""
    node = dict(node)
    src = (node.get("src") or "").strip()
    node["src"] = src if filename in src else f"《{filename}》{src}"
    return node


def _ocr_targets(
    missing: set[str], need_signature: bool, need_warranty: bool, breach_quoted: bool = False
) -> set[str]:
    """
    停止条件：付款、争议是起诉状必需的；违约条款常常没有（没有时律师用 LPR 常规话术），
    不因它继续翻页。只缺违约条款、或审批表引述过违约条款（breach_quoted，说明合同里有）时才以它为目标。
    签约日期、合同乙方以签章页为准：还没从合同读到时（`_needs_signature_page`），找到签章页才停；签章页的认法（「以下无正文」「签订日期：」
    「甲方（盖章）」，OCR 识别成表格的盖章栏也认，#116）见 `doc_search.CLAUSE_BODY_PATTERNS["signature"]`。
    质保期同理：欠款是质保金、违约金可能按每日固定金额计而质保期还没读到时（`needs_warranty_period`），
    找到质保期才停。
    """
    targets = set(missing) if breach_quoted else (missing - {"breach"}) or set(missing)
    if need_signature:
        targets = targets | {"signature"}
    if need_warranty:
        targets = targets | {"warranty"}
    return targets


async def _ocr_for_targets(
    pdf: bytes, f: dict, budget: int, targets: set[str], reused: dict[int, dict] | None = None
) -> tuple[list[dict], int, list[int], bool]:
    """
    按批并发 OCR（每批 OCR_MAX_CONCURRENCY 页），找到目标条款正文即停；返回逐页文本、剩余预算、因识别失败没读到的页码，
    以及是否因找到目标条款而停（后面的页都已有文字层、没跳过任何页的也算）。最后一项交给
    `clause_absence.mark_breach_absent`：提前停的合同违约字段出处按已识别 / 未识别页码写；整批失败而停、或读到
    最后的都不算（#344）。识别失败的页（#406）：重试后仍抛错、返回空串、没认全的（`_ocr_unread`，
    开发口径，用户选定 2026-12-25；分隔页、空白页不算），整批失败停下后没再去读的页也算；没有一页认出正文
    （`known_pages` 的口径）时，读过的页全算。因找到目标条款而停的，只列停之前识别失败的，后面没去读的不算（维护者决定，2026-12-24）。
    部分扫描的 PDF 已有文字层的页直接用、不 OCR、不占预算；预算用完后仍继续看后面有文字层的页。
    读完第一批后若有目录页，按目录把与目标条款有关的部分排到前面先读（`contract_toc.toc_priority_pages`，
    长合同的条款常在 50 页上限之后）；没有目录照原顺序。认本案合同时识别过的开头几页字数再少也不重复识别，同一批里有它们
    就不算整批失败（只上传本案合同时，它们在这一批里识别成功）。
    reused 是补充材料之前识别过的页：轮到时才取用，不占预算，不影响在哪一批停；没轮到的不返回。
    """
    reused = reused or {}
    head = {p["page"]: p for p in f.get("head_pages") or []}
    known = {**head, **known_pages(f)}
    page_total = f.get("page_count") or pdf_page_count(pdf)
    ocr_pages: list[dict] = []
    failed: list[int] = []
    stopped = False
    order = list(range(1, page_total + 1))
    pos = 0
    while pos < len(order):
        chunk = order[pos : pos + OCR_MAX_CONCURRENCY]
        first_batch = pos == 0
        pos += len(chunk)
        with_text = [known[n] for n in chunk if n in known]
        to_ocr = within_budget([n for n in chunk if n not in known], reused, budget)
        if not with_text and not to_ocr:
            if not any(n in known or n in reused for n in order[pos:]):
                break  # 预算用完，后面也没有文字层的页
            continue
        pages = await _ocr_batch(pdf, to_ocr, reused) if to_ocr else []
        budget -= cost(to_ocr, reused)
        # 认本案合同时识别过的开头几页，没认出正文的也算没读到
        got = {p["page"] for p in [*pages, *(known[n] for n in chunk if n in head)] if is_fully_read(p)}
        failed += [n for n in chunk if (n in to_ocr or n in head) and n not in got]
        if to_ocr and not pages and not any(n in head for n in chunk):
            failed += [n for n in order[pos:] if n not in known]
            break  # 整批失败 → OCR 不可用，停止，优雅降级
        ocr_pages.extend(sorted(with_text + pages, key=lambda p: p["page"]))
        if targets <= locate_clause_bodies(ocr_pages):
            stopped = True
            break
        if first_batch:
            rest = set(order[pos:])
            priority = [n for n in toc_priority_pages(ocr_pages, page_total, targets) if n in rest]
            if priority:
                ahead = set(priority)
                order = order[:pos] + priority + [n for n in order[pos:] if n not in ahead]
                run_log.log_event("ocr_toc_order", pages=len(priority))
    # 提前停止时，后面没遍历到的文字层页也一并返回：调用方用返回值覆盖 pages，不能丢掉已有文本（#79 评审）
    seen = {p["page"] for p in ocr_pages}
    ocr_pages.extend(p for n, p in sorted(known.items()) if n not in seen)
    # 之前已退回去用的扫描文字层页同理（#202）：这次没重新识别到的照样带回去
    ocr_pages.extend(p for p in f.get("pages") or [] if p.get("scan_layer") and p["page"] not in seen)
    ocr_pages.sort(key=lambda p: p["page"])
    if budget > 0 and not has_known_text({"pages": ocr_pages}):  # 页数用完的另有提示
        failed = sorted({*failed, *(p["page"] for p in ocr_pages)})
    return ocr_pages, budget, sorted(failed), stopped


def _mark_strategic_dispute_location(fields: dict, extracted: dict, filename: str) -> None:
    """
    争议条款从战略合同读到时，位置写「主合同第X条及战略合同第Y条」：起诉状「依据案涉合同…约定」
    同时引用主合同的转引条款与战略合同的约定，不会把战略合同的条款号当成本案合同的。
    保留主合同条款号时，出处拼成「主合同位置原出处；《战略合同》」：原出处里的说明（如「条款号按扫描页列表
    顺序推算，待核实」）不能丢（#201 评审）。
    位置只剩「战略合同」、没有条款号时由随后的 `apply_strategic_guards` 写明并标待核实（#189）。
    """
    text = fields.get("dispute_clause_text")
    if not (isinstance(text, dict) and from_files(text, [filename])):
        return
    loc = extracted.get("dispute_clause_location")
    strategic_loc = str(loc.get("value") or "") if isinstance(loc, dict) else ""
    main = fields.get("dispute_clause_location")
    main_src = str(main.get("src") or "") if isinstance(main, dict) else ""
    # 主合同位置须真取自主合同：缺失时合并循环可能已把战略合同的条款号填进来，不能当成主合同的
    main_loc = str(main.get("value") or "") if isinstance(main, dict) and filename not in main_src else ""
    if main_loc.startswith(STRATEGIC_LABEL):
        main_loc = ""
    # 战略合同里读到的位置本身已含「战略合同」（小标题「关于本战略合同争议的解决」）时不再加前缀，同 apply_strategic_guards
    part = strategic_loc if STRATEGIC_LABEL in strategic_loc else f"{STRATEGIC_LABEL}{strategic_loc}"
    # 条款读自扫描件时位置同样带 OCR 标记
    strategic_src = f"《{filename}》"
    if has_ocr_mark(text.get("src")):
        strategic_src = _mark_ocr_src({"src": strategic_src}, filename)["src"]
    fields["dispute_clause_location"] = (
        {"value": f"{main_loc}及{part}", "src": f"{main_src}；{strategic_src}" if main_src else strategic_src}
        if main_loc
        else {"value": part, "src": strategic_src}
    )


def _unknown_marked_only(state: GraphState) -> dict:
    """按需读取没有新内容：字段照旧，只在另有类型不明的材料时提醒核对（部分页有文字层的扫描合同，抽取时已经取到值）。"""
    fields = copy.deepcopy(state.get("extracted_fields", {}))
    return {"extracted_fields": fields} if mark_unknown_materials(fields, case_files(state.get("files", []))) else {}


async def ocr_augment_node(state: GraphState) -> dict:
    """
    按需从合同里补读条款，两种情形：扫描合同 OCR 后抽取，文字版合同直接抽取。
    扫描合同：付款/违约/争议条款字段仍缺失（或签章页、质保金按日违约金所需的质保期还没读到）、且暂存了字节时，
    按批并发 OCR（找到付款 + 争议条款正文即停，跳过目录页；有目录时按目录先读条款部分；页数受
    AGENT_MAX_OCR_PAGES 约束），再据 OCR 文本定向补齐条款字段，并以合同为准覆盖合同名称、
    合同台数、安装地址，最后重新锚定页码。OCR 不可用则优雅降级、条款保持缺失。
    主合同读完仍缺条款时接着读战略 / 框架合同：只补缺失的条款（`STRATEGIC_CLAUSE_KEYS`），争议条款
    位置写成「主合同第X条及战略合同第Y条」；文字版战略合同不 OCR，直接定向抽取。争议条款读自战略合同的补充协议、还有原文没读的，
    接着读原文，原文里没读到、或只为它读原文时模型出错，才用补充协议的（`strategic_clauses.SupplementDispute`）。
    取自审批表引述的字段（#366，`clause_source.drop_quoted_clauses`）和同组里缺的（`clause_source.reread_keys`）从主合同里
    重新取：只要有这样的字段，文字版主合同就定向抽取一遍，只取这些字段；扫描合同不为取自引述的质保期等多识别页，
    欠款就是质保金时除外。这些字段不从战略合同补，也不为它们读战略合同（例外见 `clause_source.barred_from_strategic`）；
    有几份文字版主合同时，引述的只从按编号认准的那一份里补，认不准不补。
    初次抽取就取自战略合同的条款（#285，`strategic_clauses.InitialStrategicClauses`）先置缺，同样从主合同里重新取；主合同没写的
    再放回来，不能确定主合同有没有写的标待核实。有几份合同、认不准本案那一份的，不重读、值不动，同样标待核实。
    有几份合同、其中有扫描件的（#369），这里只看 `case_files` 给的材料：认准了，与只上传了本案合同时一样处理；认不准，哪份都
    不读、也不拿战略合同代替，缺的留空、出处写明原因。
    """
    fields = copy.deepcopy(state.get("extracted_fields", {}))
    all_files = copy.deepcopy(state.get("files", []))
    files = case_files(all_files)  # 以下只看它；就地更新，返回的 all_files 带上 OCR 结果
    if why := unclear_reason(files):
        mark_contract_unclear(fields, files, why, _CONTRACT_KEYS)
        return {"extracted_fields": fields}
    quoted_keys = reread_keys(fields)  # 开头定下来：主合同补上原文后，同组还缺的位置照样不从战略合同补
    picked = pick_case_contract(files)
    reread = set() if picked.why else quoted_keys
    blocked = quoted_keys if picked.why else set()  # 分不清引述的是哪一份：哪份合同都不许补的字段
    initial = InitialStrategicClauses.hold(fields, files, picked.case, picked.why)  # 初次抽取取自战略合同的，先看主合同有没有
    missing = {c for c, key in _CLAUSE_INDICATOR.items() if _is_missing(fields, key) and key not in blocked}
    need_signature = _needs_signature_page(fields, files)
    # 欠款是质保金、违约金可能按日计时，起算日要用质保期推算：质保期还没读到也要 OCR 找
    need_warranty = "warranty_period" not in blocked and needs_warranty_period(fields)
    contracts = _clause_ocr_targets(files)
    rereads = [f for f in _text_contracts_to_reread(files) if (reread or initial.held) and f is picked.case]
    if not rereads and not ((missing or need_signature or need_warranty) and contracts):
        initial.settle(fields)
        if not initial.mark_unsure(fields, {}, False):
            return _unknown_marked_only(state)
        mark_unknown_materials(fields, files)
        return {"extracted_fields": fields}

    used = state.get("ocr_pages_used") or 0
    done = state.get("ocr_done")
    # 认本案合同时识别过的开头几页，占本案合同这一份的页数；另一份的只计入全案总数
    budget = AGENT_MAX_OCR_PAGES - sum(
        cost([p["page"] for p in f.get("head_pages") or []], done_pages(done, f)) for f in contracts
    )
    strategic_budget = AGENT_MAX_STRATEGIC_OCR_PAGES  # 战略合同单独计，不被主合同用完；两者都还受全案总上限约束
    did_ocr = False
    hit_limit = False  # 有扫描合同因页数上限没读完
    failures: dict[str, str] = {}  # 有页识别失败、上传材料取不到的扫描合同：文件名 → 哪几页（#406）
    stopped_early: set[str] = set()  # 因找到目标条款而提前停的扫描主合同 file_id

    supplement = SupplementDispute()

    queue = rereads + contracts
    for i, f in enumerate(queue):
        text_reread = f in rereads
        if not (missing or need_signature or need_warranty or text_reread):
            break
        strategic = f.get("identified_type") == "战略合同"
        if strategic:
            initial.settle(fields)
            missing = {c for c in missing if _is_missing(fields, _CLAUSE_INDICATOR[c])}
            need_warranty = "warranty_period" not in blocked and needs_warranty_period(fields)
        # 主合同读完才知道争议是否转引战略合同，逐份判断；放开后不再收回（战略合同原文填入后转引标记就没了）
        quoted_keys = barred_from_strategic(fields, quoted_keys)
        barred = blocked | (quoted_keys | written_keys(fields, files) if strategic else set())  # 不从这一份补的字段
        wanted = {c for c in missing if _CLAUSE_INDICATOR[c] not in barred}
        if supplement.held and is_strategic_supplement(f):
            wanted.discard("dispute")  # 已有一份补充协议的争议条款备用，不为它再读别的补充协议
        find_warranty = need_warranty and "warranty_period" not in barred
        if strategic and not (wanted or find_warranty):
            continue  # 只差签章页：战略合同的签章页不是本案的
        later: list[dict] = []  # 提前停止时没读到的扫描文字层页：不给条款抽取看，只并进 pages
        if not f.get("is_scanned"):
            # 文字版战略合同、要重读的文字版主合同：已有逐页文本，直接定向抽取条款
            ocr_pages = list(f.get("pages") or []) or [{"page": 1, "text": f.get("text") or ""}]
        else:
            pdf = file_store.get(f.get("file_id"))
            reused = done_pages(done, f)
            cap = min(strategic_budget if strategic else budget, _total_left(used))
            targets = _ocr_targets(
                wanted, need_signature and not strategic, find_warranty,
                breach_quoted="breach" in wanted and any(is_quoted(fields.get(k)) for k in BREACH_KEYS),
            )
            if pdf is None or (cap <= 0 and not f.get("head_pages") and not reused):
                # 字节已淘汰 / 丢失，或页数已用完：一页都不识别；有扫描文字层就只用它抽条款，否则跳过（条款保持缺失）
                if pdf is not None:
                    hit_limit = hit_limit or bool(_unread_pages(f, pdf))
                elif not _read_all_pages(f):
                    failures[f.get("filename", "合同")] = page_failure_note(
                        f.get("filename", "合同"), _unread_pages(f, None), lost=True
                    )
                ocr_pages = list(f.get("pages") or [])
                if not _scan_layer_rest(f, {p["page"] for p in ocr_pages}):
                    continue
            else:
                ocr_pages, left, failed, stopped = await _ocr_for_targets(pdf, f, cap, targets, reused)
                if stopped and not strategic:
                    stopped_early.add(f["file_id"])
                spent = cap - left
                used += spent
                if strategic:
                    strategic_budget -= spent
                else:
                    budget -= spent
                if failed:
                    failures[f.get("filename", "合同")] = page_failure_note(f.get("filename", "合同"), failed)
                if left <= 0:
                    # 上限用完时还有没读的页：目标若仍没找到，不能当作「合同没约定」。按 known_pages 的严格口径算读到：
                    # OCR 只回来「- 3 -」这类页码的页不能证明那页没有条款
                    known = set(known_pages({"pages": ocr_pages}))
                    total = f.get("page_count") or pdf_page_count(pdf)
                    hit_limit = hit_limit or any(n not in known for n in range(1, total + 1))
            # 最终没读到的扫描文字层页退回去用（#202；页数上限、识别失败、原件缺失都一样，PR #204 评审）。
            # 目标条款已在重新识别的页里找到（提前停止）时，兜底页不给条款抽取看，免得取到扫描仪认错的那份
            rest = _scan_layer_rest(f, {p["page"] for p in ocr_pages})
            if rest:
                if targets <= locate_clause_bodies([p for p in ocr_pages if is_read(p)]):
                    later = rest
                else:
                    ocr_pages = sorted(ocr_pages + rest, key=lambda p: p["page"])

        if not ocr_pages:
            continue
        did_ocr = True  # 抽过条款就要写回：要识别的页全部失败、只从已有文字层的页抽到的也算（#406）
        # 回填该合同的逐页文本，供 provenance 定位页码 + 后续展示
        f["pages"] = ocr_pages
        f["clauses_from_part"] = bool(f.get("is_scanned")) and not fully_read(f)  # 抽条款时还有页没读到
        f["text"] = "\n\n".join(p["text"] for p in ocr_pages if p["text"])

        try:
            extracted = await _extract_clauses(f)
        except RuntimeError as exc:
            if supplement.held and strategic and wanted == {"dispute"} and not find_warranty:
                # 已有补充协议的争议条款，只为它读原文：读不成就换回补充协议的（#375）
                logger.warning("读取战略合同原文条款失败（%s）", type(exc).__name__)
                supplement.failed.add(f.get("filename", "合同"))
                continue
            if not text_reread or reread:
                raise
            # 只为初次抽取取自战略合同的条款重读主合同：读不成就用原来的值、标待核实，不让整次分析失败（#285）
            logger.warning("重读主合同条款失败（%s）", type(exc).__name__)
            initial.reread_failed = True
            continue
        if later:
            _merge_pages(f, later)  # 后面的节点（台数核对等）用得上
        filename = f.get("filename", "合同")
        mark = _mark_ocr_src if f.get("is_scanned") else _mark_file_src
        dispute_before = snapshot(fields, DISPUTE_KEYS)
        if strategic:
            barred |= make_room(fields, extracted, barred)
        for key in _ALL_CLAUSE_KEYS:
            if key in barred or (strategic and key not in STRATEGIC_CLAUSE_KEYS) or (
                text_reread and key not in reread | initial.keys
            ):
                continue
            if _is_missing(fields, key) or is_quoted(fields[key]):
                node = extracted.get(key)
                if isinstance(node, dict) and not _is_missing({key: node}, key):
                    fields[key] = mark(node, filename)
        for key in [] if strategic or text_reread else _CONTRACT_AUTHORITATIVE_KEYS:
            if key == "project_site" and f.get("main_contract") and not _is_missing(fields, key):
                continue  # 主合同的工程地点不一定是本案几张订单的，已有的不覆盖
            node = extracted.get(key)
            if isinstance(node, dict) and not _is_missing({key: node}, key):
                fields[key] = mark(node, filename)
        if strategic:
            _mark_strategic_dispute_location(fields, extracted, filename)
        elif "dispute_clause_text" not in blocked:
            apply_strategic_dispute_ref(fields, [f])  # 模型漏了「争议……按战略合同执行」时补上（#126）
        apply_rule_guards(fields, files)
        apply_strategic_guards(fields, files)
        if strategic:
            supplement.put_off(fields, dispute_before, f, queue[i + 1 :])
        missing = {c for c in missing if _is_missing(fields, _CLAUSE_INDICATOR[c])}
        need_signature = need_signature and _needs_signature_page(fields, files)
        need_warranty = "warranty_period" not in blocked and needs_warranty_period(fields)

    initial.settle(fields)
    from_supplement = supplement.restore(fields)
    if name := initial.fall_back(fields):
        _mark_strategic_dispute_location(fields, initial.held["dispute"], name)
    missing = {c for c in missing if _is_missing(fields, _CLAUSE_INDICATOR[c])}
    if did_ocr:
        # 有新 OCR 文本：重新逐页锚定，令条款字段拿到真实页码 + channel=ocr
        enrich_provenance(fields, files)
        apply_strategic_guards(fields, files)  # 按锚定后的实际来源再把关
        apply_registry_source_guard(fields, files)
        drop_main_contract_totals(fields, files)
    main_hit_limit = hit_limit and not (picked.case and picked.case.get("file_id") in stopped_early)
    unsure = initial.mark_unsure(fields, failures, main_hit_limit)
    if from_supplement:
        supplement.note_originals(fields, failures, hit_limit)
    if hit_limit or failures:
        why = "；".join([*failures.values(), *([OCR_BUDGET_HINT] if hit_limit else [])])
        _mark_clauses_unread(fields, missing, need_warranty, why, _all_main_clause_sections_read(contracts))
    if failures and _is_missing(fields, "contract_sign_date"):
        node = dict(fields.get("contract_sign_date") or {})
        fields["contract_sign_date"] = {**node, "value": None, "src": f"{'；'.join(failures.values())}，签约日期未读到，请查看合同材料"}
    # 合同都读完了、或因找到目标条款提前停，仍没有违约条款：换掉上传阶段「扫描件暂未识别」的出处（#344）
    breach_absent = mark_breach_absent(fields, files, stopped_early)
    if not (did_ocr or hit_limit or failures or breach_absent or unsure):
        return _unknown_marked_only(state)
    mark_unknown_materials(fields, files, reread)
    update: dict = {"extracted_fields": fields, "ocr_pages_used": used}
    if did_ocr:
        update["files"] = all_files
    return update


def _toc_clause_sections_read(f: dict) -> bool:
    """扫描合同有目录，且按目录估出的条款部分（合同书 / 专用条件 / 通用条件等）各页都已有文字。"""
    pages = f.get("pages") or []
    total = f.get("page_count") or 0
    if not f.get("is_scanned") or not total:
        return False
    priority = toc_priority_pages(pages, total, {"breach"})
    known = {p["page"] for p in pages if is_fully_read(p)}
    return bool(priority) and all(n in known for n in priority)


def _all_main_clause_sections_read(contracts: list[dict]) -> bool:
    """
    每份扫描主合同要么全文都读到了，要么按目录估出的条款部分都读到了，且至少一份是按目录读完的；扫描的战略合同
    也都全文读完了：只有这样才能说「条款部分里没有违约条款」。有一份没读完（又没有目录可依），就不能替它下结论（#175 评审）。
    """
    main = [f for f in contracts if f.get("identified_type") != "战略合同"]
    toc = [_toc_clause_sections_read(f) for f in main]
    if not (any(toc) and all(t or fully_read(f) for f, t in zip(main, toc))):
        return False
    # 战略 / 框架合同也可能补出违约条款（STRATEGIC_CLAUSE_KEYS）：扫描件须全文读完才下结论（#175 复审）
    strategic = [f for f in contracts if f.get("identified_type") == "战略合同" and f.get("is_scanned")]
    return all(fully_read(f) for f in strategic)


def _mark_clauses_unread(
    fields: dict, missing: set[str], need_warranty: bool, why: str, toc_read: bool = False
) -> None:
    """
    OCR 页数上限用完、有页识别失败或上传材料取不到（#406），目标条款仍缺失：出处写明原因 why
    （OCR_BUDGET_HINT、page_failure_note；审核页可见，起诉状【待补充】后也带上），不让律师误以为合同没有约定
    （#71；CODING_STANDARDS.md「LLM、OCR 与解析出错」）。不加断点：律师看出处提示自行查原件。
    例外：每份主合同都按目录读完了条款部分（toc_read）、违约条款原文和利率都没读到时，违约条款出处写明这一点、
    不带没读完的原因，派生规则按合同未约定写逾期付款利息 + LPR 并标待核实（开发口径，律师未明确，用户选定 2026-11-16，待律师确认；
    docs/agents/complaint-rules.md「逾期利息」）。抽到的条款只写了乙方违约责任的不在例外之内，抽出的费率也不能当成甲方的同样写明原因。
    """
    keys = [_CLAUSE_INDICATOR[c] for c in missing]
    if need_warranty:
        keys.append("warranty_period")
    for key in keys:
        node = dict(fields.get(key) or {})
        if is_quoted(node):
            # 审批表引述过这一条（#366）：引述（出处里的，或保留的质保期）留着，也不按「目录读完未见」处理
            node["src"] = f"{why}，合同可能未读完，未读到此条款；{node.get('src') or ''}"
        elif not _is_missing(fields, key):
            continue
        elif toc_read and key == _CLAUSE_INDICATOR["breach"] and _is_missing(fields, "breach_clause_text"):
            # 违约条款原文已抽到（只差利率）时不是「没有违约条款」，照旧交律师核对（#175 评审）
            node["value"] = None
            node["src"] = f"{TOC_CLAUSES_READ_NOTE}，未见甲方逾期付款违约条款；合同其余页（技术规范等）未全部识别，待核实"
        else:
            node["value"] = None
            node["src"] = f"{why}，合同可能未读完，未读到此条款，请查看合同材料"
        fields[key] = node
    if plaintiff_rate_extracted(fields):
        # 条款只写了乙方违约责任，抽出的费率也不能当成甲方的（#569），甲方逾期付款的约定可能就在没读到的页上：值照旧给律师看，出处带上原因，
        # 派生规则据此留【待补充】，不按合同未约定写。按目录读完条款部分的也一样：与只抽到乙方条款、没抽到费率的一致
        node = fields[_CLAUSE_INDICATOR["breach"]]
        node["src"] = f"{node.get('src') or ''}（抽到的条款只写了乙方的违约责任，费率没写明是甲方逾期付款的，没有采用；{why}，合同可能未读完，请查看合同材料）"


def _acceptance_from_approval(fields: dict) -> bool:
    """
    验收日期缺失，或只是从审批表「政府验收时间」兜底来的（不是报告批准日期）：这种日期不参与「取最晚」
    比较，扫描报告读到批准日期就替换掉（兜底律师未明确，待确认单（十一）第 18 题）。
    """
    node = fields.get("acceptance_latest_date")
    src = str(node.get("src") or "") if isinstance(node, dict) else ""
    return _is_missing(fields, "acceptance_latest_date") or "政府验收时间" in src


# ── 签约日期被印章遮挡（确认单（七）第 7 题选 B）──────────────────────────────────
# 普通 OCR 会把被公章盖住的日期读成一个确定的错日期、且漏掉我方盖章旁的手写日期，抽取提示词无从判断；
# 对签约日期所在的扫描签署页另做一次签署栏专用识别（返回结构见 prompts/ocr-signature.md），
# 日期被遮挡 / 看不清时取我方盖章处日期
_OCCLUDED_RE = re.compile(r"覆盖|遮挡|遮住|盖住|压住|看不清|模糊|不清|无法辨认|难以辨认|无法识别")
_OUR_ROLE_RE = re.compile(r"乙方|供货方|供方|卖方|出卖人|承包方|承包人|分包方|分包人|承揽方|承揽人|安装方")


def _parse_signature_json(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _our_party(parties: list) -> dict | None:
    """我方（原告）盖章处：称谓是乙方 / 供货方 / 承包方等，或单位名称是原告总公司及其分公司。"""
    hq = PLAINTIFF_HQ_NAME.split("（")[0]
    for p in parties:
        if not isinstance(p, dict):
            continue
        if _OUR_ROLE_RE.search(str(p.get("role") or "")) or (hq and hq in str(p.get("name") or "")):
            return p
    return None


def _sign_dates(data: dict) -> list[tuple[str, object, bool]]:
    """签署栏里写了的日期：[(谁的, 原文, 能否看清)]。能否看清只认明确的 true（缺失 / 非布尔都不算看清）。"""
    out = []
    if data.get("shared_date"):
        out.append(("公共", data["shared_date"], data.get("shared_date_legible") is True))
    for p in data.get("parties") if isinstance(data.get("parties"), list) else []:
        if isinstance(p, dict) and p.get("date"):
            out.append((str(p.get("role") or "一方"), p["date"], p.get("date_legible") is True))
    return out


def _clean_ymd(raw: object) -> tuple[int, int, int] | None:
    return None if "?" in str(raw) or "？" in str(raw) else parse_date(raw)


def seal_date_override(fields: dict, data: dict, filename: str, page: int) -> dict | None:
    """
    签署栏识别结果 → 新的签约日期节点；不需要改时返回 None（#172 评审后的规则）：
    - 有日期被印章遮挡 / 看不清（明确标 false；没标时看说明里是否写日期被遮挡），且我方盖章处日期明确标清楚
      → 取我方日期（确认单（七）第 7 题选 B）；
    - 写了的日期都明确标清楚 → 取最晚的（确认单（六）第 4 题选 D）。说明里只是提到「被印章覆盖」、
      但各日期都标了清楚的，以清楚为准；
    - 其余（我方日期也看不清 / 没标、可读性说不清）不改，保留原值：律师未明确（待确认单（十一）第 14 题），
      答复不同时改这里。与现值相同也不改。
    改了的标待核实，出处写原识别值（「原识别为「…」」），通道记为 OCR。
    """
    dates = _sign_dates(data)
    ours = _our_party(data.get("parties") if isinstance(data.get("parties"), list) else [])
    old = _str_value(fields, "contract_sign_date")
    old_ymd = parse_date(old)
    notes = str(data.get("notes") or "")
    flagged_unclear = any(
        (who == "公共" and data.get("shared_date_legible") is False)
        for who, _, _ in dates
    ) or any(
        isinstance(p, dict) and p is not ours and p.get("date") and p.get("date_legible") is False
        for p in (data.get("parties") if isinstance(data.get("parties"), list) else [])
    )
    unflagged = [d for d in dates if not d[2]]  # 没明确标清楚的日期
    noted_unclear = bool(unflagged) and "日期" in notes and bool(_OCCLUDED_RE.search(notes))
    head = f"《{filename}》第{page}页签署栏专用识别"
    was = f"原识别为「{old or '无'}」"
    if flagged_unclear or noted_unclear:
        if not ours or ours.get("date_legible") is not True:
            return None
        ymd = _clean_ymd(ours.get("date"))
        if ymd is None or ymd == old_ymd:
            return None
        role = str(ours.get("role") or "我方")
        src = (f"{head}：{role}（我方）盖章处日期；签署栏日期被印章遮挡或看不清（{was}），"
               "按律师规则取我方盖章处日期（OCR识别，请核实），待核实")
    else:
        if not dates or unflagged:
            return None
        parsed = [_clean_ymd(raw) for _, raw, _ in dates]
        if any(y is None for y in parsed):
            return None
        ymd = max(parsed)
        if ymd == old_ymd:
            return None
        if len(dates) == 1:
            # 签署栏只有一处写了日期（其余各方没写，不是看不清）：出处只说看到的（#172 复审）
            src = (f"{head}：签署栏只有{dates[0][0]}处写了日期，其余未写日期（{was}）"
                   "（OCR识别，请核实），待核实")
        else:
            who = "、".join(d[0] for d in dates)
            src = (f"{head}：{who}日期均清楚，按律师规则取盖章页记载的最晚日期（{was}）"
                   "（OCR识别，请核实），待核实")
    return {"value": f"{ymd[0]}年{ymd[1]}月{ymd[2]}日", "src": src, "page": page, "channel": "ocr"}


_SIGNATURE_PAGE_RE = CLAUSE_BODY_PATTERNS["signature"]


def _signature_target(fields: dict, files: list[dict]) -> tuple[dict, int] | None:
    """
    要复核的扫描签署页 (合同文件, 页码)：签约日期出自扫描合同某页（OCR）时取那一页；签约日期缺失或还是
    审批表的（普通 OCR 因遮挡没读出），从已识别的扫描合同页里找签章页（#172 评审）。律师改过的不复核。
    files 是 `case_files` 给的：有几份合同时只看本案那一份，认不准就找不到（#369）。
    """
    sign = fields.get("contract_sign_date")
    sign = sign if isinstance(sign, dict) else {}
    if is_lawyer_confirmed(sign):
        return None
    src = str(sign.get("src") or "")
    scanned = [f for f in files if f.get("identified_type") == "合同" and f.get("is_scanned")]
    source = sign.get("source_file")
    types = {f.get("filename"): f.get("identified_type") for f in files}
    # 暂取审批表日期（含扫描审批表 OCR 出来、也带页码与 OCR 通道的）：去合同签章页复核（#172 复审）
    from_approval = (
        types.get(source) == "审批表" if source else "审批表" in src_with_piece_types(src, files)
    )
    if not _is_missing(fields, "contract_sign_date") and not from_approval:
        if isinstance(sign.get("page"), int) and (sign.get("channel") == "ocr" or has_ocr_mark(src)):
            for f in scanned:
                if (source and f.get("filename") == source) or (not source and f"《{f.get('filename')}》" in src):
                    return f, sign["page"]
        return None  # 出自文字版合同（文字层日期）或找不到对应的扫描合同：不复核
    for f in scanned:
        for pg in reversed(f.get("pages") or []):
            if isinstance(pg.get("page"), int) and _SIGNATURE_PAGE_RE.search(str(pg.get("text") or "")):
                return f, pg["page"]
    return None


def _note_unreviewed(fields: dict, reason: str) -> dict:
    """
    签署栏没复核成（页数用完 / 合同上传材料取不到 / 识别失败 / 结果看不懂）：保留原值，出处注明未复核及原因、
    标待核实，交律师核对原件（宁缺勿造）。
    """
    node = fields.get("contract_sign_date")
    if not isinstance(node, dict):
        return fields
    fields = copy.deepcopy(fields)
    node = dict(node)
    node["src"] = f"{node.get('src') or ''}（签署栏未复核：{reason}，日期是否被印章遮挡请核对原件），待核实"
    fields["contract_sign_date"] = node
    return fields


async def signature_ocr_node(state: GraphState) -> dict:
    """
    签约日期出自扫描合同签署页（或因遮挡没读出、暂取审批表）时，对签署页做一次签署栏专用识别（占全案 OCR
    总页数 1 页，排在验收报告 OCR 之后，不抢报告页数）；日期被印章遮挡 / 看不清时改取我方盖章处日期并标待核实
    （确认单（七）第 7 题选 B），双方都清楚取最晚日期（（六）第 4 题）。没复核成时出处写明原因，不影响流程。
    """
    fields = state.get("extracted_fields", {})
    files = case_files(state.get("files", []))
    target = _signature_target(fields, files)
    used = state.get("ocr_pages_used") or 0
    if target is None:
        return {}
    if _total_left(used) <= 0:
        return {"extracted_fields": _note_unreviewed(fields, OCR_BUDGET_HINT)}
    f, page = target
    pdf = file_store.get(f.get("file_id")) if f.get("file_id") else None
    if pdf is None:
        return {"extracted_fields": _note_unreviewed(fields, f"合同{LOST}")}
    count_pages(sent=1)
    try:
        text = await ocr_signature_page(pdf, page)
    except Exception as exc:  # noqa: BLE001 — 签署栏复核失败不影响主流程，签约日期保持原值
        logger.warning("签署栏识别失败：%s", type(exc).__name__)
        return {"extracted_fields": _note_unreviewed(fields, "识别失败"), "ocr_pages_used": used + 1}
    if not text.strip() and not await page_under_read(pdf, page, text):
        return {"extracted_fields": _note_unreviewed(fields, "这一页是空白页"), "ocr_pages_used": used + 1}
    data = _parse_signature_json(text)
    if not data:
        return {"extracted_fields": _note_unreviewed(fields, "识别结果无法解析"), "ocr_pages_used": used + 1}
    node = seal_date_override(fields, data, f.get("filename", "合同"), page)
    if node is None:
        return {"ocr_pages_used": used + 1}
    fields = copy.deepcopy(fields)
    fields["contract_sign_date"] = node
    mark_unknown_materials(fields, files)
    return {"extracted_fields": fields, "ocr_pages_used": used + 1}


async def report_ocr_node(state: GraphState) -> dict:
    """
    扫描验收报告按需 OCR（新案卷核对：报告常是手机拍照，没有文本层）：还有没读过的扫描报告就
    逐页 OCR（读哪些页、先后、两个上限怎么管见 report_reads.plan_pages，台数不够时怎么接着读见
    report_reads.read_reports、_qty_to_reach），再按**全部**验收报告汇总
    ——文字版报告已抽到的批准日期与 OCR 读到的取最晚（确认单第 10 题，_merge_acceptance_date），
    台数 = 文字版报告与扫描报告去重后的份数（_merge_acceptance_qty、_count_acceptance）；
    安装地点还没有时取第一份读到「安装地点」的扫描报告（OCR 待核实）。
    预算用尽、有页识别失败或扫描报告的上传材料取不到时在日期 / 台数出处里注明可能不全、待核实（宁缺勿造：
    不把子集当全案结论），页数用完的注明 OCR_BUDGET_HINT、接着读时数够台数就停的注明 report_reads.ENOUGH、
    识别服务不可用而停下的写明原因、材料取不到的点名哪几份（与签署栏复核的「合同上传材料取不到」一致）；一页扫描报告都没读到时，已有日期 / 台数只来自其余材料，同样注明。
    每份没读到的页和原因、数出台数没有都记在材料上（report_reads.record_unread / mark_counted），台数断点据此告诉律师
    哪些没读到、哪些没算进台数。
    """
    fields = state.get("extracted_fields", {})
    files = copy.deepcopy(state.get("files", []))
    reports = [f for f in files if f.get("identified_type") == "验收报告"]
    # 还有没读过的页就补读（部分扫描的报告 text 不为空，按页判断，#79 评审）
    scanned: list[dict] = []
    pdfs: dict[int, bytes] = {}
    lost: list[str] = []  # 原件取不到（字节已淘汰 / 丢失）、又没读完的扫描报告：不能静默略过
    for f in reports:
        if not f.get("is_scanned"):
            continue
        pdf = file_store.get(f["file_id"]) if f.get("file_id") else None
        if pdf is None:
            if not _read_all_pages(f):
                lost.append(f"《{f.get('filename', '验收报告')}》")
                record_lost(f)
        elif _unread_pages(f, pdf):
            f["page_count"] = f.get("page_count") or pdf_page_count(pdf)
            pdfs[len(scanned)] = pdf
            scanned.append(f)
    if not scanned and not lost:
        return {}
    used = state.get("ocr_pages_used") or 0
    left = _total_left(used)
    incomplete = bool(lost)
    ocr_reports: list[tuple[str, list[dict]]] = []
    ocr_files: list[dict] = []
    # 逐份读到底时，8 份 7 页的报告读到第 5 份就用完 30 页，后 3 份一页没读、台数少数
    # （新案卷核对：8 台数成 6 台）；先读哪些页见 report_reads.plan_pages
    unread_pages = [_unread_pages(f, pdfs[i]) for i, f in enumerate(scanned)]
    done = state.get("ocr_done")
    reused = {(i, n): page for i, f in enumerate(scanned) for n, page in done_pages(done, f).items()}
    target = _qty_to_reach(fields)

    def enough(plan: list[tuple[int, int]], results: list[dict | None]) -> bool:
        return _counted_so_far(fields, reports, scanned, plan, results) >= (target or 0)

    plan, results, asked, beyond = await read_reports(
        unread_pages,
        left,
        AGENT_MAX_REPORT_OCR_PAGES,
        _pages_for_later_steps(fields, files, done),
        lambda batch: _ocr_pages([(pdfs[i], n) for i, n in batch], [reused.get(t) for t in batch]),
        enough if target is not None else None,
        reused,
    )
    cut_short = len(plan) < sum(map(len, unread_pages))  # 有页不去读，原因是 beyond（区别于 OCR 本身失败）
    used += asked
    still_unread = unread_reasons(unread_pages, plan, results, beyond)
    for i, (f, unread) in enumerate(zip(scanned, still_unread)):
        pages = [page for (k, _), page in zip(plan, results) if k == i and page]
        if unread:
            incomplete = True  # 有页超时 / 失败 / 没认全，或因页数上限、台数已够、识别服务不可用没去读
        record_unread(f, unread)
        if not _merge_report_pages(f, pages):
            continue
        if not f["text"].strip():
            incomplete = True  # 整份都是空白页（多半是扫坏了）：说明不了这份报告的日期（#570）
            record_unread(f, {**{p["page"]: BLANK for p in f["pages"]}, **unread})
        ocr_reports.append((f.get("filename", "验收报告"), f["pages"]))
        ocr_files.append(f)
    # 没读全的原因写进出处：页数上限触发要注明（成本上限不静默降级），数够台数就停的、识别服务不可用而停下的
    # 也写明，原件取不到的点名哪几份；识别失败没有更具体的原因可写
    reasons = [beyond] if cut_short else []
    if any(UNAVAILABLE in unread.values() for unread in still_unread):
        reasons.append(UNAVAILABLE_SRC)
    if lost:
        reasons.append(f"{'、'.join(lost)}{LOST}")
    if not ocr_reports:
        if not incomplete:
            return {"ocr_pages_used": used}
        # 一页扫描报告都没读到（页数已用完、OCR 不可用或原件全都取不到）：已有的验收日期 / 台数只来自
        # 其余材料，出处注明可能不全，不当作全案结论（#85 评审）
        fields = copy.deepcopy(fields)
        _mark_counted_by_extraction(reports)
        for key in ("acceptance_latest_date", "elevator_qty_by_acceptance", "elevator_qty"):
            # 文字版报告数不出台数的提醒去掉后并进这一句，整段只留一个「待核实」
            _note_incomplete(fields, key, unread_scan_note(reasons, pop_uncounted_hint(fields, key)))
        return {"extracted_fields": fields, "files": files, "ocr_pages_used": used}

    fields = copy.deepcopy(fields)
    missed = ""  # 扫描报告没读全的说明（不带「可能不全，待核实」，台数汇总时与其他原因并成一句）
    if incomplete:
        missed = "部分扫描报告未识别" + (f"（{'；'.join(reasons)}）" if reasons else "")
    _merge_acceptance_date(fields, ocr_reports, incomplete_tail(missed))
    _merge_acceptance_qty(fields, reports, ocr_files, missed)
    if _is_missing(fields, "install_address"):
        for filename, pages in ocr_reports:
            found = first_install_address(pages)
            if found:
                value, page = found
                fields["install_address"] = {
                    "value": value,
                    "src": f"《{filename}》第{page}页安装地点（OCR识别，请核实）",
                    "page": page,
                    "channel": "ocr",
                }
                break
    return {"extracted_fields": fields, "files": files, "ocr_pages_used": used}


def _qty_to_reach(fields: dict) -> int | None:
    """
    扫描报告要读到数出几台为止：合同台数，没取到时用审批表签约台数；都没有返回 None，不接着读（#610）。审批表台数在这里只决定
    读多少页，不写进任何台数、不参与台数比对（_qty_mismatch）。
    """
    return parse_qty(_str_value(fields, "elevator_qty_by_contract")) or parse_qty(
        _str_value(fields, "elevator_qty_by_approval")
    )


def _pages_for_later_steps(fields: dict, files: list[dict], done: DonePages | None) -> int:
    """
    接着读报告时给后面两步留的页数，按它们最多会读的算（#610）：签署栏复核要做的留 1 页（signature_ocr_node）；台数对不上时
    补读合同数 VGE 的，留合同还没读的页（contract_scan_node，_contract_rest）。合同最多读 AGENT_MAX_OCR_PAGES 页，留了之后
    报告仍有上百页可读。复用的页（done）不用留。没有合同台数（_qty_mismatch 比不了）或认不准本案合同时，那一步不补读合同，不给合同留页。
    """
    seen = case_files(files)
    no_rescan = parse_qty(_str_value(fields, "elevator_qty_by_contract")) is None or unclear_reason(files)
    rest = [] if no_rescan else _contract_rest(seen, done)
    return (_signature_target(fields, seen) is not None) + sum(cost(todo, done_pages(done, f)) for f, _, _, todo in rest)


def _counted_so_far(
    fields: dict, reports: list[dict], scanned: list[dict], plan: list[tuple[int, int]], results: list[dict | None]
) -> int:
    """只读到这里就停的话，验收报告台数会写几台（同 _merge_acceptance_qty：一台没数出时沿用已有的）。用副本数，不改材料。"""
    files = [dict(f) for f in scanned]
    ocr_files = [
        f for i, f in enumerate(files) if _merge_report_pages(f, [p for (k, _), p in zip(plan, results) if k == i and p])
    ]
    counted = _count_acceptance(reports, ocr_files)[0]
    return counted or parse_qty(_str_value(fields, "elevator_qty_by_acceptance")) or 0


def _note_incomplete(fields: dict, key: str, note: str) -> None:
    """在字段出处后追加「可能不全」说明；没有值的字段出处直接写说明。"""
    node = dict(fields.get(key) or {})
    if _is_missing(fields, key):
        node["value"] = None
        node["src"] = note
    else:
        node["src"] = single_incomplete_note(f"{node.get('src') or ''}；{note}".lstrip("；"))
    fields[key] = node


def _merge_acceptance_date(
    fields: dict, ocr_reports: list[tuple[str, list[dict]]], partial: str
) -> None:
    """
    OCR 读到的批准日期与文字版报告已抽到的日期取最晚（确认单第 10 题；审批表兜底的日期不参与比较，
    见 _acceptance_from_approval）。扫描报告没读全、或有报告首页没读到批准日期时，最晚日期可能漏掉：
    已有日期也标待核实，出处写「可能不全」/「可能不是最晚」（宁缺勿造）。
    """
    undated = sum(first_pages_without_date(pages) for _, pages in ocr_reports)
    if undated:
        partial += f"；{undated} 份扫描报告未识别出批准日期，可能不是最晚，待核实"
    best = None
    for filename, pages in ocr_reports:
        found = latest_approved_date(pages)
        if found and (best is None or _date_key(found[0]) > _date_key(best[1][0])):
            best = (filename, found)
    existing = None if _acceptance_from_approval(fields) else _str_value(
        fields, "acceptance_latest_date"
    )
    if best is None or (existing and _date_key(existing) >= _date_key(best[1][0])):
        if partial and not _is_missing(fields, "acceptance_latest_date"):
            node = dict(fields["acceptance_latest_date"])
            note = "已与扫描报告比对，取最晚" if best else "扫描报告未读到批准日期"
            node["src"] = f"{node.get('src') or ''}（{note}{partial}）"
            fields["acceptance_latest_date"] = node
        return
    filename, (value, page) = best
    fields["acceptance_latest_date"] = {
        "value": value,
        "src": f"《{filename}》第{page}页批准日期（多份取最晚；OCR识别，请核实{partial}）",
        "page": page,
        "channel": "ocr",
    }


def _mark_counted_by_extraction(reports: list[dict]) -> None:
    """验收台数沿用抽取时数出的：部分扫描的报告已有的文字当时也数了（apply_acceptance_count），断点里不能说没算进去。"""
    for f in reports:
        if f.get("is_scanned") and count_acceptance_units([f]) is not None:
            mark_counted(f)


def _count_acceptance(reports: list[dict], ocr_files: list[dict]) -> tuple[int, list[str], bool]:
    """
    数验收台数，返回（台数，出处各项，有没有报告数不出台数）。
    文字版报告按设备代码 / 报告编号认（text_report_ids），扫描报告先按首页（「设备品种」栏）认——手机拍照常把报告编号
    裁掉，按编号去重会少数；某份扫描报告认不出首页时，退回按设备代码 / 报告编号认。各份材料的标识放在一起数，同一份报告
    只算一份（合并版与单份、文字版与扫描件同时上传，怎么算同一份见 acceptance_report.count_distinct_reports），
    读不到标识的首页照算；只凭停在年份的编号当成重复的，出处提醒。什么都认不出的报告不算进台数，第三项为真。
    数出台数的扫描报告就地标记（report_reads.mark_counted），台数断点据此说明哪几份没算进去。
    """
    text_reports = [f for f in reports if not f.get("is_scanned") and f.get("text")]
    typed = read_text_reports(text_reports)
    ids, gaps = [typed.ids], []
    by_head = []
    for f in ocr_files:
        heads = report_first_page_ids(f.get("pages") or [])
        by_head.append(bool(heads))
        read = None if heads else read_text_reports([f])
        ids.append(read.ids if read else heads)
        gaps.append(read.gaps if read else [])
    text_qty, *scan_qty = count_distinct_reports(ids)
    parts: list[str] = []
    if text_qty:
        parts.append(f"文字版报告 {text_qty} 台{report_gap_note(typed.gaps, parenthesized=True)}")
    doubtful = doubtful_duplicates(ids)[1:]
    for f, found, has_head, gap, qty, doubt in zip(ocr_files, ids[1:], by_head, gaps, scan_qty, doubtful):
        if not found:
            continue
        mark_counted(f)
        name = f"《{f.get('filename', '验收报告')}》"
        dup = (len(found) if has_head else sum(count_distinct_reports([found]))) - qty
        why = DOUBTFUL_DUPLICATE_NOTE if doubt else ""
        unit = "页" if has_head else "台"
        note = f"（另有 {dup} {unit}与已计数的报告设备代码 / 报告编号相同，不重复计数{why}）" if dup else ""
        if has_head:
            parts.append(f"{name}按报告首页计数 {qty} 份{note}")
        else:
            parts.append(f"{name}按设备代码 / 报告编号计数 {qty} 台{note}{report_gap_note(gap, parenthesized=True)}")
    uncounted = bool(text_reports and not ids[0]) or not all(ids[1:])
    return text_qty + sum(scan_qty), parts, uncounted


def _merge_acceptance_qty(
    fields: dict,
    reports: list[dict],
    ocr_files: list[dict],
    missed: str,
) -> None:
    """
    把数出的台数（_count_acceptance）写进验收报告台数；有报告数不出台数的，在出处注明「有报告数不出台数，可能不全，待核实」，
    不静默保留旧的子集数（宁缺勿造）。
    missed 是扫描报告没读全的说明（没有为空串）；与「有报告数不出台数」并成一句，只留一个「可能不全，待核实」。
    """
    total, parts, uncounted = _count_acceptance(reports, ocr_files)
    if not total:
        _mark_counted_by_extraction(reports)
        if not _is_missing(fields, "elevator_qty_by_acceptance"):
            # 文字版报告数不出台数时抽取阶段已注明（extraction.apply_acceptance_count）：去掉后并进下面这句
            uncounted = pop_uncounted_hint(fields, "elevator_qty_by_acceptance") or uncounted
            node = dict(fields["elevator_qty_by_acceptance"])
            node["src"] = single_incomplete_note(
                f"{node.get('src') or ''}（扫描报告未数出台数{incomplete_tail(missed, uncounted)}）"
            )
            fields["elevator_qty_by_acceptance"] = node
        return
    fields["elevator_qty_by_acceptance"] = {
        "value": total,
        "src": single_incomplete_note(
            f"{' + '.join(parts)}，共 {total} 台（OCR识别，请核实{incomplete_tail(missed, uncounted)}）"
        ),
        "channel": "ocr",
    }


def _date_key(value: str) -> tuple[int, int, int]:
    return parse_date(value) or (0, 0, 0)


def _str_value(fields: dict, key: str) -> str | None:
    node = fields.get(key)
    val = node.get("value") if isinstance(node, dict) else node
    if val is None:
        return None
    s = str(val).strip()
    return s or None


def _qty_mismatch(fields: dict) -> tuple[int, int] | None:
    """
    合同台数与验收报告台数不一致时返回 (合同, 报告)；律师已定最终台数则不再过问。
    只比合同台数：合同台数没读到（约定台数暂取审批表）时，审批表与报告不一致也返回 None——不暂停、
    不核对 VGE，验收台数不标待核实，出处只附审批表台数（derived_fields.elevator_qty_field）。
    律师未明确，待确认单（十一）第 11 题，答复不同时改这里、derived_fields.elevator_qty_field 与
    validators.check_elevator_qty（「需处理」清单里的说明）。
    """
    if is_lawyer_confirmed(fields.get("elevator_qty")):
        return None
    contract = parse_qty(_str_value(fields, "elevator_qty_by_contract"))
    acceptance = parse_qty(_str_value(fields, "elevator_qty_by_acceptance"))
    if contract is None or acceptance is None or contract == acceptance:
        return None
    return contract, acceptance


def _contract_rest(
    files: list[dict], done: DonePages | None
) -> list[tuple[dict, bytes, dict[int, dict], list[int]]]:
    """
    台数对不上时各份扫描合同要补读的页：（合同，上传材料，认本案合同时识别过、还没并进 pages 的开头几页，要识别的页码）。
    连同已读的合计不超过 AGENT_MAX_OCR_PAGES，复用的页（done）不占；上传材料取不到的不列。
    """
    out = []
    budget = AGENT_MAX_OCR_PAGES
    for f in files:
        if not (f.get("is_scanned") and f.get("identified_type") == "合同"):
            continue
        pdf = file_store.get(f.get("file_id")) if f.get("file_id") else None
        if pdf is None:
            continue
        # 退回去用的扫描文字层页不算读过：照样补读，读到就替换（#202）
        have = {p.get("page") for p in f.get("pages") or [] if not p.get("scan_layer")}
        head = {p["page"]: p for p in f.get("head_pages") or [] if p["page"] not in have}
        read = have | set(head)
        reused = done_pages(done, f)
        budget -= cost(read, reused)
        total = f.get("page_count") or pdf_page_count(pdf)
        todo = within_budget([n for n in range(1, total + 1) if n not in read], reused, budget)
        budget -= cost(todo, reused)
        out.append((f, pdf, head, todo))
    return out


async def _ocr_rest_of_contracts(
    files: list[dict], total_left: int, done: DonePages | None = None
) -> tuple[bool, int]:
    """
    把扫描合同尚未 OCR 的页补读完（读哪些页见 _contract_rest，另受全案剩余总页数 total_left 约束），
    就地更新 files；返回（files 是否有更新，送 OCR 的页数）。认本案合同时识别过、还没并进 pages 的开头几页一起并进去，
    分批与整批失败的判断同只上传本案合同时一样：当作在这里识别成功。
    """
    did = False
    spent = 0
    for f, pdf, head, todo in _contract_rest(files, done):
        reused = done_pages(done, f)
        todo = within_budget(todo, reused, total_left - spent)
        by_page = {p.get("page"): p for p in f.get("pages") or []}
        order = sorted([*head, *todo])
        for start in range(0, len(order), OCR_MAX_CONCURRENCY):
            chunk = order[start : start + OCR_MAX_CONCURRENCY]
            to_ocr = [n for n in chunk if n not in head]
            got = [head[n] for n in chunk if n in head] + (await _ocr_batch(pdf, to_ocr, reused) if to_ocr else [])
            if not got:
                break
            by_page.update({p["page"]: p for p in got})
            did = True
        spent += cost(todo, reused)
        # 补读完仍没读到的扫描文字层页退回去用（页数不够、识别失败），设备清单在后面时台数不至于漏数（PR #204 评审）
        rest = _scan_layer_rest(f, set(by_page))
        if rest:
            by_page.update({p["page"]: p for p in rest})
            did = True
        pages = sorted(by_page.values(), key=lambda p: p.get("page") or 0)
        f["pages"] = pages
        f["text"] = "\n\n".join(p["text"] for p in pages if p.get("text"))
    return did, spent


async def contract_scan_node(state: GraphState) -> dict:
    """
    台数核对准备（补充确认单第 2 题）：合同台数与验收报告台数不一致时，把扫描合同剩余页
    （设备清单通常在最后）补读完，数出 VGE 型号（家用电梯，无需验收报告）的台数
    （清单怎么认见 services/equipment_list.py）。出现过 VGE 但台数数不准时只记「出现过」、台数留空，
    由 qty_check 在问题里提醒律师核对。
    与断点分成两个节点：断点恢复时节点会从头重跑，OCR 不能放在断点节点里。
    有几份合同时只读、只数本案那一份；认不准的不补读，出现过 VGE 也只提醒核对、不写台数（#369）。
    """
    fields = state.get("extracted_fields", {})
    if _qty_mismatch(fields) is None:
        return {}
    files = copy.deepcopy(state.get("files", []))
    used = state.get("ocr_pages_used") or 0
    seen_files = case_files(files)
    unclear = unclear_reason(files)
    did_ocr, spent = (False, 0) if unclear else await _ocr_rest_of_contracts(
        seen_files, _total_left(used), state.get("ocr_done")
    )
    text = "\n".join(
        f.get("text") or "" for f in seen_files if f.get("identified_type") == "合同"
    )
    vge, seen = count_vge_units(text)
    if unclear:
        vge = 0
    fields = copy.deepcopy(fields)
    if seen:
        why = f"{CONTRACT_UNCLEAR_HINT}，设备清单台数未取" if unclear else "设备清单台数未能自动识别"
        fields["elevator_qty_vge"] = {
            "value": vge or None,
            "src": f"合同设备清单中 VGE 型号（家用电梯）台数{CODE_COUNT_MARK}"
            if vge
            else f"合同中出现 VGE 型号，但{why}，待核实",
        }
    update: dict = {"extracted_fields": fields, "ocr_pages_used": used + spent}
    if did_ocr:
        update["files"] = files
    return update


async def qty_check_node(state: GraphState) -> dict:
    """
    合同台数与验收报告台数不一致、且差额不是 VGE 家用电梯时，暂停提醒律师核对
    （报告是否齐全 / 有无补充协议 / 是否口头取消部分电梯），由律师确定验收台数（补充确认单第 2 题）；
    合同里出现过 VGE 的，问题末尾附上 VGE 台数，数不准时请律师核对。
    扫描报告没读完时，在请律师核对之前先写明哪些没读到、几份没算进台数（report_reads.unread_reports_note，#597）：
    不说的话律师会以为自己漏传。
    没有验收报告台数、只有审批表 / 合同台数时，也暂停请律师确认（不拿签约台数代替验收台数，
    见 _qty_without_acceptance_pending）。
    """
    fields = state.get("extracted_fields", {})
    no_acceptance = _qty_without_acceptance_pending(fields, state.get("files", []))
    if no_acceptance is not None:
        return _ask_qty(fields, no_acceptance)
    mismatch = _qty_mismatch(fields)
    if mismatch is None:
        return {}
    contract, acceptance = mismatch
    vge_node = fields.get("elevator_qty_vge")
    vge = parse_qty(_str_value(fields, "elevator_qty_vge")) or 0
    if vge and acceptance == contract - vge:
        return {}  # 差额正好是家用电梯：按验收报告台数继续（最终台数已标待核实提醒）
    mismatched = f"合同约定 {contract} 台，验收报告 {acceptance} 台，两者不一致。"
    unread = unread_reports_note(state.get("files", []))
    lines = [
        *([mismatched, unread, "请核对："] if unread else [f"{mismatched}请核对："]),
        "1、验收报告是否齐全（有无漏传）？",
        "2、是否存在补充协议更改了电梯台数？",
        "3、是否双方口头默认取消了部分电梯？",
        "漏传了验收报告或补充协议的，请点「补充材料」加上后重新分析。",
    ]
    if isinstance(vge_node, dict):
        lines.append(
            f"另：合同中有 VGE 型号（家用电梯，无需验收报告）{vge} 台。"
            if vge
            else "另：合同中出现 VGE 型号（家用电梯，无需验收报告），台数请核对。"
        )
    lines.append("确认后，请选择起诉状「N 台电梯均于……验收合格」写几台；暂不确定的，提交时让输入框空着，该处写【待补充】。")
    return _ask_qty(
        fields,
        _with_qty_candidates(
            fields,
            {
                "kind": "confirm",
                "question": "\n".join(lines),
                "options": [str(acceptance), str(contract)],
                "field_keys": ["elevator_qty"],
            },
            ["elevator_qty_by_acceptance", "elevator_qty_by_contract"],
        ),
    )


def _with_qty_candidates(fields: dict, pending: dict, source_keys: list[str]) -> dict:
    """
    给台数确认断点附上带结构化来源的候选（PR #310 维护者决定第 1 点）：取值、顺序与 options 一致，律师点候选时
    材料面板显示它的来源。options 照旧保留：升级前的前端与质量统计照常用它。列不出候选时不加，与旧断点相同。
    """
    candidates = qty_confirm_options(fields, source_keys)
    return {**pending, "field_options": {"elevator_qty": candidates}} if candidates else pending


def _lawyer_answer(answer: object) -> dict:
    """确认断点的作答写成字段；留空记为律师已答、值为空，起诉状写【待补充】，派生规则不再兜底（宁缺勿造）。"""
    if answer is None or not str(answer).strip():
        return {"value": None, "src": "律师确认：系统提问时留空"}
    return {"value": answer, "src": "律师确认"}


def _ask_qty(fields: dict, pending: dict) -> dict:
    """
    暂停请律师定起诉状台数。律师留空：记为律师已答、值为空，起诉状写【待补充】，台数断点不再问，也不按验收报告
    台数写（没人确认过的台数不进起诉状；维护者决定 2026-12-28，#545）。没有验收报告台数、审批表与合同台数又不同的，
    留空仍算冲突，validate 的冲突断点会再问一次（complaint-rules「台数」）。
    """
    decisions = interrupt({"pending": pending})
    fields = copy.deepcopy(fields)
    fields["elevator_qty"] = _lawyer_answer((decisions or {}).get("elevator_qty"))
    return {"extracted_fields": fields}


def _qty_without_acceptance_pending(fields: dict, files: list[dict]) -> dict | None:
    """
    没有验收报告台数、律师也没确认过起诉状台数，但审批表 / 合同写了台数：暂停请律师确认验收合格的
    台数。签约台数不能证明已验收（宁缺勿造），不自动写进「N 台电梯均于……验收合格」（抽取模型预填的
    elevator_qty 由 derived_fields.elevator_qty_field 清空，断点输入框也不预填它（前端 pendingInputs，#560））。
    问题里列出各来源台数及原出处，并区分「没有验收报告」与「报告已上传但没数出台数」（保留原因；扫描报告
    没读完的，另写读了多少、还有多少没读到，只读了一部分、没数出台数时出处里没有这些，#597）。
    审批表 / 合同都没写台数时不问，起诉状留【待补充】。来由：#168 评审撤回「无验收报告时用审批表 /
    合同台数兜底」，#168 复审补上清空模型预填值。
    """
    if is_lawyer_confirmed(fields.get("elevator_qty")):
        return None
    if parse_qty(_str_value(fields, "elevator_qty_by_acceptance")) is not None:
        return None
    sources: list[tuple[int, str]] = []
    for key, name in (("elevator_qty_by_approval", "审批表"), ("elevator_qty_by_contract", "合同")):
        qty = parse_qty(_str_value(fields, key))
        if qty is not None:
            node = fields.get(key)
            src = str(node.get("src") or "").strip() if isinstance(node, dict) else ""
            sources.append((qty, f"{name}写 {qty} 台：{src or '来源未注明'}"))
    if not sources:
        return None
    if any(f.get("identified_type") == "验收报告" for f in files):
        node = fields.get("elevator_qty_by_acceptance")
        why = str(node.get("src") or "").strip() if isinstance(node, dict) else ""
        head = "已上传验收报告，但没有数出验收台数" + (f"（{why}）" if why else "") + "。"
    else:
        head = "材料中没有验收报告，验收合格的台数无从印证。"
    unread = unread_reports_note(files, counted=False)
    lines = [head, *([unread] if unread else []), *(text for _, text in sources)]
    lines.append("请核对后选择起诉状「N 台电梯均于……验收合格」写几台；暂不确定的，提交时让输入框空着，该处写【待补充】。")
    options = list(dict.fromkeys(str(q) for q, _ in sources))
    return _with_qty_candidates(
        fields,
        {
            "kind": "confirm",
            "question": "\n".join(lines),
            "options": options,
            "field_keys": ["elevator_qty"],
        },
        ["elevator_qty_by_approval", "elevator_qty_by_contract"],
    )


async def retention_node(state: GraphState) -> dict:
    """
    质保金确认（确认单第 9 题、补充确认单第 4 题）：合同约定了质保金时暂停，请律师按本次
    起诉是否包含质保金（或只含已到期的部分）选定起诉状「被告应按合同约定支付至 X% 合同款」。
    选项按质保金条款的分期比例给出（如 5% → 100%/95%；满一年 2%、满二年 3% → 100%/97%/95%）。
    """
    fields = state.get("extracted_fields", {})
    ratio = parse_percent(_str_value(fields, "retention_ratio"))
    lawyer_set = is_lawyer_confirmed(fields.get("payable_ratio"))
    # 「已付 + 欠款」已与付款条款的累计节点对上（payable_ratio_field）：比例已定，不再问律师
    # 正常图里 retention 在 validate（派生字段）之前，这里当场匹配，不能等派生结果（#54 评审）
    matched = payable_ratio_field(fields)
    from_stages = bool(matched) and str(matched.get("src") or "").startswith(PAYABLE_FROM_STAGES)
    # 只是银行质保保函、合同款里没有扣留质保金：不问律师，比例由 payable_ratio_field 定（节点拆不出写 100%，对不上留空）
    if not ratio or lawyer_set or from_stages or retention_is_guarantee(fields):
        return {}
    clause = _str_value(fields, "retention_clause_text")
    unpaid = _str_value(fields, "retention_unpaid_amount")
    lines = ["本次起诉的欠款包含质保金吗？"]
    lines.append(f"合同约定了质保金（{ratio:g}%）" + (f"：{clause}" if clause else "。"))
    lines.append(f"审批表「未付款项构成」中质保金为：{unpaid or '未识别'}。")
    lines.append(
        "审批表「未付款金额」即本次起诉的欠款金额。起诉状按您选的比例写「被告应按合同约定支付至…合同款」。"
    )
    options = payable_ratio_options(fields)
    decisions = interrupt(
        {
            "pending": {
                "kind": "confirm",
                "question": "\n".join(lines),
                "options": list(options),
                "option_notes": options,
                "field_keys": ["payable_ratio"],
            }
        }
    )
    decisions = decisions or {}
    if "payable_ratio" not in decisions:
        # 请求里根本没有这个键（重复提交、两个标签页各提交一次等）≠ 律师留空：不记，下次断点照常追问（#198 评审）
        return {}
    fields = copy.deepcopy(fields)
    # 律师留空（输入框写明暂不确定可留空）：记为律师已答、值为空，起诉状写【待补充】、不再追问。
    # 不记的话派生规则会按「有质保金」兜底填 100%，等于替律师定了起诉范围（宁缺勿造，用户决定 2026-12-09）
    fields["payable_ratio"] = _lawyer_answer(decisions["payable_ratio"])
    return {"extracted_fields": fields}
