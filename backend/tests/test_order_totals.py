# 订单的台数、金额（#635）：模型抄的数字要在它抄的那句原文里，合计由代码算，读不准的写明原因、不当成 0；与审批表比对只提醒。
# 从选主合同到审核页的整条流程见 test_contract_choice.py。材料全部虚构。
import pytest

from app.services.derived_fields import MAIN_CONTRACT_HINT, apply_derived_fields
from app.services.order_totals import (
    drop_main_contract_totals,
    order_checks,
    order_reading,
    unread_order,
)

ROW1, ROW2 = "| 1 | 乘客电梯 | 2 台 | 150,000.00 | 300,000.00 |", "| 2 | 载货电梯 | 1 台 | 180,000.00 | 180,000.00 |"
FREIGHT = "| 3 | 运费 | | | 20,000.00 |"
TOTAL = "| 合计 | | 3 台 | | 500,000.00 元 |"
TABLE = f"虚构订单\n订单编号：DD-01\n{ROW1}\n{ROW2}\n{FREIGHT}\n{TOTAL}\n商务条件与主合同一致"
LINES = [
    {"qty": "2", "amount": "300000.00", "quote": ROW1},
    {"qty": "1", "amount": "180,000.00", "quote": "2 载货电梯 1 台 180,000.00 180,000.00"},  # 抄的时候去掉了表格线
    {"qty": "无", "amount": "20000", "quote": FREIGHT},
]


def _stated(value: str, quote: str = TOTAL) -> dict:
    return {"value": value, "quote": quote}


def _file(text: str, **extra) -> dict:
    return {"filename": "虚构订单一.pdf", "is_scanned": True, "page_count": 1, "pages": [{"page": 1, "text": text}], **extra}


def _read(text: str, *orders: dict) -> tuple[object, object]:
    """（台数，金额）；没读到的是原因。"""
    reading = order_reading(_file(text), {"orders": list(orders)})
    return tuple(r["value"] if r["value"] is not None else r["why"] for r in (reading["qty"], reading["amount"]))


def test_totals_written_on_the_order_agree_with_its_rows():
    assert _read(TABLE, {"qty_total": _stated("3"), "amount_total": _stated("500000.00"), "lines": LINES}) == (3, 500000)
    assert _read(TABLE, {"qty_total": None, "amount_total": None, "lines": LINES}) == (3, 500000)  # 没写合计的由代码相加
    said = "本订单共采购电梯 3 台，合计金额人民币 500,000.00 元（大写：伍拾万元整）"  # 没有清单，只写一句
    assert _read(said, {"qty_total": _stated("3", said), "amount_total": _stated("500000", said), "lines": []}) == (3, 500000)


def test_several_orders_in_one_file_are_added_up():
    text = "订单甲 电梯 2 台 300,000.00 元\n订单乙 电梯 3 台 45万元"
    a = {"lines": [{"qty": "2", "amount": "300,000.00", "quote": "电梯 2 台 300,000.00 元"}]}
    b = {"lines": [{"qty": "3", "amount": "45", "quote": "电梯 3 台 45万元"}]}
    assert _read(text, a, b) == (5, 750000)
    unread = {"lines": [{"qty": "3", "amount": None, "quote": "电梯 3 台 45万元"}]}
    assert _read(text, a, unread) == (5, "没有读到")  # 有一张没读到，不拿剩下的当合计


MISMATCH, NOT_FOUND = "订单写的合计与各行相加对不上", "与订单原文核对不上"
TWICE, LEFT = "同一处读了两遍", "可能还有没读到的行"
WHICH_QTY, WHICH_AMOUNT = "分不清哪个数是台数", "分不清哪个数是金额小计"


