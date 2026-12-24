# 确认单（五）答复落地的规则测试（虚构数据）：原告 / 被告取合同盖章页、应付金额、剩余 / 到期合同款、
# 质保期到期句、补充协议、违约条款称谓、签订地不一致、移交对象等。
from datetime import date

import pytest

from app.config import PLAINTIFF_HQ_NAME
from app.services import derived_fields
from app.services.clause_no import finest_clause_no
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields
from app.services.extraction import apply_rule_guards, mark_supplement_agreements
from app.services.file_parser import _identify_type

HQ = PLAINTIFF_HQ_NAME


def _f(**kw):
    return {k: {"value": v, "src": "《审批表》"} for k, v in kw.items()}


# ── 第 1 题：安装合同原告以合同盖章页乙方为准 ─────────────────────────────────
def test_install_plaintiff_takes_contract_party_b_over_approval_path():
    fields = _f(
        contract_type="安装合同",
        plaintiff_branch_raw="集团/营销网络/江苏分公司/苏州分公司",
        contract_party_b=HQ + "苏州分公司",
    )
    node = apply_derived_fields(fields)["plaintiff_name_final"]
    assert node["value"] == HQ + "苏州分公司"
    assert "仅作参考" in node["src"] and "待核实" not in node["src"]


def test_party_b_that_is_not_plaintiff_is_ignored():
    # 律师反馈：曾把验收报告上的施工单位当成合同乙方
    fields = _f(
        contract_type="安装合同",
        plaintiff_branch_raw="集团/营销网络/江苏分公司",
        contract_party_b="某某智慧楼宇设备有限公司",
    )
    node = apply_derived_fields(fields)["plaintiff_name_final"]
    assert node["value"] == HQ + "江苏分公司"
    assert "不像原告" in node["src"] and "待核实" in node["src"]


def test_party_b_from_ocr_keeps_review_note():
    fields = _f(contract_type="安装合同", plaintiff_branch_raw="集团/江苏分公司")
    fields["contract_party_b"] = {"value": HQ + "江苏分公司", "src": "《合同》盖章页（OCR识别，请核实）"}
    node = apply_derived_fields(fields)["plaintiff_name_final"]
    assert "OCR" in node["src"]


def test_sales_plaintiff_still_head_office():
    fields = _f(contract_type="买卖合同", plaintiff_branch_raw="集团/江苏分公司")
    assert apply_derived_fields(fields)["plaintiff_name_final"]["value"] == HQ


def test_sales_plaintiff_follows_contract_party_b_for_review():
    # 补充确认单第 1 题：买卖合同盖章页乙方不是总公司时以乙方为准，标待核实
    fields = _f(contract_type="买卖合同")
    fields["contract_party_b"] = {"value": HQ + "江苏分公司", "src": "《买卖合同.pdf》第5页", "page": 5}
    node = apply_derived_fields(fields)["plaintiff_name_final"]
    assert node["value"] == HQ + "江苏分公司"
    assert "以合同盖章页乙方名称为准" in node["src"] and "待核实" in node["src"]
    # 买卖合同的总公司来自固定规则，没读审批表：出处不能让律师去审批表里找依据（#203 评审第 3 项）
    assert "审批表" not in node["src"]
    assert f"与买卖合同默认原告（总公司）「{HQ}」不一致" in node["src"]


def test_sales_party_b_that_is_not_plaintiff_is_ignored():
    # 现状：买卖合同乙方不像原告时忽略，原告照写总公司，暂不标待核实。是否标待核实待确认
    # （待确认单（十一）第 9 题），律师答复后再改断言
    fields = _f(contract_type="买卖合同", contract_party_b="某某智慧楼宇设备有限公司")
    node = apply_derived_fields(fields)["plaintiff_name_final"]
    assert node["value"] == HQ
    assert "不像原告，已忽略" in node["src"]


# 合同里常写半角括号：只差括号写法的是同一家公司，原告写全角括号的规范全称，不提示不一致（#203 复审）
HQ_HALF_WIDTH = HQ.replace("（", "(").replace("）", ")")


def test_sales_party_b_with_half_width_brackets_is_head_office():
    assert HQ_HALF_WIDTH != HQ
    fields = _f(contract_type="买卖合同", contract_party_b=HQ_HALF_WIDTH)
    node = apply_derived_fields(fields)["plaintiff_name_final"]
    assert node["value"] == HQ
    assert "不一致" not in node["src"]


@pytest.mark.parametrize(
    ("party_b", "branch_raw", "expected"),
    [
        (HQ_HALF_WIDTH, None, HQ),
        (HQ_HALF_WIDTH + "苏州分公司", "集团/营销网络/苏州分公司", HQ + "苏州分公司"),
    ],
)
def test_install_party_b_with_half_width_brackets_matches_canonical_name(party_b, branch_raw, expected):
    fields = _f(contract_type="安装合同", contract_party_b=party_b)
    if branch_raw:
        fields["plaintiff_branch_raw"] = {"value": branch_raw, "src": "《审批表》"}
    node = apply_derived_fields(fields)["plaintiff_name_final"]
    assert node["value"] == expected
    assert "不一致" not in node["src"] and "仅作参考" not in node["src"]


def test_install_plaintiff_from_approval_path_is_marked_for_review():
    # 合同乙方读不到时才按审批表「合同分公司」推出：分公司前拼总公司全称，标待核实
    fields = _f(contract_type="安装合同", plaintiff_branch_raw="集团/营销网络/江苏分公司")
    node = apply_derived_fields(fields)["plaintiff_name_final"]
    assert node["value"] == HQ + "江苏分公司"
    assert "合同乙方未识别" in node["src"] and "待核实" in node["src"]


