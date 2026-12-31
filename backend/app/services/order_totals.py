# 一份主合同加几张订单（#635，律师在 contract_choice 断点指定）：主合同写的总价、台数不当本案的；订单的台数、金额由代码合计，
# 只用来与审批表比对提醒，不写进起诉状（订单合计能不能当本案合同总价，律师还没答复）。
#
# 模型只从订单里抄出数字和它所在的那句原文（prompt-a-order.md，nodes.order_node 调用）；抄得对不对、怎么合计都在这里由代码定。
# 读不准就算没读到、写明原因，不当成 0，也不拿剩下几张的合计去比对。
from __future__ import annotations

import re
import unicodedata
from collections.abc import Container
from decimal import Decimal
from typing import Any, Literal, NamedTuple

from app.services.derived_fields import MAIN_CONTRACT_HINT, OCR_BUDGET_HINT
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
# 数字后面跟着这些字的，不是台数 / 不是金额
_NOT_QTY_AFTER = re.compile(r"\s*(?:%|万|元|层|站|门|年|月|日|天|号|个)")
_NOT_AMOUNT_AFTER = re.compile(r"\s*(?:%|台|部|套|层|站|门|年|月|日|天|号|个)")
_MAX_QUOTE = 300
_NO_QTY = "无"  # 运费、安装费等没有台数的行
_UNIT = r"(?:台|部|套)"
_NAMED_QTY_RE = re.compile(rf"(?<![\d.,A-Za-z-])(\d{{1,3}})[\s|(]*{_UNIT}")  # 「2 台」
_UNIT_FIRST_RE = re.compile(rf"{_UNIT}[)\s|]*(\d{{1,3}})(?![\d.,])")  # 单位列在数量前面：「台 | 2」
_MONEY_RE = re.compile(r"[\d,]*[,.]\d|\d+\s*[万元]")  # 看写法是金额，不是载重、尺寸
_RESTATED_RE = re.compile(r"(?:[合总共]计|共)\D{0,10}$")  # 「合计 3 台」「本订单共采购电梯 3 台」
_MIN_ORDER = 10000  # 一张订单不到 1 万元，多半是把「万元」当成了元


class _Unclear(Exception):
    """读不准：消息是写给律师看的原因。"""


_NOT_FOUND = "与订单原文核对不上"
_Span = tuple[int, int]


class _Number(NamedTuple):
    start: int
    end: int
    written: Decimal
    value: Decimal


class _Row(NamedTuple):
    line: dict
    span: _Span


def _plain(text: object) -> str:
    """全角转半角，表格标签换成表格线。"""
    return _TAG_RE.sub("|", unicodedata.normalize("NFKC", str(text or "")))


def _numbers(text: str, kind: _Kind) -> list[_Number]:
    """能当台数 / 金额的数；写着「万」的已换算成元。"""
    not_after = _NOT_QTY_AFTER if kind == "qty" else _NOT_AMOUNT_AFTER
    found = []
    for m in _NUMBER_RE.finditer(text):
        if not not_after.match(text, m.end()):
            written = Decimal(m[0].replace(",", ""))
            wan = kind == "amount" and bool(_WAN_RE.match(text, m.end()))
            found.append(_Number(m.start(), m.end(), written, written * 10000 if wan else written))
    return found


def _places(text: str, quote: object) -> list[_Span]:
    """抄来的那句在原文的哪几处。"""
    chars = re.sub(r"[\s|*#]", "", _plain(quote))
    if not chars or len(chars) > _MAX_QUOTE:
        return []
    return [m.span() for m in re.finditer(_GAP.join(map(re.escape, chars)), text)]


def _take(text: str, quotes: list[object]) -> list[_Span]:
    """每句各占原文一处，互不重叠；没有地方可占的，是同一处抄了两遍。"""
    places = [_places(text, q) for q in quotes]
    if not all(places):
        raise _Unclear(_NOT_FOUND)
    taken: dict[int, _Span] = {}
    for i in sorted(range(len(places)), key=lambda i: len(places[i])):
        free = (p for p in places[i] if all(p[1] <= t[0] or t[1] <= p[0] for t in taken.values()))
        if (span := next(free, None)) is None:
            raise _Unclear("同一处读了两遍")
        taken[i] = span
    return [taken[i] for i in range(len(places))]


def _inside(text: str, span: _Span, kind: _Kind) -> list[_Number]:
    """这一句里的数，按原文认，不按模型抄的那句：抄的时候去掉了表格线的，「2 | 300,000」会连成另一个数。"""
    return [n for n in _numbers(text, kind) if span[0] <= n.start and n.end <= span[1]]


def _whole(numbers: list[_Number]) -> set[Decimal]:
    return {n.value for n in numbers if n.value == n.value.to_integral_value() and 0 < n.value < 1000}


def _multiplies(qty: Decimal, price: Decimal, amount: Decimal) -> bool:
    """数量 × 单价 = 金额；单价四舍五入到分的也算。"""
    return 0 < qty < 1000 <= price and abs(qty * price - amount) <= qty / 100


