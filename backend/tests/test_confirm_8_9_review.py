# 确认单（八）（九）落实后的评审补丁（#183 评审）：九-4 LPR 兜底时上限照写与出处页码、八-4 违约金 / 利息按带费率
# 那句的叫法、八-1 选中项里的仲裁机构。八-1 争议条款写法 → 情况的测试已并入 test_dispute_choice.py（#184）。
# 全部虚构数据。
import re

import pytest

from app.services.complaint_renderer import fill_status, render_complaint
from app.services.derived_fields import LPR_INTEREST_BASIS, apply_derived_fields


def _dispute(clause):
    return apply_derived_fields({
        "dispute_clause_text": {"value": clause, "src": "《虚构合同.pdf》第17条"},
        "project_site": {"value": "上海市杨浦区虚构路1号", "src": "《虚构合同.pdf》第1条"},
    })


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
    assert "计付标准先按一年期 LPR 写" in cap["src"] and "请按条款原文核对" in cap["src"]


def test_per_day_penalty_without_rate_number_falls_back_to_lpr_with_cap():
    # 九-4：按日计违约金但没写费率数字，同样算写了计付标准 → 先按 LPR、标待核实；上限照写（八-3）
    f = _breach("甲方逾期付款的，按日支付违约金，最高不超过合同总价的10%。")
    basis = f["interest_rate_basis"]
    assert basis["value"] == LPR_INTEREST_BASIS and "待核实" in basis["src"] and basis.get("page") == 7
    assert f["penalty_cap"]["value"] == "，最高不超过合同总价的10%" and "待核实" in f["penalty_cap"]["src"]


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


# ── 第三轮评审起：八-1 仲裁机构截取（不带「也可」、保留申请人 / 被申请人 / 申请方字样）──
_LIT, _ARB = "向工程所在地法院提起诉讼", "向工程所在地仲裁委员会提请仲裁"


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


# ── 乙方违约那句的叫法不算（#443）：乙方与甲方的费率数字相同、叫法不同，或费率没抽出时，仍按甲方逾期付款那句定叫法 ──
_BUYER = "甲方逾期付款的，每日按欠款的万分之三支付"
_SELLER = "乙方逾期交货的，每日按合同总价的万分之三支付"


def _term_of(clause, rate="每日按欠款的万分之三"):
    f = _breach(clause, breach_interest_rate_text={"value": rate, "src": "《虚构合同.pdf》第10条" if rate else "未抽到"})
    return f["interest_term"]["value"], f


@pytest.mark.parametrize("rate", ["每日按欠款的万分之三", None])
@pytest.mark.parametrize(
    ("clause", "term"),
    [
        (f"{_SELLER}违约金；{_BUYER}利息。", "逾期付款利息"),
        (f"{_BUYER}利息；{_SELLER}违约金。", "逾期付款利息"),
        (f"10.1 {_SELLER}违约金。10.2 {_BUYER}逾期付款利息。", "逾期付款利息"),
        (f"{_SELLER}违约金，{_BUYER}利息。", "逾期付款利息"),  # 同一句里逗号连着写
        (f"{_BUYER}利息，{_SELLER}违约金。", "逾期付款利息"),
        (f"乙方逾期交货的，违约金按每日合同总价的万分之三计算；{_BUYER}利息。", "逾期付款利息"),  # 乙方那句没写支付
        (f"乙方逾期交货的，违约金按每日合同总价的万分之三计算，{_BUYER}利息。", "逾期付款利息"),
        (f"乙方每逾期一日按合同总价的万分之三支付违约金；{_BUYER}利息。", "逾期付款利息"),
        (f"{_BUYER}利息，因乙方原因延误工期的，每日按合同总价的万分之三支付违约金。", "逾期付款利息"),
        (f"乙方逾期交货的，甲方可每日按合同总价的万分之三扣除违约金；{_BUYER}利息。", "逾期付款利息"),
        (f"{_SELLER}违约金；拖欠乙方货款的，每日按欠款的万分之三支付利息。", "逾期付款利息"),  # 乙方是收款方
        (f"{_SELLER}违约金；应付乙方款项逾期的，每日按欠款的万分之三支付利息。", "逾期付款利息"),
        (f"{_SELLER}违约金；逾期付款，经乙方催告后未按期付清的，每日按欠款的万分之三支付利息。", "逾期付款利息"),
        (f"{_SELLER}违约金；甲方违约导致乙方延误工期的，每日按欠款的万分之三支付利息。", "逾期付款利息"),
        # 乙方是权利人，这一句说的仍是甲方逾期付款
        (f"{_SELLER}违约金；乙方有权按逾期天数每日按欠款的万分之三收取利息。", "逾期付款利息"),
        (f"{_SELLER}违约金；甲方逾期付款的，乙方有权按每日万分之三收取利息。", "逾期付款利息"),
        (f"{_SELLER}违约金；甲方违约的，每日按欠款的万分之三支付利息。", "逾期付款利息"),  # 没写明逾期付款
        # 任何一方、没写主体的，不当成乙方的
        (f"{_SELLER}违约金；任何一方逾期付款的，每日按欠款的万分之三支付利息。", "逾期付款利息"),
        (f"{_SELLER}违约金；逾期付款的，每日按欠款的万分之三支付利息。", "逾期付款利息"),
    ],
)
def test_interest_term_ignores_seller_breach_sentence(clause, term, rate):
    value, f = _term_of(clause, rate)
    assert value == term and "核对叫法" not in f["interest_term"]["src"]
    assert f["breach_clause_sentence"]["value"] == ""
    text = render_complaint(f)  # 诉请与事实理由都不出现乙方那句
    assert "支付逾期付款利息（" in text and "违约金" not in text and "逾期交货" not in text