@pytest.mark.parametrize("change, expected", [
    # 漏了运费一行：写着合计台数、各行也对得上的照用；没写合计台数的，台数也可能漏，不用
    ({"lines": LINES[:2]}, (3, MISMATCH)),
    ({"lines": LINES[:2], "qty_total": None}, (MISMATCH, MISMATCH)),
    # 模型算错、编的数，或抄的句子原文里没有
    ({"amount_total": _stated("510000")}, (3, NOT_FOUND)),
    ({"amount_total": _stated("500000", "总计 500,000.00 元")}, (3, NOT_FOUND)),
    ({"amount_total": _stated("500000", "")}, (3, NOT_FOUND)),
    ({"qty_total": _stated("5")}, (NOT_FOUND, 500000)),
    # 金额不能当台数、台数不能当金额
    ({"amount_total": _stated("3")}, (3, NOT_FOUND)),
    ({"qty_total": _stated("500000", "500,000.00 元")}, (NOT_FOUND, 500000)),
    # 同一行列了两遍，另一遍抄得短
    ({"lines": [LINES[0], *LINES]}, (TWICE, TWICE)),
    ({"lines": [*LINES, LINES[0] | {"quote": "乘客电梯 2 台"}]}, (TWICE, TWICE)),
    # 清单没列全：写着的合计也可能认错，不用
    ({"lines": []}, (LEFT, LEFT)),
    ({"qty_total": None, "amount_total": None, "lines": LINES[:1]}, (LEFT, LEFT)),
])
def test_doubtful_numbers_are_not_read(change, expected):
    order = {"qty_total": _stated("3"), "amount_total": _stated("500000.00"), "lines": LINES} | change
    assert _read(TABLE, order) == expected


def test_numbers_joined_across_cells_are_not_a_number():
    """抄的时候丢了表格线，「2 | 300,000」连成「2300,000」。"""
    assert _read("| 2 | 300,000 |", {"amount_total": _stated("2300000", "2300,000")})[1] == NOT_FOUND
    assert _read("| 2 | 300,000 |", {"amount_total": _stated("300000", "2300,000")})[1] == 300000


def _line(qty: str, amount: str, quote: str) -> dict:
    return {"lines": [{"qty": qty, "amount": amount, "quote": quote}]}


SHORT = "乘客电梯 2 台 金额 300,000.00 元"  # 没有单价、没有合计
SHORT_TOTAL = "乘客电梯 2 台 总价 300,000.00 元"
PRICED = "1 乘客电梯 2台 160,000.00 320,000.00"


@pytest.mark.parametrize("text, orders, expected", [
    # 同一张列了两次；一份里真有两张写得一样的，照常合计
    (SHORT, [_line("2", "300000", SHORT)] * 2, (TWICE, TWICE)),
    (f"{SHORT}\n{SHORT}", [_line("2", "300000", SHORT)] * 2, (4, 600000)),
    # 漏了一张、一行；行里写着「总价」的不当成复述合计
    (f"{SHORT_TOTAL}\n{SHORT_TOTAL}", [_line("2", "300000", SHORT_TOTAL)], (LEFT, LEFT)),
    (f"{SHORT}\n{SHORT}", [_line("2", "300000", SHORT)], (LEFT, LEFT)),
    (f"{PRICED}\n2 载货电梯 1 180000 180000", [_line("2", "320000", PRICED)], (LEFT, LEFT)),
    # 两行抄成了一句
    (f"{SHORT}\n{SHORT}", [_line("2", "300000", f"{SHORT}{SHORT}")], ("分不清有几行",) * 2),
    # 一张的清单、合计拆成了两张
    (f"{PRICED}\n合计 2台 320,000.00", [_line("2", "320000", PRICED), {"qty_total": _stated("2", "合计 2台"), "lines": []}],
     ("分不清是一张订单还是几张",) * 2),
])
def test_every_row_is_counted_once(text, orders, expected):
    assert _read(text, *orders) == expected


NO_UNIT = "1 乘客电梯 2 160000 320000"
TAXED = "1 乘客电梯 2台 141,592.92 283,185.84 13% 36,814.16 320,000.00"


@pytest.mark.parametrize("text, order, expected", [
    # 单价当成小计、序号当成台数、抄了不含税金额
    (PRICED, _line("2", "160000", PRICED), (2, WHICH_AMOUNT)),
    (PRICED, _line("1", "320000", PRICED), (WHICH_QTY, WHICH_QTY)),
    (NO_UNIT, _line("1", "320000", NO_UNIT), (WHICH_QTY, WHICH_QTY)),
    (TAXED, _line("2", "283185.84", TAXED), (2, WHICH_AMOUNT)),
    (f"{PRICED}\n合计 2台 160,000.00 320,000.00",
     {"amount_total": _stated("160000", "合计 2台 160,000.00 320,000.00"), **_line("2", "320000", PRICED)}, (WHICH_AMOUNT, WHICH_AMOUNT)),
    # 只有序号、数量、金额，又没有合计可对
    ("1 乘客电梯 2 320,000.00", _line("2", "320000", "1 乘客电梯 2 320,000.00"), (WHICH_QTY, WHICH_QTY)),
    # 看得出是哪一列的照常读
    (NO_UNIT, _line("2", "320000", NO_UNIT), (2, 320000)),
    (TAXED, _line("2", "320000", TAXED), (2, 320000)),
    ("| 1 | 乘客电梯 | 台 | 2 | 320,000.00 |", _line("2", "320000", "1 乘客电梯 台 2 320,000.00"), (2, 320000)),
    ("1\n乘客电梯\n2台\n160,000.00\n320,000.00", _line("2", "320000", PRICED), (2, 320000)),
    ("1 乘客电梯 3台 106,666.67 320,000.00", _line("3", "320000", "1 乘客电梯 3台 106,666.67 320,000.00"), (3, 320000)),
])
def test_number_must_be_in_the_right_column(text, order, expected):
    assert _read(text, order) == expected


