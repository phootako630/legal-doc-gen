# 律师只改「文书类型」、与争议条款不一致时，管辖句和致送按改后的类型写，不猜法院和仲裁机构（#414，虚构数据）
import pytest

from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import DISPUTE_ABSENT_NOTE, apply_derived_fields

LAWYER = "律师人工确认修改"
ARBITRATE = "发生争议，提交虚构仲裁委员会仲裁。"
LITIGATE = "发生争议，向工程所在地人民法院提起诉讼。"
# 列了两种方式、没写选哪一种：系统先按诉讼（确认单（八）第 1 题）
UNPICKED = "发生争议，按下列第（ ）种方式解决：（1）提交虚构仲裁委员会仲裁；（2）向工程所在地人民法院起诉。"
COMPLAINT, APPLICATION = "民事起诉状", "仲裁申请书"


def _node(value, src="《虚构合同.pdf》第3页"):
    return {"value": value, "src": src}


def _case(dispute, **edits):
    """分析完的案件，再加上律师在审核页改的字段。"""
    values = {
        "contract_type": "安装合同",
        "contract_party_a": "虚构置业有限公司",
        "project_location": "南京市雨花台区虚构路88号",
        "dispute_clause_text": dispute,
    }
    fields = apply_derived_fields({k: _node(v) for k, v in values.items()})
    return fields | {k: _node(v, LAWYER) for k, v in edits.items()}


def _written(fields):
    """文书里的（标题, 管辖句, 致送）。"""
    lines = render_complaint(fields).replace("⚠️ 待核实：", "").splitlines()
    cite = next(line for line in lines if "依据案涉合同" in line)
    addressee = lines[next(i for i, line in enumerate(lines) if "此致" in line) + 1]
    return lines[0].replace(" ", ""), cite[cite.rindex("，故" if "，故" in cite else "。故") + 1 :], addressee


@pytest.mark.parametrize("kind", [COMPLAINT, "", "其他文书"])  # 清空、认不出的按民事起诉状，与模板一致
def test_arbitration_clause_changed_to_complaint(kind):
    fields = _case(ARBITRATE, document_kind=kind)
    assert _written(fields) == (COMPLAINT, "故原告向【待补充】人民法院提起诉讼。", "【待补充】人民法院")
    src = apply_derived_fields(fields)["court_district"]["src"]
    assert "文书类型由律师确定、不是仲裁申请书" in src and "请律师填写「管辖法院（辖区）」" in src


@pytest.mark.parametrize("dispute", [LITIGATE, UNPICKED, "协商解决", "争议解决方式见附录一。"])
def test_other_clause_changed_to_application(dispute):
    fields = _case(dispute, document_kind=APPLICATION)
    assert _written(fields) == (APPLICATION, "故申请人向【待补充】提请仲裁。", "【待补充】")
    fields = apply_derived_fields(fields)
    assert fields["court_district"]["value"] is None
    for key in ("jurisdiction_text", "addressee"):
        assert "请律师填写「仲裁机构」" in fields[key]["src"]


def test_court_filled_by_lawyer_is_used():
    fields = _case(ARBITRATE, document_kind=COMPLAINT, court_district="南京市雨花台区")
    assert _written(fields)[1:] == ("故原告向南京市雨花台区人民法院提起诉讼。", "南京市雨花台区人民法院")


@pytest.mark.parametrize("dispute", [LITIGATE, UNPICKED])
def test_institution_filled_by_lawyer_is_used(dispute):
    fields = _case(dispute, document_kind=APPLICATION, arbitration_institution="虚构市仲裁委员会")
    assert _written(fields)[1:] == ("故申请人向虚构市仲裁委员会提请仲裁。", "虚构市仲裁委员会")


@pytest.mark.parametrize(("dispute", "original", "changed"), [
    (ARBITRATE, APPLICATION, COMPLAINT),
    (LITIGATE, COMPLAINT, APPLICATION),
])
def test_changing_kind_back_restores_clause_result(dispute, original, changed):
    # 中间推出的值不能被当成律师改过的，否则改回来也不刷新
    before = _written(_case(dispute))
    fields = apply_derived_fields(_case(dispute, document_kind=changed))
    fields["document_kind"] = _node(original, LAWYER)
    assert _written(fields) == before
    assert before[0] == original


def test_kind_same_as_clause_changes_nothing():
    assert _written(_case(LITIGATE, document_kind=COMPLAINT)) == _written(_case(LITIGATE))


def test_sentences_edited_by_lawyer_are_kept():
    edited = {"jurisdiction_text": "故原告依约向虚构法院起诉。", "addressee": "虚构法院"}
    assert _written(_case(ARBITRATE, document_kind=COMPLAINT, **edited))[1:] == tuple(edited.values())


def test_no_dispute_clause_sentence_stays_hidden():
    # 合同没有争议条款、律师改成仲裁：仍不写「依据案涉合同【待补充】约定，【待补充】。」那半句
    absent = {"dispute_clause_text": {"value": None, "src": DISPUTE_ABSENT_NOTE}}
    text = render_complaint(apply_derived_fields(absent) | {"document_kind": _node(APPLICATION, LAWYER)})
    assert "故申请人向" in text and "依据案涉合同" not in text


