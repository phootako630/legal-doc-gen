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
    ["按以下方式____解决", "按以下方式（ ）解决", "按下列方式之一解决", "按以下第（  ）种方式解决", "按以下第(  )种方式解决"],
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


# ── 第三轮评审：选项编号写法、选择痕迹只在选项附近找、没有选择痕迹的不说「写了选择」──
_LIT, _ARB = "向工程所在地法院提起诉讼", "向工程所在地仲裁委员会提请仲裁"


@pytest.mark.parametrize(
    "items",
    [f"①{_LIT}；②{_ARB}。", f"1、{_LIT}；2、{_ARB}。", f"1.{_LIT}；2.{_ARB}。", f"一、{_LIT}；二、{_ARB}。"],
)
def test_unpicked_with_other_item_numbering_defaults_to_litigation(items):
    f = _dispute(f"任何一方可以按以下方式____解决：{items}")
    assert f["document_kind"]["value"] == "民事起诉状"
    assert "确认单（八）第 1 题" in f["document_kind"]["src"]


def test_picked_litigation_with_dun_numbering():
    f = _dispute(f"任何一方可以按以下方式1解决：1、{_LIT}；2、向上海仲裁委员会提请仲裁。")
    assert f["document_kind"]["value"] == "民事起诉状"
    assert "确认单（八）第 1 题" not in f["document_kind"]["src"]


@pytest.mark.parametrize(
    "clause",
    [
        f"任何一方可以按以下方式____解决：(1){_LIT}；(2){_ARB}。在争议审理期间，合同其他部分仍应继续履行。",  # 套话
    ],
)
def test_no_pick_trace_is_unpicked_not_unlocated(clause):
    f = _dispute(clause)
    assert f["document_kind"]["value"] == "民事起诉状"
    assert "确认单（八）第 1 题" in f["document_kind"]["src"]
    assert "未能定位" not in f["document_kind"]["src"]


def test_crossed_box_is_not_located_but_reminded():
    # ☒ 有的合同表示选中、有的表示划掉：不据此定位，按原规则判断并提示核对
    f = _dispute(f"任何一方可以按以下方式解决：(1)☒{_LIT}；(2)□{_ARB}。")
    assert f["document_kind"]["value"] == "仲裁申请书"
    assert "未能定位" in f["document_kind"]["src"]


@pytest.mark.parametrize(
    "clause",
    [
        "协商不成的，任何一方可向工程所在地法院起诉，也可向工程所在地仲裁委员会申请仲裁。",  # 不分项列出
        f"任何一方可以按以下方式____解决：(1)向甲方所在地法院起诉；(2)向乙方所在地法院起诉；(3){_ARB}。",  # 两项诉讼
        f"任何一方可以按以下方式Ⅱ解决：(1){_LIT}；(2){_ARB}。",  # 认不出的编号
    ],
)
def test_undetermined_litigation_and_arbitration_reminded(clause):
    # 八-1 字面范围内、系统判不清是否已选 / 选哪项：按原规则（仲裁），如实提示核对
    f = _dispute(clause)
    assert f["document_kind"]["value"] == "仲裁申请书"
    src = f["document_kind"]["src"]
    assert "无法判断" in src and "待核实" in src and "未能定位" not in src


def test_arbitration_body_not_cut_with_also_prefix():
    f = _dispute("协商不成的，任何一方可向工程所在地法院起诉，也可向工程所在地仲裁委员会申请仲裁。")
    assert not str(f["addressee"]["value"] or "").startswith("也可")


# ── 第三轮评审：八-4 按抽出的费率定位分句；同一分句两种叫法看主宾语，判断不了标待核实 ──
@pytest.mark.parametrize(
    ("clause", "rate", "term"),
    [
        ("甲方逾期付款的，应支付违约金，违约金按每日万分之三的利息计算。", "每日万分之三", "违约金"),
        ("按每月1%支付逾期付款利息；并每日按未付款的万分之五支付违约金。", "每日万分之五", "违约金"),
        ("按每月1%支付逾期付款利息；并每日按未付款的万分之五支付违约金。", "每月1%", "逾期付款利息"),
    ],
)
def test_interest_term_located_by_extracted_rate(clause, rate, term):
    f = _breach(clause, breach_interest_rate_text={"value": rate, "src": "《虚构合同.pdf》第10条"})
    assert f["interest_term"]["value"] == term
    assert "核对叫法" not in f["interest_term"]["src"]