def test_restated_total_is_not_a_missing_row():
    total = "合计（大写）叁拾贰万元整 ￥320,000.00"
    text = f"{PRICED}\n{total}\n本订单共 2 台，总价人民币 320,000.00 元。\n发货前付 70% 即 224,000.00 元。"
    assert _read(text, {"amount_total": _stated("320000", total), **_line("2", "320000", PRICED)}) == (2, 320000)


def test_quantity_price_and_total_written_separately():
    text, qty = "数量：2台\n单价：160,000.00元\n总价：320,000.00元", _stated("2", "数量：2台")
    assert _read(text, {"qty_total": qty, "amount_total": _stated("320000", "总价：320,000.00元")}) == (2, 320000)
    assert _read(text, {"qty_total": qty, "amount_total": _stated("160000", "单价：160,000.00元")}) == (LEFT, LEFT)


def test_same_order_read_twice_never_agrees_with_the_approval_form():
    read = order_reading(_file(SHORT), {"orders": [_line("2", "300000", SHORT)] * 2})
    for check in _checks([_file(SHORT, order_read=read)], total=600000, qty=4).values():
        assert check.needs_review and "一致" not in check.message and "没有与审批表比对" in check.message


@pytest.mark.parametrize("header", ["单价万元 总价万元", "（以上单位为万元）", "单价（万元） 总价（万元）", "总价（万）", "单位：万元"])
def test_amount_that_may_be_in_ten_thousands_is_not_read(header):
    row = "1 乘客电梯 2台 16 32"
    assert _read(f"{header}\n{row}", _line("2", "32", row)) == (2, "不到 1 万元，单位是元还是万元分不清")


def test_unit_written_after_the_number():
    row = "1 乘客电梯 2台 16万元 32万元"
    assert _read(row, _line("2", "32", row)) == _read(row, _line("2", "320000", row)) == (2, 320000)


@pytest.mark.parametrize("reply", [None, [], {}, {"orders": None}, {"orders": []}, {"orders": ["500000"]}])
def test_unusable_reply_is_unread(reply):
    reading = order_reading(_file(TABLE), reply)
    assert [(r["value"], r["why"]) for r in reading.values()] == [(None, "没有读到")] * 2


def test_order_with_an_unread_page_is_not_read():
    """各种没读到的原因见 test_contract_choice.py。"""
    assert unread_order(_file(TABLE)) is None
    assert unread_order(_file(TABLE, page_count=5), over_limit=[4, 5])["amount"] == {
        "value": None, "why": "第2–3页识别失败；扫描识别页数已达上限，第4–5页没有识别",
    }
    layer = _file("", pages=[{"page": 1, "text": TABLE, "scan_layer": True}])  # 扫描仪自带的文字层，认错字较多
    assert unread_order(layer)["qty"]["value"] is None
    assert unread_order({"filename": "订单.docx", "text": TABLE}) is None
    assert unread_order({"filename": "订单.docx", "text": ""})["qty"]["why"] == "没有读到文字"


def _order(name: str, qty: int | None, amount: float | None) -> dict:
    def node(value):
        return {"value": value} if value is not None else {"value": None, "why": "没有读到"}

    return {"filename": name, "identified_type": "合同", "order_read": {"qty": node(qty), "amount": node(amount)}}


def _checks(orders: list[dict], total=800000, qty=6, src: str = "《审批表.pdf》") -> dict:
    fields = {"total_amount": {"value": total, "src": src}, "elevator_qty_by_approval": {"value": qty, "src": src}}
    return {c.key: c for c in order_checks(fields, [{"filename": "主合同.pdf", "main_contract": True}, *orders])}