@pytest.mark.parametrize("rate", ["每日按欠款的万分之三", None])
@pytest.mark.parametrize("clause", [f"{_SELLER}利息；{_BUYER}违约金。", f"{_BUYER}违约金，{_SELLER}利息。"])
def test_buyer_penalty_not_ambiguous_beside_seller_interest(clause, rate):
    # 乙方写利息、甲方写违约金：写违约金，不再说「判断不了」；引用仍是整条原文
    value, f = _term_of(clause, rate)
    assert value == "违约金" and "核对叫法" not in f["interest_term"]["src"]
    quoted = clause.rstrip("。").replace("甲方", "被告").replace("乙方", "原告")
    assert quoted in f["breach_clause_sentence"]["value"]


# 守护用例（除另注明的，改动前也通过）：甲方那句提到乙方（催告、收款、权利、工期顺延）、没写主体、两方叫法相同的，叫法不变
_RATE = "每日按欠款的万分之三"
_EXTRA = "逾期超过90日的，甲方另应支付违约金5000元。"


@pytest.mark.parametrize(
    ("clause", "rate", "term"),
    [
        ("甲方未按约定付款，经乙方催告后仍不履行的，每日支付违约金1000元。", "每日1000元", "违约金"),
        ("甲方逾期付款，经乙方书面催告后10日内仍未履行的，应支付违约金50000元。", "50000元", "违约金"),
        ("甲方逾期付款，经乙方书面催告后10日内仍未履行的，应按合同总价的5%支付违约金。", None, "违约金"),
        (f"甲方未按约定付款，经乙方催告后仍不履行的，{_RATE}支付违约金。", None, "违约金"),
        (f"甲方未按约定付款，经乙方催告后仍不履行的，{_RATE}支付违约金。", "每日0.03%", "违约金"),
        ("甲方不按时付款，逾期超过7日的，乙方按日加收万分之五的违约金。", None, "违约金"),
        ("甲方应于验收后30日内付款。逾期的，乙方每日按欠款的万分之三加收违约金。", _RATE, "违约金"),
        (f"甲方逾期付款导致乙方延误工期的，{_RATE}支付利息；{_EXTRA}", _RATE, "逾期付款利息"),
        (f"甲方违约，乙方延期交货不承担责任，甲方{_RATE}支付利息；{_EXTRA}", _RATE, "逾期付款利息"),
        # 乙方是权利人，不是乙方逾期
        (f"甲方应于验收后30日内付款。乙方有权按逾期天数每日万分之三收取利息；{_EXTRA}", "每日万分之三", "逾期付款利息"),
        ("甲方应于验收后30日内付款。乙方可自逾期之日起每日万分之三收取违约金；逾期利息另计。", None, "违约金"),
        (f"甲方应于验收后30日内付款。乙方按逾期天数每日万分之三收取利息；{_EXTRA}", "每日万分之三", "逾期付款利息"),
        ("甲方应于验收后30日内付款。乙方每逾期一日加收违约金1000元；逾期利息另计。", "每逾期一日1000元", "违约金"),
        (f"经乙方催告后仍不付款的，{_RATE}支付利息；{_EXTRA}", _RATE, "逾期付款利息"),
        (f"经乙方催告后仍未付款的，{_RATE}支付利息；{_EXTRA}", None, "逾期付款利息"),
        (f"乙方有权{_RATE}收取违约金。", _RATE, "违约金"),
        (f"{_RATE}支付违约金。", _RATE, "违约金"),
        ("任何一方逾期履行的，每日按逾期金额的万分之三支付违约金。", _RATE, "违约金"),
        (f"{_SELLER}违约金；{_BUYER}违约金。", _RATE, "违约金"),
        (f"{_SELLER}利息；{_BUYER}利息。", _RATE, "逾期付款利息"),
        (f"乙方逾期交货的，每日按合同总价的万分之五支付违约金；{_BUYER}利息。", _RATE, "逾期付款利息"),
        (f"{_SELLER}违约金；甲方逾期付款的，按同样标准执行。", None, "违约金"),  # 甲方那句没写叫法，照旧看整条
        (f"{_SELLER}违约金。", _RATE, "逾期付款利息"),  # 整条只写了乙方的违约责任，不拿它定叫法（#569；费率按欠款计，不是乙方的）
    ],
)
def test_interest_term_kept_when_no_seller_conflict(clause, rate, term):
    assert _term_of(clause, rate)[0] == term


