# 合同全部读完、抽到的违约条款只写了乙方（原告）的违约责任时，不当成被告的（#569）：叫法、费率、违约金金额、上限、引用都
# 不用这一条，按合同没约定甲方逾期付款利率写逾期付款利息 + 一年期 LPR，标待核实。认不准写的是哪一方的照旧。条款为虚构。
import pytest

from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import (
    CLAUSE_QUOTED_HINT,
    LPR_INTEREST_BASIS,
    apply_derived_fields,
    is_lump_sum_penalty,
    plaintiff_rate_extracted,
)

_SRC = "《虚构安装合同.pdf》第2页"
_NOTE = "抽到的违约条款只写了乙方的违约责任，没有采用，请律师核对合同有没有甲方逾期付款的约定，待核实"
_OTHER_RATE_NOTE = "抽到的违约条款只写了乙方的违约责任，费率不是取自这一条，请律师核对是不是甲方逾期付款的约定，待核实"
_DAILY = "乙方未按约定期限竣工的，每逾期一日，按合同总价的万分之三向甲方支付违约金。"
_YUAN = "乙方逾期竣工的，每逾期一日向甲方支付违约金%s元。"
_CAPPED = _DAILY[:-1] + "，最高不超过合同总价的5%。"


def _derived(clause: str, rate: str | None = None, **extra) -> dict:
    fields = {
        "contract_kind": {"value": "安装", "src": "《虚构审批表.pdf》"},
        "total_amount": {"value": 100000, "src": "《虚构审批表.pdf》"},
        "paid_amount": {"value": 50000, "src": "《虚构审批表.pdf》"},
        "unpaid_amount": {"value": 50000, "src": "《虚构审批表.pdf》"},
        "breach_clause_text": {"value": clause, "src": _SRC, "page": 2},
        "breach_interest_clause_location": {"value": "第4.2条", "src": _SRC},
        "breach_interest_rate_text": {"value": rate, "src": _SRC if rate else ""},
        **extra,
    }
    return apply_derived_fields(fields)


def _breach_lines(fields: dict) -> str:
    return "\n".join(ln for ln in render_complaint(fields).splitlines() if "逾期" in ln or "违约" in ln)


