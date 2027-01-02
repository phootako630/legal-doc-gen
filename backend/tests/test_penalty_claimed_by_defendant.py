# 违约条款写明由甲方（被告）要求或扣除违约金时，按只写了乙方（原告）的违约责任处理（#593）：合同全部读完的写逾期付款利息 +
# 一年期 LPR、标待核实，有页没读到的留【待补充】；甲方其实是付钱一方、或认不准的保持现状。条款为虚构。
import time

import pytest

from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import (
    LPR_INTEREST_BASIS,
    _only_plaintiff_penalty,
    _states_defendant_penalty,
    apply_derived_fields,
    is_lump_sum_penalty,
    plaintiff_rate_extracted,
)
from app.services.page_reads import page_failure_note

_SRC = "《虚构安装合同.pdf》第2页"
_NOTE = "抽到的违约条款只写了乙方的违约责任，没有采用，请律师核对合同有没有甲方逾期付款的约定，待核实"
_UNREAD = page_failure_note("虚构安装合同.pdf", [3])
# issue 表格里的四种写法
_ISSUE_CLAUSES = [
    "乙方逾期交货的，甲方应扣除违约金。",
    "乙方未按甲方要求交货的，甲方有权要求支付违约金10000元。",
    "支付乙方预付款10000元后仍未交货的，甲方有权要求支付违约金。",
    "拖欠乙方工人工资达到10000元的，甲方有权要求支付违约金。",
]
_BEFORE = "乙方逾期交货的，甲方应扣除违约金，"
_LOSS = _BEFORE + "造成甲方损失的，还应赔偿损失，"
_CAP = "最高不超过合同总价的5%。"
_AMOUNT_KEYS = ("penalty_amount", "penalty_daily_text", "penalty_start_date", "penalty_until_date")


def _derived(clause: str, rate: str | None = None, rate_src: str = "") -> dict:
    return apply_derived_fields(
        {
            "contract_kind": {"value": "安装", "src": "《虚构审批表.pdf》"},
            "total_amount": {"value": 100000, "src": "《虚构审批表.pdf》"},
            "paid_amount": {"value": 50000, "src": "《虚构审批表.pdf》"},
            "unpaid_amount": {"value": 50000, "src": "《虚构审批表.pdf》"},
            "breach_clause_text": {"value": clause, "src": _SRC, "page": 2},
            "breach_interest_clause_location": {"value": "第4.2条", "src": _SRC},
            "breach_interest_rate_text": {"value": rate, "src": rate_src or (_SRC if rate else "")},
        }
    )


def _claim_and_facts(fields: dict) -> tuple[str, str]:
    """诉请第 2 项、事实理由里说被告违约的那一段。"""
    lines = render_complaint(fields).splitlines()
    claim = next(ln for ln in lines if ln.startswith("2、"))
    return claim, next(ln for ln in lines if "已构成违约" in ln)


