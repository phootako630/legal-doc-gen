# 律师改字段后（#422）：/api/validate 返回系统重新推出的字段与材料定位，/api/generate 返回【待补充】是哪一栏、
# 为什么留空；原因不进正文、分段和 Word。律师改过的字段另返回按其他修改会推出的来源（#541）。主体、地址均为虚构，不调模型
import base64
import io
from unittest.mock import AsyncMock

import docx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.complaint_renderer import (
    missing_fields,
    prepare_fields,
    render_complaint,
)
from app.services.extraction import enrich_provenance
from tests.test_document_kind_override import ARBITRATE, COMPLAINT, LAWYER, _case, _node

COURT = "南京市雨花台区"
ASK_COURT = "请律师填写「管辖法院（辖区）」"


def _post(path, fields, **extra):
    res = TestClient(app).post(path, json={"validated_json": fields, **extra})
    assert res.status_code == 200
    return res.json()


def _missing(fields):
    return {m["key"]: m["src"] for m in _post("/api/generate", fields)["missing_fields"]}


def test_changed_kind_refreshes_jurisdiction_rows():
    fields = _case(ARBITRATE, document_kind=COMPLAINT)
    body = _post("/api/validate", fields)
    refreshed = body["refreshed_fields"]
    assert refreshed["jurisdiction_text"]["value"] == "故原告向【待补充】人民法院提起诉讼。"
    assert refreshed["addressee"]["value"] == "【待补充】人民法院"
    for key in ("court_district", "jurisdiction_text", "addressee"):
        assert ASK_COURT in refreshed[key]["src"]
        assert body["refreshed_locations"][key] == {"reason": "derived", "source": "rule"}
    # 返回的就是起诉状会写的那一份；律师改的、没变的都不返回
    prepared = prepare_fields(fields)
    assert refreshed == {k: v for k, v in prepared.items() if v != fields.get(k)}
    assert "document_kind" not in refreshed and "defendant_name" not in refreshed


def test_filled_court_replaces_missing_mark():
    fields = _case(ARBITRATE, document_kind=COMPLAINT, court_district=COURT)
    refreshed = _post("/api/validate", fields)["refreshed_fields"]
    assert refreshed["jurisdiction_text"]["value"] == f"故原告向{COURT}人民法院提起诉讼。"
    assert refreshed["addressee"]["value"] == f"{COURT}人民法院"
    assert "court_district" not in refreshed
    assert not {"jurisdiction_text", "addressee"} & set(_missing(fields))


def test_rows_edited_by_lawyer_are_not_refreshed():
    fields = _case(ARBITRATE, document_kind=COMPLAINT, addressee="虚构法院")
    refreshed = _post("/api/validate", fields)["refreshed_fields"]
    assert "addressee" not in refreshed and "jurisdiction_text" in refreshed


def test_nothing_refreshed_without_changes():
    body = _post("/api/validate", _case(ARBITRATE))
    assert body["refreshed_fields"] == {} and body["refreshed_locations"] == {}


def test_page_of_old_value_is_dropped():
    fields = prepare_fields({"contract_party_a": {**_node("虚构置业有限公司"), "page": 3}})
    assert fields["defendant_name"]["page"] == 3
    # 前端 applyEditMap 只换值和出处，旧页码还留在律师改过的那一栏上，不能带到重新推出的被告名称上
    fields["contract_party_a"] = {**fields["contract_party_a"], "value": "虚构开发有限公司", "src": LAWYER}
    body = _post("/api/validate", fields)
    assert body["refreshed_fields"]["defendant_name"]["value"] == "虚构开发有限公司"
    assert "page" not in body["refreshed_fields"]["defendant_name"]
    assert body["refreshed_locations"]["defendant_name"] == {"reason": "derived", "source": "rule"}


def test_copied_node_does_not_keep_old_source():
    # 引用的付款节点整项沿用归纳的付款条款：律师改过归纳，旧值的页码、来源文件不沿用（通道留着，派生规则要按它判断）
    old = {"page": 4, "source_file": "虚构合同.pdf", "channel": "ocr", "verified": True}
    fields = prepare_fields({"payment_clause_summary": {**_node("验收后付95%"), **old}})
    assert fields["payment_cite_text"]["source_file"] == "虚构合同.pdf"
    fields["payment_clause_summary"] = {**fields["payment_clause_summary"], "value": "验收后付清", "src": LAWYER}
    refreshed = _post("/api/validate", fields)["refreshed_fields"]
    assert refreshed["payment_cite_text"] == {
        "value": "验收后付清", "src": f"依据「付款条款」：{LAWYER}", "channel": "ocr", "derived": True,
    }


