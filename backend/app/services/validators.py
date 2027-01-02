# ② 确定性交叉校验：金额勾稽 / 台数三源一致 / 信用代码校验位 / 日期合法性
#
# 设计意图（对应 AGENTS.md「校验用代码，不用 LLM」）：
#   所有可量化的一致性判断都在这里用确定性 Python 完成，LLM 只负责"抽出数字"，
#   "比对"由本模块算。每个检查返回 ValidationCheck，供 confidence/状态映射与 UI 使用。
#
#   applicable 字段区分"检查不适用（输入缺失，无法判断）"与"检查过且失败（真冲突）"，
#   这样上层能把「缺失」与「冲突」分开——缺失走 missing，冲突才是最高优先级的 conflict。
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field

from app.services.doc_search import dispute_source, refers_to_strategic
from app.services.lawyer_source import is_lawyer_src
from app.services.ocr_source import is_ocr_src
from app.services.payment_nodes import (
    case_payment_section,
    match_cumulative,
    parse_payment_stages,
)

# 律师指定了一份主合同加几张订单时，主合同写的总价、台数的出处里带这句（services/order_totals.py 写入，#635）
MAIN_CONTRACT_HINT = "不是本案几张订单的"


def _main_not_taken(src: object, label: str) -> str:
    """合同这一栏没有值，是因为主合同写了、但没有采用：不能说没读到。不是这种情况返回空串。"""
    return f"主合同写的{label}{MAIN_CONTRACT_HINT}，没有采用" if MAIN_CONTRACT_HINT in str(src or "") else ""


# ── 结果模型 ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ValidationCheck:
    """单项交叉校验结果。message 为面向律师的中文说明。"""

    key: str
    passed: bool
    message: str
    related_fields: list[str] = field(default_factory=list)
    # applicable=False 表示本次检查跳过（既非通过也非冲突）：passed=False 是没读到、没法核对，要让律师知道没核对过；
    # passed=True 是本案没有这回事（如没有转引战略合同），审核页不列
    applicable: bool = True
    # 通过但需律师留意（如台数不一致、已按律师规则取验收报告口径）：前端标橙色提醒，不算冲突
    needs_review: bool = False

    @property
    def is_conflict(self) -> bool:
        """真冲突 = 适用且未通过。缺失场景 applicable=False，不算冲突。"""
        return self.applicable and not self.passed


# ── 解析辅助 ──────────────────────────────────────────────────────────────────


def parse_amount(raw: object) -> float | None:
    """把金额（可能带千分位/货币符号/单位）解析为浮点数，失败、或大到浮点数放不下的返回 None。"""
    if raw is None:
        return None
    number = raw
    if not isinstance(raw, (int, float)):
        number = re.sub(r"[，,\s]", "", unicodedata.normalize("NFKC", str(raw)))
        number = re.sub(r"[^\d.\-]", "", number)
    try:
        value = float(number)
    except (ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def parse_qty(raw: object) -> int | None:
    """把台数解析为整数（容忍 '6台' / '6.0'），失败返回 None。"""
    num = parse_amount(raw)
    if num is None:
        return None
    if abs(num - round(num)) > 1e-9:
        return None
    return round(num)


# 日期写法：从材料文字里读日期都用这一份，匹配结果交 date_from_match 转成数值。
# 「日」的两位数字被换行或空格隔开时，只有写成「X月X X日」才按同一个数读（「2024年2月2\n6日」是 26 日，#394），
# 其余只取前一位，后一个数字多半是别的内容：后面是「号」的常是楼栋、梯号（「2024年2月2 6号楼」）；用 - / . 分隔的
# 日期到数字就写完了（「2024-2-2 6日内付清」）；后面什么都没有的分不清（「2024年2月2 6:30」的 6 是时间）
DATE_PATTERN = (
    r"(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*(?:月\s*(\d\s+\d)(?=\s*日)|[月\-/.]\s*(\d{1,2}))\s*[日号]?"
)
_DATE_RE = re.compile(DATE_PATTERN)
_DAYS_IN_MONTH = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


def parse_date(raw: object) -> tuple[int, int, int] | None:
    """解析常见中文/ISO 日期为 (年,月,日) 并校验合法性，失败/非法返回 None。"""
    if raw is None:
        return None
    m = _DATE_RE.search(unicodedata.normalize("NFKC", str(raw)))
    return date_from_match(m) if m else None


def date_from_match(m: re.Match[str]) -> tuple[int, int, int] | None:
    """
    DATE_PATTERN 的匹配结果 → (年,月,日)；没有这一天（2 月 31 日）返回 None。
    1、2 组是年、月；两位数字被隔开的「日」在第 3 组，其余在第 4 组。
    """
    year, month, day = int(m.group(1)), int(m.group(2)), int(re.sub(r"\s", "", m.group(3) or m.group(4)))
    if not (1 <= month <= 12):
        return None
    max_day = _DAYS_IN_MONTH[month - 1]
    # 2 月闰年判断
    if month == 2 and not (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)):
        max_day = 28
    if not (1 <= day <= max_day):
        return None
    return (year, month, day)


