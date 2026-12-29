# 从合并文件拆出的材料沿用整案的文件名：按文件名判断内容的规则改看律师确认的类型和材料自己的标题。
# 单独上传的材料照旧看文件名。材料全部虚构
import asyncio
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes
from app.services.clause_location import refine_clause_locations
from app.services.derived_fields import apply_derived_fields
from app.services.extraction import (
    UNCLEAR_PIECE_NOTE,
    _is_integrated,
    apply_dual_contract_amounts,
    apply_registry_source_guard,
    apply_rule_guards,
    enrich_provenance,
    is_strategic_supplement,
    src_with_piece_types,
)

_ADDR = "虚构市甲区虚构路1号"
_CONTRACT_TEXT = "电梯安装合同\n甲方：虚构甲方置业有限公司\n乙方：虚构乙方电梯有限公司"


def _single(name: str, doc_type: str, text: str = "", **more) -> dict:
    return {"filename": name, "identified_type": doc_type, "is_scanned": not text, "text": text,
            "pages": [{"page": 1, "text": text}] if text else [], **more}


def _piece(merged: str, pages: str, doc_type: str, text: str = "", **more) -> dict:
    origin = {"filename": f"{merged}.pdf", "pages": [1]}
    return _single(f"{merged}(原{pages}页).pdf", doc_type, text, origin=origin, **more)


def _guarded_parties(files: list[dict], cited: str) -> list[dict]:
    fields = {k: {"value": "虚构甲方置业有限公司", "src": f"《{cited}》第1页"} for k in ("contract_party_a", "contract_party_b")}
    apply_rule_guards(fields, files)
    return list(fields.values())


def _parties_after_guard(files: list[dict], cited: str) -> list[str | None]:
    return [node["value"] for node in _guarded_parties(files, cited)]


# ── 合同当事人只取合同 ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("merged", ["虚构项目审批表、合同、检验报告", "案件材料"])
def test_parties_follow_the_type_of_the_piece(merged):
    files = [
        _piece(merged, "1", "审批表", "诉讼审批表"),
        _piece(merged, "2-3", "合同", _CONTRACT_TEXT),
        _piece(merged, "4", "验收报告", "检验报告"),
    ]
    approval, contract, report = (f["filename"] for f in files)
    assert _parties_after_guard(files, contract) == ["虚构甲方置业有限公司"] * 2
    assert _parties_after_guard(files, approval) == [None, None]
    assert _parties_after_guard(files, report) == [None, None]
    # 文件名后带「｜类型」也算写清
    assert _parties_after_guard(files, f"{contract}｜合同") == ["虚构甲方置业有限公司"] * 2
    assert _parties_after_guard(files, f"{approval}｜审批表") == [None, None]
    # 模型漏写「(原2-3页)」：说不清是哪一份，保留、交律师核对
    for node in _guarded_parties(files, f"{merged}.pdf"):
        assert node["value"] == "虚构甲方置业有限公司" and UNCLEAR_PIECE_NOTE in node["src"]


_PARTY_A = "虚构甲方置业有限公司"
_BUYER = f"{_PARTY_A}（一期）"  # 审批表多写了括号备注
_APPROVAL_TEXT = f"诉讼审批表\n合同买方名称 {_BUYER}"


def _merged_case(merged: str, contract_text: str = _CONTRACT_TEXT) -> list[dict]:
    return [_piece(merged, "1-2", "审批表", _APPROVAL_TEXT),
            _piece(merged, "3-5", "合同", contract_text, file_id="c" * 32),
            _piece(merged, "6-9", "战略合同", "虚构集团战略合作合同\n第十条 争议解决", file_id="s" * 32)]


def _buyer(files: list[dict]) -> dict:
    return {"value": _BUYER, "src": f"《{files[0]['filename']}》合同买方名称"}


@pytest.mark.parametrize("cited", [
    "《{m}(原{p}页)》第1页",
    "《{m}（原{p}页）.pdf》第1页",
    "《{m}(原{en}页).pdf》第1页",  # 连字符写成了短横线
    "《{m}》第1页",
    "《{m}.pdf》第1页",
    "《{m}.pdf｜合同》第1页",
    "{m}.pdf 盖章页",
    "《{short}》第1页",
    "盖章页",
])
@pytest.mark.parametrize(("value", "pages"), [(_PARTY_A, "3-5"), (_BUYER, "1-2")])
@pytest.mark.parametrize("merged", ["虚构项目审批表、合同、检验报告", "案件材料"])
def test_party_with_unclear_source_is_kept_for_review(merged, value, pages, cited):
    files = _merged_case(merged)
    src = cited.format(m=merged, p=pages, en=pages.replace("-", "–"), short=merged[:-1])
    fields = {"defendant_name": _buyer(files), "contract_party_a": {"value": value, "src": src}}
    apply_rule_guards(fields, files)
    enrich_provenance(fields, files)
    apply_derived_fields(fields)
    assert fields["defendant_name"]["value"] == value
    assert "待核实" in fields["defendant_name"]["src"]