def test_extra_buyer_penalty_still_reported_beside_seller_penalty():
    # 叫法改按甲方那句写利息后，甲方另约定的违约金照样提示；乙方承担的不提示
    _, f = _term_of(f"{_SELLER}违约金；{_BUYER}利息；逾期超过90日的，甲方另应按合同总价的5%支付违约金。")
    for key in ("interest_term", "breach_clause_sentence"):
        src = f[key]["src"]
        assert "合同另约定了违约金（「甲方另应按合同总价的5%支付违约金」）" in src and "待核实" in src, key
    _, f = _term_of(f"{_SELLER}违约金；{_BUYER}利息。")
    for key in ("interest_term", "breach_clause_sentence"):
        assert "另约定了违约金" not in f[key]["src"] and "另有违约金" not in f[key]["src"], key


def test_additional_penalty_not_claimed_is_reported_not_called_absent():
    # X 案：叫法按利息写，但合同另约定了一次性违约金——出处如实说明、标待核实，不写「未约定」
    f = _breach("甲方未按约定付款的，每逾期一日按应付未付款项的万分之三向乙方支付逾期付款利息，"
                "逾期超过90日的，甲方另应按合同总价的5%向乙方支付违约金。")
    for key in ("interest_term", "breach_clause_sentence"):
        src = f[key]["src"]
        assert "未约定" not in src and "另约定了违约金" in src and "待核实" in src, key


# ── 第四轮评审：仲裁机构保留「申请人 / 被申请人」字样 ──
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


# ── 第五轮评审：仲裁机构保留「申请方」；另约定违约金按谁支付判断 ──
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


# ── 第六轮评审：违约金付款方的动词、权利人不是付款方、条款写着违约金时不写「未约定」──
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