def _checked(text: str, raw: object, span: _Span, kind: _Kind, sure: bool) -> Decimal:
    """
    模型抄的数字写在它抄的那句原文里、而且看得出是哪一列，才算读到，返回换算成元 / 台的值。
    金额是那一句里最大的数：单价、不含税金额都比它小。台数挨着「台 / 部 / 套」，或乘单价等于金额；sure 是另有依据，两样都没有也收。
    """
    parsed = parse_amount(raw)
    if parsed is None:
        raise _Unclear("没有读到")
    value = Decimal(str(parsed))
    money = _inside(text, span, "amount")
    top = _top(text, span)
    if kind == "amount":
        values = {n.value for n in money if value in (n.written, n.value)}
        if not values:
            raise _Unclear(_NOT_FOUND)
        if top not in values:
            raise _Unclear("分不清哪个数是金额小计")
        return top
    whole = _whole(_inside(text, span, "qty"))
    if value not in whole:
        raise _Unclear(_NOT_FOUND)
    quoted = text[slice(*span)]
    named = {Decimal(q) for q in _NAMED_QTY_RE.findall(quoted) or _UNIT_FIRST_RE.findall(quoted)}
    prices = sorted(n.value for n in money)[:-1]  # 金额自己不能当单价，不然序号 1 总乘得上
    priced = {q for q in whole for price in prices if _multiplies(q, price, top)}
    if any(known and value not in known for known in (named, priced)) or not (named or priced or sure):
        raise _Unclear("分不清哪个数是台数")
    return value


def _stated(order: dict, kind: _Kind) -> dict | None:
    """订单上写着的合计。"""
    node = order.get(f"{kind}_total")
    return node if isinstance(node, dict) and node.get("value") not in (None, "") else None


def _rows(text: str, orders: list[dict]) -> list[list[_Row]]:
    """各张订单的清单，每行对上它在原文的那一处。"""
    listed = [lines if isinstance(lines := order.get("lines"), list) else [] for order in orders]
    lines = [[line for line in ls if isinstance(line, dict)] for ls in listed]
    if len({bool(ls) for ls in lines}) > 1:  # 一张的清单和合计被拆成了两张，会数两遍
        raise _Unclear("分不清是一张订单还是几张")
    spans = iter(_take(text, [line.get("quote") for ls in lines for line in ls]))
    rows = [[_Row(line, next(spans)) for line in ls] for ls in lines]
    _check_none_left(text, orders, rows)
    return rows


def _top(text: str, span: _Span) -> Decimal:
    return max((n.value for n in _inside(text, span, "amount")), default=Decimal(0))


def _check_none_left(text: str, orders: list[dict], rows: list[list[_Row]]) -> None:
    """
    原文里还有没抄到的行，或一句里抄了几行的，算没读准。行只认两种：连着的三个数「数量、单价、金额」乘得上；「N 台」后面跟着
    1 万元以上的金额。复述合计的（「本订单共 2 台，总价 320,000.00 元」）不算漏。
    """
    spans = [row.span for ls in rows for row in ls]
    totals = []
    for order, ls in zip(orders, rows):
        places = {kind: _places(text, node.get("quote"))[:1] for kind in _LABEL if (node := _stated(order, kind))}
        spans += [span for found in places.values() for span in found]
        listed = [row.span for row in ls]
        totals.append(sum((_top(text, span) for span in places.get("amount") or listed), Decimal(0)))

    def covered(at: int) -> bool:
        return any(a <= at < b for a, b in spans)

    money = _numbers(text, "amount")
    every = sorted({n.start: n for n in [*_numbers(text, "qty"), *money]}.values())
    priced = [a.start for q, p, a in zip(every, every[1:], every[2:]) if _multiplies(q.value, p.value, a.value)]
    named = []
    qtys = list(_NAMED_QTY_RE.finditer(text))
    for q, following in zip(qtys, [*(m.start() for m in qtys[1:]), len(text)]):
        stop = min(following, q.end() + 80)
        after = [n for n in money if q.end() <= n.start < stop and n.value >= _MIN_ORDER and _MONEY_RE.match(text, n.start)]
        restated = _RESTATED_RE.search(text[max(q.start() - 15, 0) : q.start()]) and {n.value for n in after} & {*totals, sum(totals)}
        if after and not restated:
            # 台数、单价、总价分几处写的，抄到总价就算
            amounts = (after[0].start, max(after, key=lambda n: n.value).start)
            named.append(next(filter(covered, amounts), amounts[0]))
    for starts in (priced, named):
        if not all(map(covered, starts)):
            raise _Unclear("可能还有没读到的行")
        if any(sum(a <= at < b for at in starts) > 1 for a, b in spans):
            raise _Unclear("分不清有几行")


