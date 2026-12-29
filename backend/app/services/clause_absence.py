# 合同里没有某条款时，条款字段出处怎么写：按需 OCR 读完（或找到目标条款就停）后，争议解决条款、甲方逾期付款违约条款
# 仍缺失时，按每份主合同读到了哪些页写明「合同已全文读完，未见……」或「合同第…页已识别，……；第…页未识别，待核实」
# （#176、#344）。只读字段与材料、改写出处，不做 OCR / LLM；何时调用由 agent 节点编排（争议条款在 validate_node，
# 违约条款在 ocr_augment_node，后者传入因找到目标条款而提前停的合同）。「读到」的口径见 page_reads.known_pages。
from __future__ import annotations

from app.services.derived_fields import (
    CLAUSE_QUOTED_HINT,
    CONTRACT_UNCLEAR_HINT,
    DISPUTE_ABSENT_NOTE,
    OCR_BUDGET_HINT,
    TOC_CLAUSES_READ_NOTE,
    only_plaintiff_breach,
)
from app.services.extraction import (
    RETENTION_CLAUSE_DROPPED_NOTE,
    SELLER_RATE_DROPPED_NOTE,
    is_missing,
)
from app.services.page_reads import (
    format_page_ranges,
    fully_read,
    known_pages,
    page_failures,
)

# 违约条款的三个字段：合同全文读完或因找到目标条款提前停、仍都为空时一并改写出处（`mark_breach_absent`）
BREACH_KEYS = ("breach_clause_text", "breach_interest_rate_text", "breach_interest_clause_location")
# 合同全文读完、仍没有甲方逾期付款违约条款时违约字段出处的说法：替换上传阶段「扫描件暂未识别」的出处。
# 派生规则不看它——违约字段都为空时照旧按合同未约定处理
BREACH_ABSENT_NOTE = "合同已全文读完，未见甲方逾期付款违约条款"
# 扫描合同按需 OCR 因找到目标条款而提前停、仍没有甲方逾期付款违约条款时写的说法，填已识别 / 未识别页码
BREACH_PAGES_READ_NOTE = "合同第{read}页已识别，未见甲方逾期付款违约条款；第{unread}页未识别，待核实"


def mark_dispute_absent(fields: dict, files: list[dict]) -> None:
    """
    争议条款为空、且每份主合同都全文读到了（文字版；扫描件每一页都有文字）时，在争议条款出处写明
    「合同已全文读完，未见争议解决条款」：派生规则只凭这个标记按「未约定」处理。没有主合同、有一页没读到、
    已标页数上限 / 识别失败 / 未识别的，都不写；抽条款时还有页没读到（clauses_from_part）、之后补读台数时才读到的也不写，
    条款没有再抽过（#406）（#176 评审：出处为空不能证明合同读完了）。审批表引述了争议条款的也不写：
    合同里多半有、只是没抽到，交律师核对（#366）。分不清哪份是本案合同的同样不写（#369）；认准了的，files 里只有本案合同。
    """
    node = fields.get("dispute_clause_text")
    if not is_missing(fields, "dispute_clause_text"):
        return
    src = str(node.get("src") or "") if isinstance(node, dict) else ""
    told = (DISPUTE_ABSENT_NOTE, OCR_BUDGET_HINT, CLAUSE_QUOTED_HINT, CONTRACT_UNCLEAR_HINT)
    if any(note in src for note in told) or page_failures(src) or (isinstance(node, dict) and node.get("strategic_ref")):
        return
    main = main_contracts_read(files)
    if not main or any(f.get("clauses_from_part") for f in main):
        return
    fields["dispute_clause_text"] = {**(node if isinstance(node, dict) else {}), "value": None, "src": f"{cited_names(main)}{DISPUTE_ABSENT_NOTE}"}


