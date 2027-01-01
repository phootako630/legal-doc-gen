# 确定性校验的结论：agent 校验节点（分析时）与 POST /api/validate（律师在审核页改字段后重算，#216）共用。
# 审核页把有问题的列进「需处理」清单，断点页列成「核对结果」。
#
# 设计意图：审核页的结论要与起诉状一致。重算前的字段预处理与起诉状渲染判冲突用同一个函数
# （complaint_renderer.prepare_fields），字段级校验同为 validators.run_all_checks；另几项提醒
# （审批表未付款总金额、签约日期疑似识别有误、订单合计、材料是否齐全）要读上传材料原文或清点结论，只在拿得到会话时算。
# 律师确认的取值（出处以「律师」开头，如审核页改过的台数）由各校验按出处自行体现（「律师已确认按 N 台」）。
# 审核页重算时，系统按律师的修改重新推出的字段一并返回（#422）：律师看到的值与出处就是起诉状会写的那一份。
# 律师改过的字段另由 recheck_edited 推一遍（#541）：只用来显示它的来源，不是起诉状会写的。
from __future__ import annotations

from typing import NamedTuple

from app.services.complaint_renderer import prepare_fields
from app.services.derived_fields import contract_unclear_fields
from app.services.extraction import (
    approval_sign_date,
    approval_unpaid_total,
    is_missing,
)
from app.services.lawyer_source import is_lawyer_confirmed
from app.services.materials import MaterialStatus, material_lawyer_note
from app.services.order_totals import order_checks
from app.services.validators import (
    ValidationCheck,
    check_materials,
    check_sign_date_ocr,
    check_unpaid_total,
    run_all_checks,
)


def case_checks(fields: dict, files: list[dict], checklist: dict | None) -> list[ValidationCheck]:
    """字段校验 + 读材料原文的提醒 + 材料是否齐全（清点节点的结论，缺材料只提醒）。fields 须已补推派生字段。"""
    checks = run_all_checks(fields)
    # 审批表「未付款总金额」多于本次取的未付金额：只提醒（一体化合同审批表只列了买卖部分等）
    unpaid = fields.get("unpaid_amount")
    found = approval_unpaid_total(files, unpaid)
    checks.append(
        check_unpaid_total(
            found[0] if found else None,
            unpaid.get("value") if isinstance(unpaid, dict) else unpaid,
            found[1] if found else "",
        )
    )
    # 签约日期是扫描识别的、与审批表签约时间只差一位易混数字：疑似识别有误，只提醒
    sign = fields.get("contract_sign_date") if isinstance(fields.get("contract_sign_date"), dict) else {}
    approval_sign = approval_sign_date(files)
    checks.append(
        check_sign_date_ocr(
            sign.get("value"), sign.get("src"),
            approval_sign[0] if approval_sign else None, approval_sign[1] if approval_sign else "",
        )
    )
    checks += order_checks(fields, files)  # 律师指定了订单的：订单合计与审批表比对，只提醒（#635）
    if checklist:  # 没跑过清点（如单测直接调校验节点）时不报「材料齐全」
        # 说明按清点结论现写，不用 checklist 的 notes：那是写进抽取提示词的文字，不给律师看（#349）
        status = MaterialStatus(checklist.get("missing") or [], bool(checklist.get("can_proceed")))
        checks.append(check_materials(status.missing, material_lawyer_note(status)))
    return checks


class Recheck(NamedTuple):
    """一次重算的结果。"""

    checks: list[ValidationCheck]
    refreshed: dict[str, dict]  # 重新推出后与重算前不同的字段
    fields: dict  # 重算用的全部字段。给材料定位用：派生字段的定位要看它沿用的上游字段（locate_noted_fields）


def recheck(
    fields: dict, files: list[dict] | None = None, checklist: dict | None = None, edited_key: str | None = None
) -> Recheck:
    """
    审核页当前字段（含律师修改，形状同 /api/generate 的 validated_json）重算，不改调用方数据。
    律师改过的字段照律师的，不在 refreshed 里（它们的新来源另由 recheck_edited 推）。是不是律师改的看重推后的出处：
    #433 之前保存的案件，提交的派生字段可能带着抄来的「律师确认修改」，不是律师改的，照样返回。
    files 为 None（会话已过期等，拿不到材料原文）时只算字段级校验，即起诉状渲染判冲突的那一组；
    其余提醒由前端保留分析时的结论。
    edited_key 只由 recheck_edited 给：这次要看来源的、律师改过的那一栏。
    """
    prepared = prepare_fields(fields, edited_key)
    refreshed = {
        key: node
        for key, node in prepared.items()
        if node != fields.get(key) and not is_lawyer_confirmed(node)
    }
    checks = run_all_checks(prepared) if files is None else case_checks(prepared, files, checklist)
    return Recheck(checks, refreshed, prepared)


def recheck_edited(
    fields: dict,
    originals: dict[str, dict],
    files: list[dict] | None = None,
    checklist: dict | None = None,
) -> list[Recheck]:
    """
    律师改过的字段，假如没改这一项、由系统按律师其他的修改来推，会是什么（#541）。只给审核页显示来源与材料定位：
    律师改的值照旧生效，校验结论与起诉状都不看这里的结果。
    fields 同 recheck；originals 是律师在审核页改过的字段在分析结果里的原样。逐项还原成原样各重算一次，其他修改都留着；
    不能只把这一项去掉：抽取的字段会被当成缺失，派生的字段也可能推得不一样。
    每个推出来与分析时不同的字段返回一次 recheck 的结果，refreshed 只留这个字段；没变的、断点里律师定过的不返回，
    它们的来源仍是分析时的。推不出的，来源只写原因，不说「值已清除，待补充」。
    """
    results = []
    for key, original in originals.items():
        result = recheck({**fields, key: original}, files, checklist, edited_key=key)
        if key in result.refreshed:
            results.append(result._replace(refreshed={key: result.refreshed[key]}))
    return results


def still_unclear_fields(fields: dict, originals: dict[str, dict]) -> list[str]:
    """
    律师修改之后仍受「分不清本案合同」影响的字段（#586）。fields 是重算后的当前字段；originals 是律师改过的字段在系统里的原样，
    推得出新来源的用新的（recheck_edited）。
    由它推出的字段按律师填的值看：填了争议条款，管辖法院就不再等。律师清空的等于没填，仍按系统的原样看，原因还在那里。
    律师改过的字段自己也算：逐个换回原样看它原来等不等。填好的审核页不列（状态已正常），清空的仍归在这一件事里。
    """
    current = {**fields, **{key: node for key, node in originals.items() if is_missing(fields, key)}}
    waiting = set(contract_unclear_fields(current))
    waiting |= {key for key, node in originals.items() if key in contract_unclear_fields({**current, key: node})}
    return [key for key in current if key in waiting]