# ── 金额勾稽：总额 == 已付 + 未付 ────────────────────────────────────────────


def check_amounts(
    total: object,
    paid: object,
    unpaid: object,
    *,
    srcs: tuple[object, object, object] = (None, None, None),
    payable_ratio: object = None,
    stage_ends: list[float] | None = None,
) -> ValidationCheck:
    """
    金额勾稽：合同总价 == 已付 + 未付（按分容差）。缺任一项则不适用。

    差额正好是未到期部分时通过（#283）：「已付 + 未付」比总价少的部分恰为「合同总价 ×（1 − 支付至比例）」、
    支付至比例 payable_ratio < 100%，且这个比例是付款条款某个节点的累计比例（stage_ends，由调用方从本案付款条款
    拆出）——审批表「未付款金额」只记已到期的部分，剩下的是还没到期的质保金等（确认单（六）第 1 题）。比例要对得上
    付款节点才算数：只凭「已付 + 未付」反推出来的比例必然对得上差额，不能证明勾稽；拆不出节点、比例未定或不是节点
    比例时维持冲突。

    srcs 为三项金额的出处：三项都是律师确认（lawyer_source.is_lawyer_src，冲突断点作答或审核页改过）时，
    差额对不上也不算冲突，标「律师已确认」需律师留意（#283，与台数断点 #213 一致）；律师清空的不适用，改了值的
    按改后的值重算。
    """
    key = "amount_reconcile"
    related = ["total_amount", "paid_amount", "unpaid_amount"]
    t, p, u = parse_amount(total), parse_amount(paid), parse_amount(unpaid)

    if t is None or p is None or u is None:
        return ValidationCheck(
            key, False, "合同总价、已付、未付金额没有读全，未核对。", related, applicable=False
        )

    if abs(t - (p + u)) <= 0.01:
        return ValidationCheck(
            key,
            True,
            f"金额对得上：总价 {_yuan(t)} = 已付 {_yuan(p)} + 未付 {_yuan(u)}。",
            related,
        )
    gap = t - (p + u)
    undue = _undue_part_note(t, gap, payable_ratio, stage_ends or [])
    if undue:
        return ValidationCheck(
            key,
            True,
            f"金额对得上：总价 {_yuan(t)}，已付 {_yuan(p)} + 未付 {_yuan(u)}，{undue}。",
            related,
        )
    mismatch = f"金额对不上：总价 {_yuan(t)} ≠ 已付 {_yuan(p)} + 未付 {_yuan(u)}（差 {_yuan(gap)}）"
    if all(is_lawyer_src(s) for s in srcs):
        return ValidationCheck(
            key, True, f"{mismatch}。律师已确认以上金额，请留意。", related, needs_review=True
        )
    return ValidationCheck(key, False, f"{mismatch}。", related)