def test_old_case_with_copied_lawyer_source_is_refreshed():
    # #433 之前保存的案件：诉请金额带着暂停时从未付金额抄来的「律师确认修改」，不是律师改的这一栏，当场更新
    copied = {**_node("111111", "律师确认修改"), "derived": True}
    fields = {"unpaid_amount": _node("333333", LAWYER), "claim_amount": copied}
    claim = _post("/api/validate", fields)["refreshed_fields"]["claim_amount"]
    assert claim == {"value": "333333", "src": f"依据「未付金额」：{LAWYER}", "derived": True}
    # 律师在审核页亲自改过的不返回，哪怕节点上还留着 derived 标记和要去掉的旧页码
    for value in ("60000", ""):
        own = {**copied, "value": value, "src": LAWYER, "page": 1}
        refreshed = _post("/api/validate", {**fields, "claim_amount": own})["refreshed_fields"]
        assert not {"claim_amount", "unpaid_amount"} & set(refreshed)


@pytest.fixture
def scanned_contract(monkeypatch):
    file = {"filename": "虚构合同.pdf", "is_scanned": True, "file_id": "f" * 32, "page_count": 5}
    monkeypatch.setattr("app.routers.validate.review_materials", AsyncMock(return_value=([file], None)))


def test_location_follows_refreshed_source(scanned_contract):
    fields = {"contract_party_a": {**_node("虚构置业有限公司"), "page": 3}}
    location = _post("/api/validate", fields, run_id="a" * 32)["refreshed_locations"]["defendant_name"]
    assert location["page"] == 3 and location["material"]


def _same_hit_case() -> tuple[list[dict], dict]:
    """合同乙方同时命中买卖、安装两份合同，原告名称沿用它的出处。"""
    name = "日立电梯（中国）有限公司虚构分公司"
    files = [
        {"filename": f"虚构{kind}合同.pdf", "identified_type": "合同", "is_scanned": True, "file_id": c * 32,
         "page_count": 1, "pages": [{"page": 1, "text": f"乙方：{name}"}]}
        for kind, c in (("买卖", "a"), ("安装", "b"))
    ]
    raw = {"contract_party_b": _node(name, "合同盖章页"), "contract_type": _node("安装合同"),
           "plaintiff_branch_raw": _node("集团/营销网络/虚构分公司")}
    enrich_provenance(raw, files)
    return files, prepare_fields(raw)


def test_location_lists_upstream_candidates(monkeypatch):
    # 合同乙方同时命中两份合同（#354）；律师改审批表「合同分公司」，原告名称的出处随之重推：定位照样列出两份候选
    files, fields = _same_hit_case()
    fields["plaintiff_branch_raw"] = _node("集团/营销网络/虚构第二分公司", LAWYER)
    monkeypatch.setattr("app.routers.validate.review_materials", AsyncMock(return_value=(files, None)))
    body = _post("/api/validate", fields, run_id="a" * 32)
    assert "虚构第二分公司" in body["refreshed_fields"]["plaintiff_name_final"]["src"]
    location = body["refreshed_locations"]["plaintiff_name_final"]
    assert location["reason"] == "same_hit" and location["source"] == "rule"
    assert [(c["name"], c["chosen"], c["page"]) for c in location["candidates"]] == [
        ("虚构买卖合同.pdf", False, 1), ("虚构安装合同.pdf", False, 1),
    ]
    assert all(c["material"] and c["boxes"] == [] for c in location["candidates"])
    assert not {"anchor", "anchor_literal"} & {k for c in location["candidates"] for k in c}  # 内部用的命中片段不带出
    assert set(body["refreshed_locations"]) <= set(body["refreshed_fields"])  # 上游字段没变，不返回


def test_conflicting_field_keeps_source_list():
    # 台数判冲突：材料面板沿用分析时按来源列出的几份材料，不换成「按规则推出」
    fields = {
        "elevator_qty_by_approval": {"value": 6, "src": "《审批表》签约台数"},
        "elevator_qty_by_contract": {"value": 5, "src": "《合同》第二条"},
    }
    body = _post("/api/validate", fields)
    assert "elevator_qty" in body["refreshed_fields"]
    assert "elevator_qty" not in body["refreshed_locations"]


