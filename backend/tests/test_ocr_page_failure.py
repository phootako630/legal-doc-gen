# 扫描合同有页识别失败（超时、服务不可用）或上传材料取不到时（#406）：没读到的条款不按「合同未约定」写 LPR，
# 出处与起诉状写明哪几页没读到。OCR 与 LLM 一律打桩，材料为虚构数据。
import asyncio
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.services import file_store
from app.services.clause_absence import mark_breach_absent, mark_dispute_absent
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import LPR_INTEREST_BASIS, OCR_BUDGET_HINT, TOC_CLAUSES_READ_NOTE, apply_derived_fields
from app.services.page_reads import page_failure_note, page_failures

_NAME = "虚构安装合同.pdf"
_FILLER = "附件：电梯技术参数表，额定载重量一千千克，额定速度每秒一米。"
_PAYMENT = "第五条　付款：验收合格后３０日内，甲方支付合同总价的１００％，逾期另行协商处理。"
_PAYMENT_CLAUSES = {
    "payment_clause_location": {"value": "第五条", "src": f"《{_NAME}》"},
    "payment_clause_text": {"value": "验收合格后３０日内，甲方支付合同总价的１００％", "src": f"《{_NAME}》"},
}
_CLAUSE_KEYS = ("payment_clause_text", "breach_interest_rate_text", "dispute_clause_text")


def _contract(page_count: int = 4, pages: list[dict] | None = None, stored: bool = True) -> dict:
    return {
        "filename": _NAME, "identified_type": "合同", "is_scanned": True, "page_count": page_count,
        "pages": pages or [], "text": "\n\n".join(p["text"] for p in pages or []),
        "file_id": file_store.put(b"%PDF-failure") if stored else "0" * 32,
    }


def _ocr(failing: set[int], texts: dict[int, str] | None = None, error: type[Exception] = TimeoutError) -> AsyncMock:
    async def fake(_pdf, n):
        if n in failing:
            raise error(f"第 {n} 页识别失败")
        return (texts or {}).get(n, _FILLER)

    return AsyncMock(side_effect=fake)


def _run(monkeypatch, ocr, files, clauses=None, fields=None) -> dict:
    monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    monkeypatch.setattr(nodes_mod, "_extract_clauses", AsyncMock(return_value=clauses or {}))
    return asyncio.run(nodes_mod.ocr_augment_node({"files": files, "extracted_fields": fields or {}}))


def _breach_line(fields: dict) -> str:
    apply_derived_fields(fields)
    return next(ln for ln in render_complaint(fields).splitlines() if "被告逾期支付合同款已构成违约" in ln)


@pytest.mark.parametrize("error", [TimeoutError, RuntimeError])
def test_whole_contract_failed_is_not_written_as_not_agreed(monkeypatch, error):
    fields = _run(monkeypatch, _ocr({1, 2, 3, 4}, error=error), [_contract()])["extracted_fields"]
    for key in _CLAUSE_KEYS:
        assert fields[key]["value"] is None
        assert fields[key]["src"].startswith(f"《{_NAME}》第1–4页因识别失败没有读到")
    line = _breach_line(fields)
    assert "利率" not in line and "逾期付款利息" not in line
    assert line.count("【待补充】（合同第1–4页因识别失败没有读到，请查看上传材料）") == 2
    for key in ("interest_term", "interest_rate_basis"):
        assert fields[key]["value"] is None and "第1–4页因识别失败没有读到" in fields[key]["src"]
        assert "不能认定合同未约定" in fields[key]["src"]
    assert "合同未约定" not in fields["breach_clause_sentence"]["src"].replace("不能认定合同未约定", "")
    assert "第1–4页因识别失败没有读到" in fields["payment_cite_text"]["src"]