def _undue_part_note(total: float, gap: float, payable_ratio: object, stage_ends: list[float]) -> str:
    """差额正好是付款节点之后未到期部分时的说明；不是返回空串。"""
    ratio = parse_amount(payable_ratio)
    if gap <= 0.01 or ratio is None or not 0 < ratio < 100:
        return ""
    # 比例须是付款条款的节点（派生值写成「95%」，按百分点微差比对）；不是节点的证明不了差额是未到期部分
    end = next((e for e in stage_ends if abs(e - ratio) <= 0.01), None)
    if end is None or abs(total * (100 - end) / 100 - gap) > 0.01:
        return ""
    return f"差额 {_yuan(gap)} 为合同总价 {100 - end:g}% 的未到期部分（付款节点付至 {end:g}%）"


def _yuan(amount: float) -> str:
    """金额展示：千分位 + 两位小数（原先用 :g 只保留 6 位有效数字，638667.2 会显示成 638667）。"""
    return f"{amount:,.2f} 元"


# ── 台数三源一致：签约(审批) / 合同 / 验收 ──────────────────────────────────


def check_elevator_qty(
    by_approval: object,
    by_contract: object,
    by_acceptance: object,
    *,
    final_qty: object = None,
    final_src: object = None,
    vge_qty: object = None,
    contract_src: object = None,
) -> ValidationCheck:
    """
    台数三源比对。少于两源不适用；有验收报告、或律师已确认起诉状台数时不算冲突（需律师留意），
    否则不一致即冲突。

    final_qty / final_src 为起诉状台数 elevator_qty 的取值与出处：出处以「律师」开头即律师已确认
    （qty_check 断点写「律师确认」、冲突断点写「律师确认修改」、审核页编辑写「律师人工确认修改」，
    统一用 lawyer_source.is_lawyer_src 判断），说明写「律师已确认按 N 台」，
    不再写系统按哪一口径定（#208：律师选了合同台数后面板仍写「以验收报告为准」，与起诉状相反）。
    没有验收报告、审批表与合同不一致时，律师确认即不算冲突（维护者决定，#213；开发口径，律师未明确，
    待确认单（十一）第 15 题）：台数断点已请律师选过，validate 不再因台数冲突再停一次，起诉状重算冲突时
    也不标高亮；律师清空了台数按未确认处理。
    vge_qty 为合同设备清单里 VGE 家用电梯台数（nodes.contract_scan_node 数出）。
    contract_src 是合同台数的出处：没有值时据此分清是没读到，还是主合同写了、没有采用。

    律师留空或清空了台数（出处是律师、没有值）：起诉状写【待补充】，说明照此写，不写「按验收报告」（#545）；
    合同与报告的差额正好是 VGE 时提醒家用电梯，其余不一致的才请律师核对报告是否齐全等（补充确认单第 2 题）。
    律师填了但认不出数字的（「十三」）：起诉状照填写的内容写，说明也照此写。
    律师没确认时，说明与起诉状台数的取法一致（derived_fields.elevator_qty_field、nodes.qty_check_node）：
    合同与报告不一致——差额正好是 VGE 时按报告写并提醒家用电梯，否则由台数确认断点请律师选定
    （补充确认单第 2 题），不写「以验收报告为准」；合同与报告一致、只有审批表不同时以验收报告为准
    （确认单第 3 题）；合同台数没读到时按验收报告写（律师未明确，待确认单（十一）第 11 题）。
    律师答复不同时，这里与 derived_fields.elevator_qty_field、nodes._qty_mismatch 一起改。
    律师确认只改「没有验收报告」时的 passed（冲突 → 通过、需律师留意），其余情况状态只看三个来源。
    """
    key = "qty_consistency"
    related = [
        "elevator_qty_by_approval",
        "elevator_qty_by_contract",
        "elevator_qty_by_acceptance",
    ]
    sources = {
        "审批表": parse_qty(by_approval),
        "合同": parse_qty(by_contract),
        "验收报告": parse_qty(by_acceptance),
    }
    present = {name: qty for name, qty in sources.items() if qty is not None}

    not_taken = _main_not_taken(contract_src, "台数")
    if len(present) < 2:
        short = f"{not_taken}；其余写明台数的材料不足两份" if not_taken else "写明台数的材料不足两份"
        return ValidationCheck(key, False, f"{short}，未比对台数。", related, applicable=False)

    lawyer_qty = parse_qty(final_qty) if is_lawyer_src(final_src) else None
    confirmed = f"律师已确认按 {lawyer_qty} 台" if lawyer_qty is not None else ""
    distinct = set(present.values())
    if len(distinct) == 1:
        qty = distinct.pop()
        srcs = "、".join(present.keys())
        note = f"台数一致：{srcs}均为 {qty} 台"
        return ValidationCheck(
            key, True, note + (f"；{confirmed}。" if confirmed else "。"), related
        )
    detail = "；".join(f"{name} {qty} 台" for name, qty in present.items())
    acceptance = present.get("验收报告")
    contract = present.get("合同")
    if acceptance is None and not confirmed:
        # 没有验收报告、律师也没定台数：审批表与合同不一致即冲突
        return ValidationCheck(
            key, False, f"台数不一致：{detail}。请核实以哪份材料为准。", related
        )
    vge = parse_qty(vge_qty) or 0
    # 差额正好是 VGE 家用电梯的台数：差额已有解释，不必再查报告是否漏传
    vge_note = (
        f"合同中含 VGE 家用电梯 {vge} 台（无需验收报告）"
        if vge and contract is not None and acceptance == contract - vge
        else ""
    )
    if confirmed:
        note = confirmed
    elif is_lawyer_src(final_src) and str(final_qty or "").strip():
        # 填 0 的已在上面算律师确认，不会走到这里
        note = "律师填写的台数没有认出数字，起诉状照填写的内容写，请核对"
    elif is_lawyer_src(final_src):
        note = "律师未选定台数，起诉状写【待补充】"
        if vge_note:
            note += f"；{vge_note}"
        elif contract is not None and contract != acceptance:
            note += "；请核对验收报告是否齐全、有无补充协议或口头取消部分电梯"
    elif contract is not None and contract != acceptance:
        if vge_note:
            note = f"{vge_note}，按验收报告 {acceptance} 台写、标待核实"
        else:
            # validate 排在 qty_check 之后（#212 评审）：差额不是 VGE 的，台数断点已问过、律师留空的走上面那支；
            # 走到这里的是律师在审核页改了或清空了 VGE 台数、差额才对不上的，以及 #545 之前在断点留空的案件
            note = (
                f"合同与验收报告相差 {abs(contract - acceptance)} 台，律师未选定台数，"
                f"起诉状暂按验收报告 {acceptance} 台写、标待核实；"
                "请核对验收报告是否齐全、有无补充协议或口头取消部分电梯"
            )
    elif contract is None:
        note = f"{not_taken or '合同台数未读到'}，按验收报告 {acceptance} 台写，请核验"
    else:
        note = f"按律师规则以验收报告 {acceptance} 台为准"
    return ValidationCheck(key, True, f"台数不一致：{detail}。{note}。", related, needs_review=True)


