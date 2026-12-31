# 一份主合同加几张订单（#635，律师在 contract_choice 断点指定）：主合同写的总价、台数不当本案的；订单的台数、金额由代码合计，
# 只用来与审批表比对提醒，不写进起诉状（订单合计能不能当本案合同总价，律师还没答复）。
#
# 模型只从订单里抄出数字和它所在的那句原文（prompt-a-order.md，nodes.order_node 调用）；抄得对不对、怎么合计都在这里由代码定。
# 读不准就算没读到、写明原因，不当成 0，也不拿剩下几张的合计去比对。
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal
from typing import Any, Literal, NamedTuple

from app.services.derived_fields import MAIN_CONTRACT_HINT
from app.services.extraction import field_source_file, is_missing
from app.services.lawyer_source import is_lawyer_confirmed
from app.services.page_reads import format_page_ranges, read_and_unread, text_pages
from app.services.validators import ValidationCheck, _yuan, parse_amount, parse_qty

_Kind = Literal["qty", "amount"]
_LABEL: dict[_Kind, str] = {"qty": "台数", "amount": "金额"}

_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
_GAP = r"[\s|*#]*"  # 抄原文时常漏掉或多出空白、表格线、加粗符号
_NUMBER_RE = re.compile(r"(?<![\dA-Za-z.,-])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\dA-Za-z]|[.,]\d)")
_WAN_RE = re.compile(r"\s*万")
_WAN_COLUMN_RE = re.compile(r"[(/]\s*(?:人民币)?\s*万元|单位\s*:?\s*(?:人民币)?\s*万元")
# 数字后面跟着这些字的，不是台数 / 不是金额
_NOT_QTY_AFTER = re.compile(r"\s*(?:%|万|元|层|站|门|年|月|日|天|号|个)")
_NOT_AMOUNT_AFTER = re.compile(r"\s*(?:%|台|部|套|层|站|门|年|月|日|天|号|个)")
_MAX_QUOTE = 300
_NO_QTY = "无"  # 运费、安装费等没有台数的行


class _Unclear(Exception):
    """读不准：消息是写给律师看的原因。"""


class _Number(NamedTuple):
    start: int
    end: int
    value: Decimal
    wan: bool


def _plain(text: object) -> str:
    """全角转半角，表格标签换成表格线。"""
    return _TAG_RE.sub("|", unicodedata.normalize("NFKC", str(text or "")))


def _numbers(text: str, kind: _Kind) -> Iterator[_Number]:
    not_after = _NOT_QTY_AFTER if kind == "qty" else _NOT_AMOUNT_AFTER
    for m in _NUMBER_RE.finditer(text):
        if not not_after.match(text, m.end()):
            wan = kind == "amount" and bool(_WAN_RE.match(text, m.end()))
            yield _Number(m.start(), m.end(), Decimal(m[0].replace(",", "")), wan)


def _places(text: str, quote: object) -> list[re.Match[str]]:
    """抄来的那句在原文的哪几处。"""
    chars = re.sub(r"[\s|*#]", "", _plain(quote))
    if not chars or len(chars) > _MAX_QUOTE:
        return []
    return list(re.finditer(_GAP.join(map(re.escape, chars)), text))


def _checked(text: str, raw: object, quote: object, kind: _Kind) -> Decimal:
    """
    模型抄的数字确实写在它抄的那句原文里，才算读到，返回换算成元 / 台的值。按原文里的数字核对，不按模型抄的那句：抄的时候
    去掉了表格线的，「2 | 300,000」会连成另一个数。
    """
    parsed = parse_amount(raw)
    if parsed is None:
        raise _Unclear("没有读到")
    value = Decimal(str(parsed))
    numbers = list(_numbers(text, kind))
    for place in _places(text, quote):
        for n in numbers:
            if place.start() <= n.start and n.end <= place.end() and value in (n.value, n.value * (10000 if n.wan else 1)):
                if kind == "qty" and (value != value.to_integral_value() or value <= 0):
                    break
                if kind == "amount" and not n.wan and _WAN_COLUMN_RE.search(text):
                    raise _Unclear("单位是元还是万元分不清")
                return n.value * 10000 if n.wan else n.value
    raise _Unclear("与订单原文核对不上")


