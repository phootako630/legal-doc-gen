# 本案合同由律师指定（#635）：材料里有几份「合同」、按编号认不准本案那一份时（case_contract.mark_case_contract），抽取之前停下来
# 问律师，这里是断点的内容、答案的校验与落实。不按「买卖 / 安装」字样或文件名替律师预选，只把认不准的原因告诉律师。
#
# 断点问的是一个不进字段表的 key（CONTRACT_CHOICE_KEY），答案是一个对象：
#   {"choice": "single", "contract": 只诉的那份}
#   {"choice": "main_orders", "contract": 主合同, "orders": [订单, …]}
#   {"choice": "merge"} 合并起诉（系统还不支持） / {"choice": "unsure"} 不确定：都不动材料上「认不准」的结论，结果同没问过
# 合同以文件名指代：同一案件里文件名不重复，补充材料时保留的材料文件名不变。
#
# 律师还可以在审核页改选（#640，agent/supplement.rechoose）：先选好新的，再把全部材料从头重跑，这一题当作答过。
from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from app.services.case_contract import unclear_reason

CONTRACT_CHOICE_KEY = "case_contract"
PENDING_KIND = "contract"
SINGLE, MAIN_ORDERS, MERGE, UNSURE = "single", "main_orders", "merge", "unsure"
_LABELS = {
    SINGLE: "只诉其中一份合同",
    MAIN_ORDERS: "一份主合同加几张订单",
    MERGE: "几份合同合并起诉",
    UNSURE: "不确定",
}


def _content(f: dict, source_id: str | None) -> str:
    """认同一份材料用：原件内容的 sha256，没存下原件的用暂存编号，都没有的（Word、旧接口）用文字的 sha256。"""
    return source_id or f.get("file_id") or hashlib.sha256(str(f.get("text") or "").encode()).hexdigest()


def listed_contracts(files: list[dict], source_ids: Sequence[str | None] | None) -> list[dict]:
    """供律师选的几份合同。content 只用来认补充材料后合同变没变，不给前端。source_ids 与 files 逐份对应，升级前的分析没有。"""
    ids = source_ids if source_ids and len(source_ids) == len(files) else [None] * len(files)
    return [
        {
            "filename": f.get("filename") or "",
            "is_scanned": bool(f.get("is_scanned")),
            "page_count": f.get("page_count") or 0,
            "content": _content(f, source_id),
        }
        for f, source_id in zip(files, ids)
        if f.get("identified_type") == "合同"
    ]