@pytest.mark.parametrize(("dispute", "extracted"), [
    (LITIGATE, "虚构市仲裁委员会"),
    ("争议解决方式详见附件二。", "虚构调解中心"),
    (UNPICKED, "虚构仲裁委员会"),  # 条款仲裁那一项写了机构，也不猜
])
def test_extracted_institution_is_not_used(dispute, extracted):
    fields = _case(dispute, document_kind=APPLICATION)
    fields["arbitration_institution"] = _node(extracted)
    assert _written(fields)[1:] == ("故申请人向【待补充】提请仲裁。", "【待补充】")


@pytest.mark.parametrize("dispute", [None, "协商解决", "争议解决方式详见附件二。", LITIGATE])
@pytest.mark.parametrize("order", [("document_kind", "arbitration_institution"), ("arbitration_institution", "document_kind")])
def test_filled_institution_is_not_called_agreed(dispute, order):
    fields = _case(dispute)
    if dispute is None:
        fields["dispute_clause_text"] = {"value": None, "src": DISPUTE_ABSENT_NOTE}
    edits = {"document_kind": APPLICATION, "arbitration_institution": "虚构市仲裁委员会"}
    for key in order:
        fields = apply_derived_fields(fields | {key: _node(edits[key], LAWYER)})
    assert fields["addressee"]["value"] == "虚构市仲裁委员会"
    for key in ("jurisdiction_text", "addressee"):
        assert "按律师填写的「仲裁机构」写" in fields[key]["src"]
        assert "合同约定" not in fields[key]["src"] and "请律师填写" not in fields[key]["src"]
    if dispute is None:
        assert "依据案涉合同" not in render_complaint(fields)


def test_changing_back_with_institution_left_does_not_guess_court():
    fields = _case("协商解决", document_kind=COMPLAINT, arbitration_institution="虚构市仲裁委员会")
    fields["defendant_address"] = _node("广州市海珠区虚构中路1号")
    assert _written(fields)[1:] == ("故原告向【待补充】人民法院提起诉讼。", "【待补充】人民法院")
    fields["arbitration_institution"] = _node("", LAWYER)
    assert _written(fields)[2] == "广州市海珠区人民法院"


def test_filled_court_source_says_so():
    fields = apply_derived_fields(_case(ARBITRATE, document_kind=COMPLAINT, court_district="南京市雨花台区"))
    assert "按律师填写的「管辖法院（辖区）」写" in fields["addressee"]["src"]


# 合同已读完、没有争议条款；附录抽到仲裁机构、有条款位置的见 IN_APPENDIX
ABSENT = {"dispute_clause_text": {"value": None, "src": DISPUTE_ABSENT_NOTE}}
IN_APPENDIX = ABSENT | {
    "dispute_clause_location": _node("专用条件第19条"),
    "arbitration_institution": _node("虚构仲裁委员会"),
}
INSTITUTION = {"arbitration_institution": _node("虚构市仲裁委员会", LAWYER)}


@pytest.mark.parametrize("kind", [None, APPLICATION, COMPLAINT])
def test_cite_does_not_depend_on_lawyer_edits(kind):
    # 「依据案涉合同……约定」半句只看合同：律师填机构、改文书类型都不让它出现或消失
    edits = INSTITUTION | ({"document_kind": _node(kind, LAWYER)} if kind else {})
    assert "依据案涉合同" not in render_complaint(apply_derived_fields(ABSENT) | edits)
    assert "依据案涉合同专用条件第19条约定" in render_complaint(apply_derived_fields(IN_APPENDIX) | edits)


def test_source_does_not_claim_kind_was_changed():
    # 系统本来就推为仲裁，律师更正机构并确认类型
    fields = apply_derived_fields(IN_APPENDIX)
    assert fields["document_kind"]["value"] == APPLICATION
    fields = apply_derived_fields(fields | INSTITUTION | {"document_kind": _node(APPLICATION, LAWYER)})
    for key in ("jurisdiction_text", "addressee"):
        assert "虚构市仲裁委员会" in fields[key]["value"]
        assert "按律师填写的「仲裁机构」写" in fields[key]["src"] and "不同" not in fields[key]["src"]


@pytest.mark.parametrize("base", [IN_APPENDIX, {"dispute_clause_text": _node(ARBITRATE)}])
def test_corrected_institution_source_is_lawyer(base):
    before = apply_derived_fields(base)
    assert before["addressee"]["src"] == "合同约定的仲裁机构，待核实"
    fields = apply_derived_fields(before | INSTITUTION)
    assert fields["addressee"]["value"] == "虚构市仲裁委员会"
    assert fields["addressee"]["src"] == "按律师填写的「仲裁机构」写，待核实"
    assert "合同约定仲裁机构" not in fields["jurisdiction_text"]["src"]


def test_unresolved_strategic_reference_stays_missing():
    fields = _case("本合同争议的解决方式按战略合作协议执行。", document_kind=APPLICATION, arbitration_institution="虚构市仲裁委员会")
    fields = apply_derived_fields(fields)
    assert fields["jurisdiction_text"]["value"] is None and fields["addressee"]["value"] is None
