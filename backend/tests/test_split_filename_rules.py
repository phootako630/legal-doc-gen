# 从合并文件拆出的材料沿用整案的文件名：按文件名判断内容的规则改看律师确认的类型和材料自己的标题。
# 单独上传的材料照旧看文件名。材料全部虚构
import asyncio
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes
from app.services.extraction import (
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


def _parties_after_guard(files: list[dict], cited: str) -> list[str | None]:
    fields = {k: {"value": "虚构甲方置业有限公司", "src": f"《{cited}》第1页"} for k in ("contract_party_a", "contract_party_b")}
    apply_rule_guards(fields, files)
    return [fields[k]["value"] for k in ("contract_party_a", "contract_party_b")]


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
    # 模型漏写「(原2-3页)」：说不清是哪一份，合并文件名不作依据
    assert _parties_after_guard(files, f"{merged}.pdf") == ["虚构甲方置业有限公司"] * 2


def test_extract_node_passes_materials_to_the_guard(monkeypatch):
    files = [_piece("审批表、合同", "1", "审批表", "诉讼审批表"), _piece("审批表、合同", "2-3", "合同", _CONTRACT_TEXT)]
    party = {"value": "虚构甲方置业有限公司", "src": f"《{files[1]['filename']}》第1页"}
    monkeypatch.setattr(nodes, "chat", AsyncMock(return_value={"contract_party_a": party}))
    out = asyncio.run(nodes.extract_node({"files": files, "checklist": {}}))
    assert out["extracted_fields"]["contract_party_a"]["value"] == "虚构甲方置业有限公司"


def test_ocr_node_passes_materials_to_the_guard(monkeypatch):
    contract = _piece("审批表、合同", "2-3", "合同", file_id="f" * 32)
    monkeypatch.setattr(nodes.file_store, "get", lambda _id: b"pdf")
    read = ([{"page": 1, "text": _CONTRACT_TEXT}], 10, True, False)  # 读到的页、剩余页数、识别过、没有提前停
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