@pytest.mark.parametrize(
    "clause",
    [
        "按每日万分之三支付逾期付款利息；并按每日万分之五支付违约金。",  # 费率没抽出、两句都按日计
        "甲方逾期付款的，违约金及利息按每日万分之三计算。",  # 同一分句两种叫法都作主语
    ],
)
def test_interest_term_ambiguous_marked_for_review(clause):
    f = _breach(clause)
    assert "核对叫法" in f["interest_term"]["src"] and "待核实" in f["interest_term"]["src"]


def test_additional_penalty_not_claimed_is_reported_not_called_absent():
    # X 案：叫法按利息写，但合同另约定了一次性违约金——出处如实说明、标待核实，不写「未约定」
    f = _breach("甲方未按约定付款的，每逾期一日按应付未付款项的万分之三向乙方支付逾期付款利息，"
                "逾期超过90日的，甲方另应按合同总价的5%向乙方支付违约金。")
    for key in ("interest_term", "breach_clause_sentence"):
        src = f[key]["src"]
        assert "未约定" not in src and "另约定了违约金" in src and "待核实" in src, key



# ── 第四轮评审：只有看到空格（或「之一」）才先按诉讼；列表后有「选 / 同意」的句子、没有空格、编号认不出的，
# 一律按原规则判断并提示「无法判断是否已选」——已选仲裁不能被改判为诉讼 ──
@pytest.mark.parametrize(
    "clause",
    [
        f"双方同意按以下方式：(1){_LIT}；(2){_ARB}。双方选第二种方式。",
        f"发生争议按以下方式：(1){_LIT}；(2){_ARB}。双方同意选择仲裁方式解决。",
        f"任何一方可以按以下方式解决：(1){_LIT}；(2){_ARB}。本条选择（2）。",
        f"任何一方可以按以下方式解决：(1){_LIT}；(2){_ARB}。（双方选择：2）",
        f"双方同意按以下方式：(1){_LIT}；(2){_ARB}。",  # 只有冒号、没有空格
        f"任何一方可以按以下方式解决：(1){_LIT}；(2){_ARB}。",
        f"任何一方可以按以下方式A解决：(A){_LIT}；(B){_ARB}。",  # 字母编号
        f"任何一方可以按以下方式____解决：Ⅰ.{_LIT}；Ⅱ.{_ARB}。",  # 罗马数字编号
    ],
)
def test_without_blank_never_defaults_to_litigation(clause):
    f = _dispute(clause)
    assert f["document_kind"]["value"] == "仲裁申请书"
    assert "无法判断" in f["document_kind"]["src"] and "待核实" in f["document_kind"]["src"]


@pytest.mark.parametrize(
    ("option", "body"),
    [
        ("提交被申请人所在地仲裁委员会仲裁", "被申请人所在地仲裁委员会"),
        ("向申请人住所地仲裁委员会申请仲裁", "申请人住所地仲裁委员会"),
    ],
)
def test_arbitration_body_keeps_applicant_words(option, body):
    f = _dispute(f"任何一方可以按以下方式(2)解决：(1){_LIT}；(2){option}。")
    assert f["addressee"]["value"] == body


@pytest.mark.parametrize(
    "clause",
    [
        # 乙方承担的违约金：原告不能主张，不提示
        "甲方逾期付款的，每日按未付款的万分之三支付逾期付款利息。乙方逾期交货的，每日按货款的万分之五向甲方支付违约金。",
        # 否定写法
        "甲方逾期付款的，每日按未付款的万分之三支付逾期付款利息，乙方不再另行主张违约金。",
        # 同位写法：计付费率那一句自己说是违约金
        "甲方逾期付款的，按每日万分之三计付逾期付款利息作为违约金。",
        "甲方逾期付款的，按每日万分之三支付利息（即违约金）。",
    ],
)
def test_extra_penalty_note_not_misreported(clause):
    f = _breach(clause)
    for key in ("interest_term", "breach_clause_sentence"):
        assert "另约定了违约金" not in f[key]["src"], key