def test_one_failed_page_is_named(monkeypatch):
    # 付款条款读到了，第 3 页超时，违约、争议条款都没读到
    fields = _run(monkeypatch, _ocr({3}, {2: _PAYMENT}), [_contract()], _PAYMENT_CLAUSES)["extracted_fields"]
    assert fields["payment_clause_text"]["value"]
    assert "第3页因识别失败没有读到" in _breach_line(fields)


def test_pages_never_tried_after_a_dead_batch_are_named(monkeypatch):
    # 第 1–5 页读到了，第 6–10 页整批失败而停，第 11、12 页没再去读
    ocr = _ocr(set(range(6, 13)))
    fields = _run(monkeypatch, ocr, [_contract(12)])["extracted_fields"]
    assert ocr.await_count == 10
    assert "第6–12页因识别失败没有读到" in fields["breach_interest_rate_text"]["src"]


def test_no_text_on_any_page_counts_as_failed(monkeypatch):
    # 识别服务返回结构异常时单页返回空串：一页都没认出字，不能说合同没约定
    fields = _run(monkeypatch, AsyncMock(return_value=""), [_contract()])["extracted_fields"]
    assert "第1–4页因识别失败没有读到" in _breach_line(fields)


_DISPUTE = "第八条　争议：协商不成的，向工程所在地人民法院起诉。\n（以下无正文）\n甲方（盖章）　乙方（盖章）　签订日期：2024年5月6日"
_DISPUTE_CLAUSES = {**_PAYMENT_CLAUSES, "dispute_clause_text": {"value": "协商不成的，向工程所在地人民法院起诉", "src": f"《{_NAME}》"}}


@pytest.mark.parametrize(("failing", "failed_page"), [({3}, "3"), (set(), None)])
def test_stopped_after_a_failed_page_is_not_written_as_not_agreed(monkeypatch, failing, failed_page):
    # 第一批 5 页里付款、争议条款都读到就停：停之前第 3 页识别失败的留给律师；只是没往后读的照旧写 LPR
    ocr = _ocr(failing, {2: _PAYMENT, 4: _DISPUTE})
    fields = _run(monkeypatch, ocr, [_contract(12)], _DISPUTE_CLAUSES)["extracted_fields"]
    assert ocr.await_count == 5
    line = _breach_line(fields)
    assert "第6–12页未识别" in fields["breach_interest_rate_text"]["src"].replace("第3、6–12页", "第6–12页")
    if failed_page:
        assert f"（合同第{failed_page}页因识别失败没有读到，请查看上传材料）" in line and "利率" not in line
        assert "第3、6–12页未识别" in fields["breach_clause_text"]["src"]
    else:
        assert LPR_INTEREST_BASIS in line


def test_blank_page_is_not_a_failure(monkeypatch):
    # 其余页都读到、只有一页空白（多半是背面）：照旧按未约定写
    fields = _run(monkeypatch, _ocr(set(), {4: ""}), [_contract()]).get("extracted_fields", {})
    assert LPR_INTEREST_BASIS in _breach_line(fields)


def test_lost_upload_is_not_written_as_not_agreed(monkeypatch):
    ocr = _ocr(set())
    fields = _run(monkeypatch, ocr, [_contract(stored=False)])["extracted_fields"]
    ocr.assert_not_awaited()
    assert "合同第1–4页因上传材料取不到没有读到" in _breach_line(fields)


def test_clauses_on_text_layer_pages_survive_when_the_rest_failed(monkeypatch):
    # 部分页有文字层，要识别的页全部失败：从文字层页抽到的条款要写回，不能丢掉
    pages = [{"page": 2, "text": _PAYMENT}]
    rate = {"value": "每日万分之三", "src": f"《{_NAME}》"}
    out = _run(monkeypatch, _ocr({1, 3, 4}), [_contract(pages=pages)],
               {**_PAYMENT_CLAUSES, "breach_interest_rate_text": rate})
    fields = out["extracted_fields"]
    assert fields["payment_clause_text"]["value"] and fields["breach_interest_rate_text"]["value"] == "每日万分之三"
    assert "第1、3–4页因识别失败没有读到" in fields["dispute_clause_text"]["src"]
    assert [p["page"] for p in out["files"][0]["pages"]] == [2]