# ── 费率没识别时的 LPR 兜底、叫法定位与违约金支付方 ──
# 九-4：条款写了具体计付标准（分数、百分比，或按日 / 周 / 月 / 年计的违约金）但费率没抽出 → 先按 LPR 写、标待核实，出处带页码
@pytest.mark.parametrize(
    ("clause", "term", "reason"),
    [
        ("甲方逾期付款的，按每日万分之三支付利息。", "逾期付款利息", "具体计付标准"),
        ("甲方逾期付款的，按欠款的5%支付利息。", "逾期付款利息", "具体计付标准"),
        ("甲方逾期付款的，按年利率6%支付违约金。", "违约金", "按日 / 周 / 月 / 年计违约金"),
        # 按周计的违约金、费率没抽出：同样先按 LPR 写，出处写明按周计（#282）
        ("甲方逾期付款的，每延误一周按延误部分合同金额的万分之二支付违约金。", "违约金", "按日 / 周 / 月 / 年计违约金"),
    ],
)
def test_unrecognized_standard_falls_back_to_lpr_for_review(clause, term, reason):
    f = _breach(clause)
    basis = f["interest_rate_basis"]
    assert f["interest_term"]["value"] == term
    assert basis["value"] == LPR_INTEREST_BASIS and reason in basis["src"]
    assert "待核实" in basis["src"] and "确认单（九）第 4 题" in basis["src"] and basis.get("page") == 7


def _interest(clause, rate):
    """甲方逾期付款条款写的是「利息」，抽出的费率为 rate。"""
    return _breach(f"甲方逾期付款的，{clause}。", breach_interest_rate_text={"value": rate, "src": "《虚构合同.pdf》第10条"})


# 九-4：约定的是利息，抽出的费率漏了计算周期或系统认不出（「欠款的万分之五」看不出按日还是按年）→ 同违约金，先按 LPR 写、标待核实
@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        # 条款写着周期，抽出的费率漏了
        ("每逾期一日按欠款的万分之五支付利息", "欠款的万分之五"),
        ("每延误一周按欠款的1%支付利息", "欠款的1%"),
        ("每月按欠款的1%支付利息", "欠款的1%的标准"),
        ("年利率为6%支付利息", "6%"),
        # 周期认不出，抽全了也一样
        ("每迟付一日按欠款的1%支付利息", "每迟付一日按欠款的1%"),
        ("每迟付一日按欠款的1%支付利息", "欠款的1%"),
        ("逾期超过30日按欠款的5%支付利息", "逾期超过30日按欠款的5%"),  # 触发期限不是计算周期
        ("逾期30日5%支付利息", "逾期30日5%"),
        ("逾期三十日5%支付利息", "逾期三十日5%"),
        ("逾期满1个月利息5%", "逾期满1个月利息5%"),
        ("自逾期之日利息按5%计", "自逾期之日利息按5%"),
        # 只有限额写着「每日」，费率本身仍看不出周期
        ("每逾期一日按欠款的万分之五支付利息，每日不低于100元", "欠款的万分之五，每日不低于100元"),
        # 条款完全没写周期
        ("按欠款的5%支付利息", "欠款的5%"),
        # 提到银行的利率，但万分之几是费率本身、不是在参照利率上调整
        ("按中国人民银行规定的逾期罚息利率万分之二点一支付利息", "中国人民银行规定的逾期罚息利率万分之二点一"),
        ("利率按欠款的万分之五", "利率按欠款的万分之五"),
    ],
)
def test_interest_rate_without_known_period_falls_back_to_lpr(clause, rate):
    f = _interest(clause, rate)
    basis = f["interest_rate_basis"]
    assert f["interest_term"]["value"] == "逾期付款利息"
    assert basis["value"] == LPR_INTEREST_BASIS and basis.get("page") == 7
    assert "计算周期" in basis["src"] and f"「{rate}」" in basis["src"]
    assert "确认单（九）第 4 题" in basis["src"] and "待核实：请按条款原文核对" in basis["src"]
    assert f["penalty_cap"]["value"] == ""


@pytest.mark.parametrize("rate", ["欠款的万分之五", "欠款的万分之五，最高不超过合同总价的5%"])
def test_interest_rate_without_known_period_keeps_cap(rate):
    # 八-3：先按 LPR 写时，约定的上限照写
    cap = _interest("每逾期一日按欠款的万分之五支付利息，最高不超过合同总价的5%", rate)["penalty_cap"]
    assert cap["value"] == "，最高不超过合同总价的5%" and "待核实" in cap["src"]


