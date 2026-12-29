# validators.py 单测：金额勾稽 / 台数三源 / 信用代码校验位 / 日期 / 批量入口
import pytest

from app.services.validators import (
    ValidationCheck,
    check_amounts,
    check_date_valid,
    check_elevator_qty,
    latest_acceptance_date,
    parse_amount,
    parse_date,
    parse_qty,
    run_all_checks,
    validate_credit_code,
)

# 已知合法的统一社会信用代码（GB 32100-2015 常用样例，末位校验位 = 3）
VALID_USCC = "91350100M000100Y43"


# ── 解析辅助 ──────────────────────────────────────────────────────────────
def test_parse_amount_variants():
    assert parse_amount("894,934.00") == 894934.0
    assert parse_amount("￥638667.2 元") == pytest.approx(638667.2)
    assert parse_amount(256266.8) == pytest.approx(256266.8)
    assert parse_amount(None) is None
    assert parse_amount("无") is None


def test_parse_qty_variants():
    assert parse_qty("6台") == 6
    assert parse_qty("6.0") == 6
    assert parse_qty(6) == 6
    assert parse_qty("6.5") is None  # 非整数台数视为无法解析
    assert parse_qty(None) is None


def test_parse_date_validity():
    assert parse_date("2023年5月1日") == (2023, 5, 1)
    assert parse_date("2023-02-29") is None  # 平年 2 月无 29 日
    assert parse_date("2024-02-29") == (2024, 2, 29)  # 闰年合法
    assert parse_date("2023-13-01") is None  # 非法月份


# ── 金额勾稽 ──────────────────────────────────────────────────────────────
def test_amount_reconcile_pass_real_sample():
    # 审批表勾稽样例：638667.2 + 256266.8 == 894934
    c = check_amounts("894934", "638667.2", "256266.8")
    assert c.passed is True
    assert c.applicable is True
    assert c.is_conflict is False


def test_amount_reconcile_conflict():
    c = check_amounts(900000, 638667.2, 256266.8)
    assert c.passed is False
    assert c.is_conflict is True


def test_amount_reconcile_not_applicable_when_missing():
    c = check_amounts(894934, None, 256266.8)
    assert c.applicable is False
    assert c.is_conflict is False  # 缺失 ≠ 冲突


def test_amount_cent_tolerance():
    c = check_amounts(100.00, 33.33, 66.67)
    assert c.passed is True


# ── 台数三源 ──────────────────────────────────────────────────────────────
def test_qty_all_three_consistent():
    c = check_elevator_qty("6", "6台", 6)
    assert c.passed is True


def test_qty_conflict_without_acceptance():
    # 没有验收报告台数时，审批表与合同不一致仍是冲突（暂停问律师）
    c = check_elevator_qty(6, 5, None)
    assert c.passed is False
    assert c.is_conflict is True


def test_qty_mismatch_with_acceptance_follows_report():
    # 合同与报告一致、只有审批表不同：以验收报告为准（确认单第 3 题），不算冲突
    c2 = check_elevator_qty(15, 14, 14)
    assert c2.is_conflict is False
    assert c2.message == "台数不一致：审批表 15 台；合同 14 台；验收报告 14 台。按律师规则以验收报告 14 台为准。"
    # 通过但需留意：前端标橙色，而非「正常」的绿色
    assert c2.needs_review is True
    assert check_elevator_qty(14, 14, 14).needs_review is False


def test_qty_contract_report_mismatch_points_to_qty_confirm():
    # 合同与报告不一致、律师未确认：由台数确认断点请律师选（补充确认单第 2 题），不写「以验收报告为准」（#208）
    c = check_elevator_qty(6, 6, 5)
    assert c.is_conflict is False and c.needs_review is True
    assert "以验收报告" not in c.message
    assert c.message == (
        "台数不一致：审批表 6 台；合同 6 台；验收报告 5 台。合同与验收报告相差 1 台，律师未选定台数，"
        "起诉状暂按验收报告 5 台写、标待核实；请核对验收报告是否齐全、有无补充协议或口头取消部分电梯。"
    )
    # validate 排在 qty_check 之后，到这里断点已问过：不写「选定前」，免得读成还在等律师选（#212 评审）
    assert "选定前" not in c.message
    # VGE 台数数不准（没有台数）或差额不等于 VGE：照样写律师未选定
    assert "律师未选定台数" in check_elevator_qty(None, 15, 12, vge_qty=None).message
    assert "律师未选定台数" in check_elevator_qty(None, 15, 12, vge_qty=2).message