# ── 律师反馈：被告名称以合同盖章页甲方为准 ───────────────────────────────────
def test_defendant_takes_contract_party_a_and_explains_bracket_note():
    fields = _f(defendant_name="某某置业有限公司（某某项目）", contract_party_a="某某置业有限公司")
    node = apply_derived_fields(fields)["defendant_name"]
    assert node["value"] == "某某置业有限公司"
    assert "括号内为备注" in node["src"] and "待核实" not in node["src"]


def test_defendant_mismatch_is_marked_for_review():
    fields = _f(defendant_name="甲置业有限公司", contract_party_a="乙置业有限公司")
    node = apply_derived_fields(fields)["defendant_name"]
    assert node["value"] == "乙置业有限公司" and "待核实" in node["src"]


def test_defendant_keeps_approval_value_without_contract_party_a():
    fields = _f(defendant_name="某某置业有限公司")
    assert apply_derived_fields(fields)["defendant_name"]["value"] == "某某置业有限公司"
    # 先取了合同甲方、后来合同甲方被清掉：退回审批表的值，不留空
    fields = apply_derived_fields(_f(defendant_name="某某置业有限公司（备注）", contract_party_a="某某置业有限公司"))
    fields["contract_party_a"] = {"value": None, "src": ""}
    assert apply_derived_fields(fields)["defendant_name"]["value"] == "某某置业有限公司（备注）"


def test_party_from_acceptance_report_is_dropped():
    fields = {
        "contract_party_b": {"value": "某施工公司", "src": "《验收报告.pdf》施工单位"},
        "contract_party_a": {"value": "某使用单位", "src": "《电梯监督检验报告》使用单位名称"},
    }
    apply_rule_guards(fields, [])
    assert fields["contract_party_b"]["value"] is None
    assert fields["contract_party_a"]["value"] is None


@pytest.mark.parametrize("src", ["《虚构诉讼审批表.pdf》买方名称", "《虚构诉讼流程.pdf》第1页"])
def test_party_a_from_approval_form_is_dropped_and_defendant_falls_back(src):
    # 审批表上的单位也不算合同甲方：清空后被告名称退回审批表「合同买方名称」，不标待核实
    fields = {
        "contract_party_a": {"value": "某某置业有限公司（一期）", "src": src},
        "defendant_name": {"value": "某某置业有限公司（一期）", "src": "《虚构诉讼审批表.pdf》合同买方名称"},
    }
    apply_rule_guards(fields, [])
    assert fields["contract_party_a"]["value"] is None
    node = apply_derived_fields(fields)["defendant_name"]
    assert node["value"] == "某某置业有限公司（一期）" and "待核实" not in node["src"]


def test_party_a_from_contract_is_kept():
    fields = {"contract_party_a": {"value": "某某置业有限公司", "src": "《虚构安装合同.pdf》第5页盖章页甲方"}}
    apply_rule_guards(fields, [])
    assert fields["contract_party_a"]["value"] == "某某置业有限公司"


# ── 第 5 题：写出应付金额；第 9 题：剩余 / 到期合同款 ──────────────────────────
def test_payable_amount_is_paid_plus_unpaid():
    fields = apply_derived_fields(
        _f(total_amount="1,000,000.00", paid_amount="900000", unpaid_amount="100000")
    )
    assert fields["payable_amount"]["value"] == "1000000"
    assert fields["debt_term"]["value"] == "剩余合同款"


@pytest.mark.parametrize(
    ("paid", "unpaid", "term", "review"),
    [
        (900000, 50000, "到期合同款", False),  # 尚有未到期部分
        (900000, 150000, "到期合同款", True),  # 大于总价：可能调过价，交律师
    ],
)
def test_debt_term(paid, unpaid, term, review):
    node = apply_derived_fields(_f(total_amount=1000000, paid_amount=paid, unpaid_amount=unpaid))[
        "debt_term"
    ]
    assert node["value"] == term
    assert ("待核实" in node["src"]) is review


def test_debt_term_in_claim_and_payable_amount_in_facts():
    fields = apply_derived_fields(_f(total_amount=1000000, paid_amount=900000, unpaid_amount=50000))
    text = render_complaint(
        fields,
        template="1、判令被告向原告支付{{debt_term}}¥{{unpaid_amount}}元；支付至100%合同款¥{{payable_amount}}元",
    )
    assert text.startswith("1、判令被告向原告支付到期合同款¥")
    # 支付至 100% 但 已付 + 欠款 ≠ 总价：金额照写，标待核实交律师
    assert "100%合同款¥⚠️ 待核实：950000元" in text


# ── 第 7 题：欠款含质保金时写质保期句（核对表 Q42 / Q43 律师说明：不推算到期日）─────────
def _retention_fields(**extra):
    fields = _f(
        retention_unpaid_amount="164,630.70元",
        acceptance_latest_date="2022年12月26日",
        **extra,
    )
    fields.setdefault("warranty_period", {"value": "24个月", "src": "《安装合同.pdf》第8页第13.1条"})
    fields.setdefault("payable_ratio", {"value": "100%", "src": "律师确认"})
    return fields


def test_warranty_sentence_one_time_return(monkeypatch):
    # 质保金到期后一次性返还：写「根据合同第X条约定，案涉电梯质保期已经届满」，第X条为质保期条款
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields()
    fields["payable_ratio"] = {"value": "100%", "src": "律师确认"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "，根据合同第13.1条约定，案涉电梯质保期已经届满"
    assert "待核实" in node["src"] and "第13.1条" in node["src"]


def test_warranty_not_yet_expired_writes_nothing(monkeypatch):
    # 质保金还没到期、本次只诉到期部分（#138）：不写质保期句
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2024, 6, 1))
    fields = _retention_fields(unpaid_amount="164,630.70元")
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "" and "才届满" in node["src"]