def _assert_not_agreed(fields: dict) -> None:
    """按合同没约定甲方逾期付款利率写，正文里没有乙方的约定。"""
    assert fields["interest_term"]["value"] == "逾期付款利息"
    assert fields["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    for key in ("interest_term", "interest_rate_basis"):
        assert _NOTE in fields[key]["src"] and fields[key]["src"].startswith(_SRC)
    assert fields["breach_clause_sentence"]["value"] == "" and "只写了乙方" in fields["breach_clause_sentence"]["src"]
    assert fields["penalty_cap"]["value"] == ""
    assert not is_lump_sum_penalty(fields)
    for key in ("penalty_amount", "penalty_daily_text", "penalty_start_date", "penalty_until_date"):
        assert not (fields.get(key) or {}).get("value"), key
    text = _breach_lines(fields)
    assert "违约金" not in text and "依据合同" not in text and "⚠️ 待核实：逾期付款利息" in text


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        (_DAILY, None),
        (_DAILY, "每逾期一日，按合同总价的万分之三"),
        (_DAILY, "每日0.03%"),  # 与「万分之三」是同一个标准，只是写法不同
        ("乙方逾期竣工的，应一次性支付合同总价5%的违约金，造成甲方损失的，还应赔偿甲方的全部损失。", "合同总价5%的违约金"),
        ("因乙方原因导致工期延误的，乙方应向甲方一次性支付违约金5,000元。", "违约金5000元"),
        ("乙方逾期竣工的，每逾期一日向甲方支付违约金200元。", "每日200元"),
        ("乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金。违约金总额不超过合同总价的5%。", "每逾期一日万分之三"),
        ("乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，最高不超过合同总价的5%。", "每逾期一日万分之三，最高不超过合同总价的5%"),
        ("乙方逾期竣工的，按同期贷款利率向甲方支付违约金。", "同期贷款利率"),
        ("乙方逾期竣工的，按同期贷款基准利率向甲方支付违约金。", "同期贷款基准利率"),
        ("乙方逾期竣工的，按贷款基准利率下浮10%向甲方支付违约金。", "贷款基准利率下浮10%"),
        ("乙方逾期竣工的，按贷款基准利率加50个基点向甲方支付违约金。", "贷款基准利率加50个基点"),
        ("乙方逾期竣工的，按LPR上浮10%向甲方支付违约金。", "LPR上浮百分之十"),
        ("乙方逾期竣工的，按贷款基准利率的1.5倍向甲方支付违约金。", "贷款基准利率"),  # 摘录漏了倍数
        (_CAPPED, "每逾期一日，按合同总价的万分之三，最高不超过合同总价的5%"),
        (_CAPPED, "每日0.03%，以合同总价的百分之五为限"),
        # 只抽到上限，没写「不超过」、或换了写法：不算成一次性违约金
        (_CAPPED, "最高不超过合同总价的5%"),
        (_CAPPED, "合同总价的5%"),
        (_CAPPED, "合同总价5%的违约金"),
        (_CAPPED, "违约金总额为合同总价的5%"),
        (_DAILY[:-1] + "，最高不超过合同总价的二十分之一。", "合同总价5%的违约金"),
        (_DAILY[:-1] + "，最高不超过伍仟元。", "违约金5000元"),
        (_DAILY[:-1] + "，最高不超过伍仟元。", "5000元"),
        # 每日固定金额，条款与费率的数字写法不同
        (_YUAN % "壹仟", "每日1000元违约金"),
        (_YUAN % "两千", "每日2000元违约金"),
        (_YUAN % "伍仟伍佰", "每日5500元违约金"),
        (_YUAN % "壹万伍仟", "每日15000元违约金"),
        (_YUAN % "1万5千", "每日15000元违约金"),
        ((_YUAN % "壹仟").replace("元", "圆整"), "每日1000元违约金"),
        (_YUAN % "一千五", "每日1500元违约金"),  # 分不清是一千五百还是一千零五：判断不了，不采用
        # 费率带着条款里没有的上限（上限单独成句，没随条款抽出来）
        (_DAILY, "每日万分之三，最高不超过合同总价的5%"),
        (_DAILY, "每日万分之三的违约金，总额不超过合同总价的5%"),
        (_DAILY, "最高不超过合同总价的5%"),
        (_YUAN % "壹仟", "每日1000元违约金，总额不多于合同总价的5%"),
        (_DAILY, "伍仟元"),  # 条款里没有这个数，也不据此写
        (_CAPPED, "每日万分之三，总额不多于合同总价的5%"),
        (_DAILY.replace("万分之三", "百分之零点零三"), "每日0.03%"),
        ("乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，以合同总价的5%为限。", "每日万分之三，以合同总价的5%为限"),
        ("4.2 " + _DAILY, None),
        ("第八条 违约责任：" + _DAILY, "每日万分之三"),
        ("乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金；乙方安装质量不合格的，按合同总价的百分之五（5%）支付违约金。", None),
        ("乙方逾期交货或安装质量不合格的，应支付违约金5000元。", "违约金5000元"),
        ("乙方逾期竣工的每逾期一日按合同总价的万分之三支付违约金。", None),
        ("乙方违约的，应赔偿甲方因此遭受的全部损失。", None),
        ("乙方应按逾期天数每日按合同总价的万分之三向甲方支付违约金。", None),
        ("乙方逾期竣工的，按同期贷款利率的1.5倍向甲方支付违约金。", None),
        ("乙方未按期竣工的，每逾期一日\n按合同总价的千分之一支付违约金，甲方有权从工程款中扣除；逾期超过30日的，甲方有权解除合同。", None),
    ],
)
def test_plaintiff_penalty_is_not_the_defendants(clause, rate):
    fields = _derived(clause, rate)
    _assert_not_agreed(fields)
    assert fields["breach_clause_text"]["value"] == clause  # 抽到的原文照旧给律师看
    assert fields["breach_interest_rate_text"]["value"] == rate
    again = {k: dict(v) for k, v in fields.items()}
    assert apply_derived_fields(fields) == again