def test_qty_contract_report_mismatch_explained_by_vge():
    # 差额正好是 VGE 家用电梯：qty_check 不暂停、按报告继续，面板写明家用电梯（补充确认单第 2 题）
    c = check_elevator_qty(15, 15, 12, vge_qty="3")
    assert c.is_conflict is False and c.needs_review is True
    assert c.message == (
        "台数不一致：审批表 15 台；合同 15 台；验收报告 12 台。"
        "合同中含 VGE 家用电梯 3 台（无需验收报告），按验收报告 12 台写、标待核实。"
    )


def test_qty_contract_missing_follows_report():
    # 合同台数没读到、审批表与报告不一致：不暂停，按验收报告写（律师未明确，待确认单（十一）第 11 题）
    c = check_elevator_qty(10, None, 12)
    assert c.is_conflict is False and c.needs_review is True
    assert c.message == "台数不一致：审批表 10 台；验收报告 12 台。合同台数未读到，按验收报告 12 台写，请核验。"


@pytest.mark.parametrize("src", ["律师确认", "律师确认修改", "律师人工确认修改"])
def test_qty_lawyer_confirmed_contract_qty(src):
    # 合同 15、报告 12、律师在断点选了 15：面板写律师确认的台数，保留各来源明细，
    # 不再写「以验收报告为准」（#208）
    c = check_elevator_qty(15, 15, 12, final_qty="15", final_src=src)
    assert "以验收报告" not in c.message
    assert c.message == "台数不一致：审批表 15 台；合同 15 台；验收报告 12 台。律师已确认按 15 台。"
    assert c.is_conflict is False and c.needs_review is True


def test_qty_lawyer_confirmed_other_cases():
    # 来源一致时附上律师确认的台数
    c = check_elevator_qty(12, 12, None, final_qty=10, final_src="律师人工确认修改")
    assert c.message == "台数一致：审批表、合同均为 12 台；律师已确认按 10 台。"
    # 出处不是律师写的（派生 / 抽取值），或律师清空了台数：不算律师已确认
    derived = check_elevator_qty(15, 15, 12, final_qty=12, final_src="按验收报告台数；与合同 15 台不一致，待核实")
    assert "律师已确认" not in derived.message and "律师未选定台数" in derived.message
    cleared = check_elevator_qty(15, 15, 12, final_qty=None, final_src="律师人工确认修改")
    # 律师留空 / 清空：起诉状写【待补充】，说明不能再写「按验收报告」（#545）；差额正好是 VGE 的也一样
    assert "律师已确认" not in cleared.message
    vge = check_elevator_qty(15, 15, 12, final_qty=None, final_src="律师人工确认修改", vge_qty=3)
    for c in (cleared, vge):
        assert "起诉状写【待补充】" in c.message and "按验收报告" not in c.message
        assert c.is_conflict is False and c.needs_review is True
    # 差额正好是 VGE：提醒家用电梯，不让律师去查报告是否漏传；对不上的才请律师核对（#556 评审）
    assert "；合同中含 VGE 家用电梯 3 台（无需验收报告）。" in vge.message
    assert "验收报告是否齐全" not in vge.message
    off = check_elevator_qty(15, 15, 12, final_qty=None, final_src="律师人工确认修改", vge_qty=2)
    assert "验收报告是否齐全" in off.message and "VGE" not in off.message