def test_difference_is_a_reminder_with_both_sides_and_the_gap():
    checks = _checks([_order("一.pdf", 2, 300000.10), _order("二.pdf", 3, 480000.20)])
    amount, qty = checks["order_amount"], checks["order_qty"]
    assert amount.needs_review and not amount.is_conflict and amount.related_fields == ["total_amount"]
    for text in ("2 份订单金额合计 780,000.30 元", "《一.pdf》300,000.10 元", "审批表合同总额 800,000.00 元", "少 19,999.70 元", "没有按订单改"):
        assert text in amount.message, amount.message
    assert "合计 5 台" in qty.message and "审批表签约台数 6 台" in qty.message and "少 1 台" in qty.message
    assert "多 1 台" in _checks([_order("一.pdf", 7, 1)])["order_qty"].message


def test_equal_totals_need_no_attention():
    checks = _checks([_order("一.pdf", 2, 300000.1), _order("二.pdf", 4, 499999.9)])
    assert not any(c.needs_review or c.is_conflict for c in checks.values()) and "一致" in checks["order_amount"].message


def test_unread_order_or_approval_is_said():
    checks = _checks([_order("一.pdf", 2, 300000), _order("二.pdf", 3, None)])
    message = checks["order_amount"].message
    assert checks["order_amount"].needs_review and "《二.pdf》（没有读到）" in message and "合计" not in message
    assert "《一.pdf》300,000.00 元" in message
    blank = _checks([_order("一.pdf", 2, 300000)], total=None)["order_amount"]
    assert blank.needs_review and "审批表合同总额没有读到，没有比对" in blank.message


def test_cases_without_orders_have_no_such_check():
    assert order_checks({"total_amount": {"value": 1}}, [{"filename": "合同.pdf", "identified_type": "合同"}]) == []


MAIN_FILES = [{"filename": "主合同.pdf", "identified_type": "合同", "main_contract": True}]


def _node(value, source: str | None = "主合同.pdf", src: str = "《主合同.pdf》第2页") -> dict:
    return {"value": value, "src": src, "source_file": source}


def test_only_what_the_main_contract_says_is_dropped():
    fields = {
        "contract_total_in_contract": _node("9000000"), "elevator_qty_by_contract": _node(40, None),
        "total_amount": _node(400000, "审批表.pdf"), "paid_amount": _node(9000000), "unpaid_amount": _node(1, None),
        "payment_clause_text": _node("验收合格后付清"), "elevator_qty_by_approval": _node(5, "审批表.pdf"),
    }
    kept = {k: fields[k] for k in ("total_amount", "elevator_qty_by_approval", "unpaid_amount", "payment_clause_text")}
    drop_main_contract_totals(fields, MAIN_FILES)
    assert {k: fields[k] for k in kept} == kept
    for key in fields.keys() - kept.keys():
        assert fields[key]["value"] is None and MAIN_CONTRACT_HINT in fields[key]["src"], key


def test_approved_quantity_taken_from_the_main_contract_is_dropped():
    fields = {"elevator_qty_by_approval": _node("40")}
    drop_main_contract_totals(fields, MAIN_FILES)
    node = fields["elevator_qty_by_approval"]
    assert node["value"] is None and "签约台数（40 台）" in node["src"] and MAIN_CONTRACT_HINT in node["src"]


def test_values_set_by_the_lawyer_and_ordinary_cases_are_left_alone():
    own = {"contract_total_in_contract": {"value": "9000000", "src": "律师人工确认修改"}}
    drop_main_contract_totals(own, MAIN_FILES)
    assert own["contract_total_in_contract"]["value"] == "9000000"
    fields = {"contract_total_in_contract": _node("9000000")}
    drop_main_contract_totals(fields, [{"filename": "主合同.pdf", "identified_type": "合同"}])
    assert fields["contract_total_in_contract"]["value"] == "9000000"


def test_agreed_quantity_falls_back_to_the_approval_form():
    fields = {"elevator_qty_by_contract": _node(40), "elevator_qty_by_approval": {"value": 5, "src": "《审批表.pdf》"}}
    drop_main_contract_totals(fields, MAIN_FILES)
    apply_derived_fields(fields)
    node = fields["elevator_qty_contract"]
    assert node["value"] == 5 and "没有采用" in node["src"] and "待核实" in node["src"]