# ── 第五轮评审：反向收口——看到空格（含纯空格），且列表之后没有任何可能是选择的文字，才先按诉讼 ──
_ARB_OPTS = f"(1){_LIT}；(2){_ARB}。"


@pytest.mark.parametrize(
    "clause",
    [
        f"任何一方可以按以下方式____解决：{_ARB_OPTS}本合同争议提交工程所在地仲裁委员会仲裁。",
        f"任何一方可以按以下方式____解决：{_ARB_OPTS}本合同适用第(2)种。",
        f"任何一方可以按以下方式____解决：{_ARB_OPTS}双方确定按第(2)种。",
        f"任何一方可以按以下方式____解决：{_ARB_OPTS}本条款执行第2种。",
        f"任何一方可以按以下方式____解决：{_ARB_OPTS}双方约定以第二项为准。",
        f"任何一方可以按以下方式____解决：{_ARB_OPTS}双方约定采用仲裁。",
        "按下列方式之一解决：(1)提交上海仲裁委员会仲裁；(2)向工程所在地人民法院起诉。本合同争议适用第(1)种。",
        f"任何一方可以按以下方式____解决：{_ARB_OPTS}诉讼期间继续履行。双方选择第(1)种。",
        f"任何一方可以按以下方式____解决：{_ARB_OPTS}仲裁费用按本合同约定第8条承担。",
        f"任何一方可以按以下方式____解决：{_ARB_OPTS}本合同按(2)办理。",
        f"任何一方可以按以下方式____解决：{_ARB_OPTS}双方一致以②处理。",
    ],
)
def test_any_possible_choice_after_list_is_undetermined(clause):
    f = _dispute(clause)
    assert f["document_kind"]["value"] == "仲裁申请书"
    assert "无法判断" in f["document_kind"]["src"]


def test_space_only_blank_defaults_to_litigation():
    # PDF 里画线的空格抽出来只剩一串空格：也算「那一格空着」
    f = _dispute(f"任何一方可以按以下方式    解决：{_ARB_OPTS}")
    assert f["document_kind"]["value"] == "民事起诉状"
    assert "确认单（八）第 1 题" in f["document_kind"]["src"]


def test_undetermined_note_mentions_rule_when_unpicked():
    src = _dispute(f"双方同意按以下方式：{_ARB_OPTS}")["document_kind"]["src"]
    assert "若合同确未选择" in src and "先按诉讼" in src


def test_arbitration_body_keeps_applicant_side():
    f = _dispute(f"任何一方可以按以下方式(2)解决：(1){_LIT}；(2)由申请方所在地仲裁委员会仲裁。")
    assert f["addressee"]["value"] == "申请方所在地仲裁委员会"


_LATE = "甲方逾期付款的，每日按未付款的万分之三支付逾期付款利息"


@pytest.mark.parametrize(
    "clause",
    [
        f"{_LATE}，逾期超过30日，乙方有权要求甲方支付合同总价5%的违约金。",
        f"{_LATE}；逾期超过30日的，甲方另应支付合同总价5%的违约金。",  # 另一句
        f"{_LATE}，乙方还可要求甲方另行支付违约金5000元。",
        f"{_LATE}，并支付卖方违约金5000元。",
    ],
)
def test_buyer_paid_extra_penalty_reported(clause):
    f = _breach(clause)
    for key in ("interest_term", "breach_clause_sentence"):
        src = f[key]["src"]
        assert "未约定" not in src and "违约金" in src and "待核实" in src, key