@pytest.mark.parametrize("qty", ["十三", "待定", "8.5"])
def test_qty_lawyer_filled_unreadable_number(qty):
    # 律师填的台数认不出数字：起诉状照填写的内容写，说明不能写成「未选定」「写【待补充】」（#556 评审）
    c = check_elevator_qty(None, 15, 13, final_qty=qty, final_src="律师确认")
    assert "没有认出数字" in c.message
    assert "【待补充】" not in c.message and "律师未选定" not in c.message
    assert c.is_conflict is False and c.needs_review is True


@pytest.mark.parametrize("qty", [0, "0"])
def test_qty_lawyer_filled_zero_is_confirmed(qty):
    # 填 0 是认得出的台数，不能当成留空
    c = check_elevator_qty(None, 15, 13, final_qty=qty, final_src="律师确认")
    assert c.message.endswith("律师已确认按 0 台。")


@pytest.mark.parametrize("blank", [None, "", "  "])
def test_qty_lawyer_cleared_asks_about_report_only_when_contract_differs(blank):
    # 核对报告是否齐全、有无补充协议是针对合同与报告不一致的（补充确认单第 2 题）：
    # 只有审批表不同、或合同台数没读到时不写（#556 评审）
    for approval, contract, acceptance, asks in ((15, 14, 14, False), (10, None, 12, False), (None, 15, 13, True)):
        c = check_elevator_qty(approval, contract, acceptance, final_qty=blank, final_src="律师人工确认修改")
        assert "律师未选定台数，起诉状写【待补充】" in c.message
        assert ("验收报告是否齐全" in c.message) is asks
        assert c.is_conflict is False and c.needs_review is True


@pytest.mark.parametrize("src", ["律师确认", "律师确认修改", "律师人工确认修改"])
def test_qty_no_acceptance_lawyer_confirmed_not_conflict(src):
    # 没有验收报告、审批表与合同不一致：律师已定台数即不算冲突（维护者决定，#213；律师未明确，待确认单（十一）第 15 题），
    # 保留需律师留意（橙色）与各来源台数明细
    c = check_elevator_qty(6, 5, None, final_qty="5", final_src=src)
    assert c.passed is True and c.is_conflict is False and c.needs_review is True
    assert c.message == "台数不一致：审批表 6 台；合同 5 台。律师已确认按 5 台。"


def test_qty_no_acceptance_unconfirmed_still_conflict():
    # 律师没定台数：照旧判冲突，请律师核实
    msg = "台数不一致：审批表 6 台；合同 5 台。请核实以哪份材料为准。"
    c = check_elevator_qty(6, 5, None)
    assert c.is_conflict is True and c.message == msg
    # 出处不是律师写的，或律师清空了台数（出处是律师、值为空）：按未确认处理
    for qty, src in ((5, "《审批表》"), (None, "律师人工确认修改"), ("", "律师确认修改")):
        c = check_elevator_qty(6, 5, None, final_qty=qty, final_src=src)
        assert c.is_conflict is True and c.message == msg


def test_run_all_checks_passes_lawyer_confirmed_qty():
    # 批量入口把 elevator_qty 的取值与出处、VGE 台数传进台数校验
    fields = {
        "elevator_qty_by_contract": {"value": "15", "src": "合同"},
        "elevator_qty_by_acceptance": {"value": 12, "src": "按设备代码计数"},
        "elevator_qty": {"value": "15", "src": "律师确认"},
    }
    qty = next(c for c in run_all_checks(fields) if c.key == "qty_consistency")
    assert qty.message.endswith("律师已确认按 15 台。")
    fields["elevator_qty"] = {"value": 12, "src": "按验收报告台数"}
    fields["elevator_qty_vge"] = {"value": 3, "src": "合同设备清单中 VGE 型号（家用电梯）台数（代码计数）"}
    qty = next(c for c in run_all_checks(fields) if c.key == "qty_consistency")
    assert "VGE 家用电梯 3 台" in qty.message