def test_no_retention_in_debt_writes_nothing():
    fields = apply_derived_fields(_retention_fields(**{}) | _f(retention_unpaid_amount="0.00元"))
    assert fields["warranty_expiry_sentence"]["value"] == ""


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        # 条款号只写最细一级（确认单（五）第 13 题，finest_clause_no）
        ("《合同》第9.4款（自获得《电梯检验合格证》并正式移交甲方之日起算）", "第9.4条"),
        ("《买卖合同.pdf》第2条第（6）项", "第2条第（6）项"),
        ("《安装合同.pdf》第六条6.1款（保修期从验收合格满6个月之次日起计算）（OCR识别，请核实）", "第6.1条"),
        ("《安装合同.pdf》合同协议书第13.1条（OCR识别，请核实）", "第13.1条"),
    ],
)
def test_warranty_sentence_clause_location(monkeypatch, src, expected):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields()
    fields["warranty_period"] = {"value": "24个月", "src": src}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == f"，根据合同{expected}约定，案涉电梯质保期已经届满"


# 应写但定不下来（用户决定 2026-12-09）：正文照写这句，届满情形写【待补充】，不断言已届满
_PENDING = "，根据合同第13.1条约定，案涉电梯质保期【待补充】"


@pytest.mark.parametrize(
    ("drop", "src", "expected"),
    [
        ("acceptance_latest_date", None, _PENDING),  # 验收日期缺失
        ("warranty_period", None, "，根据合同【待补充】约定，案涉电梯质保期【待补充】"),  # 质保期没读到
        # 不自验收起算
        (None, "《合同》第7.8条（自交付使用之日起计算）", "，根据合同第7.8条约定，案涉电梯质保期【待补充】"),
    ],
)
def test_warranty_sentence_undeterminable_left_to_lawyer(monkeypatch, drop, src, expected):
    # 推不出质保期是否届满：不能断言「已经届满」，正文写出这句、届满处留【待补充】（宁缺勿造）
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields()
    if drop:
        fields.pop(drop)
    if src:
        fields["warranty_period"] = {"value": "24个月", "src": src}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == expected
    assert "无法判断" in node["src"] and "待核实" in node["src"]


def test_warranty_sentence_location_missing_left_blank(monkeypatch):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields()
    fields["warranty_period"] = {"value": "24个月", "src": "《合同》"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "，根据合同【待补充】约定，案涉电梯质保期已经届满"
    assert "位置未识别" in node["src"]


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2024, 12, 26), "，根据合同第13.1条约定，案涉电梯质保期已经届满"),  # 届满日当天即算届满
        (date(2024, 12, 25), ""),  # 前一天：未届满，不写
    ],
)
def test_warranty_sentence_due_date_boundary(monkeypatch, today, expected):
    # 届满日 = 最晚验收合格日（2022-12-26）+ 质保期 24 个月，不晚于今天才算届满；到期日只写进出处，句中不写
    monkeypatch.setattr(derived_fields, "_today", lambda: today)
    node = apply_derived_fields(_retention_fields())["warranty_expiry_sentence"]
    assert node["value"] == expected
    assert "2024年12月26日" in node["src"] and "2024" not in node["value"]


def test_warranty_sentence_start_with_handover_notes_acceptance_basis(monkeypatch):
    # 起算点除验收外还含移交：仍按最晚验收合格日推算，照写「已经届满」，出处注明按验收日推算
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields()
    fields["warranty_period"] = {"value": "24个月", "src": "《合同》第9.4条（自取得检验合格证并移交甲方之日起算）"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "，根据合同第9.4条约定，案涉电梯质保期已经届满"
    assert "合同起算点还含移交等条件，按验收日推算" in node["src"] and "待核实" in node["src"]


_STAGED = "质量保留金5%分二次支付，免费维修保养期满1年后无质量问题支付3%，2年期满后无质量问题支付2%"
_STAGED_GAP = "质量保留金取合同金额的5%，分二次支付，（1）免费维修保养期满1年后无质量问题支付合同金额的3%，(2）2年免费维修保养期期满后无质量问题支付合同金额的2%。"


def test_stage_period_labels_with_words_between():
    fields = _retention_fields(retention_clause_text=_STAGED_GAP)
    assert derived_fields._stage_period_labels(fields) == ["满一年", "满二年"]


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [
        ("98%", "，根据合同第13.1条约定，案涉电梯质保期已经满一年"),  # 只诉第一期质保金
        ("100%", "，根据合同第13.1条约定，案涉电梯质保期已经届满"),  # 两期都诉
        ("96%", _PENDING),  # 对不上任何一期：写出这句，届满处留【待补充】交律师
        ("95%", ""),  # 不诉质保金：不写
    ],
)
def test_warranty_sentence_staged_return(monkeypatch, ratio, expected):
    assert derived_fields.retention_stages(_retention_fields(retention_ratio="5%", retention_clause_text=_STAGED)) == [3, 2]
    # 分期返还：按本次诉请的支付至比例对应到哪一期（核对表 Q42 律师说明）
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%", retention_clause_text=_STAGED)
    fields["payable_ratio"] = {"value": ratio, "src": "律师确认"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == expected


# ── 第 8 题：补充协议 ─────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "name",
    ["设备补协.pdf", "某项目电梯设备买卖合同补充协议.pdf", "合同修改单.pdf", "变更协议.docx"],
)
def test_supplement_files_identified_before_contract(name):
    assert _identify_type(name) == "补充协议"


def test_litigation_flow_file_is_approval_form():
    assert _identify_type("某某置业有限公司诉讼流程文件.pdf") == "审批表"