def test_party_with_full_filename_needs_no_review():
    files = _merged_case("虚构项目审批表、合同、检验报告")
    for tail in ("", "｜合同"):
        party = {"value": _PARTY_A, "src": f"《{files[1]['filename']}{tail}》第1页"}
        fields = {"defendant_name": _buyer(files), "contract_party_a": party}
        apply_rule_guards(fields, files)
        enrich_provenance(fields, files)
        apply_derived_fields(fields)
        assert fields["defendant_name"]["value"] == _PARTY_A
        assert "待核实" not in fields["defendant_name"]["src"]


def _extract_then_read_on_demand(monkeypatch, files: list[dict], extracted: dict, clauses: dict) -> dict:
    """抽取节点 → 按需识别节点（两处都会把关）；模型与识别打桩，clauses 是从合同里定向抽取的结果。"""
    async def read_clauses(file):
        return clauses if file["identified_type"] == "合同" else {}

    monkeypatch.setattr(nodes, "chat", AsyncMock(return_value={"defendant_name": _buyer(files), **extracted}))
    monkeypatch.setattr(nodes, "_extract_clauses", read_clauses)
    monkeypatch.setattr(nodes.file_store, "get", lambda _id: b"pdf")
    read = ([{"page": 1, "text": _CONTRACT_TEXT}], 10, [], False)  # 读到的页、剩余页数、识别失败的页、没有提前停
    monkeypatch.setattr(nodes, "_ocr_for_targets", AsyncMock(return_value=read))

    async def go():
        state = {"files": files, "checklist": {}}
        state |= await nodes.extract_node(state)
        return (state | await nodes.ocr_augment_node(state))["extracted_fields"]

    return asyncio.run(go())


def test_unclear_party_survives_the_second_guard(monkeypatch):
    # 第一次把关已保留并标待核实；读战略合同后再把关，不能清空
    files = _merged_case("虚构项目审批表、合同")
    party = {"value": _PARTY_A, "src": "《虚构项目审批表、合同(原3-5页)》盖章页"}
    fields = _extract_then_read_on_demand(monkeypatch, files, {"contract_party_a": party}, {})
    assert fields["contract_party_a"]["value"] == _PARTY_A
    assert UNCLEAR_PIECE_NOTE in fields["contract_party_a"]["src"]
    # 名称只在拆出的验收报告里：锚定把出处改成验收报告，再把关时同样不能清空
    files.append(_piece("虚构项目审批表、合同", "10", "验收报告", "检验报告\n使用单位：虚构使用单位有限公司"))
    party = {"value": "虚构使用单位有限公司", "src": "《虚构项目审批表、合同(原3-5页)》盖章页"}
    fields = _extract_then_read_on_demand(monkeypatch, files, {"contract_party_a": party}, {})
    assert fields["contract_party_a"]["value"] == "虚构使用单位有限公司"
    assert UNCLEAR_PIECE_NOTE in fields["contract_party_a"]["src"]


def test_unclear_note_in_the_old_wording_is_still_recognized():
    # 升级前存下的写法是「出处没写清……」：再把关、再锚定都不能丢「待核实」，也不重复标
    name = "虚构使用单位有限公司"
    files = _merged_case("虚构项目审批表、合同")
    files.append(_piece("虚构项目审批表、合同", "10", "验收报告", f"检验报告\n使用单位：{name}"))
    old = "出处没写清是哪一份材料，待核实"
    fields = {"contract_party_a": {"value": name, "src": f"《虚构项目审批表、合同(原3-5页)》盖章页；{old}"}}
    enrich_provenance(fields, files)
    apply_rule_guards(fields, files)
    node = fields["contract_party_a"]
    assert node["value"] == name and "(原10页)" in node["src"]
    assert node["src"].count("没写清是哪一份材料，待核实") == 1


def test_unclear_party_read_on_demand_is_kept_for_review(monkeypatch):
    files = _merged_case("虚构项目审批表、合同", contract_text="")
    party = {"value": _PARTY_A, "src": "《虚构项目审批表、合同(原3-5页)》盖章页"}
    fields = _extract_then_read_on_demand(monkeypatch, files, {}, {"contract_party_a": party})
    assert fields["contract_party_a"]["value"] == _PARTY_A
    assert UNCLEAR_PIECE_NOTE in fields["contract_party_a"]["src"]