def _lines(text: str, order: dict) -> list[dict]:
    lines = [line for line in order.get("lines") or [] if isinstance(line, dict)]
    # 几行一字不差的，原文里也要有那么多行，免得同一行数了两遍
    quotes = Counter(re.sub(r"[\s|*#]", "", _plain(line.get("quote"))) for line in lines)
    if any(n > 1 and len(_places(text, quote)) < n for quote, n in quotes.items()):
        raise _Unclear("清单的行数与订单原文核对不上")
    return lines


def _order_total(text: str, order: dict, kind: _Kind) -> Decimal:
    """
    一张订单的台数或金额：订单上写着合计的取合计，没写的由代码把各行加起来。各行都有数、又写着合计的，两者要相等。
    各行金额加起来与合计金额不等，多半是漏读了一行，台数也不能按各行相加。
    """
    stated = order.get(f"{kind}_total")
    stated = stated if isinstance(stated, dict) and stated.get("value") not in (None, "") else None
    total = _checked(text, stated["value"], stated.get("quote"), kind) if stated else None
    rows = [line for line in _lines(text, order) if not (kind == "qty" and str(line.get("qty")).strip() == _NO_QTY)]
    if total is not None and any(line.get(kind) in (None, "") for line in rows):
        return total
    if not rows:
        if total is None:
            raise _Unclear("没有读到")
        return total
    added = sum((_checked(text, line.get(kind), line.get("quote"), kind) for line in rows), Decimal(0))
    if total is not None and total != added:
        raise _Unclear("订单写的合计与各行相加对不上")
    if total is None and kind == "qty" and order.get("amount_total"):
        _order_total(text, order, "amount")
    return added


def order_text(f: dict) -> str:
    """给模型看、也用来核对的订单文字，逐页标页码。"""
    pages = [p for p in text_pages(f) if p.get("text")]
    return "\n\n".join(f"【第{p['page']}页】\n{p['text']}" for p in pages) or str(f.get("text") or "")


def unread_order(f: dict) -> dict | None:
    """有页没读到的订单不读数：没读到的页上可能还有几行、几张（文字版里夹着的扫描页也算）。都读到了返回 None。"""
    _, unread = read_and_unread(f)
    if unread and text_pages(f):
        return unread_reading(f"第{format_page_ranges(unread)}页没有识别到文字")
    return None if order_text(f).strip() else unread_reading("没有识别到文字")


def unread_reading(why: str) -> dict:
    return {kind: {"value": None, "why": why} for kind in _LABEL}


def order_reading(f: dict, extracted: object) -> dict:
    """
    一份订单文件读出的台数、金额：{"qty": {"value": 3}, "amount": {"value": None, "why": 原因}}，记在材料的 order_read 上。
    一份里有几张订单的合计在一起，有一张读不准就整份算没读到。
    """
    text = _plain(order_text(f))
    listed = extracted.get("orders") if isinstance(extracted, dict) else None
    orders = [o for o in listed if isinstance(o, dict)] if isinstance(listed, list) else []
    reading: dict[str, dict[str, Any]] = {}
    for kind in _LABEL:
        try:
            if not orders:
                raise _Unclear("没有读到")
            total = sum((_order_total(text, o, kind) for o in orders), Decimal(0))
            reading[kind] = {"value": int(total) if kind == "qty" else float(total)}
        except _Unclear as exc:
            reading[kind] = {"value": None, "why": str(exc)}
    return reading


def _shown(value: float, kind: _Kind) -> str:
    return f"{value:g} 台" if kind == "qty" else _yuan(value)


