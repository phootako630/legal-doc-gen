# 律师改字段后（#422）：/api/validate 返回系统重新推出的字段与材料定位，/api/generate 返回【待补充】是哪一栏、
# 为什么留空；原因不进正文、分段和 Word。主体、地址均为虚构，不调模型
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


def test_location_follows_refreshed_source(monkeypatch):
    file = {"filename": "虚构合同.pdf", "is_scanned": True, "file_id": "f" * 32, "page_count": 5}
    monkeypatch.setattr("app.routers.validate.review_materials", AsyncMock(return_value=([file], None)))
    fields = {"contract_party_a": {**_node("虚构置业有限公司"), "page": 3}}
    location = _post("/api/validate", fields, run_id="a" * 32)["refreshed_locations"]["defendant_name"]
    assert location["page"] == 3 and location["material"]


def test_location_lists_upstream_candidates(monkeypatch):
    # 合同乙方同时命中两份合同（#354）；律师改审批表「合同分公司」，原告名称的出处随之重推：定位照样列出两份候选
    name = "日立电梯（中国）有限公司虚构分公司"
    files = [
        {"filename": f"虚构{kind}合同.pdf", "identified_type": "合同", "is_scanned": True, "file_id": c * 32,
         "page_count": 1, "pages": [{"page": 1, "text": f"乙方：{name}"}]}
        for kind, c in (("买卖", "a"), ("安装", "b"))
    ]
    raw = {"contract_party_b": _node(name, "合同盖章页"), "contract_type": _node("安装合同"),
           "plaintiff_branch_raw": _node("集团/营销网络/虚构分公司")}
    enrich_provenance(raw, files)
    fields = prepare_fields(raw)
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