def _edited(analyzed: dict, edits: dict) -> tuple[dict, dict]:
    """律师在审核页改字段后前端提交的两份：写回修改的全部字段（同 applyEditMap）、改过的字段原来的样子。"""
    fields = {**analyzed, **{k: {**analyzed[k], "value": v, "src": LAWYER} for k, v in edits.items()}}
    return fields, {k: analyzed[k] for k in edits}


def _validate_edited(analyzed: dict, edits: dict, **extra) -> dict:
    fields, originals = _edited(analyzed, edits)
    return _post("/api/validate", fields, edited_originals=originals, **extra)


# 逾期利息计算标准：分析时照抄合同约定的费率，没有页码；律师清空费率后按违约条款原文推，来源是合同第 3 页
_INTEREST = prepare_fields({
    "breach_interest_rate_text": _node("日万分之五", "《虚构合同.pdf》第3页"),
    "breach_clause_text": {**_node("甲方逾期付款的，应支付逾期付款利息。", "《虚构合同.pdf》第3页"), "page": 3},
    "contract_no": _node("XX-虚构-001", "《虚构审批表.pdf》第1页"),
})


def test_edited_row_gets_the_source_it_would_have(scanned_contract):
    run = {"run_id": "a" * 32}
    key = "interest_rate_basis"
    assert "page" not in _INTEREST[key]
    before = _validate_edited(_INTEREST, {"breach_interest_rate_text": ""}, **run)
    assert before["refreshed_fields"][key]["page"] == before["refreshed_locations"][key]["page"] == 3
    assert before["edited_refreshed_fields"] == {}

    # 律师再改这一项：只提交分析结果加修改（刷新网页后也是这样），拿到的来源与定位和改它之前一样
    edits = {"breach_interest_rate_text": "", key: "律师填的虚构标准"}
    body = _validate_edited(_INTEREST, edits, **run)
    assert body["edited_refreshed_fields"] == {key: before["refreshed_fields"][key]}
    assert body["edited_refreshed_locations"] == {key: before["refreshed_locations"][key]}
    assert key not in body["refreshed_fields"] and key not in body["refreshed_locations"]


def test_edited_sources_do_not_change_anything_else(scanned_contract):
    # 校验结论与要写进起诉状的字段和旧页面（不带原样）拿到的一样，都按律师填的算
    analyzed = _case(ARBITRATE)
    edits = {"document_kind": COMPLAINT, "court_district": COURT, "addressee": "虚构法院"}
    fields, originals = _edited(analyzed, edits)
    old_page = _post("/api/validate", fields, run_id="a" * 32)
    assert old_page.pop("edited_refreshed_fields") == old_page.pop("edited_refreshed_locations") == {}
    body = _post("/api/validate", fields, run_id="a" * 32, edited_originals=originals)
    assert body.pop("edited_refreshed_fields") and body.pop("edited_refreshed_locations")
    assert body == old_page
    assert "虚构法院" in render_complaint(fields)


def test_each_edited_row_is_derived_from_the_other_edits():
    # 文书类型、辖区、致送都改过：推致送时用律师填的辖区；推辖区时文书类型用律师定的
    edits = {"document_kind": COMPLAINT, "court_district": COURT, "addressee": "虚构法院"}
    edited = _validate_edited(_case(ARBITRATE), edits)["edited_refreshed_fields"]
    assert set(edited) == {"court_district", "addressee"}  # 文书类型自己没有别的修改可依，来源不变
    assert edited["addressee"]["value"] == f"{COURT}人民法院"
    assert edited["court_district"]["value"] is None and ASK_COURT in edited["court_district"]["src"]


def test_edited_row_keeps_analyzed_source_when_nothing_moves_it(scanned_contract):
    # 律师直接改抽取的字段、只改派生字段没改它的依据、把依据改回原来的费率：推出来与分析时一样，不返回
    own = {"interest_rate_basis": "律师填的虚构标准"}
    for edits in ({"contract_no": "XX-虚构-002"}, {**own, "contract_no": ""},
                  {**own, "breach_interest_rate_text": "日万分之五"}):
        body = _validate_edited(_INTEREST, edits, run_id="a" * 32)
        assert body["edited_refreshed_fields"] == body["edited_refreshed_locations"] == {}