def test_supplement_sentence_and_original_price():
    fields = _f(total_amount="3,466,458.00")
    fields["contract_total_in_contract"] = {"value": "3772458", "src": "《设备合同.pdf》第2条"}
    mark_supplement_agreements(fields, [{"filename": "设备补协.pdf", "identified_type": "补充协议"}])
    apply_derived_fields(fields)
    assert fields["contract_total_stated"]["value"] == "3772458"
    assert fields["supplement_sentence"]["value"] == "后双方签订补充协议，确认合同总价变更为¥3466458元。"
    assert "待核实" in fields["supplement_sentence"]["src"]
    text = render_complaint(
        fields, template="合同总价为¥{{contract_total_stated}}元。{{supplement_sentence}}双方对"
    )
    assert "合同总价为¥⚠️ 待核实：3772458元。⚠️ 待核实：后双方签订补充协议" in text


def test_supplement_with_unread_amounts_left_for_lawyer():
    # 有补充协议但合同正文原价没读到：合同总价留【待补充】，不拿审批表合同总额顶替；
    # 审批表合同总额也没读到：补充协议句里的金额留【待补充】，标待核实
    fields = _f(total_amount=None)
    mark_supplement_agreements(fields, [{"filename": "设备补协.pdf", "identified_type": "补充协议"}])
    apply_derived_fields(fields)
    assert fields["contract_total_stated"]["value"] is None
    assert "请律师填写" in fields["contract_total_stated"]["src"]
    sentence = fields["supplement_sentence"]
    assert sentence["value"] == "后双方签订补充协议，确认合同总价变更为¥【待补充】元。"
    assert "待核实" in sentence["src"]


def test_without_supplement_total_is_approval_total_and_no_sentence():
    fields = apply_derived_fields(_f(total_amount="841,534.00"))
    assert fields["contract_total_stated"]["value"] == "841,534.00"
    assert fields["supplement_sentence"]["value"] == ""
    assert render_complaint(fields, template="{{supplement_sentence}}双方对") == "双方对"


# ── 第 13 题：违约条款引用 ────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("loc", "expected"),
    [
        ("第十条第10.2条", "第10.2条"),
        ("第10.1条", "第10.1条"),
        ("第十一条第4款", "第十一条第4款"),  # 没有分级编号，不猜
        ("第7.6条及第7.8条", "第7.6条及第7.8条"),  # 多条不合并
        ("第7.6条、第7.8条", "第7.6条、第7.8条"),
        # 记录现状（与 clause_no.finest_segments 口径不同，待统一）：不核对上下级同号，款 / 项也写成条
        ("第十四条第13.1条", "第13.1条"),
        ("第十条第10.2款", "第10.2条"),
        ("第十条第10.2项", "第10.2条"),
        ("第十条第10.2条第3款", "第10.2条"),
        ("第7.6条和第7.8条", "第7.8条"),
    ],
)
def test_finest_clause_no(loc, expected):
    assert finest_clause_no(loc) == expected


def test_breach_sentence_uses_litigant_terms():
    fields = apply_derived_fields(
        _f(
            breach_interest_clause_location="第十条第10.2条",
            breach_clause_text="甲方未按时支付安装费的，按未付款每天万分之二向乙方支付违约金。",
        )
    )
    assert fields["breach_clause_sentence"]["value"] == (
        "依据合同第10.2条约定，被告未按时支付安装费的，按未付款每天万分之二向原告支付违约金。"
    )


# ── 第 15 题：封面与盖章页签订地不一致交律师 ─────────────────────────────────
_SIGN_DISPUTE = "因本合同发生的纠纷，向合同签订地人民法院起诉。"


def test_sign_place_conflict_left_to_lawyer():
    fields = apply_derived_fields(
        _f(
            dispute_clause_text=_SIGN_DISPUTE,
            contract_sign_place="河北省保定市莲池区某路1号",
            contract_sign_place_cover="江苏省南京市鼓楼区某路2号",
        )
    )
    assert fields["court_district"]["value"] is None
    assert "不一致" in fields["court_district"]["src"]


def test_sign_place_same_or_cover_only_still_inferred():
    fields = apply_derived_fields(
        _f(
            dispute_clause_text=_SIGN_DISPUTE,
            contract_sign_place="河北省保定市莲池区某路1号",
            contract_sign_place_cover="河北省保定市莲池区某路1号（签约处）",
        )
    )
    assert fields["court_district"]["value"] == "保定市莲池区"
    fields = apply_derived_fields(
        _f(dispute_clause_text=_SIGN_DISPUTE, contract_sign_place_cover="河北省保定市莲池区某路1号")
    )
    assert fields["court_district"]["value"] == "保定市莲池区"


def test_retention_return_interest_is_not_payment_breach_clause():
    fields = {
        "breach_clause_text": {
            "value": "甲方无约定或法定理由未按时返还保修款的，乙方有权要求甲方支付逾期付款期间的存款利息。",
            "src": "《合同》附件1第4.3条",
        },
        "breach_interest_rate_text": {"value": "按银行同期存款利率计算的存款利息", "src": "《合同》"},
        "breach_interest_clause_location": {"value": "附件1第4.3条", "src": "《合同》"},
    }
    apply_rule_guards(fields, [])
    assert fields["breach_interest_rate_text"]["value"] is None
    assert apply_derived_fields(fields)["interest_term"]["value"] == "逾期付款利息"


def test_payment_breach_clause_mentioning_retention_is_kept():
    fields = {
        "breach_clause_text": {
            "value": "甲方逾期支付工程款或逾期返还质保金的，每日按万分之五支付违约金。",
            "src": "《合同》第10条",
        }
    }
    apply_rule_guards(fields, [])
    assert fields["breach_clause_text"]["value"]