@pytest.mark.parametrize(
    "clause",
    [
        "乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金；甲方违约的，参照执行。",
        "乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，甲方逾期付款的同。",
        "乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，反之亦然。",
        "任何一方逾期履行的，每逾期一日按合同总价的万分之三向对方支付违约金。",
        "违约方应按合同总价的5%支付违约金。",
        # 没写谁付：可能是甲方逾期付款
        "每逾期一日，按合同总价的万分之三支付违约金。",
        "乙方未按约定期限竣工的，应承担违约责任。每逾期一日，按合同总价的万分之三支付违约金。",
        "乙方完成安装并经验收合格的，每逾期一日，按合同总价的万分之三支付违约金。",
        "乙方未收到工程款的，每逾期一日，按合同总价的万分之三支付违约金。",
    ],
)
def test_unsure_clause_is_handled_as_before(clause):
    fields = _derived(clause)
    assert fields["interest_term"]["value"] == "违约金"
    assert fields["breach_clause_sentence"]["value"].startswith("依据合同第4.2条约定，")
    assert not any(_NOTE in str(n.get("src")) for n in fields.values())


_LATE = "乙方逾期交货的，每日按万分之三支付违约金，"
_FIVE = "每日按万分之五支付违约金。"


@pytest.mark.parametrize(
    "clause",
    [
        # 逗号后面另起了一种违约，或写到甲方怎么付
        _LATE + "付款逾期的，" + _FIVE,
        _LATE + "付款每逾期一日按万分之五。",
        _LATE + "工程款未按时拨付的，" + _FIVE,
        _LATE + "进度款未按时到位的，" + _FIVE,
        _LATE + "委托方逾期的，" + _FIVE,
        _LATE + "虚构置业有限公司逾期的，" + _FIVE,
        _LATE + "甲方可延期但每日按万分之五付违约金。",
        "乙方逾期交货的，应赔偿损失，甲方可缓付但每日按万分之五支付违约金。",
        _LATE + "安装质量不合格的，按合同总价的5%支付违约金。",  # 没再写「乙方」
        "乙方逾期交货的，逾期30日以内" + _FIVE[:-1] + "，逾期超过30日的，每日按万分之八支付违约金。",  # 分档
        # 有「乙方」，但说的不是乙方违约
        "乙方安装费逾期未到账的，" + _FIVE,
        "乙方未能按期取得合同价款的，" + _FIVE,
        "除乙方违约外，" + _FIVE,
        "乙方无违约的，" + _FIVE,
        "乙方未违约的，" + _FIVE,
        "乙方催告后仍逾期的，" + _FIVE,
        "经乙方催告仍逾期的，" + _FIVE,
        "乙方开具发票后逾期的，" + _FIVE,
        "非因乙方原因导致工期延误的，" + _FIVE,
        "乙方完工后逾期验收的，" + _FIVE,
        "乙方逾期交货或付款逾期的，" + _FIVE,
    ],
)
def test_second_condition_is_not_taken_as_the_plaintiffs(clause):
    assert not any(_NOTE in str(n.get("src")) for n in _derived(clause).values())


def test_cap_is_still_left_to_the_lawyer_when_both_parties_are_named():
    fields = _derived(_LATE + "付款逾期的，" + _FIVE[:-1] + "；违约金总额不超过合同总价的5%。", "每日万分之五")
    assert fields["interest_term"]["value"] == "违约金" and fields["interest_rate_basis"]["value"] == "每日万分之五"
    assert fields["penalty_cap"]["value"] is None and "请律师填写整句" in fields["penalty_cap"]["src"]
    assert "上限为【待补充】" in _breach_lines(fields)


def test_unused_cap_is_told():
    # 条款里的上限随乙方那一条没有采用：出处写明，不说「未识别到上限」
    fields = _derived("乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，最高不超过合同总价的5%。")
    assert fields["penalty_cap"]["value"] == "" and _NOTE in fields["penalty_cap"]["src"]
    assert "未识别到上限" not in fields["penalty_cap"]["src"]


def test_postponement_only_clause_is_handled_as_before():
    # 只说顺延、没写谁付什么：不是「只写了乙方的违约责任」，出处不变
    fields = _derived("甲方逾期付款的，工期相应顺延。")
    assert "未写具体计付标准" in fields["interest_rate_basis"]["src"]