def test_edited_row_missing_from_the_result_is_derived_from_other_edits():
    """
    律师改过合同总额和「合同总价（写入起诉状）」，补充材料后审批表的合同总额没读到，结果里没有后一栏（#598）：前端带空的原样
    （editedOriginals），这里按律师改的合同总额推出来，审核页「改用新值」旁写的就是点了以后的值。
    """
    analyzed = prepare_fields({"total_amount": _node(None, "未读到"), "contract_no": _node("XX-虚构-001")})
    assert "contract_total_stated" not in analyzed
    blank = {"contract_total_stated": {"value": None, "src": ""}}
    edits = {"total_amount": "100000", "contract_total_stated": "120000"}
    offered = _validate_edited(analyzed | blank, edits)["edited_refreshed_fields"]["contract_total_stated"]
    assert offered["value"] == "100000"
    del edits["contract_total_stated"]  # 改用以后
    assert _validate_edited(analyzed, edits)["refreshed_fields"]["contract_total_stated"]["value"] == "100000"


@pytest.mark.parametrize("src", ["律师确认", "律师确认修改"])
def test_answer_at_the_pause_keeps_its_own_source(src):
    # 台数在分析暂停时由律师定过：律师改了审批表台数，或在审核页又改了台数，它的来源都还是当时确认的那个
    analyzed = prepare_fields({
        "elevator_qty": {**_node(5, src), "derived": True, "page": 2},
        "elevator_qty_by_approval": _node(6, "《虚构审批表.pdf》"),
        "elevator_qty_by_contract": _node(5, "《虚构合同.pdf》"),
    })
    for edits in ({"elevator_qty_by_approval": "7"}, {"elevator_qty_by_approval": "7", "elevator_qty": "8"}):
        body = _validate_edited(analyzed, edits)
        assert "elevator_qty" not in body["refreshed_fields"] | body["edited_refreshed_fields"]


@pytest.mark.parametrize(("upstream", "key", "cleared", "reason"), [
    ("unpaid_amount", "claim_amount", "", "缺「未付金额」，推不出这一项"),
    ("unpaid_amount", "claim_amount", "四万元", "「未付金额」的写法认不出，请填阿拉伯数字"),
    ("contract_party_a", "defendant_name", "", "缺「合同甲方（盖章页）」，推不出这一项"),
])
def test_edited_row_is_not_called_cleared(upstream, key, cleared, reason):
    # 依据没了、推不出：律师没改的这一行，自动填写的值确实清掉了；律师改过的，值还是律师填的，来源只写原因
    analyzed = prepare_fields({"unpaid_amount": _node("40000", "《虚构审批表.pdf》"),
                               "contract_party_a": _node("虚构置业有限公司")})
    unedited = _validate_edited(analyzed, {upstream: cleared})["refreshed_fields"][key]
    assert unedited == {"value": None, "src": f"{reason}，原自动填写的值已清除，待补充", "derived": True}
    for value in ("律师填的虚构内容", ""):
        edited = _validate_edited(analyzed, {upstream: cleared, key: value})["edited_refreshed_fields"]
        assert edited == {key: {"value": None, "src": reason, "derived": True}}


def test_edited_row_is_not_called_cleared_when_analysis_cleared_it():
    # 分析时依据就已经没了（如律师在暂停时把未付金额留空）：律师补填后，来源同样只写原因
    cleared = _node(None, "缺「未付金额」，推不出这一项，原自动填写的值已清除，待补充") | {"derived": True}
    analyzed = {"unpaid_amount": _node(None, "律师确认修改：冲突确认时留空"), "claim_amount": cleared}
    assert "claim_amount" not in _validate_edited(analyzed, {})["refreshed_fields"]
    edited = _validate_edited(analyzed, {"claim_amount": "80000"})["edited_refreshed_fields"]
    assert edited["claim_amount"]["src"] == "缺「未付金额」，推不出这一项"


@pytest.mark.parametrize(("signed", "reason"), [
    ({"elevator_qty_by_approval": _node(5), "elevator_qty_by_contract": _node(5)},
     "未数出验收报告台数，签约台数不能代替验收台数"),
    ({}, "未数出验收报告台数"),
])
def test_qty_source_only_says_why_it_is_blank(signed, reason):
    # 律师清空验收台数（#581）：台数的来源只写原因；律师再自己填了台数，来源还是这一句，不能写着「待律师确认」「待补充」
    analyzed = prepare_fields({**signed, "elevator_qty_by_acceptance": _node(5, "《虚构验收报告.pdf》")})
    assert analyzed["elevator_qty"]["value"] == 5
    blank = {"elevator_qty": {"value": None, "src": reason, "derived": True}}
    cleared = {"elevator_qty_by_acceptance": ""}
    assert _validate_edited(analyzed, cleared)["refreshed_fields"] == blank
    body = _validate_edited(analyzed, {**cleared, "elevator_qty": "4"})
    assert body["edited_refreshed_fields"] == blank and body["refreshed_fields"] == {}