@pytest.mark.parametrize("word", ["逾期", "延期", "迟延"])
def test_daily_rate_with_various_delay_words_is_periodic(word):
    # 「每延期一日按……万分之二」是按日计付的违约金，不是一次性金额（真实案件复跑时，一件湖南买卖案合同第 10.1 条；PR #53）
    fields = apply_derived_fields(
        _f(
            breach_clause_text=f"甲方没有按期支付合同价款的，每{word}一日按应付而未付款项的万分之二向乙方支付违约金。",
            breach_interest_rate_text="每日万分之二的标准",
            unpaid_amount=123456.7,
        )
    )
    assert fields["interest_rate_basis"]["value"] == "每日万分之二的标准"
    assert not fields.get("penalty_amount") or fields["penalty_amount"]["value"] in (None, "")


# ── #53 复审 ─────────────────────────────────────────────────────────────────
def test_unanchored_party_keeps_review_mark_in_complaint():
    # 合同当事人原文未找到：派生名称仍要带待核实，起诉状里标黄
    fields = _f(contract_type="安装合同", plaintiff_branch_raw="集团/甲分公司")
    fields["contract_party_b"] = {"value": HQ + "乙分公司", "src": "《合同》盖章页（原文未找到，待核实）"}
    fields["defendant_name"] = {"value": "某置业有限公司", "src": "《审批表》"}
    fields["contract_party_a"] = {"value": "虚构买方有限公司", "src": "《合同》盖章页（原文未找到，待核实）"}
    apply_derived_fields(fields)
    assert "原文未找到" in fields["plaintiff_name_final"]["src"]
    assert "原文未找到" in fields["defendant_name"]["src"]
    text = render_complaint(fields, template="原告：{{plaintiff_name_final}}\n被告：{{defendant_name}}")
    assert "原告：⚠️ 待核实：" in text and "被告：⚠️ 待核实：" in text


def test_main_contract_mentioning_supplement_is_still_contract():
    text = "电梯安装合同\n甲方：某公司\n乙方：某电梯公司\n第一条 本合同未尽事宜，双方另行签订补充协议。"
    assert _identify_type("001.pdf", text) == "合同"
    assert _identify_type("002.pdf", "某某项目\n电梯设备买卖合同补充协议\n甲方：某公司") == "补充协议"


@pytest.mark.parametrize(
    "clause",
    [
        "甲方未按时返还安装费质保金的，应按同期银行存款利率支付逾期返还期间的利息。",
        "甲方逾期返还工程保修款的，按银行同期存款利率支付利息。",
    ],
)
def test_retention_return_with_price_prefix_is_dropped(clause):
    fields = {
        "breach_clause_text": {"value": clause, "src": "《合同》"},
        "breach_interest_rate_text": {"value": "同期银行存款利率", "src": "《合同》"},
    }
    apply_rule_guards(fields, [])
    assert fields["breach_interest_rate_text"]["value"] is None


@pytest.mark.parametrize(
    "clause",
    [
        "甲方未按约定支付工程款或未按时返还质保金的，每日按万分之五支付违约金。",
        "甲方未按合同约定支付工程款或未按时返还质保金的，每日按万分之五支付违约金。",
        "甲方未按时支付工程款或未按时返还质保金的，每日按万分之五支付违约金。",
    ],
)
def test_mixed_price_and_retention_clause_is_kept(clause):
    fields = {
        "breach_clause_text": {"value": clause, "src": "《合同》"},
        "breach_interest_rate_text": {"value": "每日万分之五的标准", "src": "《合同》"},
    }
    apply_rule_guards(fields, [])
    assert fields["breach_clause_text"]["value"] == clause
    assert fields["breach_interest_rate_text"]["value"] == "每日万分之五的标准"


