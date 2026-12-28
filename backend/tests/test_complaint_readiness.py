# 就绪度与冲突字段的共用口径（#163 评审）：agent、案件 eval、快照统计调同一个函数，不各写一份。全部虚构数据。
from app.services.complaint_readiness import conflict_keys, readiness
from app.services.complaint_renderer import fill_status, missing_fields
from app.services.validators import ValidationCheck, check_to_dict, run_all_checks
from scripts.case_eval import snapshot_quality as sq

CHECKS = [
    ValidationCheck("amount_consistency", False, "金额不勾稽", ["total_amount", "paid_amount", "unpaid_amount"]),
    ValidationCheck("qty_consistency", False, "台数不一致", []),
    ValidationCheck("credit_code", True, "通过", ["defendant_credit_code"]),
    ValidationCheck("sign_date", False, "缺失", ["contract_sign_date"], applicable=False),  # 跳过的不算冲突
]


def test_conflict_keys_same_for_checks_and_dicts():
    expected = {"total_amount", "paid_amount", "unpaid_amount", "elevator_qty"}
    assert conflict_keys(CHECKS) == expected
    assert conflict_keys([check_to_dict(c) for c in CHECKS]) == expected  # 快照 / 接口里存的字典形式
    assert conflict_keys([]) == set() and conflict_keys(None) == set()


def test_readiness_drops_conflicted_fills():
    fields = {
        "total_amount": {"value": 1000.0, "src": "x"},
        "paid_amount": {"value": 600.0, "src": "x"},
        "unpaid_amount": {"value": 300.0, "src": "x"},
    }
    assert readiness(fields, CHECKS) < readiness(fields, [])
    assert readiness({}, []) == readiness({}, CHECKS)


def test_wording_left_blank_counts_as_missing_fill():
    # 「违约金 / 逾期付款利息」留成【待补充】时算一项填空、也算缺项（正文写两处只算一项）；写出来时不算（#409）
    template = "被告{{defendant_name}}负责{{contract_action}}，支付{{interest_term}}，应支付{{interest_term}}"
    fields = {"contract_type": {"value": "安装合同", "src": "x"}, "defendant_name": {"value": "虚构置业", "src": "x"}}
    cleared = fields | {"interest_term": {"value": "", "src": "律师人工确认修改"}}
    assert fill_status(cleared, template) == (["defendant_name", "interest_term"], {"interest_term"})
    for term in ("违约金", "逾期付款利息"):
        written = fields | {"interest_term": {"value": term, "src": "律师人工确认修改"}}
        assert fill_status(written, template) == (["defendant_name"], set())
    assert fill_status(fields, template) == (["defendant_name"], set())

    # 整份模板：只多出这一项填空，就绪度相应降低；缺项与预览页列出的字段一致
    (keys, missing), (blank_keys, blank_missing) = fill_status(fields), fill_status(cleared)
    assert "interest_term" not in keys
    assert set(blank_keys) - set(keys) == blank_missing - missing == {"interest_term"}
    assert len(blank_keys) == len(keys) + 1
    good = len(keys) - len(missing)
    assert readiness(fields, []) == round(good / len(keys) * 100)
    assert readiness(cleared, []) == round(good / (len(keys) + 1) * 100) < readiness(fields, [])
    assert blank_missing == set(missing_fields(cleared))


def test_snapshot_export_readiness_uses_shared_function():
    final = {
        "total_amount": {"value": 1000.0, "src": "x"},
        "paid_amount": {"value": 600.0, "src": "x"},
        "unpaid_amount": {"value": 300.0, "src": "x"},
    }
    assert sq.final_readiness(final) == readiness(final, run_all_checks(final))


def _no_acceptance_qty(final: dict | None) -> dict:
    # 没有验收报告，审批表 6 台、合同 5 台（虚构）
    fields = {
        "elevator_qty_by_approval": {"value": 6, "src": "《审批表》签约台数"},
        "elevator_qty_by_contract": {"value": 5, "src": "《合同》第二条"},
    }
    if final is not None:
        fields["elevator_qty"] = final
    return fields


def test_lawyer_confirmed_qty_not_conflict_key():
    # 律师确认过台数（断点 / 冲突断点 / 审核页手改）：重算冲突时不再标 elevator_qty（维护者决定，#213；律师未明确，待确认单（十一）第 15 题）
    for src in ("律师确认", "律师确认修改", "律师人工确认修改"):
        fields = _no_acceptance_qty({"value": "5", "src": src})
        assert "elevator_qty" not in conflict_keys(run_all_checks(fields))
    # 律师没确认或清空了台数：仍标冲突
    assert "elevator_qty" in conflict_keys(run_all_checks(_no_acceptance_qty(None)))
    cleared = _no_acceptance_qty({"value": None, "src": "律师人工确认修改"})
    assert "elevator_qty" in conflict_keys(run_all_checks(cleared))