# ── 统一社会信用代码：18 位 + 字符集 + 校验位（GB 32100-2015）──────────────

# 代码字符集（不含 I O S V Z），下标即字符权值
_USCC_CHARS = "0123456789ABCDEFGHJKLMNPQRTUWXY"
_USCC_CHAR_INDEX = {c: i for i, c in enumerate(_USCC_CHARS)}
# 前 17 位加权因子（3^i mod 31）
_USCC_WEIGHTS = [1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28]
_USCC_RE = re.compile(r"^[0-9A-HJ-NP-RT-Y]{18}$")


def _uscc_check_char(body17: str) -> str | None:
    """按标准算法计算第 18 位校验字符；body17 含非法字符返回 None。"""
    total = 0
    for ch, w in zip(body17, _USCC_WEIGHTS):
        idx = _USCC_CHAR_INDEX.get(ch)
        if idx is None:
            return None
        total += idx * w
    remainder = total % 31
    check_val = (31 - remainder) % 31
    return _USCC_CHARS[check_val]


def validate_credit_code(code: object) -> ValidationCheck:
    """统一社会信用代码：18 位、字符集合法、校验位正确。空值不适用。"""
    key = "credit_code"
    related = ["defendant_credit_code"]

    if code is None or str(code).strip() == "":
        return ValidationCheck(
            key, False, "没有统一社会信用代码，未核对。", related, applicable=False
        )

    text = str(code).strip().upper()
    if len(text) != 18:
        return ValidationCheck(
            key, False, f"统一社会信用代码位数错误（应为 18 位，实为 {len(text)} 位）。", related
        )
    if not _USCC_RE.match(text):
        return ValidationCheck(
            key, False, "统一社会信用代码含不该有的字符（不含 I、O、S、V、Z）。", related
        )

    expected = _uscc_check_char(text[:17])
    if expected is not None and expected == text[17]:
        return ValidationCheck(key, True, "统一社会信用代码格式正确。", related)
    return ValidationCheck(
        key,
        False,
        f"统一社会信用代码有误（按编码规则末位应为 {expected}，实为 {text[17]}），请核对。",
        related,
    )