@pytest.mark.parametrize(("cited", "value"), [
    ("《合同.pdf》第1页", _PARTY_A), ("《合同》第1页", _PARTY_A),
    ("《虚构审批表.pdf》", None), ("《虚构审批表》", None),
])
def test_single_uploads_beside_pieces_are_judged_as_before(cited, value):
    files = [_single("合同.pdf", "合同", _CONTRACT_TEXT), _single("虚构审批表.pdf", "审批表", _APPROVAL_TEXT),
             _piece("虚构项目审批表、合同", "1", "未知", "其他材料")]
    fields = {"contract_party_a": {"value": _PARTY_A, "src": cited}}
    apply_rule_guards(fields, files)
    assert fields["contract_party_a"]["value"] == value
    assert UNCLEAR_PIECE_NOTE not in fields["contract_party_a"]["src"]
    # 名字是合并文件名的一截：不能把「《虚构项目审批表、合同.pdf》」当成写清了「合同.pdf」
    fields = {"contract_party_a": {"value": _PARTY_A, "src": "《虚构项目审批表、合同.pdf》第1页"}}
    apply_rule_guards(fields, files)
    assert fields["contract_party_a"]["value"] == _PARTY_A
    assert UNCLEAR_PIECE_NOTE in fields["contract_party_a"]["src"]


def test_extract_node_passes_materials_to_the_guard(monkeypatch):
    files = [_piece("审批表、合同", "1", "审批表", "诉讼审批表"), _piece("审批表、合同", "2-3", "合同", _CONTRACT_TEXT)]
    party = {"value": "虚构甲方置业有限公司", "src": f"《{files[1]['filename']}》第1页"}
    monkeypatch.setattr(nodes, "chat", AsyncMock(return_value={"contract_party_a": party}))
    out = asyncio.run(nodes.extract_node({"files": files, "checklist": {}}))
    assert out["extracted_fields"]["contract_party_a"]["value"] == "虚构甲方置业有限公司"


def test_ocr_node_passes_materials_to_the_guard(monkeypatch):
    contract = _piece("审批表、合同", "2-3", "合同", file_id="f" * 32)
    monkeypatch.setattr(nodes.file_store, "get", lambda _id: b"pdf")
    read = ([{"page": 1, "text": _CONTRACT_TEXT}], 10, [], False)  # 读到的页、剩余页数、识别失败的页、没有提前停
    monkeypatch.setattr(nodes, "_ocr_for_targets", AsyncMock(return_value=read))
    clauses = {"contract_party_a": {"value": "虚构甲方置业有限公司", "src": f"《{contract['filename']}》第1页"}}
    monkeypatch.setattr(nodes, "_extract_clauses", AsyncMock(return_value=clauses))
    out = asyncio.run(nodes.ocr_augment_node({"files": [contract], "extracted_fields": {}}))
    assert out["extracted_fields"]["contract_party_a"]["value"] == "虚构甲方置业有限公司"


def test_single_uploads_are_still_judged_by_filename():
    # 旁边有拆出的材料也一样，名字相近也不误伤
    pieces = [_piece("审批表", "1", "合同", _CONTRACT_TEXT)]
    single = _single("虚构审批表.pdf", "审批表", "诉讼审批表")
    assert _parties_after_guard([single], single["filename"]) == [None, None]
    assert _parties_after_guard([*pieces, single], single["filename"]) == [None, None]


def test_piece_names_ending_alike_are_not_mixed_up():
    files = [_piece("材料", "1", "合同"), _piece("案件材料", "1", "审批表")]
    assert src_with_piece_types("《案件材料(原1页).pdf》第1页", files) == "《审批表》第1页"
    assert src_with_piece_types("《材料(原1页).pdf》第1页", files) == "《合同》第1页"


# ── 签约日期是不是审批表的 ──────────────────────────────────────────────────────


def test_sign_date_from_contract_piece_is_not_taken_for_approval():
    contract = _piece("审批表、合同", "2-3", "合同", file_id="f" * 32)
    contract["pages"] = [{"page": 1, "text": "甲方（盖章） 乙方（盖章） 签订日期"}, {"page": 3, "text": "附件"}]
    fields = {
        "contract_sign_date": {
            "value": "2020年1月1日", "src": f"《{contract['filename']}》第3页（OCR识别，请核实）", "page": 3, "channel": "ocr",
        },
        "contract_party_b": {"value": "虚构乙方电梯有限公司", "src": "合同"},
    }
    assert not nodes._needs_signature_page(fields, [contract])
    assert nodes._signature_target(fields, [contract]) == (contract, 3)
    # 中性的合并文件名：出自拆出的审批表的，照样去合同签章页找
    approval = _piece("案件材料", "1", "审批表", "诉讼审批表")
    fields["contract_sign_date"] = {"value": "2020年1月1日", "src": f"《{approval['filename']}》签约时间"}
    assert nodes._needs_signature_page(fields, [approval, contract])