# 八-3：费率整句换成 LPR 时，它自带的限额照抄：不丢「每日」，没写「最高」的也不丢
@pytest.mark.parametrize(
    ("limit", "cap"),
    [
        ("，每日最高不超过1000元", "每日最高不超过1000元"),
        ("，每日最高不超过10,000元", "每日最高不超过10,000元"),
        ("，每日不超过1000元", "每日不超过1000元"),
        ("，最高不超过人民币5万元", "最高不超过人民币5万元"),
        ("，累计不超过合同总价的5%", "累计不超过合同总价的5%"),
        ("，以合同总价的5%为限", "以合同总价的5%为限"),
        ("，最高不超过年利率24%", "最高不超过年利率24%"),
        ("，每日不超过1000元，累计不超过合同总价的5%", "每日不超过1000元，累计不超过合同总价的5%"),
        ("，累计不超过合同总价（含税）的5%的标准", "累计不超过合同总价（含税）的5%"),
        ("，累计不超过合同总价的5%的利息", "累计不超过合同总价的5%"),
        # 费率抽到了句末：「支付……」「计算的……」不带进上限
        ("，累计不超过合同总价的5%的标准支付利息", "累计不超过合同总价的5%"),
        ("，累计不超过合同总价的5%计算的利息", "累计不超过合同总价的5%"),
        # 写在括号里的，不带出括号
        ("（最高不超过合同总价的5%）", "最高不超过合同总价的5%"),
        ("（累计不超过合同总价的5%）", "累计不超过合同总价的5%"),
        ("（累计不超过合同总价（含税）的5%）", "累计不超过合同总价（含税）的5%"),
        ("，累计不超过合同总价（含税）的5%，最高不超过5万元", "累计不超过合同总价（含税）的5%，最高不超过5万元"),
        ("【累计不超过合同总价的5%】", "累计不超过合同总价的5%"),
        # PDF 断行、空格
        ("，累计不超过合同总\n价的 5%", "累计不超过合同总价的5%"),
        # 另有下限：只取上限
        ("，每日不低于100元，每日最高不超过1000元", "每日最高不超过1000元"),
    ],
)
def test_limit_in_rate_copied_when_lpr_used(limit, cap):
    rate = f"欠款的万分之五{limit}"
    f = _interest(f"每逾期一日按{rate}支付利息", rate)
    assert f["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert f["penalty_cap"]["value"] == f"，{cap}"
    assert "计付标准先按一年期 LPR 写" in f["penalty_cap"]["src"] and "待核实" in f["penalty_cap"]["src"]


def test_limit_in_rate_copied_for_penalty_too():
    # 违约金认不出周期、先按 LPR 写的同样处理
    rate = "每迟付一日按欠款的1%，累计不超过合同总价的5%"
    f = _breach(f"甲方逾期付款的，{rate}支付违约金。", breach_interest_rate_text={"value": rate, "src": "《虚构合同.pdf》"})
    assert (f["interest_term"]["value"], f["interest_rate_basis"]["value"]) == ("违约金", LPR_INTEREST_BASIS)
    assert f["penalty_cap"]["value"] == "，累计不超过合同总价的5%"


# 费率里有限额、但不是整个分句干干净净就是限额：不猜，留给律师；也不能说成没有约定上限
@pytest.mark.parametrize(
    "rate",
    [
        # 与计付标准连写，没有逗号
        "欠款的万分之五但累计不超过合同总价的5%",
        "欠款的1%最高不超过合同总价的5%",
        "欠款的十分之一最高不超过合同总价的5%",
        "欠款的五厘最高不超过合同总价的5%",
        "同期银行存款利率最高不超过合同总价的5%",
        "每迟付一日按最高不超过合同总价的5%",
        # 没写数字比率 / 金额，或写法不认得
        "欠款的万分之五，以合同总价的5%封顶",
        "欠款的万分之五，累计不超过合同总价的十分之一",
        "欠款的万分之五，累计不超过欠款本金",
        # 一句两个数
        "欠款的万分之五，累计不超过合同总价的5%且不超过5万元",
        # 按欠款金额分档的门槛
        "欠款不超过10万元的，按万分之三，超过10万元的，按万分之五",
        "欠款不超过100万元的部分万分之五，超过100万元的部分万分之三",
        "欠款不超过十万元的部分万分之五，超过十万元的部分万分之三",
    ],
)
def test_unclear_limit_in_rate_left_to_lawyer(rate):
    f = _breach(
        # 前半句乙方的上限不能拿来用
        "乙方逾期交货的，每日按货款的万分之三向甲方支付违约金，最高不超过合同总价的3%。"
        f"甲方逾期付款的，每迟付一日按{rate}支付违约金。",
        breach_interest_rate_text={"value": rate, "src": "《虚构合同.pdf》"},
    )
    assert f["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    # 律师填的内容替换整段上限：提示要写明填整句，不能只填「合同总价的5%」
    assert f["penalty_cap"]["value"] is None and "请律师填写整句" in f["penalty_cap"]["src"]


@pytest.mark.parametrize(
    "rate",
    [
        "逾期不超过30日的按欠款的万分之三，超过30日的按欠款的万分之五",
        "欠款的万分之五，逾期不超过30日万分之三",
        "欠款的万分之五，逾期不超过一年的按万分之三",
        "逾期不超过30（三十）日的，按万分之三，超过的，按万分之五",
        "逾期不超过1年的万分之三，超过1年的万分之五",
        "逾期不超过15个工作日的万分之三，超过的万分之五",
        "逾期不超过 30 日的，按万分之三，超过 30 日的，按万分之五",  # PDF 抽出的空格
    ],
)
def test_deadline_in_rate_is_not_cap(rate):
    # 「不超过30日」是分档的期限，不是限额
    f = _interest(f"{rate}支付利息", rate)
    assert f["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS and f["penalty_cap"]["value"] == ""
    assert "未约定上限" not in f["penalty_cap"]["src"]  # 只是没识别到，不断言合同没有约定


@pytest.mark.parametrize("limit", ["，最高不超过欠款的3%", "（最高不超过欠款的3%）"])
def test_cap_taken_from_rate_not_from_seller_clause(limit):
    # 条款前半句是乙方的上限：取甲方费率自带的
    f = _breach(
        "乙方逾期交货的，每日按货款的万分之三向甲方支付违约金，最高不超过合同总价的5%。"
        f"甲方逾期付款的，每逾期一日按欠款的万分之五{limit}支付利息。",
        breach_interest_rate_text={"value": f"欠款的万分之五{limit}", "src": "《虚构合同.pdf》第10条"},
    )
    assert f["interest_term"]["value"] == "逾期付款利息"
    assert f["penalty_cap"]["value"] == "，最高不超过欠款的3%"


@pytest.mark.parametrize("term", ["利息", "违约金", "滞纳金"])
def test_lpr_fallback_cites_rate_source_without_clause_text(term):
    # 没有条款原文：出处用费率字段的文件与页码；措辞不替合同定叫法
    rate = f"每迟付一日按欠款的1%支付{term}"
    basis = apply_derived_fields(
        {"breach_interest_rate_text": {"value": rate, "src": "《虚构合同.pdf》第10条", "page": 7}}
    )["interest_rate_basis"]
    assert basis["value"] == LPR_INTEREST_BASIS
    assert basis["src"].startswith("《虚构合同.pdf》") and basis["page"] == 7
    assert "逾期付款利息" not in basis["src"]


@pytest.mark.parametrize(
    "rate",
    [
        "每日按欠款的万分之五",
        "每逾期一日，按欠款的万分之五",
        "每日，按欠款的万分之五",
        "日万分之五的利率",
        "日息万分之五",
        "月息1%",
        "月利率1%",
        "年利率6%的标准",
        "年息6%",
        "按日0.05%",
        "0.05%/天",
        "欠款的万分之五逐日",
        "每日按欠款的万分之五，最高不超过合同总价的5%",
        # 计算周期紧挨着比率的简写
        "年化6%",
        "按照年化利率6%",
        "年6%",
        "日0.05%",
        "日利万分之五",
        "年利息6%",
        "月费率1%",
        "季度利率1.5%",
        "每年度6%",
        # 周期认得出、比率写法认不出：照抄不会丢周期
        "月息2分",
        "每日按欠款的1/1000",
        # 固定金额、没写数字的利率不是比率，不看计算周期
        "每日100元",
        "每日100元，最高不超过合同总价的5%",
        "5000元",
        # 限额里的百分数不是费率
        "100元/日，最高不超过合同总价的5%",
        "5000元，最高不超过合同总价的5%",
        "同期银行存款利率",
        # 百分数是在参照利率上调整，不是漏了周期的费率
        "同期活期存款利率上浮30%",
        "银行同期存款利率的150%",
        "同期银行利率的130%",
        "中国人民银行规定的逾期罚息标准上浮30%",
        # 没写「贷款」的基准利率、存款基准利率不是贷款利率
        "中国人民银行同期基准利率",
        "中国人民银行同期基准利率上浮30%",
        "银行同期存款基准利率加3个百分点",
    ],
)
def test_interest_rate_with_known_period_or_no_ratio_kept(rate):
    basis = _interest(f"{rate}支付利息", rate)["interest_rate_basis"]
    assert basis["value"] == rate and "采用合同约定" in basis["src"]


def test_lawyer_edited_interest_rate_kept():
    # 律师在审核页改过的违约利率照用，没写周期也不改按 LPR
    f = _breach(
        "甲方逾期付款的，每逾期一日按欠款的万分之五支付利息。",
        breach_interest_rate_text={"value": "欠款的万分之四", "src": "律师人工确认修改"},
    )
    assert f["interest_rate_basis"]["value"] == "欠款的万分之四"


@pytest.mark.parametrize("arbitration", [False, True])
@pytest.mark.parametrize(
    ("rate", "cap"),
    [
        ("欠款的万分之五", "最高不超过合同总价的5%"),
        ("欠款的万分之五，每日最高不超过1000元", "每日最高不超过1000元"),
        ("欠款的万分之五（累计不超过合同总价的5%）", "累计不超过合同总价的5%"),
    ],
)
def test_interest_rate_without_period_rendered(rate, cap, arbitration):
    # 端到端：诉请 / 仲裁请求与事实理由两句都写 LPR + 上限，看不到漏了周期的费率
    fields = {
        "breach_clause_text": {
            "value": f"甲方逾期付款的，每逾期一日按欠款的万分之五支付利息，{cap}。",
            "src": "《虚构合同.pdf》第10条",
        },
        "breach_interest_rate_text": {"value": rate, "src": "《虚构合同.pdf》第10条"},
        "unpaid_amount": {"value": 100000, "src": "《虚构审批表.pdf》"},
    }
    if arbitration:
        fields["dispute_clause_text"] = {"value": "提交南京仲裁委员会仲裁", "src": "《虚构合同.pdf》第17条"}
    text = render_complaint(fields).replace("⚠️ 待核实：", "")
    payer, payee = ("被申请人", "申请人") if arbitration else ("被告", "原告")
    assert text.startswith("仲 裁 申 请 书") is arbitration
    span = (
        f"{payee}支付逾期付款利息（以¥100000元为基数，自起诉之日起，按照{LPR_INTEREST_BASIS}"
        f"计至实际付清之日止，{cap}）"
    )
    if arbitration:
        span = span.replace("自起诉之日", "自申请仲裁之日")
    assert f"{payer}向{span}" in text and f"{payer}应向{span}" in text
    assert "万分之五" not in text


def _penalty_calc_spans(cap_node=None, clause="甲方逾期付款的，每迟付一日按欠款的1%且累计不超过合同总价的5%支付利息。", arbitration=False):
    """起诉状 / 仲裁申请书里请求、事实与理由两句「计至实际付清之日止」到右括号之间的内容；cap_node 为律师改过的上限。"""
    fields = {
        "breach_clause_text": {"value": clause, "src": "《虚构合同.pdf》第10条"},
        "breach_interest_rate_text": {
            "value": clause.removeprefix("甲方逾期付款的，").removesuffix("支付利息。"),
            "src": "《虚构合同.pdf》第10条",
        },
        "unpaid_amount": {"value": 100000, "src": "《虚构审批表.pdf》"},
    }
    if arbitration:
        fields["dispute_clause_text"] = {"value": "提交南京仲裁委员会仲裁", "src": "《虚构合同.pdf》第17条"}
    if cap_node:
        fields["penalty_cap"] = cap_node
    text = render_complaint(fields)
    assert text.startswith("仲 裁 申 请 书") is arbitration
    return re.findall(r"计至实际付清之日止(.*?)）[；。]", text), "penalty_cap" in fill_status(fields)[1]


@pytest.mark.parametrize("arbitration", [False, True])
def test_unclear_cap_rendered_as_missing(arbitration):
    # 八-3：约定了上限、系统取不干净 → 两句都留【待补充】，也计入缺失，不能悄悄少了上限
    assert _penalty_calc_spans(arbitration=arbitration) == (["，上限为【待补充】"] * 2, True)


@pytest.mark.parametrize("arbitration", [False, True])
def test_no_cap_not_rendered_as_missing(arbitration):
    clause = "甲方逾期付款的，每迟付一日按欠款的1%支付利息。"
    assert _penalty_calc_spans(clause=clause, arbitration=arbitration) == (["", ""], False)


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        ("", ""),  # 律师清空：不写上限
        ("，累计不超过合同总价的5%", "，累计不超过合同总价的5%"),
        ("累计不超过合同总价的5%", "，累计不超过合同总价的5%"),  # 没写开头的逗号也接得上
    ],
)
def test_lawyer_filled_or_cleared_cap(value, shown):
    assert _penalty_calc_spans({"value": value, "src": "律师人工确认修改"}) == ([shown] * 2, False)


def test_lawyer_basis_with_limit_needs_no_cap():
    # 律师把限额写进了计付标准（字段上仍留着「费率没认出」的标记）：不再另写上限、不留【待补充】
    f = _breach(
        "甲方逾期付款的，每迟付一日按欠款的1%且累计不超过合同总价的5%支付利息。",
        breach_interest_rate_text={"value": "每迟付一日按欠款的1%且累计不超过合同总价的5%", "src": "《虚构合同.pdf》第10条"},
    )
    assert f["penalty_cap"]["value"] is None
    f["interest_rate_basis"].update(value="每日按欠款的1%，累计不超过合同总价的5%", src="律师人工确认修改")
    assert apply_derived_fields(f)["penalty_cap"]["value"] == ""
    f["interest_rate_basis"].update(value="每日按欠款的1%")  # 没写限额的仍提醒
    assert apply_derived_fields(f)["penalty_cap"]["value"] is None


def test_lawyer_basis_with_day_tiers_keeps_contract_cap():
    # 律师把计付标准改成按天数分档：「不超过30日」是期限不是限额，合同约定的上限照写
    f = _breach(
        "甲方逾期付款的，每迟付一日按欠款的1%支付违约金，最高不超过合同总价的5%。",
        breach_interest_rate_text={"value": "欠款的1%", "src": "《虚构合同.pdf》第10条"},
    )
    assert f["penalty_cap"]["value"] == "，最高不超过合同总价的5%"
    f["interest_rate_basis"].update(
        value="逾期不超过30日的按每日万分之三，超过30日的按每日万分之五", src="律师人工确认修改"
    )
    assert apply_derived_fields(f)["penalty_cap"]["value"] == "，最高不超过合同总价的5%"


# 八-4：费率没抽出时定位费率分句——先取既有费率又有计算周期的分句；没有再取所在句有计算周期的费率分句
@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，按每日万分之三支付逾期付款利息；逾期超过90日的，另应支付合同总价10%的违约金。",
        # 周期「每逾期一日」单独成分句：取同句里的费率分句，不因后一句另有违约金就按整条写违约金
        "甲方逾期付款的，每逾期一日，应按未付款的万分之五支付逾期付款利息；逾期超过90日的，另应支付合同总价10%的违约金。",
    ],
)
def test_interest_term_rate_part_found_without_extracted_rate(clause):
    f = _breach(clause)
    assert f["interest_term"]["value"] == "逾期付款利息"
    assert "核对叫法" not in f["interest_term"]["src"]


# 另约定违约金谁支付：「给 / 予 / 对」后面的一方是收款方，不是支付方（「向」见 test_additional_penalty_not_claimed_is_reported_not_called_absent）
@pytest.mark.parametrize("mark", ["给", "予", "对"])
def test_payee_after_marker_is_not_payer(mark):
    src = _breach(f"{_LATE}；逾期超过30日的，甲方另应{mark}乙方支付违约金5000元。")["interest_term"]["src"]
    assert "另约定了违约金" in src and "待核实" in src