# ── 日期合法性与最晚验收日 ──────────────────────────────────────────────────


def check_date_valid(date_value: object, field_key: str = "contract_sign_date") -> ValidationCheck:
    """日期合法性：能否解析为合法年月日。空值不适用。"""
    key = "date_valid"
    if date_value is None or str(date_value).strip() == "":
        return ValidationCheck(
            key, False, "没有读到签约日期，未核对。", [field_key], applicable=False
        )
    parsed = parse_date(date_value)
    if parsed is None:
        return ValidationCheck(
            key, False, f"签约日期不是有效日期：{date_value}。", [field_key]
        )
    y, m, d = parsed
    return ValidationCheck(key, True, f"签约日期有效：{y}年{m}月{d}日。", [field_key])


def latest_acceptance_date(dates: list[object]) -> tuple[int, int, int] | None:
    """从多份验收报告的合格日期中取最晚者（acceptance_latest_date 计算依据）。"""
    parsed = [p for p in (parse_date(d) for d in dates) if p is not None]
    if not parsed:
        return None
    return max(parsed)


# ── 批量入口：从 extracted_fields 跑全部检查 ────────────────────────────────


def check_payment_progress(
    total: object, paid: object, unpaid: object, payment_clause: object
) -> ValidationCheck:
    """
    「已付 + 欠款」占合同总价的比例能否对上付款条款的某个累计节点（确认单（五）第 3 题、律师反馈）。
    对不上不算冲突，标琥珀色提醒律师：可能调过价、实际台数与合同不同或质保金到期时间不统一。
    """
    key = "payment_progress"
    related = ["payable_ratio", "payment_clause_text", "total_amount", "paid_amount", "unpaid_amount"]
    t, p, u = parse_amount(total), parse_amount(paid), parse_amount(unpaid)
    stages = parse_payment_stages(payment_clause if isinstance(payment_clause, str) else None)
    if not t or p is None or u is None or not stages:
        return ValidationCheck(key, False, "没有从付款条款读出各期比例，未核对付款进度。", related, applicable=False)
    due = (p + u) / t * 100
    hit = match_cumulative(stages, due)
    due_text = f"{due:.2f}".rstrip("0").rstrip(".")
    if hit:
        return ValidationCheck(
            key, True, f"已付 + 欠款占合同总价 {due_text}%，与付款节点「付至 {hit.end:g}%」相符。", related
        )
    cums = "、".join(f"{s.end:g}%" for s in stages)
    return ValidationCheck(
        key,
        True,
        f"已付 + 欠款占合同总价 {due_text}%，与付款条款各节点的累计比例（{cums}）都对不上：可能调过价、"
        "实际台数与合同不同或质保金到期时间不统一，请手动核对。",
        related,
        needs_review=True,
    )