# ── 工商登记信息 ───────────────────────────────────────────────────────────────

_STATEMENT = f"往来对账单\n客户 虚构甲方置业有限公司\n地址 {_ADDR}\n欠款 100000 元，另附营业执照"
_LICENSE = f"营 业 执 照\n名称 虚构甲方置业有限公司\n住所 {_ADDR}\n法定代表人 虚构甲"


@pytest.mark.parametrize("merged", ["审批表、合同、营业执照", "案件材料"])
@pytest.mark.parametrize(("text", "kept"), [(_STATEMENT, None), (_LICENSE, _ADDR)])
def test_registry_piece_is_recognised_by_its_own_title(merged, text, kept):
    files = [_piece(merged, "5", "未知", text)]
    fields = {
        "defendant_name": {"value": "虚构甲方置业有限公司", "src": "审批表"},
        "defendant_address": {"value": _ADDR, "src": f"《{files[0]['filename']}》"},
    }
    enrich_provenance(fields, files)
    apply_registry_source_guard(fields, files)
    assert fields["defendant_address"]["value"] == kept


# ── 买卖 / 安装、一体化、战略合同补充协议 ─────────────────────────────────────────

_DUAL_APPROVAL = (
    "合同类型 买卖附带安装合同 买卖合同总额 4000000 已付款金额 3600000 未付款金额 400000 质保金 200000元 "
    "安装合同总额 1000000 已付款金额 900000 未付款金额 100000 质保金 50000元 其他情况 无"
)


@pytest.mark.parametrize(("contract", "unpaid"), [
    (_piece("虚构项目设备款诉讼材料", "2-9", "合同", "电梯安装合同\n甲方"), 100000),
    (_piece("虚构项目设备款诉讼材料", "2-9", "合同"), 500000),  # 扫描件还没有正文：判断不了，不动
    (_single("虚构项目设备合同.pdf", "合同"), 400000),  # 单独上传的照旧看文件名
])
def test_contract_kind_ignores_merged_filename(contract, unpaid):
    fields = {"unpaid_amount": {"value": 500000, "src": "审批表"}}
    apply_dual_contract_amounts(fields, [_single("审批表.pdf", "审批表", _DUAL_APPROVAL), contract])
    assert fields["unpaid_amount"]["value"] == unpaid


def test_integrated_contract_ignores_merged_filename():
    assert not _is_integrated({}, [_piece("虚构一体化项目材料", "1", "审批表", "诉讼审批表"),
                                   _piece("虚构一体化项目材料", "2-3", "合同", _CONTRACT_TEXT)])
    assert _is_integrated({}, [_piece("案件材料", "2-3", "合同", "电梯设备及安装一体化合同")])
    assert _is_integrated({}, [_single("虚构项目一体化合同.pdf", "合同")])


def test_strategic_original_piece_is_not_a_supplement():
    merged = "战略合同及补充协议"
    assert not is_strategic_supplement(_piece(merged, "1-9", "战略合同", "虚构集团战略合作合同\n第十条 争议解决"))
    assert is_strategic_supplement(_piece(merged, "10-11", "战略合同", "战略合作合同补充协议\n第十条 照旧"))


@pytest.mark.parametrize("contract_name", ["安装合同.pdf", "虚构项目｜安装合同.pdf", "案件材料(原3-5页).pdf"])
@pytest.mark.parametrize("order", [(0, 1, 2), (2, 0, 1)])  # 合同总排在审批表 / 战略合同后面：锚定先命中它们
def test_party_cited_with_material_type_survives_the_second_guard(monkeypatch, contract_name, order):
    files = [_single("审批表.pdf", "审批表", _APPROVAL_TEXT),
             _single(contract_name, "合同", _CONTRACT_TEXT, file_id="c" * 32),
             _single("战略合同.pdf", "战略合同", f"虚构集团战略合作合同\n适用于{_PARTY_A}", file_id="s" * 32)]
    if "(原" in contract_name:
        files[1]["origin"] = {"filename": "案件材料.pdf", "pages": [3]}
    party = {"value": _PARTY_A, "src": f"《{contract_name}｜合同》第1页"}
    approval = {"value": _BUYER, "src": "《审批表.pdf》合同买方名称"}
    fields = _extract_then_read_on_demand(
        monkeypatch, [files[i] for i in order], {"contract_party_a": party, "defendant_name": approval}, {})
    assert fields["contract_party_a"]["value"] == _PARTY_A
    assert fields["contract_party_a"]["src"] == f"《{contract_name}》第1页"


