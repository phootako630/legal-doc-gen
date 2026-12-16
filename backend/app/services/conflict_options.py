# 冲突断点的候选值（#70）：按校验项列出各字段可选的取值及来源，律师在审核页一键选用
#
# 只罗列材料里已有的值和据此能算出的值，不替律师选：
#   - 金额勾稽：三项的现值，以及用另外两项推出的值（总价 = 已付 + 未付 等）；
#     有一项不是纯数字写法（如「100万元」）就不推算，避免单位被剥掉后算错
#   - 台数三源：各来源字段只给自身现值；写进起诉状的台数从各来源的台数里选（带出处）
#   - 信用代码 / 日期：现值及出处（律师核对原件后修改）
#
# 每个候选带结构化来源 source_fields（#255）：值取自哪些抽取字段（台数取自审批表 / 合同 / 验收报告那几个来源字段，
# 现值取自字段自身）；推算值不是从材料里读的，为空列表。审核工作区按它在材料面板显示候选的来源（材料、页码、框
# 由 material_location 按这些字段现有的定位口径给出）。source 仍是给律师看的出处文字：升级前的会话（checkpoint
# 里的候选没有 source_fields）材料面板退回显示它。
from __future__ import annotations

import re
import unicodedata

from app.services.validators import ValidationCheck, parse_amount, parse_qty

_AMOUNT_KEYS = ("total_amount", "paid_amount", "unpaid_amount")
_QTY_SOURCES = {
    "elevator_qty_by_approval": "审批表",
    "elevator_qty_by_contract": "合同",
    "elevator_qty_by_acceptance": "验收报告",
}


def source_fields_of(key: str) -> tuple[str, ...]:
    """
    冲突字段的值取自哪些抽取字段（#255）：写进起诉状的台数取自审批表 / 合同 / 验收报告三个来源字段，
    其余字段取自自身。候选的结构化来源与材料面板的来源小标签都按它列。
    """
    return tuple(_QTY_SOURCES) if key == "elevator_qty" else (key,)


def _node(fields: dict, key: str) -> dict:
    node = fields.get(key)
    return node if isinstance(node, dict) else {"value": node}


# 纯数字金额：可带货币符号、千分位、末尾「元」；含「万 / 亿」等单位的不算
_PLAIN_AMOUNT = re.compile(r"^(?:¥|RMB)?-?[\d,]+(?:\.\d+)?元?$")


def _plain_amount(raw: object) -> float | None:
    """只认数字或纯数字写法的金额；其余返回 None（parse_amount 会剥掉单位不换算）。"""
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    text = re.sub(r"\s", "", unicodedata.normalize("NFKC", str(raw or "")))
    return parse_amount(text) if _PLAIN_AMOUNT.match(text) else None


def _amount_text(amount: float) -> str:
    """金额写成可直接回填的数字：整数不带小数，其余保留到分。"""
    rounded = round(amount, 2)
    return str(int(rounded)) if rounded == int(rounded) else f"{rounded:.2f}"


def _current(fields: dict, key: str) -> dict | None:
    node = _node(fields, key)
    value = node.get("value")
    if value is None or str(value).strip() == "":
        return None
    src = str(node.get("src") or "").strip() or "出处未注明"
    return {"value": str(value), "source": f"现值：{src}"}


def _add(
    options: dict[str, list[dict]],
    key: str,
    value: str,
    source: str,
    source_fields: tuple[str, ...] = (),
) -> None:
    """按值去重：同一取值出现多次时合并来源说明与来源字段。"""
    items = options.setdefault(key, [])
    for item in items:
        if item["value"] == value:
            if source not in item["source"]:
                item["source"] += f"；{source}"
            item["source_fields"] += [f for f in source_fields if f not in item["source_fields"]]
            return
    items.append({"value": value, "source": source, "source_fields": list(source_fields)})


def _amount_options(fields: dict, options: dict[str, list[dict]]) -> None:
    t, p, u = (_plain_amount(_node(fields, k).get("value")) for k in _AMOUNT_KEYS)
    for key in _AMOUNT_KEYS:
        cur = _current(fields, key)
        if cur:
            # 现值照原样给出：与审核页输入框里的值一致，点选时能看出就是现值
            _add(options, key, cur["value"], cur["source"], (key,))
    if t is None or p is None or u is None:
        return
    derived = (
        ("total_amount", p + u, "按已付 + 未付计算"),
        ("paid_amount", t - u, "按总价 − 未付计算"),
        ("unpaid_amount", t - p, "按总价 − 已付计算"),
    )
    # 冲突时三项不勾稽，推算值必与现值不同（差额超过一分）
    for key, amount, how in derived:
        if amount >= 0:
            _add(options, key, _amount_text(amount), how)


def _qty_options(fields: dict, options: dict[str, list[dict]]) -> None:
    for key, name in _QTY_SOURCES.items():
        node = _node(fields, key)
        qty = parse_qty(node.get("value"))
        if qty is None:
            continue
        # 来源字段只给自身现值：不能拿别的来源的台数补，否则会凭空造出一个来源
        cur = _current(fields, key)
        if cur:
            _add(options, key, cur["value"], cur["source"], (key,))
        src = str(node.get("src") or "").strip() or "出处未注明"
        _add(options, "elevator_qty", str(qty), f"{name}写 {qty} 台：{src}", (key,))


def qty_confirm_options(fields: dict, source_keys: list[str]) -> list[dict]:
    """
    台数确认断点（系统暂停问律师起诉状写几台）的候选：按 source_keys 的顺序列各来源写的台数，同一台数合并来源，
    每个候选带结构化来源 source_fields（PR #310 维护者决定第 1 点）。取值与顺序和断点原有的 options 一致，
    只多出来源：材料面板据此显示候选的来源。读不出台数的来源不列。
    """
    options: dict[str, list[dict]] = {}
    for key in source_keys:
        qty = parse_qty(_node(fields, key).get("value"))
        if qty is None:
            continue
        src = str(_node(fields, key).get("src") or "").strip() or "出处未注明"
        _add(options, "elevator_qty", str(qty), f"{_QTY_SOURCES[key]}写 {qty} 台：{src}", (key,))
    return options.get("elevator_qty", [])


def conflict_options(
    checks: list[ValidationCheck], fields: dict
) -> dict[str, list[dict]]:
    """为冲突校验项涉及的字段列出候选值：{字段 key: [{value, source, source_fields}]}。"""
    options: dict[str, list[dict]] = {}
    for check in checks:
        if check.key == "amount_reconcile":
            _amount_options(fields, options)
        elif check.key == "qty_consistency":
            _qty_options(fields, options)
        else:
            for key in check.related_fields:
                cur = _current(fields, key)
                if cur:
                    _add(options, key, cur["value"], cur["source"], (key,))
    return options