def test_lawyer_values_are_kept():
    # 律师改过的条款：照用、照引用
    edited = {"value": _DAILY, "src": "律师人工确认修改"}
    fields = _derived(_DAILY, "每日万分之三", breach_clause_text=edited)
    assert fields["interest_term"]["value"] == "违约金" and "依据合同" in fields["breach_clause_sentence"]["value"]
    # 律师填的费率：照用，只是不引用乙方那一条、不用那一条里的上限
    clause = "乙方逾期竣工的，每逾期一日按合同总价的万分之三支付违约金，最高不超过合同总价的5%。"
    rate = {"value": "每日万分之三", "src": "律师人工确认修改"}
    fields = _derived(clause, breach_interest_rate_text=rate)
    assert fields["interest_rate_basis"]["value"] == "每日万分之三"
    assert fields["breach_clause_sentence"]["value"] == "" and fields["penalty_cap"]["value"] == ""
    # 律师填的上限照律师的
    cap = {"value": "，最高不超过欠款的10%", "src": "律师人工确认修改"}
    fields = _derived(clause, breach_interest_rate_text=rate, penalty_cap=cap)
    assert "每日万分之三" in _breach_lines(fields) and "最高不超过欠款的10%" in _breach_lines(fields)


@pytest.mark.parametrize("rate", ["每日万分之五", "甲方逾期付款的，每日万分之三", "按欠款的万分之三每日计付"])
def test_rate_from_elsewhere_is_kept_but_the_clause_is_not_quoted(rate):
    # 费率的标准与乙方那句不同，或自己写到甲方付款：不是乙方的，照用；乙方那句仍不引用
    fields = _derived(_DAILY, rate)
    assert fields["interest_rate_basis"]["value"] == rate
    assert fields["breach_clause_sentence"]["value"] == ""


@pytest.mark.parametrize("rate_src", [_SRC, "律师人工确认修改"])
def test_term_source_agrees_with_the_kept_rate(rate_src):
    # 费率取自别处或律师填的、没写叫法：叫法出处不能说合同未约定，与计算标准的出处对得上
    fields = _derived(_DAILY, breach_interest_rate_text={"value": "每日万分之五", "src": rate_src})
    assert fields["interest_rate_basis"]["value"] == "每日万分之五" and fields["interest_term"]["value"] == "逾期付款利息"
    src = fields["interest_term"]["src"]
    assert "未约定" not in src and "请律师核对是违约金还是利息" in src and _OTHER_RATE_NOTE in src
    assert "未约定" not in fields["breach_clause_sentence"]["src"]


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        (_CAPPED, "每日万分之五，最高不超过合同总价的5%"),  # 只有上限相同
        (_CAPPED, "每日万分之五，以合同总价的5%为限"),
        (_CAPPED, "每日万分之五（最高不超过合同总价的百分之五）"),
        (_CAPPED, "逾期不超过30日的每日万分之五，最高不超过合同总价的5%"),  # 「不超过30日」不是上限
        # 几个标准只对得上一个
        (_DAILY, "逾期30日内每日万分之三，超过30日的每日万分之五"),
        (_DAILY, "每日万分之三，或按同期贷款利率"),
        (_DAILY[:-1] + "；乙方安装质量不合格的，按合同总价的5%支付违约金。", "每日万分之五，另付合同总价5%的违约金"),
        # 都按贷款利率，幅度不同
        ("乙方逾期竣工的，按贷款基准利率下浮10%向甲方支付违约金。", "贷款基准利率上浮30%"),
        ("乙方逾期竣工的，按贷款基准利率向甲方支付违约金。", "贷款基准利率的1.5倍"),
        ("乙方逾期竣工的，按贷款基准利率向甲方支付违约金。", "贷款基准利率加50个基点"),
        ("乙方逾期竣工的，按同期贷款利率向甲方支付违约金。", "同期贷款利率上浮三成"),
        ("乙方逾期竣工的，按LPR向甲方支付违约金，最高不超过合同总价的5%。", "LPR+50"),
        ("乙方逾期竣工的，按LPR上浮10%向甲方支付违约金。", "LPR下浮10%"),
        # 条款另一句写了比率，不算贷款利率有加成
        ("乙方逾期竣工的，按同期贷款利率支付违约金；乙方安装质量不合格的，按合同总价的5%支付违约金。", "同期贷款利率上浮三成"),
        (_DAILY, "同期贷款基准利率"),
        (_DAILY, "同期贷款利率的1.5倍，最高不超过5000元"),  # 带金额上限，但不是一笔固定金额
        (_DAILY, "每日壹佰元"),
        (_YUAN % "壹仟", "每日2000元违约金"),
        (_YUAN % "一千五", "每日万分之五"),  # 换算不出的是金额，不妨碍判断比率
        (_YUAN % "一千五", "甲方逾期付款的，每日1500元违约金"),
        (_DAILY, "每日按逾期金额的万分之三"),  # 数与乙方那句相同，但写到了甲方付款
    ],
)
def test_rate_sharing_only_part_of_the_clause_is_not_the_plaintiffs(clause, rate):
    # 上限或某一个标准与乙方那句相同，不能说明费率是乙方的：费率不丢，乙方那句不引用
    fields = _derived(clause, rate)
    assert not plaintiff_rate_extracted(fields)
    assert "竣工" not in fields["breach_clause_sentence"]["value"]  # 费率写了「违约金」的留【待补充】，其余不写引用句