def test_cited_material_type_keeps_review_mark_and_clause_number():
    text = "第十二条 争议\n12.1 争议由项目所在地人民法院管辖解决"
    files = [_single("审批表.pdf", "审批表", "政府验收时间 2020-08-03"), _single("合同.pdf", "合同", text)]
    fields = {
        "acceptance_latest_date": {"value": "2020年8月3日", "src": "《审批表.pdf｜审批表》政府验收时间（验收报告未识别，待核实）"},
        "dispute_clause_text": {"value": "争议由项目所在地人民法院管辖解决", "src": "《合同.pdf｜合同》第十二条"},
        "dispute_clause_location": {"value": "第十二条", "src": "《合同.pdf｜合同》"},
    }
    enrich_provenance(fields, files)
    refine_clause_locations(fields, files)
    assert "待核实" in fields["acceptance_latest_date"]["src"]
    assert fields["dispute_clause_location"]["value"] == "第12.1条"


# ── 合同甲方名称在合同原文里被断行、审批表里是完整名称（#374）────────────────────────────────────────
_WRAPPED = "电梯安装合同\n甲方：虚构甲方置业有\n限公司\n乙方：虚构乙方电梯有限公司"
_TWO_COLUMNS = "电梯安装合同\n甲方：虚构甲方置业有　乙方：虚构乙方电梯有\n限公司　限公司"  # 签署栏左右并排，两边都断行


def _wrapped_case(contract_text: str, strategic_text: str = "虚构集团战略合作合同") -> list[dict]:
    return [_single("审批表.pdf", "审批表", _APPROVAL_TEXT),
            _single("安装合同.pdf", "合同", contract_text, file_id="c" * 32),
            _single("战略合同.pdf", "战略合同", strategic_text, file_id="s" * 32)]


@pytest.mark.parametrize("strategic_text", ["虚构集团战略合作合同", f"虚构集团战略合作合同\n适用于{_PARTY_A}"])
@pytest.mark.parametrize("cited", [
    "《安装合同.pdf》第1页", "《安装合同》第1页", "《合同》盖章页", "《安装合同.pdf|合同》第1页", "《安装合同.pdf ｜ 合同》", "盖章页",
])
def test_wrapped_party_name_stays_with_the_contract(monkeypatch, cited, strategic_text):
    files = _wrapped_case(_WRAPPED, strategic_text)
    fields = _extract_then_read_on_demand(
        monkeypatch, files, {"contract_party_a": {"value": _PARTY_A, "src": cited}}, {})
    party = fields["contract_party_a"]
    assert (party["value"], party["source_file"], party["page"]) == (_PARTY_A, "安装合同.pdf", 1)
    assert "审批表" not in party["src"] and "待核实" not in party["src"]
    apply_derived_fields(fields)
    assert fields["defendant_name"]["value"] == _PARTY_A


@pytest.mark.parametrize("read_strategic", [True, False])
def test_party_found_only_in_approval_is_kept_for_review(monkeypatch, read_strategic):
    # 合同里拼不出完整名称：审批表上有同名单位不能当作合同当事人的出处，也不能悄悄换成审批表的写法
    files = _wrapped_case(_TWO_COLUMNS)[: 3 if read_strategic else 2]
    party = {"value": _PARTY_A, "src": "《安装合同.pdf》第1页"}
    fields = _extract_then_read_on_demand(monkeypatch, files, {"contract_party_a": party}, {})
    assert fields["contract_party_a"]["value"] == _PARTY_A
    assert fields["contract_party_a"]["src"].startswith("《安装合同.pdf》第1页")
    assert "原文未找到" in fields["contract_party_a"]["src"]
    apply_derived_fields(fields)
    assert fields["defendant_name"]["value"] == _PARTY_A and "待核实" in fields["defendant_name"]["src"]


@pytest.mark.parametrize(("doc_type", "name"), [("验收报告", "验收报告.pdf"), ("战略合同", "战略合同.pdf")])
def test_party_actually_from_other_material_is_still_dropped(monkeypatch, doc_type, name):
    # 出处写合同、名称其实只在验收报告 / 战略合同里：照旧按实际来源清空
    other = "虚构使用单位有限公司"
    files = _wrapped_case(_WRAPPED)
    files = [f for f in files if f["filename"] != name] + [_single(name, doc_type, f"虚构材料\n{other}", file_id="r" * 32)]
    party = {"value": other, "src": "《安装合同.pdf》第1页"}
    fields = _extract_then_read_on_demand(monkeypatch, files, {"contract_party_a": party}, {})
    assert fields["contract_party_a"]["value"] is None