def test_failure_and_budget_are_both_told(monkeypatch):
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_TOTAL_OCR_PAGES", 5)
    fields = _run(monkeypatch, _ocr({3}), [_contract(9)])["extracted_fields"]
    src = fields["breach_interest_rate_text"]["src"]
    assert "第3页因识别失败没有读到" in src and OCR_BUDGET_HINT in src
    line = _breach_line(fields)
    assert f"【待补充】（合同第3页因识别失败没有读到；{OCR_BUDGET_HINT}，请查看上传材料）" in line


def test_pages_read_later_do_not_prove_the_clause_absent(monkeypatch):
    # 抽条款时第 6–8 页失败；随后补读台数时这几页读到了，条款没有再抽 → 不写「合同已全文读完，未见……」
    out = _run(monkeypatch, _ocr({6, 7, 8}), [_contract(8)])
    fields, files = out["extracted_fields"], out["files"]
    did, _ = asyncio.run(_reread(monkeypatch, files))
    assert did and len(files[0]["pages"]) == 8
    before = {k: dict(fields[k]) for k in _CLAUSE_KEYS}
    mark_dispute_absent(fields, files)
    assert not mark_breach_absent(fields, files)
    assert {k: fields[k] for k in _CLAUSE_KEYS} == before
    apply_derived_fields(fields)
    assert fields["court_district"]["value"] is None and fields["interest_rate_basis"]["value"] is None


async def _reread(monkeypatch, files):
    monkeypatch.setattr(nodes_mod, "ocr_page", _ocr(set()))
    return await nodes_mod._ocr_rest_of_contracts(files, 100)


def test_failed_pages_outside_the_clause_part_follow_the_toc_rule(monkeypatch):
    # 按目录条款部分都读到了，只是技术规范页失败：与页数用完时同一条规则，写 LPR、标待核实
    monkeypatch.setattr(nodes_mod, "toc_priority_pages", lambda _pages, _total, _targets: [1, 2])
    fields = _run(monkeypatch, _ocr({4}), [_contract()])["extracted_fields"]
    assert TOC_CLAUSES_READ_NOTE in fields["breach_interest_rate_text"]["src"]
    apply_derived_fields(fields)
    assert fields["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert "待核实" in fields["interest_rate_basis"]["src"]


def test_lawyer_rate_replaces_the_failure(monkeypatch):
    fields = _run(monkeypatch, _ocr({1, 2, 3, 4}), [_contract()])["extracted_fields"]
    fields["breach_interest_rate_text"] = {"value": "每日万分之五", "src": "律师修改"}
    assert "每日万分之五" in _breach_line(fields)


def test_failures_in_two_contracts_are_both_told_in_the_complaint(monkeypatch):
    other = {**_contract(3), "filename": "虚构补充合同.pdf"}
    monkeypatch.setattr(nodes_mod, "case_files", lambda files: files)
    monkeypatch.setattr(nodes_mod, "unclear_reason", lambda _files: "")
    fields = _run(monkeypatch, _ocr({2}, {}), [_contract(4), other])["extracted_fields"]
    assert fields["breach_interest_rate_text"]["src"].count("第2页因识别失败没有读到") == 2
    assert "（合同第2页因识别失败没有读到；第2页因识别失败没有读到，请查看上传材料）" in _breach_line(fields)


def test_failure_note_round_trip():
    two = f"{page_failure_note('甲.pdf', [3, 4, 8])}；{page_failure_note('乙.pdf', [], lost=True)}，请查看"
    assert page_failures(two) == "第3–4、8页因识别失败没有读到；全部页因上传材料取不到没有读到"
    assert page_failures("《虚构合同.pdf》第3页") == page_failures(None) == ""