def mark_breach_absent(fields: dict, files: list[dict], stopped_early: set[str] | None = None) -> bool:
    """
    按需 OCR 后违约条款三个字段（`BREACH_KEYS`）都为空时，按主合同读到的页改写三者出处，value 保持 null；改了返回
    True（#344）。上传阶段扫描件还没正文，模型把出处写成「《x.pdf》为扫描件暂未识别（OCR识别，请核实）」，OCR 后条款
    仍缺失时这句一直留着，和派生字段 interest_term 的「合同未约定甲方逾期付款违约金」矛盾，律师会以为系统没读合同。

    逐份主合同写（`breach_pages_note`；扫描的战略 / 框架合同须全文读完，否则不改）：全文读完的写
    「合同已全文读完，未见甲方逾期付款违约条款」；因找到目标条款而提前停的写哪些页已识别、哪些页未识别并标待核实；
    没有提前停（某一批整批识别失败、读到最后仍有页没读到）或原件缺失的整句不改，交律师看原件。多份主合同按文件分别写、
    以「；」相连；每份都读完时并成一句
    「《甲.pdf》、《乙.pdf》合同已全文读完，……」。

    提前停、停之前又有页识别失败的（出处已标 page_failure_note，#406），按页码写完后带上识别失败的页：派生规则据此不按合同
    未约定处理。没有提前停的识别失败整句不改。

    下列情形照旧不改：已标页数上限（OCR_BUDGET_HINT）或按目录读完（TOC_CLAUSES_READ_NOTE）；违约条款原文、条款位置或
    利率有任一已抽到（只差利率不是「没有违约条款」）；抽到的利率出自乙方延迟交货、已去掉（SELLER_RATE_DROPPED_NOTE，
    原出处说明了去掉的缘由）；违约条款其实是逾期返还保修款 / 质保金的约定、已清空（RETENTION_CLAUSE_DROPPED_NOTE，
    `extraction.apply_rule_guards` 写明了缘由）；审批表引述了违约条款（CLAUSE_QUOTED_HINT，#366）；主合同都是文字版（上传阶段模型已读过全文，它写的出处如「仅有乙方逾期交货违约金条款，
    无甲方逾期付款违约条款」更具体，也没有「暂未识别」可换）。
    派生规则与起诉状只看有没有识别失败的页：没有的，三个字段都为空时照旧按合同未约定写逾期付款利息 + 一年期 LPR。

    抽到的违约条款只写了乙方违约责任的（#569）也按合同未约定写：提前停的，已识别 / 未识别的页码接在条款原文的出处后面，值不动。
    """
    if only_plaintiff_breach(fields):
        return _note_pages_beside_plaintiff_clause(fields, files, stopped_early or set())
    if any(not is_missing(fields, k) for k in BREACH_KEYS):
        return False
    nodes = [fields.get(k) if isinstance(fields.get(k), dict) else {} for k in BREACH_KEYS]
    srcs = [str(n.get("src") or "") for n in nodes]
    kept = (
        OCR_BUDGET_HINT, TOC_CLAUSES_READ_NOTE, SELLER_RATE_DROPPED_NOTE, RETENTION_CLAUSE_DROPPED_NOTE,
        CLAUSE_QUOTED_HINT,
    )
    if any(hint in s for s in srcs for hint in kept):
        return False
    main = [f for f in files if f.get("identified_type") == "合同"]
    strategic = [f for f in files if f.get("identified_type") == "战略合同" and f.get("is_scanned")]
    if not any(f.get("is_scanned") for f in main) or not all(fully_read(f) for f in strategic):
        return False
    notes = [breach_pages_note(f, stopped_early or set()) for f in main]
    failed = next(filter(None, map(page_failures, srcs)), "")
    if any(n is None for n in notes) or (failed and not any(notes)):
        return False
    if any(notes):
        src = "；".join(f"{cited_names([f])}{n or BREACH_ABSENT_NOTE}" for f, n in zip(main, notes))
    else:
        src = f"{cited_names(main)}{BREACH_ABSENT_NOTE}"
    if failed:
        src += f"（其中{failed}）"
    if all(s == src for s in srcs):
        return False
    for key, node in zip(BREACH_KEYS, nodes):
        fields[key] = {**node, "value": None, "src": src}
    return True


def _note_pages_beside_plaintiff_clause(fields: dict, files: list[dict], stopped_early: set[str]) -> bool:
    """抽到的违约条款只写了乙方违约责任：条款原文的出处后面接上提前停的各份主合同哪些页没识别；有接返回 True。"""
    main = [f for f in files if f.get("identified_type") == "合同"]
    notes = [f"{cited_names([f])}{n}" for f in main if (n := breach_pages_note(f, stopped_early))]
    if not notes:
        return False
    node = fields["breach_clause_text"]
    fields["breach_clause_text"] = {**node, "src": "；".join([str(node.get("src") or ""), *notes])}
    return True


def breach_pages_note(f: dict, stopped_early: set[str]) -> str | None:
    """
    一份主合同在违约字段出处里怎么写（`mark_breach_absent`）：全文读完（文字版；扫描件每一页都有文字）为空串；
    `nodes._ocr_for_targets` 因找到目标条款而提前停的（stopped_early 记着 file_id），写
    「合同第1、3–5页已识别，未见甲方逾期付款违约条款；第2、6–25页未识别，待核实」，页码按连续区间写。
    没读到的页一律列进「未识别」：停下后没去读的、超时的、返回空的、只回来「- 3 -」这类页码的都一样，
    统一按未识别处理（维护者决定，2026-12-22）。停下时找的是违约条款
    还是付款 / 争议条款都这样写，不看读过的页里有没有违约条款正文。「已识别」与 `fully_read` 同用 `known_pages`
    的严格口径。
    为 None（整句不改，交律师看原件）：没有提前停的（某一批整批识别失败、读到最后仍有页没读到、原件缺失），
    或一页都没识别出来。
    """
    if not f.get("is_scanned"):
        return "" if (f.get("text") or "").strip() else None
    if fully_read(f):
        return ""
    known = known_pages(f)
    read = sorted(known)
    unread = [n for n in range(1, (f.get("page_count") or 0) + 1) if n not in known]
    if f.get("file_id") not in stopped_early or not read or not unread:
        return None
    return BREACH_PAGES_READ_NOTE.format(read=format_page_ranges(read), unread=format_page_ranges(unread))


def main_contracts_read(files: list[dict]) -> list[dict]:
    """每份主合同都全文读到了（文字版有正文；扫描件每一页都有文字）时返回这些主合同；没有主合同或有一份没读完返回空列表。"""
    main = [f for f in files if f.get("identified_type") == "合同"]
    if all(not f.get("is_scanned") and (f.get("text") or "").strip() or fully_read(f) for f in main):
        return main
    return []


def cited_names(files: list[dict]) -> str:
    """出处里列文件名：「《合同一.pdf》、《合同二.pdf》」。"""
    return "、".join(f"《{f.get('filename', '合同')}》" for f in files)