_BRANCH = "日立电梯（中国）有限公司梧桐分公司"
_OTHER_BRANCH = "日立电梯（中国）有限公司虚构分公司"
_INSTALL = {"contract_type": {"value": "安装合同", "src": "《审批表.pdf》"},
            "plaintiff_branch_raw": {"value": "集团/营销网络/梧桐分公司", "src": "《审批表.pdf》"}}


def _report(text: str) -> dict:
    return _single("验收报告.pdf", "验收报告", text, file_id="r" * 32)


@pytest.mark.parametrize("read_strategic", [True, False])
def test_wrapped_plaintiff_stays_with_the_contract(monkeypatch, read_strategic):
    text = "电梯安装合同\n甲方：虚构甲方置业有限公司\n乙方：日立电梯（中国）有限公司梧\n桐分公司"
    files = (_wrapped_case(text)[: 3 if read_strategic else 2]) + [_report(f"施工单位：{_BRANCH}")]
    fields = _extract_then_read_on_demand(
        monkeypatch, files, {"contract_party_b": {"value": _BRANCH, "src": "《安装合同.pdf》第1页"}, **_INSTALL}, {})
    assert fields["contract_party_b"]["source_file"] == "安装合同.pdf"
    apply_derived_fields(fields)
    assert fields["plaintiff_name_final"]["value"] == _BRANCH
    assert "待核实" not in fields["plaintiff_name_final"]["src"]


@pytest.mark.parametrize("read_strategic", [True, False])
@pytest.mark.parametrize("cited", ["《安装合同.pdf》第1页", "盖章页"])
@pytest.mark.parametrize(("doc_type", "text"), [
    ("验收报告", f"使用单位：{_PARTY_A}"), ("补充协议", f"补充协议\n甲方：{_PARTY_A}"),
    ("战略合同", f"战略合作合同\n适用于{_PARTY_A}"), ("未知", f"企业信息 {_PARTY_A}"),
])
def test_same_name_in_other_material_does_not_replace_the_contract_party(monkeypatch, doc_type, text, cited, read_strategic):
    # 合同里拼不出完整名称，审批表和另一份材料都有：不能因为多传一份材料就清空、改用审批表写法
    files = _wrapped_case(_TWO_COLUMNS)[: 3 if read_strategic else 2] + [_single("其他材料.pdf", doc_type, text, file_id="r" * 32)]
    fields = _extract_then_read_on_demand(
        monkeypatch, files, {"contract_party_a": {"value": _PARTY_A, "src": cited}}, {})
    apply_derived_fields(fields)
    assert fields["defendant_name"]["value"] == _PARTY_A and "待核实" in fields["defendant_name"]["src"]


@pytest.mark.parametrize("doc_type", ["验收报告", "战略合同"])
def test_defendant_is_flagged_when_the_cited_party_is_dropped(monkeypatch, doc_type):
    other = "虚构使用单位有限公司"
    files = _wrapped_case(_WRAPPED) + [_single("验收报告2.pdf" if doc_type == "验收报告" else "战略2.pdf", doc_type, other, file_id="r" * 32)]
    party = {"value": other, "src": "《安装合同.pdf》第1页"}
    fields = _extract_then_read_on_demand(monkeypatch, files, {"contract_party_a": party}, {})
    apply_derived_fields(fields)
    assert fields["contract_party_a"]["value"] is None
    assert fields["defendant_name"]["value"] == _BUYER and "待核实" in fields["defendant_name"]["src"]
    apply_derived_fields(fields)  # 重算不重复加
    assert fields["defendant_name"]["src"].count("待核实") == 1


def test_defendant_from_approval_is_normal_when_the_contract_party_was_never_read(monkeypatch):
    for party in ({"value": None, "src": "合同未识别，待核实"}, {"value": _PARTY_A, "src": "《审批表.pdf》"}):
        fields = _extract_then_read_on_demand(monkeypatch, _wrapped_case(_WRAPPED), {"contract_party_a": party}, {})
        apply_derived_fields(fields)
        assert fields["defendant_name"]["value"] == _BUYER and "待核实" not in fields["defendant_name"]["src"]


@pytest.mark.parametrize("read_strategic", [True, False])
@pytest.mark.parametrize("in_report", [True, False])
def test_wrapped_mention_elsewhere_in_the_contract_is_not_the_party(monkeypatch, in_report, read_strategic):
    text = (f"电梯安装合同\n甲方：{_PARTY_A}\n乙方：{_BRANCH}\n第九条 维保由日立电梯（中国）有限公司虚构\n分公司承担")
    files = _wrapped_case(text)[: 3 if read_strategic else 2] + ([_report(f"施工单位：{_OTHER_BRANCH}")] if in_report else [])
    fields = _extract_then_read_on_demand(
        monkeypatch, files, {"contract_party_b": {"value": _OTHER_BRANCH, "src": "《安装合同.pdf》第1页"}, **_INSTALL}, {})
    apply_derived_fields(fields)
    assert "待核实" in fields["plaintiff_name_final"]["src"]