def test_amount_message_keeps_cents():
    # :g 只保留 6 位有效数字，曾把 638667.2 显示成 638667
    ok = check_amounts(894934, 638667.2, 256266.8)
    assert ok.passed
    assert "894,934.00 元" in ok.message and "638,667.20 元" in ok.message
    assert "256,266.80 元" in ok.message
    bad = check_amounts(900000, 638667.2, 256266.8)
    assert "差 5,066.00 元" in bad.message


def test_qty_two_sources_enough():
    c = check_elevator_qty(6, None, 6)
    assert c.applicable is True
    assert c.passed is True


def test_qty_single_source_not_applicable():
    c = check_elevator_qty(6, None, None)
    assert c.applicable is False
    assert c.is_conflict is False


# ── 统一社会信用代码 ──────────────────────────────────────────────────────
def test_credit_code_valid():
    c = validate_credit_code(VALID_USCC)
    assert c.passed is True
    assert c.applicable is True


def test_credit_code_bad_checksum():
    # 篡改末位 → 校验位不符
    bad = VALID_USCC[:-1] + ("4" if VALID_USCC[-1] != "4" else "5")
    c = validate_credit_code(bad)
    assert c.passed is False
    assert c.is_conflict is True


def test_credit_code_wrong_length():
    c = validate_credit_code("9135010")
    assert c.passed is False
    assert "位数" in c.message


def test_credit_code_illegal_charset():
    # 含被排除字符 I/O/S/V/Z 之一
    c = validate_credit_code("91350100I000100Y43")
    assert c.passed is False


def test_credit_code_missing_not_applicable():
    c = validate_credit_code(None)
    assert c.applicable is False
    assert c.is_conflict is False


# ── 日期 ──────────────────────────────────────────────────────────────────
def test_date_valid_and_invalid():
    assert check_date_valid("2023年5月1日").passed is True
    assert check_date_valid("2023-02-30").passed is False
    assert check_date_valid(None).applicable is False


def test_latest_acceptance_date():
    dates = ["2023-05-01", "2023年6月15日", "2023/04/20", None, "乱码"]
    assert latest_acceptance_date(dates) == (2023, 6, 15)
    assert latest_acceptance_date(["无", None]) is None


# ── 批量入口 ──────────────────────────────────────────────────────────────
def test_run_all_checks_on_extracted_fields():
    fields = {
        "total_amount": {"value": 894934, "src": "《审批表》"},
        "paid_amount": {"value": 638667.2, "src": "《审批表》"},
        "unpaid_amount": {"value": 256266.8, "src": "《审批表》"},
        "elevator_qty_by_approval": {"value": 6, "src": "《审批表》"},
        "elevator_qty_by_contract": {"value": 6, "src": "《合同》"},
        "elevator_qty_by_acceptance": {"value": 6, "src": "《验收报告》"},
        "defendant_credit_code": {"value": VALID_USCC, "src": "《验收报告》"},
        "contract_sign_date": {"value": "2023年5月1日", "src": "《审批表》"},
    }
    checks = run_all_checks(fields)
    assert all(isinstance(c, ValidationCheck) for c in checks)
    assert all(c.passed for c in checks if c.applicable)
    assert not any(c.is_conflict for c in checks)


# ── 金额勾稽：差额正好是未到期部分 / 律师已确认（#283）────────────────────────
# 虚构金额：总价 100000、已付 50000、未付 45000，付款条款验收后付至 95%、剩 5% 质保金未到期
_PAY_95 = (
    "3.1 电梯进场后10日内，甲方支付合同价款的50%；3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的95%；"
    "3.3 剩余合同价款的5%作为质保金，质保期满后15日内无息付清。"
)


def test_amount_gap_is_undue_part_of_payment_stage_passes():
    c = check_amounts(100000, 50000, 45000, payable_ratio="95%", stage_ends=[50.0, 95.0, 100.0])
    assert c.passed is True and c.is_conflict is False and c.needs_review is False
    assert c.message == (
        "金额对得上：总价 100,000.00 元，已付 50,000.00 元 + 未付 45,000.00 元，"
        "差额 5,000.00 元 为合同总价 5% 的未到期部分（付款节点付至 95%）。"
    )