@pytest.mark.parametrize(
    ("handover", "expected"),
    [
        ("设备移交甲方后，由甲方委托物业公司负责日常保养", "已全部移交被告"),
        ("本合同电梯无需移交物业，由甲方自行管理", "已全部移交被告"),
        ("电梯不得移交物业，应直接移交甲方。", "已全部移交被告"),
        ("电梯不应移交物业", "已全部移交被告"),
        ("严禁乙方擅自将电梯交付物业", "已全部移交被告"),
        ("验收合格后乙方将电梯交付给甲方指定的物业公司", "已全部移交物业"),
    ],
)
def test_handover_recipient_not_just_mention_of_property(handover, expected):
    fields = apply_derived_fields(
        _f(payment_clause_text="验收合格后支付全部价款", handover_clause_text=handover)
    )
    assert fields["handover_text"]["value"] == expected


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        # 第一期（满一年）已到、末期（满二年）未到，律师只诉第一期：写「已经满一年」（#170 评审）
        (date(2024, 6, 1), "，根据合同第13.1条约定，案涉电梯质保期已经满一年"),
        (date(2023, 6, 1), ""),  # 第一期都还没到：不写，提醒律师核对诉请
    ],
)
def test_warranty_sentence_staged_checks_that_stage(monkeypatch, today, expected):
    monkeypatch.setattr(derived_fields, "_today", lambda: today)
    fields = _retention_fields(retention_ratio="5%", retention_clause_text=_STAGED, unpaid_amount="164,630.70元")
    fields["payable_ratio"] = {"value": "98%", "src": "律师确认"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == expected


def test_warranty_sentence_full_staged_checks_last_stage(monkeypatch):
    # 全诉分期质保金：末期「满3年」晚于质保期 24 个月，按末期核对（#170 复审）
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2024, 7, 1))
    clause = "质保金5%分两次支付：满1年支付3%，满3年支付2%"
    fields = _retention_fields(retention_ratio="5%", retention_clause_text=clause)
    fields["acceptance_latest_date"] = {"value": "2022年1月1日", "src": "《验收报告.pdf》第3页"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "" and "2025年1月1日" in node["src"]


def test_warranty_sentence_one_time_ratio_mismatch(monkeypatch):
    # 一次性返还，支付至 98% 既不是全诉 100% 也不是不诉 95%：留【待补充】（#170 复审）
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%")
    fields["payable_ratio"] = {"value": "98%", "src": "律师确认"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == _PENDING
    assert "对不上" in node["src"] and "待核实" in node["src"]


def test_warranty_sentence_src_traces_all_inputs(monkeypatch):
    # 出处带上质保期条款、分期条款、验收日期各自的文件与位置（#170 复审）
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2024, 6, 1))
    fields = _retention_fields(retention_ratio="5%", unpaid_amount="164,630.70元")
    fields["retention_clause_text"] = {"value": _STAGED, "src": "《安装合同.pdf》第9页第6条f款"}
    fields["acceptance_latest_date"] = {"value": "2022年12月26日", "src": "《验收报告.pdf》第3页"}
    fields["payable_ratio"] = {"value": "98%", "src": "律师确认"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "，根据合同第13.1条约定，案涉电梯质保期已经满一年"
    for src in ("第8页第13.1条", "第9页第6条f款", "《验收报告.pdf》第3页"):
        assert src in node["src"]


# ── 质保期句定不下来时正文写出并留【待补充】（用户决定 2026-12-09，宁缺勿造）────────
_STAGED_NO_PERIOD = "质量保留金5%分二次支付，第一次支付3%，第二次支付2%"


@pytest.mark.parametrize(
    "ratio",
    [
        # 律师在质保金断点留空：比例为 None、出处以「律师」开头，派生不覆盖
        {"value": None, "src": "律师确认：暂不确定，待补充"},
        # 已付 + 欠款对不上付款节点、断点前派生留空
        {"value": None, "src": "已付 + 欠款与付款条款各节点对不上，待核实"},
    ],
)
def test_warranty_sentence_ratio_undecided_writes_pending(monkeypatch, ratio):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%")
    fields["payable_ratio"] = ratio
    node = derived_fields.warranty_expiry_field(fields)
    assert node["value"] == _PENDING
    assert "支付至比例未定" in node["src"] and "待核实" in node["src"]


def test_warranty_sentence_ratio_undecided_first_stage_due_writes_pending(monkeypatch):
    # 比例未定、分期返还：第一期（满一年）已到、质保期（24个月）未到，可能已诉第一期，不能当作未届满不写
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2024, 6, 1))
    fields = _retention_fields(retention_ratio="5%", retention_clause_text=_STAGED)
    fields["payable_ratio"] = {"value": None, "src": "律师确认：暂不确定，待补充"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == _PENDING


def test_warranty_sentence_stage_periods_unreadable_writes_pending(monkeypatch):
    # 分期返还只诉第一期，但条款没写各期期限：写不出「满几年」，留【待补充】
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%", retention_clause_text=_STAGED_NO_PERIOD)
    fields["payable_ratio"] = {"value": "98%", "src": "律师确认"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == _PENDING
    assert "对不上" in node["src"] and "待核实" in node["src"]


def test_warranty_sentence_full_staged_last_period_unreadable_writes_pending(monkeypatch):
    # 全诉分期质保金，末期返还期限读不出：无法判断是否已全部届满，留【待补充】
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%", retention_clause_text=_STAGED_NO_PERIOD)
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == _PENDING
    assert "末期返还期限读不出" in node["src"] and "待核实" in node["src"]


def test_warranty_sentence_stage_period_not_convertible_writes_pending(monkeypatch):
    # 分期期限换算不出月数（防御分支）：留【待补充】
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    monkeypatch.setattr(derived_fields, "_stage_period_labels", lambda f: ["满几年", "满二年"])
    fields = _retention_fields(retention_ratio="5%", retention_clause_text=_STAGED)
    fields["payable_ratio"] = {"value": "98%", "src": "律师确认"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == _PENDING
    assert "无法换算" in node["src"] and "待核实" in node["src"]


@pytest.mark.parametrize(
    ("clause", "today"),
    [
        (None, date(2024, 6, 1)),  # 一次性返还：质保期（2024-12-26）未到
        (_STAGED, date(2023, 6, 1)),  # 分期返还：第一期（满一年，2023-12-26）都还没到
    ],
)
def test_warranty_sentence_ratio_undecided_but_nothing_due_writes_nothing(monkeypatch, clause, today):
    # 比例未定，但核对后质保金最早一期都还没到期：仍按「未届满不写、提醒律师核对诉请」
    monkeypatch.setattr(derived_fields, "_today", lambda: today)
    extra = {"retention_clause_text": clause} if clause else {}
    fields = _retention_fields(retention_ratio="5%", **extra)
    fields["payable_ratio"] = {"value": None, "src": "律师确认：暂不确定，待补充"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    # 比例本身没定 / 对不上，审核页仍标待核实
    assert node["value"] == "" and "核对诉请" in node["src"] and "待核实" in node["src"]


def test_warranty_sentence_one_time_not_claimed_writes_nothing(monkeypatch):
    # 一次性返还，支付至 95% 扣掉了全部 5% 质保金（不诉质保金）：不写
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%")
    fields["payable_ratio"] = {"value": "95%", "src": "律师确认"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "" and "不含质保金" in node["src"]


_FACT_LINE = "案涉电梯{{handover_text}}{{warranty_expiry_sentence}}，被告应按合同约定支付至{{payable_ratio}}合同款"


def test_warranty_sentence_pending_visible_in_complaint(monkeypatch):
    # 律师在质保金断点留空：起诉状正文写出质保期句，律师看得见两处【待补充】
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%")
    fields["payable_ratio"] = {"value": None, "src": "律师确认：暂不确定，待补充"}
    fields["handover_text"] = {"value": "已全部移交被告", "src": "《合同》"}
    text = render_complaint(fields, template=_FACT_LINE)
    # 「⚠️ 待核实：」是审核期标记（放在句首逗号之后，与「已经届满」句相同），导出 Word 时去掉
    assert text == (
        "案涉电梯已全部移交被告，⚠️ 待核实：根据合同第13.1条约定，案涉电梯质保期【待补充】，"
        "被告应按合同约定支付至【待补充】合同款"
    )


@pytest.mark.parametrize(
    ("retention", "ratio", "today"),
    [
        ("0.00元", "100%", date(2026, 1, 1)),  # 欠款不含质保金
        ("164,630.70元", "95%", date(2026, 1, 1)),  # 不诉质保金
        ("164,630.70元", "100%", date(2024, 6, 1)),  # 核对后未届满
    ],
)
def test_warranty_sentence_not_needed_stays_out_of_complaint(monkeypatch, retention, ratio, today):
    monkeypatch.setattr(derived_fields, "_today", lambda: today)
    fields = _retention_fields(retention_ratio="5%")
    fields["retention_unpaid_amount"] = {"value": retention, "src": "《审批表》"}
    fields["payable_ratio"] = {"value": ratio, "src": "律师确认"}
    fields["handover_text"] = {"value": "已全部移交被告", "src": "《合同》"}
    text = render_complaint(fields, template=_FACT_LINE)
    assert text == f"案涉电梯已全部移交被告，被告应按合同约定支付至{ratio}合同款"


# ── 审批表未付质保金读不到：按「定不下来」写出并留【待补充】（用户决定 2026-12-09）──────
# 审批表同时列买卖、安装两栏、本栏没写质保金时，extraction 记 value=None 并注明（#80 评审）
_RETENTION_UNREAD = {"value": None, "src": "《审批表》安装合同栏未列质保金，请律师核实"}
_GUARANTEE_CLAUSE = "同时乙方向甲方开具安装结算金额5%，有效期至质保期满的银行质保保函"


@pytest.mark.parametrize(
    ("retention", "extra"),
    [
        (_RETENTION_UNREAD, {"retention_ratio": "5%"}),  # 本栏未列质保金
        ({"value": "", "src": ""}, {"retention_ratio": "5%"}),  # 没抽到
        ({"value": "见附表", "src": "《审批表》"}, {"retention_ratio": "5%"}),  # 读不出金额
        # 合同质保金比例也没读到：没有可靠的「合同无质保金」依据，仍写出交律师
        (_RETENTION_UNREAD, {}),
        # 分期返还、全诉、两期都已到：也不断言「已经届满」
        (_RETENTION_UNREAD, {"retention_ratio": "5%", "retention_clause_text": _STAGED}),
    ],
)
def test_warranty_sentence_retention_unread_writes_pending(monkeypatch, retention, extra):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(**extra)
    fields["retention_unpaid_amount"] = retention
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == _PENDING
    assert "审批表未付质保金没读到" in node["src"] and "无法判断欠款是否含质保金" in node["src"]
    assert "待核实" in node["src"]


def test_warranty_sentence_retention_key_absent_writes_pending(monkeypatch):
    # 审批表字段整个缺失（不是 0）：同样按读不到处理
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%")
    del fields["retention_unpaid_amount"]
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == _PENDING and "审批表未付质保金没读到" in node["src"]


def test_warranty_sentence_retention_unread_and_ratio_undecided_keeps_both_reasons(monkeypatch):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%")
    fields["retention_unpaid_amount"] = _RETENTION_UNREAD
    fields["payable_ratio"] = {"value": None, "src": "律师确认：暂不确定，待补充"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == _PENDING
    assert "审批表未付质保金没读到" in node["src"] and "支付至比例未定" in node["src"]


@pytest.mark.parametrize(
    ("retention", "extra", "ratio", "hint"),
    [
        # 明确为 0：欠款不含质保金
        ({"value": "0.00元", "src": "《审批表》"}, {"retention_ratio": "5%"}, "100%", "欠款不含质保金"),
        # 读不到，但合同明确没有质保金（retention_ratio 填「无」/ 0%）
        (_RETENTION_UNREAD, {"retention_ratio": "无"}, "100%", "合同无质保金"),
        (_RETENTION_UNREAD, {"retention_ratio": "0%"}, "100%", "合同无质保金"),
        # 读不到，但合同的「质保金」只是乙方另开银行保函，合同款里没扣留
        (
            _RETENTION_UNREAD,
            {"retention_ratio": "5%", "retention_clause_text": _GUARANTEE_CLAUSE},
            "100%",
            "银行质保保函",
        ),
        # 读不到，支付至比例扣掉了全部质保金（不诉质保金）
        (_RETENTION_UNREAD, {"retention_ratio": "5%"}, "95%", "本次诉请不含质保金"),
        (_RETENTION_UNREAD, {"retention_ratio": "5%", "retention_clause_text": _STAGED}, "95%", "本次诉请不含质保金"),
    ],
)
def test_warranty_sentence_retention_unread_but_not_needed_writes_nothing(monkeypatch, retention, extra, ratio, hint):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(**extra)
    fields["retention_unpaid_amount"] = retention
    fields["payable_ratio"] = {"value": ratio, "src": "律师确认"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "" and hint in node["src"]


@pytest.mark.parametrize(
    ("clause", "ratio", "today"),
    [
        (None, {"value": "100%", "src": "律师确认"}, date(2024, 6, 1)),  # 一次性返还，质保期未到
        (_STAGED, {"value": "98%", "src": "律师确认"}, date(2023, 6, 1)),  # 只诉第一期，第一期未到
        # 比例未定，质保金最早一期（满一年）都还没到
        (_STAGED, {"value": None, "src": "律师确认：暂不确定，待补充"}, date(2023, 6, 1)),
    ],
)
def test_warranty_sentence_retention_unread_not_yet_due_writes_nothing(monkeypatch, clause, ratio, today):
    # 读不到未付质保金，但质保金（或本次对应的那期）还没到期：不论欠款含不含质保金都写不了这句，
    # 不写，提醒律师核对诉请（标待核实）
    monkeypatch.setattr(derived_fields, "_today", lambda: today)
    extra = {"retention_clause_text": clause} if clause else {}
    fields = _retention_fields(retention_ratio="5%", **extra)
    fields["retention_unpaid_amount"] = _RETENTION_UNREAD
    fields["payable_ratio"] = ratio
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "" and "核对诉请" in node["src"]
    assert "审批表未付质保金没读到" in node["src"] and "待核实" in node["src"]


def test_warranty_sentence_retention_unread_visible_in_complaint(monkeypatch):
    # 审批表未付质保金读不到：起诉状正文写出质保期句，届满处【待补充】
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%")
    fields["retention_unpaid_amount"] = _RETENTION_UNREAD
    fields["handover_text"] = {"value": "已全部移交被告", "src": "《合同》"}
    text = render_complaint(fields, template=_FACT_LINE)
    assert text == (
        "案涉电梯已全部移交被告，⚠️ 待核实：根据合同第13.1条约定，案涉电梯质保期【待补充】，"
        "被告应按合同约定支付至100%合同款"
    )


# ── PR #199 评审修正 ──────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("extra", "ratio"),
    [
        ({"retention_ratio": "5%"}, "90%"),  # 一次性返还 5%，支付至 90%：低于 95%
        ({"retention_ratio": "5%"}, "60%"),  # 只诉到进度款节点
        ({"retention_ratio": "5%", "retention_clause_text": _STAGED}, "90%"),  # 分期返还
    ],
)
@pytest.mark.parametrize("retention", [{"value": "164,630.70元", "src": "《审批表》"}, _RETENTION_UNREAD])
def test_warranty_sentence_ratio_below_retention_base_writes_nothing(monkeypatch, extra, ratio, retention):
    # 评审 1：支付至比例低于「100% − 质保金比例合计」，本次诉请不含质保金，与恰好相等一样整句不写
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(**extra)
    fields["retention_unpaid_amount"] = retention
    fields["payable_ratio"] = {"value": ratio, "src": "律师确认"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "" and "本次诉请不含质保金" in node["src"]


@pytest.mark.parametrize(
    ("extra", "ratio", "expected"),
    [
        ({"retention_ratio": "5%"}, "95%", ""),  # 恰好扣掉全部质保金：不写（不变）
        ({"retention_ratio": "5%"}, "98%", _PENDING),  # 介于两者之间：对不上，仍交律师
        ({"retention_ratio": "5%", "retention_clause_text": _STAGED}, "96%", _PENDING),
    ],
)
def test_warranty_sentence_ratio_boundaries_unchanged(monkeypatch, extra, ratio, expected):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(**extra)
    fields["payable_ratio"] = {"value": ratio, "src": "律师确认"}
    assert apply_derived_fields(fields)["warranty_expiry_sentence"]["value"] == expected


def test_warranty_sentence_ratio_undecided_keeps_start_point_note(monkeypatch):
    # 评审 2：比例未定、质保期又不自验收合格起算：出处写明起算点的问题
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%")
    fields["warranty_period"] = {"value": "24个月", "src": "《合同》第7.8条（自交付使用之日起计算）"}
    fields["payable_ratio"] = {"value": None, "src": "律师确认：暂不确定，待补充"}
    node = apply_derived_fields(fields)["warranty_expiry_sentence"]
    assert node["value"] == "，根据合同第7.8条约定，案涉电梯质保期【待补充】"
    assert "支付至比例未定" in node["src"] and "质保期不是自验收合格之日起算" in node["src"]


def test_warranty_sentence_expired_marker_after_leading_comma(monkeypatch):
    # 评审 4：待核实标记放在句首逗号之后，不夹在移交句与逗号之间
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%")
    fields["handover_text"] = {"value": "已全部移交被告", "src": "《合同》"}
    text = render_complaint(fields, template=_FACT_LINE)
    assert text == (
        "案涉电梯已全部移交被告，⚠️ 待核实：根据合同第13.1条约定，案涉电梯质保期已经届满，"
        "被告应按合同约定支付至100%合同款"
    )


def test_warranty_sentence_all_pending_marked_per_segment(monkeypatch):
    # 评审 4：条款号与届满处都【待补充】时，每段前都带待核实标记，预览高亮（遇「【」截止）覆盖整句；
    # 去掉标记后正文与值一致（导出 Word 时前端去掉标记）
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 1, 1))
    fields = _retention_fields(retention_ratio="5%")
    fields["warranty_period"] = {"value": "24个月", "src": "《合同》（自交付使用之日起计算）"}
    fields["handover_text"] = {"value": "已全部移交被告", "src": "《合同》"}
    text = render_complaint(fields, template=_FACT_LINE)
    sentence = "，⚠️ 待核实：根据合同【待补充】⚠️ 待核实：约定，案涉电梯质保期【待补充】"
    assert text == f"案涉电梯已全部移交被告{sentence}，被告应按合同约定支付至100%合同款"
    assert sentence.replace("⚠️ 待核实：", "") == "，根据合同【待补充】约定，案涉电梯质保期【待补充】"