@pytest.mark.parametrize("text", [
    "甲 方（盖章）：\n单位名称：虚构甲方置业有\n限公司", "虚构甲方置业有\n限公司（以下简称“甲方”）", "甲方：乙方：\n虚构甲方置业有\n限公司",
    "甲方（发包方）：____虚构甲方置业有\n限公司", "买受人：虚构甲方置业有\n限公司", "虚构甲方置业有\n限公司（下称：甲方）",
])
def test_wrapped_name_beside_the_party_title_needs_no_review(monkeypatch, text):
    fields = _extract_then_read_on_demand(
        monkeypatch, _wrapped_case(text), {"contract_party_a": {"value": _PARTY_A, "src": "《安装合同.pdf》第1页"}}, {})
    apply_derived_fields(fields)
    assert fields["defendant_name"]["value"] == _PARTY_A and "待核实" not in fields["defendant_name"]["src"]


def test_source_stays_with_the_cited_contract():
    files = _wrapped_case(_WRAPPED) + [_single("设备合同.pdf", "合同", _CONTRACT_TEXT)]
    fields = {"contract_party_a": {"value": _PARTY_A, "src": "《安装合同.pdf》第1页"}}
    enrich_provenance(fields, files)
    assert fields["contract_party_a"]["source_file"] == "安装合同.pdf"


def test_whole_case_in_one_approval_file_keeps_its_page():
    # 整案合并成一份、认成审批表：分不清写在合同页还是审批表页，标待核实，但不能说原文里没有
    files = [_single("合并.pdf", "审批表", f"{_APPROVAL_TEXT}\n{_CONTRACT_TEXT}")]
    fields = {"contract_party_a": {"value": _PARTY_A, "src": "《合并.pdf》第1页盖章页"}}
    enrich_provenance(fields, files)
    party = fields["contract_party_a"]
    assert party["page"] == 1 and "待核实" in party["src"] and "原文未找到" not in party["src"]


def test_unclear_party_also_named_in_strategic_piece_is_kept(monkeypatch):
    # 拆出的材料认不出是哪一份、名称在战略合同里也有：锚定不能把出处改成战略合同、随即清空并悄悄换成审批表写法
    files = _merged_case("材料", _TWO_COLUMNS)
    files[2] = _piece("材料", "6-9", "战略合同", f"虚构集团战略合作合同\n适用于{_PARTY_A}", file_id="s" * 32)
    fields = _extract_then_read_on_demand(
        monkeypatch, files, {"contract_party_a": {"value": _PARTY_A, "src": "《材料.pdf》盖章页"}}, {})
    apply_derived_fields(fields)
    assert fields["defendant_name"]["value"] == _PARTY_A and "待核实" in fields["defendant_name"]["src"]


# ── 名称不能从合同里证实：原告、被告名称都要标待核实 ─────────────────────────────────────────────────────
_HQ = "日立电梯（中国）有限公司"
_WRAPPED_BRANCH, _WRAPPED_OTHER = f"{_HQ}梧\n桐分公司", f"{_HQ}虚构\n分公司"
_SALE = {"contract_type": {"value": "买卖合同", "src": "《审批表.pdf》"}}
_CITE = "《安装合同.pdf》第1页"


def _final_names(monkeypatch, files: list[dict], extracted: dict) -> dict:
    fields = _extract_then_read_on_demand(monkeypatch, files, extracted, {})
    apply_derived_fields(fields)
    return fields


@pytest.mark.parametrize("extra", [_SALE, _INSTALL], ids=["买卖", "安装"])
@pytest.mark.parametrize("text", [
    f"甲方（盖章）： 乙方（盖章）：\n{_PARTY_A}\n{_WRAPPED_BRANCH}", f"设备由以下单位供货\n{_WRAPPED_BRANCH}",
])
@pytest.mark.parametrize("other", ["战略合同", "验收报告"])
def test_wrapped_name_away_from_the_title_stays_with_the_contract(monkeypatch, other, text, extra):
    # 别的材料里同样断行写着这个名称：不能改认别的材料、再被清空，原告换成总公司
    files = _wrapped_case(text, _WRAPPED_BRANCH if other == "战略合同" else "虚构集团战略合作合同")
    files += [_report(_WRAPPED_BRANCH)] if other == "验收报告" else []
    fields = _final_names(monkeypatch, files, {"contract_party_b": {"value": _BRANCH, "src": _CITE}, **extra})
    party, plaintiff = fields["contract_party_b"], fields["plaintiff_name_final"]
    assert (party["value"], party["source_file"], party["page"]) == (_BRANCH, "安装合同.pdf", 1)
    assert "原文未找到" not in party["src"]
    assert plaintiff["value"] == _BRANCH and "待核实" in plaintiff["src"]