def check_strategic_dispute(dispute: object, strategic_ref: bool) -> ValidationCheck:
    """
    争议解决按战略 / 框架合同执行、却没读到战略合同的争议条款（#126）：管辖与文书类型定不了，
    琥珀色提醒律师上传战略合同，不算冲突。看不出争议是不是也转引的（#554），提醒对照战略合同，不叫律师上传。
    """
    key = "strategic_dispute"
    related = ["dispute_clause_text", "document_kind", "court_district", "addressee"]
    text = str(dispute) if dispute not in (None, "") else ""
    if not (refers_to_strategic(text) or (not text and strategic_ref)):
        return ValidationCheck(key, True, "争议条款未转引战略合同。", related, applicable=False)
    if dispute_source(text) == "unclear":
        message = (
            "争议条款自己写了争议怎么解决，又提到战略 / 框架合同，看不出争议解决是不是也按战略合同执行：请对照战略合同的争议条款，"
            "确定文书类型（起诉状 / 仲裁申请书）与管辖法院。没有上传战略合同的，请点「补充材料」加上。"
        )
    else:
        message = (
            "合同约定争议解决按战略 / 框架合同执行，但没有读到战略合同的争议条款：请点「补充材料」加上战略合同后重新分析，"
            "或查看战略合同后确定文书类型（起诉状 / 仲裁申请书）与管辖。"
        )
    return ValidationCheck(
        key,
        True,
        message,
        related,
        needs_review=True,
    )


def check_strategic_original(from_supplement: bool) -> ValidationCheck:
    """
    争议条款取自战略合作协议的补充协议（原文没上传或原文里没读到）：琥珀色提醒上传战略合作合同原文，不算冲突
    （确认单（六）第 5 题：律师要求引用原文条款，补充协议只是到期后对条款的再确认）。
    """
    key = "strategic_original"
    related = ["dispute_clause_location", "dispute_clause_text"]
    if not from_supplement:
        return ValidationCheck(key, True, "争议条款未取自战略合作协议的补充协议。", related, applicable=False)
    return ValidationCheck(
        key,
        True,
        "争议条款取自战略合作协议的补充协议：律师要求引用战略合作合同原文条款，请点「补充材料」加上原文后重新分析；"
        "补充协议只是到期后对条款的再确认，原文条款号可能不同。",
        related,
        needs_review=True,
    )


def check_materials(missing: list[str], note: str) -> ValidationCheck:
    """材料是否齐全（缺什么由 services/materials.py 按文件类型判定）：缺了只提醒，不算冲突。"""
    key = "materials"
    if not missing:
        return ValidationCheck(key, True, "审批表、合同、验收报告均已上传。")
    return ValidationCheck(key, True, note, needs_review=True)


def check_contract_total(
    approval_total: object,
    contract_total: object,
    has_supplement: bool,
    integrated_parts: tuple[object, object] = (None, None),
    contract_src: object = None,
) -> ValidationCheck:
    """
    合同里读到的合同总价与审批表合同总额不一致：只提醒，起诉金额仍按审批表未付款金额（确认单（七）
    第 4 题选 B：公司录入审批表时可能没写全，由办案律师核对结算价后自行修改）。有补充协议时
    起诉状已写「后双方签订补充协议，确认合同总价变更为…」，不重复提醒；一体化合同读到了设备款与安装款、
    审批表只列其中一部分且合同总价正好是两者之和时，起诉状已按一体化规则写全部总价（确认单（六）第 6 题），也不提醒。
    """
    key = "contract_total_match"
    related = ["total_amount", "contract_total_in_contract"]
    approval, contract = parse_amount(approval_total), parse_amount(contract_total)
    if has_supplement:
        return ValidationCheck(key, True, "有补充协议，不比对合同总价与审批表合同总额。", related, applicable=False)
    if approval is None or contract is None:
        not_taken = _main_not_taken(contract_src, "总价")
        note = f"{not_taken}，没有与审批表合同总额核对。" if not_taken else "没有读到合同正文里的总价或审批表合同总额，两者未核对。"
        return ValidationCheck(key, False, note, related, applicable=False)
    parts = [parse_amount(p) for p in integrated_parts]
    if (
        all(p is not None for p in parts)
        and abs(contract - sum(parts)) <= 0.01
        and any(abs(approval - p) <= 0.01 for p in parts)
    ):
        return ValidationCheck(
            key, True, "一体化合同：审批表只列了其中一部分合同额，起诉状写设备款与安装款合计。", related, applicable=False
        )
    if abs(approval - contract) <= 0.01:
        return ValidationCheck(key, True, f"合同总价与审批表合同总额一致（{_yuan(approval)}）。", related)
    return ValidationCheck(
        key,
        True,
        f"合同中读到的合同总价 {_yuan(contract)} 与审批表合同总额 {_yuan(approval)} 不一致"
        f"（相差 {_yuan(abs(contract - approval))}）。起诉金额仍按审批表未付款金额；"
        "如合同价款经变更签证或结算调整，请核对后在审核页修改。",
        related,
        needs_review=True,
    )