def _against(fields: dict, kind: _Kind) -> tuple[float | None, str]:
    """比对的另一边：审批表的合同总额、签约台数；律师在审核页改过的按改后的值，说法跟着变。"""
    key, name = ("elevator_qty_by_approval", "签约台数") if kind == "qty" else ("total_amount", "合同总额")
    node = fields.get(key)
    raw = node.get("value") if isinstance(node, dict) else node
    whose = "您填写的" if is_lawyer_confirmed(node) else "审批表"
    return (parse_qty(raw) if kind == "qty" else parse_amount(raw)), f"{whose}{name}"


def order_checks(fields: dict, files: list[dict]) -> list[ValidationCheck]:
    """几张订单的金额、台数合计与审批表比对，对不上只提醒，不算冲突、不改起诉状。没有指定订单的案件返回空。"""
    orders = [f for f in files if f.get("order_read")]
    return [_order_check(fields, orders, kind) for kind in ("amount", "qty")] if orders else []


def _order_check(fields: dict, orders: list[dict], kind: _Kind) -> ValidationCheck:
    label = _LABEL[kind]
    key = f"order_{kind}"
    related = ["elevator_qty_by_approval"] if kind == "qty" else ["total_amount"]
    readings = [(f"《{f.get('filename')}》", f["order_read"][kind]) for f in orders]
    each = "、".join(f"{name}{_shown(r['value'], kind)}" for name, r in readings if r["value"] is not None)
    if unread := [f"{name}（{r['why']}）" for name, r in readings if r["value"] is None]:
        got = f"读到的有：{each}。" if each else ""
        message = f"订单{label}没有读全，没有与审批表比对：{'、'.join(unread)}。{got}请自行核对。"
        return ValidationCheck(key, True, message, related, needs_review=True)
    total = float(sum(Decimal(str(r["value"])) for _, r in readings))
    summed = f"{len(orders)} 份订单{label}合计 {_shown(total, kind)}（{each}）" if len(orders) > 1 else f"订单{label} {each}"
    other, other_name = _against(fields, kind)
    if other is None:
        message = f"{summed}；{other_name}没有读到，没有比对。请自行核对。"
        return ValidationCheck(key, True, message, related, needs_review=True)
    gap = total - other
    if abs(gap) <= 0.01:
        return ValidationCheck(key, True, f"{summed}，与{other_name}一致。", related)
    message = (
        f"{summed}，{other_name} {_shown(other, kind)}，订单{'多' if gap > 0 else '少'} {_shown(abs(gap), kind)}。"
        f"起诉状{label}没有按订单改，请核对订单是否齐全、有没有变更。"
    )
    return ValidationCheck(key, True, message, related, needs_review=True)


def drop_main_contract_totals(fields: dict, files: list[dict]) -> None:
    """
    主合同写的总价、台数常是全年暂定的，不是本案几张订单的：清空，出处写明，不进起诉状，也不拿去和审批表、验收报告比。
    合同总额、已付、未付只有确实取自主合同时才清空（文字版主合同，抽取时可能取错）；取自审批表的不动。律师改过的不动。
    """
    main = next((f["filename"] for f in files if f.get("main_contract")), None)
    if main is None:
        return
    own = {"contract_total_in_contract": "总价", "elevator_qty_by_contract": "台数"}
    amounts = {"total_amount": "合同总额", "paid_amount": "已付金额", "unpaid_amount": "未付金额"}
    for key, label in {**own, **amounts}.items():
        node = fields.get(key)
        if is_missing(fields, key) or is_lawyer_confirmed(node):
            continue
        # 没有出处文件的（原文没找到、或几份材料同时命中）：只有本来就该取自合同的两栏算主合同的
        if field_source_file(node) not in ((main, None) if key in own else (main,)):
            continue
        value = node.get("value") if isinstance(node, dict) else node
        parsed = parse_qty(value) if label == "台数" else parse_amount(value)
        shown = value if parsed is None else _shown(parsed, "qty" if label == "台数" else "amount")
        fields[key] = {"value": None, "src": f"主合同《{main}》写的{label}（{shown}）{MAIN_CONTRACT_HINT}，没有采用"}