def _order_total(text: str, order: dict, rows: list[_Row], kind: _Kind) -> Decimal:
    """一张订单的台数或金额：写着合计的取合计，没写的由代码把各行加起来。各行都有数、又写着合计的，两者要相等。"""
    total = None
    if stated := _stated(order, kind):
        [span] = _take(text, [stated.get("quote")])
        only = len(_whole(_inside(text, span, "qty"))) == 1  # 「合计 | 3 | 500,000.00」：只有它能当台数
        total = _checked(text, stated["value"], span, kind, sure=only)
    if kind == "qty":
        rows = [row for row in rows if str(row.line.get("qty")).strip() != _NO_QTY]
    if total is None and not rows:
        raise _Unclear("没有读到")
    if not rows or total is not None and any(row.line.get(kind) in (None, "") for row in rows):
        return total
    added = sum((_checked(text, row.line.get(kind), row.span, kind, sure=total is not None) for row in rows), Decimal(0))
    if total not in (None, added):
        raise _Unclear("订单写的合计与各行相加对不上")
    return added


def _file_total(text: str, orders: list[dict], rows: list[list[_Row]], kind: _Kind) -> Decimal:
    _take(text, [stated.get("quote") for order in orders if (stated := _stated(order, kind))])  # 合计也不能抄两遍
    totals = []
    for order, ls in zip(orders, rows):
        totals.append(_order_total(text, order, ls, kind))
        # 没写这一项的合计，看不出漏没漏行、认没认错列：金额要台数也读准，台数要写着的金额合计也对得上
        other: _Kind = "amount" if kind == "qty" else "qty"
        if not _stated(order, kind) and (kind == "amount" or _stated(order, other)):
            _order_total(text, order, ls, other)
    if kind == "amount" and min(totals) < _MIN_ORDER:
        raise _Unclear("不到 1 万元，单位是元还是万元分不清")
    return sum(totals, Decimal(0))


def order_text(f: dict) -> str:
    """给模型看、也用来核对的订单文字，逐页标页码。"""
    pages = [p for p in text_pages(f) if p.get("text")]
    return "\n\n".join(f"【第{p['page']}页】\n{p['text']}" for p in pages) or str(f.get("text") or "")


def unread_order(f: dict, over_limit: Container[int] = (), lost: bool = False) -> dict | None:
    """
    有页没读到的订单不读数：没读到的页上可能还有几行、几张。写明哪几页、为什么；都读到了返回 None。
    over_limit 是页数用完、没送识别的页，lost 是上传材料取不到。
    """
    pages = {p["page"]: p for p in text_pages(f)}
    unread: dict[str, list[int]] = {}
    for n in read_and_unread(f)[1]:
        if (pages.get(n) or {}).get("partial"):
            why = "{}没有认全"
        elif not f.get("is_scanned"):  # 夹着的扫描页、乱码页，上传时已清空
            why = "{}读不出文字（可能是扫描页），系统没有识别"
        elif lost:
            why = "上传材料取不到，{}没有读到"
        elif n in over_limit:
            why = f"{OCR_BUDGET_HINT}，{{}}没有识别"
        else:
            why = "{}识别失败"
        unread.setdefault(why, []).append(n)
    if unread and (pages or f.get("is_scanned")):
        return unread_reading("；".join(why.format(f"第{format_page_ranges(ns)}页") for why, ns in unread.items()))
    if order_text(f).strip():
        return None
    return unread_reading("上传材料取不到" if lost else "没有读到文字")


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
    if not orders:
        return unread_reading("没有读到")
    try:
        rows = _rows(text, orders)
    except _Unclear as exc:
        return unread_reading(str(exc))
    reading: dict[str, dict[str, Any]] = {}
    for kind in _LABEL:
        try:
            total = _file_total(text, orders, rows, kind)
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
    审批表的几栏只有确实取自主合同时才清空（文字版主合同，抽取时可能取错）；取自审批表的不动。律师改过的不动。
    """
    main = next((f["filename"] for f in files if f.get("main_contract")), None)
    if main is None:
        return
    own = {"contract_total_in_contract": "总价", "elevator_qty_by_contract": "台数"}
    approval = {
        "total_amount": "合同总额", "paid_amount": "已付金额", "unpaid_amount": "未付金额", "elevator_qty_by_approval": "签约台数",
    }
    for key, label in {**own, **approval}.items():
        node = fields.get(key)
        if is_missing(fields, key) or is_lawyer_confirmed(node):
            continue
        # 没有出处文件的（原文没找到、或几份材料同时命中）：只有本来就该取自合同的两栏算主合同的
        if field_source_file(node) not in ((main, None) if key in own else (main,)):
            continue
        value = node.get("value") if isinstance(node, dict) else node
        kind: _Kind = "qty" if key.startswith("elevator_qty") else "amount"
        parsed = parse_qty(value) if kind == "qty" else parse_amount(value)
        shown = value if parsed is None else _shown(parsed, kind)
        fields[key] = {"value": None, "src": f"主合同《{main}》写的{label}（{shown}）{MAIN_CONTRACT_HINT}，没有采用"}