def contract_set(contracts: Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """是哪几份合同：文件名与内容都相同才算同一份，与先后无关。"""
    return sorted((c["filename"], c["content"]) for c in contracts)


def contract_pending(files: list[dict], source_ids: Sequence[str | None] | None, chosen: list[dict] | None) -> dict | None:
    """
    要不要停下来问律师，要问时返回断点。chosen 是以律师的选择为准的那一次列出的合同（`chosen_contracts`）：合同没变，即使编号
    认得准了（如新加了审批表、上次没认出的页这次认出了），也以律师的选择为准，不改按编号认（断点照样抛出，由 kept_answer 自动
    作答）。除此以外编号认得准的不问。
    """
    contracts = listed_contracts(files, source_ids)
    why = unclear_reason(files)
    if not why and (not chosen or contract_set(chosen) != contract_set(contracts)):
        return None
    reason = f"（{why}）" if why else ""
    return {
        "kind": PENDING_KIND,
        "question": f"材料里有 {len(contracts)} 份合同，系统按合同编号分不清哪一份是本案合同{reason}。请选择本案的情形。",
        "options": [],
        "field_keys": [CONTRACT_CHOICE_KEY],
        "contracts": contracts,
    }


def answer_error(pending: Mapping[str, Any], answer: object) -> str | None:
    """律师的选择哪里不对，写给律师看；没问题返回 None。不对的不收，案件仍停在这个断点，不按任何一种往下走。"""
    if not isinstance(answer, Mapping) or answer.get("choice") not in _LABELS:
        return "没有收到您的选择，请刷新页面后重新选择本案的情形"
    choice = answer["choice"]
    if choice not in (SINGLE, MAIN_ORDERS):
        return None
    names = {c["filename"] for c in pending.get("contracts") or []}
    contract, orders = answer.get("contract"), answer.get("orders") or []
    if not contract:
        return "请选择哪一份是主合同" if choice == MAIN_ORDERS else "请选择本案诉的是哪一份合同"
    if not isinstance(contract, str) or not isinstance(orders, list) or not all(isinstance(o, str) for o in orders):
        return "没有收到您的选择，请刷新页面后重新选择本案的情形"
    if {contract, *orders} - names:
        return "选择的合同不在这个案件的材料里，请刷新页面后重新选择"
    if choice == SINGLE:
        return "只诉其中一份合同时不能再选订单，请重新选择" if orders else None
    if not orders:
        return "请至少选择一份订单；没有订单的，请选「只诉其中一份合同」"
    if contract in orders:
        return "同一份合同不能既是主合同又是订单，请重新选择"
    return None


def apply_answer(files: list[dict], answer: Mapping[str, Any]) -> None:
    """
    把律师的选择记在材料上，供 `case_contract.case_files` 用。指定了本案合同（主合同）的，其余合同都不看，与只上传了那一份、
    或按编号认准了一样；主合同与订单另记下，主合同写的总价、台数不当本案的（order_totals），订单只用来比对。
    合并起诉、不确定的什么都不改；改选成这两种、编号却认得准的，改记成认不准，否则会按编号只取其中一份，与律师选的不符。
    """
    if answer["choice"] not in (SINGLE, MAIN_ORDERS):
        if not unclear_reason(files):
            for f in files:
                if f.get("identified_type") == "合同":
                    f.pop("other_contract", None)
                    f["contract_unclear"] = f"律师选了「{choice_label(answer)}」"
        return
    orders = answer.get("orders") or []
    for f in files:
        if f.get("identified_type") != "合同":
            continue
        for mark in ("contract_unclear", "other_contract"):
            f.pop(mark, None)
        if f.get("filename") != answer["contract"]:
            f["other_contract"] = True
            if f.get("filename") in orders:
                f["order"] = True
        elif answer["choice"] == MAIN_ORDERS:
            f["main_contract"] = True


def chosen_contracts(answers: Sequence[Mapping[str, Any]]) -> list[dict] | None:
    """
    律师最近一次指定了本案合同、或改选过的，当时列出的几份合同。没问过的、第一次就答合并起诉或不确定的为 None：后者等于没有
    指定，之后编号认得准了就按编号认；改选成这两种的，是律师看过结果后定的，不改按编号认。
    """
    entry = _last_entry(answers)
    if entry is None:
        return None
    if entry["answers"][CONTRACT_CHOICE_KEY]["choice"] in (SINGLE, MAIN_ORDERS) or entry["pending"].get("rechosen"):
        return entry["pending"]["contracts"]
    return None


def rechosen_pending(contracts: list[dict]) -> dict:
    """改选的答案配的断点（breakpoint_answers.with_answer）：律师没有停在断点上，重跑到这一步时由 kept_answer 按它作答。"""
    return {"kind": PENDING_KIND, "field_keys": [CONTRACT_CHOICE_KEY], "contracts": contracts, "rechosen": True}


def last_answer(answers: Sequence[Mapping[str, Any]]) -> dict | None:
    """律师最近一次在这个断点选了什么；没问过为 None。"""
    entry = _last_entry(answers)
    return entry["answers"][CONTRACT_CHOICE_KEY] if entry else None


def choice_in_effect(
    files: list[dict], source_ids: Sequence[str | None] | None, answers: Sequence[Mapping[str, Any]]
) -> dict | None:
    """
    案件当前的结果用的是哪一种选择，files 是当前结果的材料（带认本案合同的结论）。没问过的为 None；以前选过、之后补充材料换了
    合同或编号认得准了，这次没用上的也为 None：还照旧写出来，律师会以为结果是按它来的。
    """
    entry = _last_entry(answers)
    if entry is None or contract_set(entry["pending"]["contracts"]) != contract_set(listed_contracts(files, source_ids)):
        return None
    answer = entry["answers"][CONTRACT_CHOICE_KEY]
    return answer if answer["choice"] in (SINGLE, MAIN_ORDERS) or unclear_reason(files) else None


def normalized(answer: Mapping[str, Any], contracts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """校验过的选择（answer_error）写成统一的样子：只留用得上的几项，订单按材料的先后、不重复。改选时据此判断和原来是否相同。"""
    choice, picked = answer["choice"], {"choice": answer["choice"]}
    if choice in (SINGLE, MAIN_ORDERS):
        picked["contract"] = answer["contract"]
    if choice == MAIN_ORDERS:
        picked["orders"] = [c["filename"] for c in contracts if c["filename"] in answer["orders"]]
    return picked


def _last_entry(answers: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    asked = (e for e in reversed(answers) if e["pending"].get("kind") == PENDING_KIND)
    return next((e for e in asked if e["answers"].get(CONTRACT_CHOICE_KEY)), None)


def choice_label(answer: object) -> str:
    """选的是四种里的哪一种，不含合同名称。"""
    return _LABELS.get(str(answer.get("choice")), "") if isinstance(answer, Mapping) else ""


def answer_text(answer: Mapping[str, Any]) -> str:
    """律师的选择写成文字：合同变了重新问时，告诉律师之前选的是什么。"""
    label = choice_label(answer)
    if answer.get("choice") == SINGLE:
        return f"{label}（《{answer['contract']}》）"
    if answer.get("choice") == MAIN_ORDERS:
        orders = "、".join(f"《{name}》" for name in answer["orders"])
        return f"{label}（主合同《{answer['contract']}》，订单{orders}）"
    return label