def check_unpaid_total(approval_unpaid_total: float | None, unpaid: object, source: str = "") -> ValidationCheck:
    """
    审批表「未付款总金额」大于本次取的「未付金额」：可能还含另一部分欠款（一体化合同审批表只列了买卖
    部分、安装部分的欠款只在总额里），只提醒、不改起诉金额（律师确认前不定，确认单（八）第 2 题）。
    """
    key = "unpaid_total_match"
    related = ["unpaid_amount"]
    amount = parse_amount(unpaid)
    if approval_unpaid_total is None or amount is None or approval_unpaid_total <= amount + 0.01:
        return ValidationCheck(key, True, "审批表未付款总金额未多于未付金额。", related, applicable=False)
    return ValidationCheck(
        key,
        True,
        f"审批表「未付款总金额」{_yuan(approval_unpaid_total)}"
        + (f"（{source}）" if source else "")
        + f" 多于本次起诉的未付金额 {_yuan(amount)}"
        f"（相差 {_yuan(approval_unpaid_total - amount)}），可能还含另一部分欠款（如一体化合同的安装部分）。"
        "起诉金额未改，请核实。",
        related,
        needs_review=True,
    )


def _field_value(fields: dict, key: str) -> object:
    """从 extracted_fields[key] 取 value；兼容 {value,src} 结构与裸值。"""
    node = fields.get(key)
    if isinstance(node, dict):
        return node.get("value")
    return node


def _field_src(fields: dict, key: str) -> object:
    """从 extracted_fields[key] 取 src；裸值没有出处，返回 None。"""
    node = fields.get(key)
    return node.get("src") if isinstance(node, dict) else None