@pytest.mark.parametrize(
    "clause",
    [
        f"{_LATE}，乙方逾期交货的，每日按货款的千分之一支付违约金。",
        f"{_LATE}，承包人逾期完工的，承包人支付违约金。",
        f"{_LATE}，出卖人逾期交货的，应支付违约金。",
    ],
)
def test_seller_paid_penalty_in_same_sentence_not_reported(clause):
    f = _breach(clause)
    for key in ("interest_term", "breach_clause_sentence"):
        assert "另约定了违约金" not in f[key]["src"] and "另有违约金" not in f[key]["src"], key



# ── 第六轮评审：最后一项之后只允许「……继续履行」这类套话（白名单），选择接在最后一项同一句里、或用词表外的说法，
# 都不先按诉讼 ──
@pytest.mark.parametrize(
    "tail",
    [
        "(1)向工程所在地法院提起诉讼；(2)向工程所在地仲裁委员会提请仲裁；双方选择后者。",
        "(1)向工程所在地法院提起诉讼；(2)向工程所在地仲裁委员会提请仲裁，双方选第二种。",
        "(1)向工程所在地仲裁委员会提请仲裁；(2)向工程所在地法院提起诉讼。双方确认按前一种。",
        f"{_ARB_OPTS}双方约定方式乙。",
        f"{_ARB_OPTS}双方确认按后者。",
        f"{_ARB_OPTS}本合同项下争议按第2款。",
        f"{_ARB_OPTS}方式：2",
        f"{_ARB_OPTS}本合同约定第8条另有说明的除外。",
    ],
)
def test_only_whitelisted_boilerplate_after_list_defaults(tail):
    f = _dispute(f"任何一方可以按以下方式____解决：{tail}")
    assert f["document_kind"]["value"] == "仲裁申请书"
    assert "无法判断" in f["document_kind"]["src"]


@pytest.mark.parametrize(
    "clause",
    [
        f"任何一方可以按以下方式　解决：{_ARB_OPTS}",  # 单个全角空格是排版，不算留空
        f"任何一方可以按以下方式解决：{_ARB_OPTS}在第  种情形下另行协商。",  # 引导语以外的空格不算
    ],
)
def test_space_blank_only_near_lead_and_at_least_two(clause):
    f = _dispute(clause)
    assert f["document_kind"]["value"] == "仲裁申请书"


@pytest.mark.parametrize(
    "clause",
    [
        f"{_LATE}；逾期超过30日的，甲方应赔偿乙方违约金5000元。",
        f"{_LATE}，并赔偿乙方损失及违约金。",
        f"{_LATE}；逾期超过30日的，甲方应给付乙方违约金5000元。",
        f"{_LATE}；逾期超过30日的，由甲方承担合同总价5%的违约金。",
    ],
)
def test_penalty_pay_verbs_recognized(clause):
    src = _breach(clause)["interest_term"]["src"]
    assert "另约定了违约金" in src and "未约定" not in src


@pytest.mark.parametrize(
    "clause",
    [
        f"{_LATE}，乙方有权另行收取违约金5000元。",
        f"{_LATE}，乙方可要求其支付违约金。",
        f"{_LATE}，乙方可另行主张合同总价5%的违约金。",
    ],
)
def test_right_holder_is_not_payer(clause):
    f = _breach(clause)
    for key in ("interest_term", "breach_clause_sentence"):
        src = f[key]["src"]
        assert "未约定" not in src and "违约金" in src and "待核实" in src, key


@pytest.mark.parametrize(
    "clause",
    [
        f"{_LATE}，乙方逾期交货的，甲方可从货款中扣除违约金。",  # 乙方违约的情形
        f"{_LATE}，乙方逾期交货的，每日按货款的千分之一支付违约金。",
        f"{_LATE}，乙方不再另行主张违约金。",
        "甲方逾期付款的，按每日万分之三计付逾期付款利息作为违约金。",
    ],
)
def test_never_says_not_agreed_when_clause_mentions_penalty(clause):
    f = _breach(clause)
    for key in ("interest_term", "breach_clause_sentence"):
        src = f[key]["src"]
        assert "未约定" not in src and "另约定了违约金" not in src, key