def test_rate_with_the_same_cap_as_the_plaintiffs_is_used():
    rate = "每日万分之五，最高不超过合同总价的5%"
    fields = _derived(_CAPPED, rate)
    assert fields["interest_term"]["value"] == "逾期付款利息"
    assert "请律师核对是违约金还是利息" in fields["interest_term"]["src"]
    assert "万分之五" in fields["interest_rate_basis"]["value"]
    text = _breach_lines(fields)
    assert "万分之五" in text and "万分之三" not in text and "依据合同" not in text


def test_quoted_breach_is_still_left_to_the_lawyer():
    # 审批表引述过违约费率、合同里只抽到乙方那一条：说明合同里多半另有约定，不写成未约定
    quoted = {"value": None, "src": f"《虚构审批表.pdf》引述「每日万分之五」（{CLAUSE_QUOTED_HINT}）"}
    fields = _derived(_DAILY, breach_interest_rate_text=quoted)
    assert fields["interest_term"]["value"] is None and fields["interest_rate_basis"]["value"] is None


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        (_DAILY, None),
        (_DAILY, "同期贷款利率"),
        (_DAILY, "LPR"),
        (_DAILY, "同期贷款利率的1.5倍"),
        (_DAILY, "同期贷款基准利率"),
        (_DAILY, "按每日万分之五支付违约金"),
        (_DAILY, "每日万分之五"),
        (_DAILY, "每日100元违约金"),
        (_DAILY, "甲方逾期付款的，一次性支付合同总价5%的违约金"),
        (_CAPPED, "合同总价5%的违约金"),
    ],
)
def test_every_breach_field_is_marked_whatever_the_rate(clause, rate):
    # 条款只写了乙方的：不论费率走到哪个分支，每一项出处都写明、标待核实
    fields = _derived(clause, rate)
    keys = ("interest_term", "interest_rate_basis", "breach_clause_sentence", "penalty_cap", "penalty_amount", "penalty_daily_text")
    note = _NOTE if rate in (None, "合同总价5%的违约金") else _OTHER_RATE_NOTE  # 照用费率的，不说没有采用
    for key in keys:
        assert key not in fields or note in fields[key]["src"], key
    assert "⚠️ 待核实" in _breach_lines(fields)
    assert "没有取到" not in fields["breach_clause_sentence"]["src"]
    assert ("penalty_daily_text" in fields) == (rate == "每日100元违约金")
    assert ("penalty_amount" in fields) == (rate in ("每日100元违约金", "甲方逾期付款的，一次性支付合同总价5%的违约金"))


@pytest.mark.parametrize(("rate", "page"), [("每日万分之五", 7), ("LPR", 7), ("每日万分之三", 2)])
def test_source_page_is_where_the_value_comes_from(rate, page):
    # 照用别处费率的，出处写费率所在页；费率是乙方那条的，写条款所在页
    fields = _derived(_DAILY, breach_interest_rate_text={"value": rate, "src": "《虚构安装合同.pdf》第7页", "page": 7})
    for key in ("interest_term", "interest_rate_basis", "breach_clause_sentence", "penalty_cap"):
        assert fields[key]["src"].startswith(f"《虚构安装合同.pdf》第{page}页；") and fields[key]["page"] == page, key