def run_all_checks(fields: dict) -> list[ValidationCheck]:
    """对一份 extracted_fields 运行全部确定性校验，返回结果列表。"""
    # 一体化合同分设备 / 安装两段时只核对本案那段（核对表 Q18 / Q22）
    payment = case_payment_section(
        _field_value(fields, "payment_clause_text"),
        _field_value(fields, "contract_type"),
        parse_amount(_field_value(fields, "total_amount")),
        parse_amount(_field_value(fields, "contract_equipment_amount")),
        parse_amount(_field_value(fields, "contract_install_amount")),
    )[0]
    stages = parse_payment_stages(payment if isinstance(payment, str) else None)
    amount_keys = ("total_amount", "paid_amount", "unpaid_amount")
    checks = [
        check_amounts(
            *(_field_value(fields, k) for k in amount_keys),
            srcs=tuple(_field_src(fields, k) for k in amount_keys),
            # 支付至比例由派生规则先算好（derived_fields.payable_ratio_field）；是否付款节点比例由 check_amounts 核对
            payable_ratio=_field_value(fields, "payable_ratio"),
            stage_ends=[s.end for s in stages],
        ),
        check_elevator_qty(
            _field_value(fields, "elevator_qty_by_approval"),
            _field_value(fields, "elevator_qty_by_contract"),
            _field_value(fields, "elevator_qty_by_acceptance"),
            final_qty=_field_value(fields, "elevator_qty"),
            final_src=_field_src(fields, "elevator_qty"),
            vge_qty=_field_value(fields, "elevator_qty_vge"),
            contract_src=_field_src(fields, "elevator_qty_by_contract"),
        ),
        validate_credit_code(_field_value(fields, "defendant_credit_code")),
        check_date_valid(_field_value(fields, "contract_sign_date"), "contract_sign_date"),
        check_payment_progress(
            _field_value(fields, "total_amount"),
            _field_value(fields, "paid_amount"),
            _field_value(fields, "unpaid_amount"),
            payment,
        ),
        check_strategic_dispute(
            _field_value(fields, "dispute_clause_text"),
            bool((fields.get("dispute_clause_text") or {}).get("strategic_ref"))
            if isinstance(fields.get("dispute_clause_text"), dict)
            else False,
        ),
        check_strategic_original(
            bool((fields.get("dispute_clause_text") or {}).get("strategic_supplement"))
            if isinstance(fields.get("dispute_clause_text"), dict)
            else False,
        ),
        check_contract_total(
            _field_value(fields, "total_amount"),
            _field_value(fields, "contract_total_in_contract"),
            bool(_field_value(fields, "supplement_agreement")),
            (_field_value(fields, "contract_equipment_amount"), _field_value(fields, "contract_install_amount")),
            contract_src=_field_src(fields, "contract_total_in_contract"),
        ),
    ]
    return checks


# 扫描件里容易认混的数字（印章 / 日期戳盖得淡时：「08」读成「03」）
_CONFUSABLE_DIGITS = {frozenset(p) for p in ("38", "08", "68", "98", "17", "56", "06", "09", "35")}


def check_sign_date_ocr(sign_date: object, sign_src: object, approval_date: str | None, approval_src: str = "") -> ValidationCheck:
    """
    合同签约日期来自扫描识别，且与审批表「签约时间」只差一位、这一位又是容易认混的数字（3 / 8 等）：
    疑似识别有误，只提醒律师看签章页原件（新案件核对：日期戳「2020-08-03」的 8 盖得淡，读成了 03）。
    值不改：签约日期以签章页为准（确认单（六）第 4 题），两个日期本就常常不同，其他不同不提醒。
    """
    key = "sign_date_ocr"
    related = ["contract_sign_date"]
    contract = parse_date(sign_date)
    approval = parse_date(approval_date)
    src = str(sign_src or "")
    if not contract or not approval or not is_ocr_src(src):
        return ValidationCheck(key, True, "签约日期不是扫描识别的，或审批表没有签约时间，不比对。", related, applicable=False)
    a, b = ("{:04d}{:02d}{:02d}".format(*d) for d in (contract, approval))
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    if len(diff) == 1 and frozenset(diff[0]) in _CONFUSABLE_DIGITS:
        x, y = diff[0]
        return ValidationCheck(
            key, True,
            f"合同签约日期 {contract[0]}年{contract[1]}月{contract[2]}日（扫描识别）与审批表签约时间"
            f" {approval_date}（{approval_src or '审批表'}）只差一位数字（{x} / {y} 容易认混），疑似识别有误，"
            "请看签章页原件核对。",
            related, needs_review=True,
        )
    return ValidationCheck(key, True, "签约日期与审批表签约时间不是只差一位易混数字，不提醒。", related, applicable=False)


def check_to_dict(check: ValidationCheck) -> dict[str, object]:
    """把 ValidationCheck 序列化为 API/前端可消费的字典（含派生的 is_conflict）。"""
    return {
        "key": check.key,
        "passed": check.passed,
        "applicable": check.applicable,
        "is_conflict": check.is_conflict,
        "needs_review": check.needs_review,
        "message": check.message,
        "related_fields": list(check.related_fields),
    }
