# 确认单（八）（九）落实后的评审补丁（#183 评审）：八-1 诉讼仲裁都列未选按诉讼、九-4 LPR 兜底时上限照写与出处页码、
# 八-4 违约金 / 利息按带费率那句的叫法。全部虚构数据。
import pytest

from app.services.derived_fields import LPR_INTEREST_BASIS, apply_derived_fields

UNPICKED = (
    "17.2 凡与合同履行有关而引起的一切争议，买卖双方应首先通过友好协商解决，如经协商后仍不能达成协议时，"
    "任何一方可以按以下方式____解决：(1)向工程所在地法院提起诉讼；(2)向工程所在地仲裁委员会提请仲裁。"
    "在争议审理期间，合同其他部分仍应继续履行。"
)


def _dispute(clause):
    return apply_derived_fields({
        "dispute_clause_text": {"value": clause, "src": "《虚构合同.pdf》第17条"},
        "project_site": {"value": "上海市杨浦区虚构路1号", "src": "《虚构合同.pdf》第1条"},
    })


def test_unpicked_litigation_and_arbitration_defaults_to_litigation():
    # 确认单（八）第 1 题：既有诉讼又有仲裁、合同未选择时，先按诉讼，提示办案律师核对
    f = _dispute(UNPICKED)
    assert f["document_kind"]["value"] == "民事起诉状"
    assert f["court_district"]["value"] == "上海市杨浦区"
    assert "确认单（八）第 1 题" in f["document_kind"]["src"]
    assert "仲裁委员会" not in str(f.get("addressee", {}).get("value") or "")


def test_unpicked_with_only_arbitration_options_still_arbitration():
    # 列的选项里没有诉讼：不套诉讼
    clause = "任何一方可以按以下方式____解决：(1)提交虚构仲裁委员会仲裁；(2)提交另一虚构仲裁委员会仲裁。"
    assert _dispute(clause)["document_kind"]["value"] == "仲裁申请书"


def _breach(clause, **extra):
    fields = {
        "breach_clause_text": {"value": clause, "src": "《虚构合同.pdf》第10条", "page": 7},
        "breach_interest_rate_text": {"value": None, "src": "未抽到"},
    }
    fields.update(extra)
    return apply_derived_fields(fields)


def test_lpr_fallback_keeps_contract_cap_and_page():
    # 九-4：写了计付标准但费率没识别 → 先按 LPR；合同约定的上限仍照写（八-3），出处带页码
    f = _breach("甲方逾期付款的，每日按未付款的万分之五支付违约金，最高不超过合同总价的10%。")
    basis = f["interest_rate_basis"]
    assert basis["value"] == LPR_INTEREST_BASIS and "待核实" in basis["src"]
    assert basis.get("page") == 7 and basis["src"].startswith("《虚构合同.pdf》")
    cap = f["penalty_cap"]
    assert cap["value"] == "，最高不超过合同总价的10%" and "待核实" in cap["src"]


def test_plain_lpr_still_has_no_cap():
    # 合同没写具体标准、按常规话术写 LPR 的：没有上限可写
    f = _breach("甲方逾期付款的，应支付逾期付款利息，利率由双方另行协商。")
    assert f["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert not f["penalty_cap"]["value"]


def test_interest_term_follows_the_rate_sentence():
    # 八-4：按日计的那部分合同叫「利息」，后面另有一次性违约金 → 写逾期付款利息
    f = _breach("甲方逾期付款的，按每日万分之三支付逾期付款利息；逾期超过90日的，另应支付合同总价10%的违约金。",
                breach_interest_rate_text={"value": "每日万分之三", "src": "《虚构合同.pdf》第10条"})
    assert f["interest_term"]["value"] == "逾期付款利息"
    f = _breach("甲方逾期付款的，应按每日万分之三支付违约金。",
                breach_interest_rate_text={"value": "每日万分之三", "src": "《虚构合同.pdf》第10条"})
    assert f["interest_term"]["value"] == "违约金"


# ── 八-1：「没选」只认明确的空格写法；写了选择的（定位得到或定位不到）都不改判（#183 第二轮评审）──
_OPTIONS = "(1)向工程所在地法院提起诉讼；(2)向工程所在地仲裁委员会提请仲裁。"


@pytest.mark.parametrize(
    "clause",
    [
        f"任何一方可以按以下方式解决：{_OPTIONS}双方选择第(2)种方式。",  # 列表后另写选择
        f"任何一方可以按以下方式解决：{_OPTIONS}本合同选定第(2)项。",
        "任何一方可以按以下方式解决：(1)□向工程所在地法院提起诉讼；(2)☑向工程所在地仲裁委员会提请仲裁。",  # 勾选框
        f"任何一方可以按以下方式②解决：{_OPTIONS}",  # 圈数字
        f"任何一方可以按以下方式【2】解决：{_OPTIONS}",  # 方括号
    ],
)
def test_picked_arbitration_is_not_defaulted_to_litigation(clause):
    f = _dispute(clause)
    assert f["document_kind"]["value"] == "仲裁申请书"
    assert "确认单（八）第 1 题" not in f["document_kind"]["src"]


def test_pick_written_but_not_located_keeps_original_rule_with_reminder():
    # 写了选择、却定位不到选中项（编号超出选项）：按原规则（条款出现仲裁 → 仲裁），提示律师核对，不改判诉讼
    f = _dispute(f"任何一方可以按以下方式解决：{_OPTIONS}双方选择第(5)种方式。")
    assert f["document_kind"]["value"] == "仲裁申请书"
    assert "未能定位" in f["document_kind"]["src"] and "待核实" in f["document_kind"]["src"]


@pytest.mark.parametrize(
    "lead",
    ["按以下方式____解决", "按以下方式（ ）解决", "按以下方式解决", "按下列方式之一解决"],
)
def test_explicitly_unpicked_forms_default_to_litigation(lead):
    f = _dispute(f"任何一方可以{lead}：{_OPTIONS}")
    assert f["document_kind"]["value"] == "民事起诉状"
    assert "确认单（八）第 1 题" in f["document_kind"]["src"]


# ── 八-4：同一句里用逗号连接时，按费率所在分句的叫法（#183 第二轮评审）──
@pytest.mark.parametrize(
    ("clause", "term"),
    [
        ("甲方逾期付款的，按每日万分之三支付逾期付款利息，逾期超过90日的，另应支付合同总价10%的违约金。", "逾期付款利息"),
        ("甲方逾期付款的，每逾期一日，应按未付款的万分之五支付违约金。", "违约金"),
        ("甲方逾期付款的，按每日万分之五计算，作为逾期付款利息。", "逾期付款利息"),
        ("甲方逾期付款的，违约金按每日万分之五计算；另按LPR支付逾期付款利息。", "违约金"),
    ],
)
def test_interest_term_follows_the_rate_sub_clause(clause, term):
    rate = {"value": "每日万分之三" if "万分之三" in clause else "每日万分之五", "src": "《虚构合同.pdf》第10条"}
    assert _breach(clause, breach_interest_rate_text=rate)["interest_term"]["value"] == term