@pytest.mark.parametrize(
    ("unpaid", "ratio", "ends"),
    [
        (44000, "95%", [50.0, 95.0, 100.0]),  # 差 6000，不是 5% 未到期部分
        (45000, "95%", []),  # 付款条款拆不出节点：比例不能证明差额，维持冲突
        (45000, "95%", [50.0, 90.0, 100.0]),  # 95% 不是付款节点（如只凭已付 + 未付反推的比例）
        (45000, None, [50.0, 95.0, 100.0]),  # 支付至比例未定
        (45000, "100%", [50.0, 95.0, 100.0]),  # 付至 100%：差额不是未到期部分
    ],
)
def test_amount_gap_not_undue_part_still_conflict(unpaid, ratio, ends):
    c = check_amounts(100000, 50000, unpaid, payable_ratio=ratio, stage_ends=ends)
    assert c.is_conflict is True
    assert c.message.startswith("金额对不上：")


@pytest.mark.parametrize("src", ["律师确认修改", "律师人工确认修改"])
def test_amount_lawyer_confirmed_not_conflict(src):
    # 三项金额都是律师确认（冲突断点原值确认 / 审核页改过）：差额对不上也不算冲突，标需律师留意（与台数 #213 一致）
    c = check_amounts(100000, 50000, 44000, srcs=(src, src, src))
    assert c.passed is True and c.is_conflict is False and c.needs_review is True
    assert c.message == (
        "金额对不上：总价 100,000.00 元 ≠ 已付 50,000.00 元 + 未付 44,000.00 元（差 6,000.00 元）。"
        "律师已确认以上金额，请留意。"
    )


def test_amount_partly_lawyer_confirmed_still_conflict():
    # 只有部分金额是律师确认的：其余仍是抽取值，照旧判冲突；律师清空了金额不适用
    c = check_amounts(100000, 50000, 44000, srcs=("律师人工确认修改", "《审批表》", "《审批表》"))
    assert c.is_conflict is True
    cleared = check_amounts(100000, 50000, None, srcs=("律师确认修改",) * 3)
    assert cleared.applicable is False and cleared.is_conflict is False


def test_run_all_checks_amount_gap_uses_payment_stage_ratio():
    # 批量入口：支付至比例取派生字段，节点从本案付款条款拆出
    fields = {
        "total_amount": {"value": "100,000.00", "src": "《审批表》"},
        "paid_amount": {"value": "50,000.00", "src": "《审批表》"},
        "unpaid_amount": {"value": "45,000.00", "src": "《审批表》"},
        "payment_clause_text": {"value": _PAY_95, "src": "《合同》第三条"},
        "payable_ratio": {"value": "95%", "src": "按律师规则：付款节点"},
    }
    amount = next(c for c in run_all_checks(fields) if c.key == "amount_reconcile")
    assert amount.passed is True and "差额 5,000.00 元 为合同总价 5% 的未到期部分" in amount.message
    # 付款条款没读到：拆不出节点，维持冲突
    fields["payment_clause_text"] = {"value": None, "src": ""}
    assert next(c for c in run_all_checks(fields) if c.key == "amount_reconcile").is_conflict is True


def test_irrelevant_checks_are_not_told_to_the_model():
    """本案没有的情况不写进给模型的清单，免得说明里复述；没读到、没核对的要写。"""
    from app.services.extraction import format_checks_for_llm

    listed = format_checks_for_llm(run_all_checks({}))
    assert "战略" not in listed and "未核对" in listed


def test_lookup_status_is_not_told_to_the_model():
    """联网查询没有接入：说明里不能写「未启用联网查询」，律师没有地方启用。原字段表不动。"""
    from app.services.extraction import fields_json_for_llm

    fields = {"defendant_name": {"value": "虚构公司"}, "internet_lookup_status": {"value": "未启用联网查询"}}
    told = fields_json_for_llm(fields)
    assert "虚构公司" in told and "联网" not in told
    assert "internet_lookup_status" in fields