_PENALTY = {
    "breach_interest_rate_text": _node(None, ""),
    "contract_no": _node("XX-虚构-001", "《虚构审批表.pdf》第1页"),
}


@pytest.mark.parametrize(("clause", "reason"), [
    ("甲方逾期付款的，每逾期一个月，应向乙方支付违约金1000元。",
     "合同约定按期计付的固定金额违约金（如每月若干元），不自动填写，不套用 LPR"),
    # 按日计、带上限的也走到这一句：按日固定金额的写法律师确认过（补充答复 Q6），来源不能说没有写法
    ("甲方逾期付款的，每逾期一日支付违约金100元，累计不超过合同总价的5%。",
     "合同约定按期计付的固定金额违约金（如每月若干元），不自动填写，不套用 LPR"),
    ("甲方每迟付一个月，应向乙方支付违约金1000元。",
     ("《虚构合同.pdf》第3页；合同违约条款约定了固定金额，可能是按期计付（写有「每……日 / 周 / 月 / 年」「逾期一日……」等字样），"
      "但系统识别不出确切的计算周期，不自动填写，不按一次性违约金计算金额，不套用 LPR")),
])
def test_periodic_amount_source_only_says_why_it_is_blank(clause, reason):
    # 按期计付、系统不自动填的固定金额违约金（#589）：来源只写系统为什么没填。律师填好后来源不变、起诉状写律师填的；
    # 预览页【待补充】清单写的也是这一句
    key = "interest_rate_basis"
    analyzed = prepare_fields({**_PENALTY, "breach_clause_text": _node(clause, "《虚构合同.pdf》第3页")})
    assert (analyzed[key]["value"], analyzed[key]["src"]) == (None, reason)
    assert _missing(analyzed)[key] == reason
    body = _validate_edited(analyzed, {key: "律师填的虚构标准"})
    assert key not in body["refreshed_fields"] and body["edited_refreshed_fields"] == {}
    edited, _ = _edited(analyzed, {key: "律师填的虚构标准"})
    assert key not in _missing(edited) and "按照律师填的虚构标准计至实际付清之日止" in render_complaint(edited)


@pytest.mark.parametrize(("key", "old", "new"), [
    ("elevator_qty", "律师确认：暂不确定，待补充", "律师确认：系统提问时留空"),
    ("payable_ratio", "律师确认：暂不确定，待补充", "律师确认：系统提问时留空"),
    ("unpaid_amount", "律师确认修改：冲突确认时留空，待补充", "律师确认修改：冲突确认时留空"),
])
def test_old_left_blank_source_behaves_the_same(key, old, new):
    # #589 之前存下的案件，断点里留空的来源还是旧文字：不迁移、不重新推出，校验、起诉状、缺项都与新文字的一样
    def case(src):
        return prepare_fields({
            "elevator_qty_by_contract": _node(3), "elevator_qty_by_acceptance": _node(2),
            "total_amount": _node("90000"), "paid_amount": _node("45000"), "unpaid_amount": _node("45000"),
            "retention_ratio": _node("5%"), "retention_clause_text": _node("质保金5%，质保期满后无息返还。"),
            key: _node(None, src),
        })

    before, after = case(old), case(new)
    assert before[key] == _node(None, old)
    results = []
    for fields in (before, after):
        checked, generated = _post("/api/validate", fields), _post("/api/generate", fields)
        assert key not in checked["refreshed_fields"]
        results.append((checked["validations"], generated["complaint_text"], list(_missing(fields))))
        # 律师补填后以律师填的为准，来源一栏仍是存下的那句
        edited = _validate_edited(fields, {key: "95%" if key == "payable_ratio" else "4"})
        assert key not in edited["refreshed_fields"] and key not in edited["edited_refreshed_fields"]
    assert results[0] == results[1]