@pytest.mark.parametrize("clause", [*_ISSUE_CLAUSES, _ISSUE_CLAUSES[1].replace("10000", "10,000")])
@pytest.mark.parametrize("rate", [None, "违约金10000元"])
def test_all_pages_read(clause, rate):
    fields = _derived(clause, rate)
    assert fields["interest_term"]["value"] == "逾期付款利息"
    assert fields["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert fields["breach_clause_sentence"]["value"] == ""
    for key in ("interest_term", "interest_rate_basis", "breach_clause_sentence"):
        assert fields[key]["src"].startswith(_SRC) and _NOTE in fields[key]["src"], key
        assert "约定为违约金" not in fields[key]["src"], key
    assert not is_lump_sum_penalty(fields)
    assert not any((fields.get(k) or {}).get("value") for k in _AMOUNT_KEYS)
    for text in _claim_and_facts(fields):
        assert "⚠️ 待核实：逾期付款利息（以¥50000元为基数" in text and LPR_INTEREST_BASIS in text
        assert "违约金" not in text and "依据合同" not in text and "10000元" not in text
    assert fields["breach_clause_text"]["value"] == clause  # 抽到的原文照旧给律师看


@pytest.mark.parametrize("clause", [*_ISSUE_CLAUSES, _ISSUE_CLAUSES[1].replace("10000", "10,000")])
def test_page_not_read(clause):
    fields = _derived(clause, rate_src=_UNREAD)
    for key in ("interest_term", "interest_rate_basis"):
        assert fields[key]["value"] is None
        assert "第3页因识别失败没有读到" in fields[key]["src"] and "不能认定合同未约定" in fields[key]["src"]
    assert fields["breach_clause_sentence"]["value"] == "" and "没有读到" in fields["breach_clause_sentence"]["src"]
    assert not any((fields.get(k) or {}).get("value") for k in _AMOUNT_KEYS)
    lines = render_complaint(fields).splitlines()
    facts = next(ln for ln in lines if "已构成违约" in ln)
    assert "被告应向原告支付【待补充】" in facts and "第3页因识别失败没有读到" in facts
    claims = "\n".join(ln for ln in lines if "判令被告" in ln)
    for text in (claims, facts):
        assert "违约金" not in text and "依据合同" not in text and LPR_INTEREST_BASIS not in text and "10000元" not in text


@pytest.mark.parametrize(
    "clause",
    [
        # 换别的违约条件、别的要求 / 扣除写法，都一样认
        "甲方支付预付款10000元后仍未交货的，甲方有权要求支付违约金。",
        "甲方书面通知后仍未整改的，甲方可向乙方收取违约金。",
        "经甲方催告后仍未整改的，甲方有权从应付工程款中扣除违约金5000元。",
        "工程延期的，甲方有权从未付工程款中扣除违约金。",
        "甲方组织验收发现设备不合格的，甲方有权要求支付违约金。",
        "乙方交付的设备不符合甲方标准的，甲方有权要求乙方支付合同总价5%的违约金。",
        "工程延期的，每逾期一日，甲方有权按合同总价的万分之三收取违约金。",
        "拖欠乙方分包单位工程款的，甲方有权要求支付违约金10000元。",
        "乙方未按甲方要求交货的，甲方有权要求乙方支付逾期交货违约金10000元。",
        "工程延期的，甲方有权解除合同，并要求乙方支付违约金。",
        "第八条 违约责任：质量不合格的，甲方有权主张违约金。",
        "乙方未按甲方要求\n交货的，甲方有权要求支付\n违约金10000元。",
        "买方要求整改而卖方拒不整改的，买方有权要求卖方支付违约金10000元。",
        "工程延期的，甲方有权要求乙方支付违约金并赔偿损失。",
        "乙方未按甲方要求交货的，则甲方有权要求支付违约金10000元。",
        "乙方逾期交货的，由甲方扣除违约金10000元。",
        "乙方未按甲方要求交货的，甲方有权请求支付违约金10000元。",
        "乙方未按甲方要求交货的，甲方有权拒收货物，并要求乙方支付违约金10000元。",
        "乙方逾期交货的，违约金10000元由甲方从货款中扣除。",
        # 全角千分位、括号里的逗号不是分句
        "乙方未按甲方要求交货的，甲方有权要求支付违约金10，000元。",
        "工程延期的，每逾期一周（不足一周的，按一周计），甲方有权要求支付违约金1000元。",
        # 写明违约金的比例、是乙方应付的，或按约定扣
        "工程延期的，甲方有权扣除乙方应支付的违约金。",
        "工程延期的，甲方有权按合同约定扣除违约金。",
        "工程延期的，甲方有权暂停付款并要求乙方支付违约金，并有权解除合同。",
        "乙方逾期交货的，甲方有权扣除合同价款5%的违约金。",
        # 后面接着写这笔违约金多少、上限、赔甲方的损失，或另一句也是乙方的
        "工程延期的，甲方有权要求支付违约金，违约金按合同总价的5%计算。",
        "工程延期的，甲方有权要求支付违约金，最高不超过合同总价的5%。",
        "工程延期的，甲方有权要求支付违约金10000元，造成甲方损失的，还应赔偿全部损失。",
        _BEFORE + "给甲方造成损失的，乙方应赔偿全部损失。",
        "工程延期的，甲方有权要求乙方按合同总价的5%向甲方支付违约金，违约金总额以合同总价的5%为限。",
        _BEFORE + "违约金从货款中扣除。",
        _BEFORE + "违约金按合同价款的5%计算，" + _CAP,
        "乙方未按甲方要求交货的，甲方有权要求支付违约金10000元，造成甲方损失的，乙方应承担相应的赔偿责任。",
        "乙方未按甲方要求交货的，甲方有权收取合同价款每日万分之三的违约金。",
        "乙方应按甲方要求交货，否则甲方有权要求支付违约金10000元。",
    ],
)
def test_whoever_claims_the_penalty_decides(clause):
    assert _only_plaintiff_penalty(clause) and not _states_defendant_penalty(clause)


@pytest.mark.parametrize("clause", ["拖欠乙方货款的，甲方应支付违约金。", "甲方逾期付款的，乙方有权要求甲方支付违约金。"])
def test_defendant_penalty_is_still_quoted(clause):
    for rate_src in ("", _UNREAD):
        fields = _derived(clause, rate_src=rate_src)
        assert not any(_NOTE in str(n.get("src")) for n in fields.values())
    fields = _derived(clause)
    assert fields["interest_term"]["value"] == "违约金"
    assert fields["breach_clause_sentence"]["value"].startswith("依据合同第4.2条约定，")
    assert "违约金" in _claim_and_facts(fields)[0]


def test_clear_defendant_penalty_survives_an_unread_page():
    fields = _derived("甲方逾期付款的，乙方有权要求甲方支付违约金。", rate_src=_UNREAD)
    assert fields["interest_term"]["value"] == "违约金" and fields["breach_clause_sentence"]["value"]


@pytest.mark.parametrize(
    "clause",
    [
        # 赔偿损失后面接着写的计付标准
        _LOSS + "迟付货款每日按万分之五支付违约金，" + _CAP,
        _LOSS + "每日按应付货款的万分之五支付违约金，" + _CAP,
        # 接着写的违约金按货款、应付款算
        _BEFORE + "违约金按迟付货款的日万分之五计算，" + _CAP,
        _BEFORE + "违约金按应付货款的日万分之五计算，" + _CAP,
        "乙方逾期交货的，甲方应扣除违约金，违约金从货款中扣除并按迟付货款的日万分之五计算，" + _CAP,
        "乙方未按甲方要求交货的，甲方有权要求按每日万分之五支付违约金，最高不超过合同总价的5%，迟付货款亦按此标准执行。",
        "乙方未按甲方要求交货的，甲方有权要求按每日万分之五支付违约金，最高不超过合同总价的5%。迟付货款亦按此标准执行。",
        "迟付货款的，甲方有权要求按每日万分之五支付违约金，" + _CAP,
        # 要求违约金的是乙方
        "甲方有权暂停付款而乙方有权停工并要求按每日万分之五支付违约金，" + _CAP,
        "甲方有权暂停付款而承包单位有权停工并要求按每日万分之五支付违约金，" + _CAP,
        "乙方可向违约的甲方按每日万分之五收取违约金，" + _CAP,
        "乙方可向逾期的甲方收取合同总价每日万分之五的违约金，" + _CAP,
        "由乙方向违约的甲方按每日万分之五计收违约金，" + _CAP,
        "承包人可向逾期履行义务的发包人按合同总价每日万分之五计收违约金，" + _CAP,
        "乙方可从违约的甲方按每日万分之五收取违约金，" + _CAP,
        "乙方可在催告后甲方按每日万分之五计收违约金，" + _CAP,
        _BEFORE[:-1] + "。乙方可向违约的甲方按每日万分之五收取违约金，" + _CAP,
        "乙方书面通知的，甲方应要求按每日万分之五支付违约金，" + _CAP,
        "乙方书面通知的，甲方应当请求按每日万分之五支付违约金，" + _CAP,
        # 扣的是货款，不是违约金
        "甲方扣留货款每日违约金为万分之五，" + _CAP,
        "甲方扣留乙方结算余额的违约金按日万分之五计算，" + _CAP,
        "甲方扣留货款的违约金按日万分之五计算，" + _CAP,
        "付款期限届满的，甲方扣留货款的违约金按日万分之五计算，" + _CAP,
    ],
)
def test_defendant_rate_and_cap_are_not_lost(clause):
    # 甲方付款的计付标准接在后面：叫法仍是违约金，上限归谁分不清，留【待补充】，不能悄悄没了
    rate = "每日万分之五" if "每日万分之五" in clause else "日万分之五"
    fields = _derived(clause, rate)
    assert fields["interest_term"]["value"] == "违约金" and fields["interest_rate_basis"]["value"] == rate
    assert fields["penalty_cap"]["value"] is None and "上限为【待补充】" in _claim_and_facts(fields)[0]
    assert _derived(clause, rate_src=_UNREAD)["interest_term"]["value"] == "违约金"


_DEFENDANT = ["甲方逾期付款的，应支付违约金10000元", "工程款未按时拨付的，每日按万分之五支付违约金", "甲方逾期付款的，乙方有权要求甲方支付违约金"]


@pytest.mark.parametrize("separator", ["。", "；", "，"])
@pytest.mark.parametrize("defendant", _DEFENDANT)
@pytest.mark.parametrize("claim", [c.rstrip("。") for c in _ISSUE_CLAUSES])
def test_clause_naming_both_sides_is_not_dropped(claim, defendant, separator):
    for clause in (f"{claim}{separator}{defendant}。", f"{defendant}{separator}{claim}。"):
        assert not _only_plaintiff_penalty(clause) and _states_defendant_penalty(clause), clause
    assert _derived(f"{claim}{separator}{defendant}。")["interest_term"]["value"] == "违约金"


@pytest.mark.parametrize(
    "clause",
    [
        "乙方逾期交货的，甲方有权要求乙方支付违约金，但甲方逾期付款的，应支付违约金10000元。",
        "乙方逾期交货的，甲方有权要求乙方支付违约金但甲方逾期付款的除外。",
        "乙方逾期交货的，甲方应扣除违约金，甲方逾期付款的同。",
        "乙方逾期交货的，甲方应扣除违约金，反之亦然。",
        "甲方逾期付款的，工期顺延，乙方逾期交货的，甲方应扣除违约金。",
        # 要求少付、缓付、退回
        "违约金过高的，甲方有权要求减免违约金。",
        "违约金过高的，甲方有权要求调整违约金。",
        "甲方有权主张违约金过高。",
        "甲方有权要求延期支付违约金。",
        "甲方有权要求乙方退还已支付的违约金。",
        # 甲方自己付
        "甲方应支付违约金，并有权要求乙方继续施工。",
        "甲方应支付违约金，并有权要求乙方支付违约金。",
        "甲方有权解除合同并支付违约金10000元。",
        "甲方有权要求解除合同并支付违约金10000元。",
        "甲方有权以支付违约金的方式解除合同。",
        "甲方要求乙方停工的应承担违约金10000元。",
        "甲方要求乙方停工的，应承担违约金10000元。",
        "乙方未按甲方要求交货的，甲方应扣除违约金，并应支付违约金10000元。",
        "工程延期的，甲方有权扣除违约金并支付利息。",
        "工程延期的，甲方有权要求乙方支付违约金并应承担利息。",
        _LOSS + "并支付利息。",
        _LOSS + "迟付货款按同期贷款利率赔偿损失。",
        _BEFORE + "违约金为应付货款的5%。",
        _BEFORE + "违约金从逾期之日起按货款的日万分之五计算。",
        "工程延期的，甲方有权按迟付货款的日万分之五收取违约金。",
        "甲方扣除工程款的违约金为10000元。",
        "甲方扣留货款每日万分之五的违约金。",
        "甲方扣留设备的违约金为10000元。",
        "乙方未按甲方要求交货的，由甲方支付违约金10000元。",
        "甲方逾期付款的，则甲方有权要求支付违约金10000元。",
        "甲方逾期付款的，违约金10000元由甲方从货款中扣除。",
        "甲方有权支付违约金10000元解除合同，并要求乙方支付违约金10000元。",
        "甲方可延期付款但应补偿乙方，并要求乙方支付违约金10000元。",
        # 没写赔的是谁：可能是甲方赔
        "工程延期的，甲方应扣除违约金，并应赔偿损失。",
        # 条件与「甲方要求」矛盾，或管着两方
        "甲方逾期付款的，甲方有权要求支付违约金10000元。",
        "付款逾期的，甲方有权要求支付违约金。",
        "拖欠乙方货款的，甲方有权要求支付违约金10000元。",
        "任何一方违约的，甲方有权要求支付违约金。",
        "甲方有权解除合同而乙方有权停工，并要求支付违约金10000元。",
        _BEFORE[:-1] + "。甲方逾期付款违约金最高不超过合同总价的5%。",
        "工程延期的，甲方应扣除违约金，甲方应组织验收。",
        "造成乙方损失的，甲方有权要求支付违约金10000元。",
        "质保金未结清的，甲方有权要求支付违约金10000元。",
        "乙方有权停工的，甲方应扣除违约金。",
        "乙方未收到价款的，甲方有权要求支付违约金。",
        "逾期付款的，甲方有权要求支付违约金10000元。",
        "欠乙方货款的，甲方有权要求支付违约金10000元。",
        # 写了费率或上限，条件又提到钱款
        "迟付货款的，甲方有权要求支付违约金。违约金总额不超过合同总价的5%。",
        "迟付货款的，甲方有权要求按每日合同总价的万分\n之五支付违约金。",
        # 多半是乙方的，但有放行写法以外的字，不认
        "工程延期的，甲方应扣除违约金后支付余款。",
        "工程延期的，甲方应扣除逾期交付设备的违约金。",
        "乙方未按甲方要求交货的甲方有权要求支付违约金10000元。",
        "拖欠乙方工人工资的，甲方有权要求支付违约金；乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金。",
        # 另一句没写谁付
        "拖欠乙方工人工资的，甲方应扣除违约金；每逾期一日，按万分之五支付违约金。",
    ],
)
def test_unsure_claim_is_handled_as_before(clause):
    assert not _only_plaintiff_penalty(clause)


def test_rate_from_the_claimed_penalty_is_not_the_defendants():
    # 费率取自甲方要求的那笔违约金：不采用；写明甲方逾期付款的照用
    assert plaintiff_rate_extracted(_derived(_ISSUE_CLAUSES[1], "违约金10000元"))
    assert _derived(_ISSUE_CLAUSES[1], "甲方逾期付款的，每日万分之五")["interest_rate_basis"]["value"] == "甲方逾期付款的，每日万分之五"


def test_cap_beside_the_plaintiffs_penalty_is_read_the_same_either_way():
    # 乙方那句带上限的，合同读没读完判断一致：有页没读到时也不当成甲方的
    clause = "乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，最高不超过合同总价的5%。"
    assert _only_plaintiff_penalty(clause) and not _states_defendant_penalty(clause)
    assert _derived(clause, rate_src=_UNREAD)["interest_term"]["value"] is None


def test_long_clause_is_judged_quickly():
    start = time.perf_counter()
    for text in ("甲方有权按" + "按以从每另" * 200 + "扣除", "甲方可" + "在每按从" * 200 + "要求", "甲方有权要求" + "另一次性按" * 200, "甲方有权拒收并且同时" * 200, "甲方扣除" + "款的5%" * 200 + "的违约金", "的甲方应扣除违约金" * 300, "甲方应扣除违约金" + "，违约金按合同总价的5%计算" * 200 + "x"):
        _only_plaintiff_penalty(text)
    assert time.perf_counter() - start < 2