@pytest.mark.parametrize("sentence", [
    "维保由乙方委托{n}承担", "维保由乙方指定的{n}承担", "维保由乙方及{n}承担", "维保由乙方、{n}承担", "通知乙方。{n}承担维保",
    "维保由{n}（乙方委托）承担", "乙方：某某有限责任公司、{n}",
])
def test_narrative_about_the_party_does_not_confirm_the_name(monkeypatch, sentence):
    text = f"电梯安装合同\n甲方：{_PARTY_A}\n乙方：{_BRANCH}\n第九条 {sentence.format(n=_WRAPPED_OTHER)}"
    fields = _final_names(
        monkeypatch, _wrapped_case(text), {"contract_party_b": {"value": _OTHER_BRANCH, "src": _CITE}, **_INSTALL})
    assert "待核实" in fields["plaintiff_name_final"]["src"]


@pytest.mark.parametrize(("name", "strategic_text"), [(_BRANCH, _BRANCH), (_HQ, _HQ), (_HQ, "虚构集团战略合作合同")])
def test_sale_plaintiff_is_flagged_when_party_b_is_not_confirmed(monkeypatch, name, strategic_text):
    # 签署栏左右并排拼不出乙方，名称只在战略合同里（乙方被清空）或哪里都没有：照写总公司，不能不提示
    text = f"电梯买卖合同\n甲方：虚构甲方置业有　乙方：{name[:-4]}\n限公司　（盖章）{name[-4:]}"
    fields = _final_names(
        monkeypatch, _wrapped_case(text, strategic_text), {"contract_party_b": {"value": name, "src": _CITE}, **_SALE})
    plaintiff = fields["plaintiff_name_final"]
    assert plaintiff["value"] == _HQ and "待核实" in plaintiff["src"] and "一致" not in plaintiff["src"]


@pytest.mark.parametrize("party", [
    {"value": None, "src": "合同为扫描件，未识别，待核实"}, {"value": None, "src": ""}, {"value": _HQ, "src": _CITE},
])
def test_sale_plaintiff_is_normal_when_party_b_was_never_read_or_is_confirmed(monkeypatch, party):
    files = _wrapped_case(f"电梯买卖合同\n甲方：{_PARTY_A}\n乙方：日立电梯（中国）有\n限公司")
    fields = _final_names(monkeypatch, files, {"contract_party_b": party, **_SALE})
    assert fields["plaintiff_name_final"]["value"] == _HQ and "待核实" not in fields["plaintiff_name_final"]["src"]


@pytest.mark.parametrize("read_strategic", [True, False])
@pytest.mark.parametrize("doc_type", ["未知", "补充协议"])
def test_name_only_in_other_material_is_flagged(monkeypatch, doc_type, read_strategic):
    files = _wrapped_case(f"电梯安装合同\n甲方：{_PARTY_A}\n乙方：{_BRANCH}")[: 3 if read_strategic else 2]
    files.append(_single("工程联系单.pdf", doc_type, f"工程联系单\n{_OTHER_BRANCH}", file_id="r" * 32))
    fields = _final_names(
        monkeypatch, files, {"contract_party_b": {"value": _OTHER_BRANCH, "src": _CITE}, **_INSTALL})
    assert fields["contract_party_b"]["source_file"] == "工程联系单.pdf"
    assert "待核实" in fields["plaintiff_name_final"]["src"]


def test_page_points_to_where_the_party_is_named():
    contract = _single("安装合同.pdf", "合同", _WRAPPED)
    contract["pages"] = [{"page": 1, "text": "本项目由虚构甲方置业有\n限公司开发"}, {"page": 2, "text": _WRAPPED}]
    fields = {"contract_party_a": {"value": _PARTY_A, "src": "《安装合同.pdf》"}}
    for _ in range(2):  # 按需读取后会再锚定一次，结果不变
        enrich_provenance(fields, [contract])
        assert fields["contract_party_a"]["page"] == 2 and "待核实" not in fields["contract_party_a"]["src"]
    contract["pages"].pop()
    for _ in range(2):
        enrich_provenance(fields, [contract])
        assert fields["contract_party_a"]["page"] == 1 and fields["contract_party_a"]["src"].count("待核实") == 1