def test_old_periodic_amount_source_still_works():
    # #589 之前存下的「逾期利息计算标准」仍是旧文字：起诉状一样；律师改了别的栏、重新推出时，来源换成现在的说法
    clause = _node("甲方逾期付款的，每逾期一个月，应向乙方支付违约金1000元。", "《虚构合同.pdf》第3页")
    now = prepare_fields({**_PENALTY, "breach_clause_text": clause})
    key = "interest_rate_basis"
    stored = {**now, key: {**now[key], "src": "合同约定按期计付的固定金额违约金（如每月若干元），写法待律师确认，不套用 LPR"}}
    assert render_complaint(stored) == render_complaint(now)
    assert _validate_edited(stored, {"contract_no": "XX-虚构-002"})["refreshed_fields"] == {key: now[key]}


def test_edited_row_lists_upstream_candidates(monkeypatch):
    # 上游同等命中两份合同（#354）：律师改过的原告名称照样列出两份候选，与没改它时一样
    files, fields = _same_hit_case()
    monkeypatch.setattr("app.routers.validate.review_materials", AsyncMock(return_value=(files, None)))
    branch = {"plaintiff_branch_raw": "集团/营销网络/虚构第二分公司"}
    key, run = "plaintiff_name_final", {"run_id": "a" * 32}
    expected = _validate_edited(fields, branch, **run)["refreshed_locations"][key]
    assert expected["reason"] == "same_hit" and len(expected["candidates"]) == 2
    body = _validate_edited(fields, {**branch, key: "律师填的虚构公司"}, **run)
    assert body["edited_refreshed_locations"] == {key: expected}


def test_edited_conflicting_field_keeps_source_list(scanned_contract):
    # 律师清空验收台数后又定了台数，提交的字段已不算冲突；假如没定，审批表与合同对不上，是冲突：同没改它时一样不给
    # 新定位，材料面板沿用分析时的。定位要用同一次推算的校验结论，不能用提交的字段的
    analyzed = prepare_fields({
        "elevator_qty_by_approval": _node(6, "《虚构审批表.pdf》"),
        "elevator_qty_by_contract": _node(5, "《虚构合同.pdf》"),
        "elevator_qty_by_acceptance": _node(5, "《虚构验收报告.pdf》"),
    })
    edits = {"elevator_qty_by_acceptance": ""}
    unedited = _validate_edited(analyzed, edits, run_id="a" * 32)
    assert "elevator_qty" in unedited["refreshed_fields"]
    assert "elevator_qty" not in unedited["refreshed_locations"]
    body = _validate_edited(analyzed, {**edits, "elevator_qty": "6"}, run_id="a" * 32)
    assert not any(v["is_conflict"] for v in body["validations"])
    assert "elevator_qty" in body["edited_refreshed_fields"]
    assert body["edited_refreshed_locations"] == {}


def test_generate_lists_missing_fields_outside_the_document():
    fields = _case(ARBITRATE, document_kind=COMPLAINT)
    body = _post("/api/generate", fields)
    listed = [m["key"] for m in body["missing_fields"]]
    assert len(listed) == len(set(listed))  # 原告名称、诉请金额在正文出现几次，只列一条
    assert "plaintiff_name_final" in listed and "claim_amount" in listed
    missing = {m["key"]: m["src"] for m in body["missing_fields"]}
    assert ASK_COURT in missing["jurisdiction_text"] and ASK_COURT in missing["addressee"]
    assert missing["contract_no"] == ""  # 出处没写原因的不编
    assert "court_district" not in missing  # 不直接写进正文的不列

    assert body["complaint_text"] == render_complaint(fields, mark_fills=True)
    document = docx.Document(io.BytesIO(base64.b64decode(body["docx_base64"])))
    written = "".join([
        body["complaint_text"],
        *(p["text"] for p in body["paragraphs"]),
        *(p.text for p in document.paragraphs),
    ])
    assert "请律师填写" not in written and "文书类型由律师确定" not in written


@pytest.mark.parametrize(("key", "node", "listed"), [
    ("interest_term", _node("", LAWYER), True),  # 措辞类占位符平时不算填空，律师清空了正文同样写【待补充】
    ("defendant_name", _node("  ", LAWYER), True),
    ("penalty_cap", _node("", LAWYER), False),  # 可选句清空就是不写，正文没有【待补充】
    ("contract_no", _node("XX-【待补充】", LAWYER), True),
])
def test_listed_only_when_mark_is_in_the_text(key, node, listed):
    fields = _case(ARBITRATE) | {key: node}
    assert (key in missing_fields(fields)) is listed


def test_no_mark_no_list():
    template = "{{defendant_name}}{{jurisdiction_text}}"
    fields = _case(ARBITRATE)
    assert "【待补充】" not in render_complaint(fields, template)
    assert missing_fields(fields, template) == {}
