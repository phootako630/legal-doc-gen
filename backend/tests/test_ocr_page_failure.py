# 扫描合同有页识别失败（超时、服务不可用）或上传材料取不到时（#406）：没读到的条款不按「合同未约定」写 LPR，
# 出处与起诉状写明哪几页没读到。OCR 与 LLM 一律打桩，材料为虚构数据。
import asyncio
from unittest.mock import AsyncMock

import fitz  # PyMuPDF
import pytest

from app.agent import nodes as nodes_mod
from app.services import derived_fields, file_store, ocr_engine
from app.services.clause_absence import mark_breach_absent, mark_dispute_absent
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import (
    LPR_INTEREST_BASIS,
    OCR_BUDGET_HINT,
    TOC_CLAUSES_READ_NOTE,
    apply_derived_fields,
)
from app.services.page_reads import page_failure_note, page_failures, read_and_unread

_NAME = "虚构安装合同.pdf"
_FILLER = "附件：电梯技术参数表，额定载重量一千千克，额定速度每秒一米。"
_FULL_PAGE = "附件：安装施工要求，乙方应按图纸与规范施工，做好成品保护，并接受甲方的检查。" * 8  # 印满字的页认全了
_PAYMENT = "第五条　付款：验收合格后３０日内，甲方支付合同总价的１００％，逾期另行协商处理。"
_PAYMENT_CLAUSES = {
    "payment_clause_location": {"value": "第五条", "src": f"《{_NAME}》"},
    "payment_clause_text": {"value": "验收合格后３０日内，甲方支付合同总价的１００％", "src": f"《{_NAME}》"},
}
_CLAUSE_KEYS = ("payment_clause_text", "breach_interest_rate_text", "dispute_clause_text")


def _pdf(lines: list[int]) -> bytes:
    """每页印这么多行字的 PDF：分清「没认全」与「本来就没几个字」要看页面本身。"""
    doc = fitz.open()
    for count in lines:
        page = doc.new_page()
        for i in range(count):
            page.insert_text((60, 80 + i * 18), "Clause text printed on this page " * 2, fontsize=11)
    return doc.tobytes()


def _contract(
    page_count: int = 4, pages: list[dict] | None = None, stored: bool = True, pdf: bytes = b"%PDF-failure"
) -> dict:
    return {
        "filename": _NAME, "identified_type": "合同", "is_scanned": True, "page_count": page_count,
        "pages": pages or [], "text": "\n\n".join(p["text"] for p in pages or []),
        "file_id": file_store.put(pdf) if stored else "0" * 32,
    }


def _ocr(
    failing: set[int], texts: dict[int, str] | None = None, error: type[Exception] = TimeoutError, rest: str = _FILLER
) -> AsyncMock:
    async def fake(_pdf, n):
        if n in failing:
            raise error(f"第 {n} 页识别失败")
        return (texts or {}).get(n, rest)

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
    assert line.count(f"【待补充】（《{_NAME}》第1–4页因识别失败没有读到，请查看上传材料）") == 2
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


@pytest.mark.parametrize("texts", [{}, {1: _FILLER}])
def test_empty_results_count_as_failed(monkeypatch, texts):
    # 页面判断不了是不是空白时，返回空串的是识别失败，全部为空、大部分为空都不能说合同没约定
    ocr = _ocr(set(), {n: "" for n in range(1, 9)} | texts)
    line = _breach_line(_run(monkeypatch, ocr, [_contract(8)])["extracted_fields"])
    assert f"第{2 if texts else 1}–8页因识别失败没有读到" in line and "利率" not in line


def test_only_page_numbers_recognized_counts_as_failed(monkeypatch):
    fields = _run(monkeypatch, _ocr(set(), {n: f"- {n} -" for n in range(1, 9)}), [_contract(8)])["extracted_fields"]
    assert "第1–8页因识别失败没有读到" in _breach_line(fields)


def test_malformed_response_counts_as_failed(monkeypatch):
    # 走真实的 ocr_page，只对渲染和 HTTP 返回打桩：第 3 页返回错误结构
    class Resp:
        def __init__(self, page):
            self.page = page

        def json(self):
            if self.page == 3:
                return {"code": "InternalError", "message": "虚构错误"}
            text = _PAYMENT if self.page == 2 else _FILLER
            return {"output": {"choices": [{"message": {"content": [{"text": text}]}}]}}

    monkeypatch.setattr(ocr_engine, "_keys", lambda: ["sk-dummy"])
    monkeypatch.setattr(ocr_engine, "_render_page_b64", lambda _pdf, n: str(n))
    monkeypatch.setattr(ocr_engine, "_post_with_fallback",
                        lambda payload: Resp(int(payload["input"]["messages"][0]["content"][0]["image"][-1])))
    fields = _run(monkeypatch, ocr_engine.ocr_page, [_contract()], _PAYMENT_CLAUSES)["extracted_fields"]
    assert "第3页因识别失败没有读到" in _breach_line(fields)


_DISPUTE = "第八条　争议：协商不成的，向工程所在地人民法院起诉。\n（以下无正文）\n甲方（盖章）　乙方（盖章）　签订日期：2024年5月6日"
_DISPUTE_CLAUSES = {**_PAYMENT_CLAUSES, "dispute_clause_text": {"value": "协商不成的，向工程所在地人民法院起诉", "src": f"《{_NAME}》"}}


@pytest.mark.parametrize(("failing", "failed_page"), [({3}, "3"), (set(), None)])
def test_stopped_after_a_failed_page_is_not_written_as_not_agreed(monkeypatch, failing, failed_page):
    # 第一批 5 页里付款、争议条款都读到就停：停之前第 3 页识别失败的留给律师；只是没往后读的照旧写 LPR
    ocr = _ocr(failing, {2: _PAYMENT, 4: _DISPUTE})
    fields = _run(monkeypatch, ocr, [_contract(12)], _DISPUTE_CLAUSES)["extracted_fields"]
    assert {c.args[1] for c in ocr.await_args_list} == {1, 2, 3, 4, 5}
    line = _breach_line(fields)
    assert "第6–12页未识别" in fields["breach_interest_rate_text"]["src"].replace("第3、6–12页", "第6–12页")
    if failed_page:
        assert f"（《{_NAME}》第{failed_page}页因识别失败没有读到，请查看上传材料）" in line and "利率" not in line
        assert "第3、6–12页未识别" in fields["breach_clause_text"]["src"]
    else:
        assert LPR_INTEREST_BASIS in line


def test_blank_page_is_not_a_failure(monkeypatch):
    # 其余页都读到、只有一页空白：照旧按未约定写
    fields = _run(monkeypatch, _ocr(set(), {4: "图中没有任何文字内容。"}), [_contract()]).get("extracted_fields", {})
    assert LPR_INTEREST_BASIS in _breach_line(fields)


_PAYMENT_PAGE = _PAYMENT + _FULL_PAGE


@pytest.mark.parametrize(
    ("lines", "text"),
    [
        (35, "- 3 -"),
        (35, "逾期付款"),
        (35, "合同编号：XG-2099-018　第3页　共4页"),  # 只认出页眉，字数过了 20 个
        (4, "- 3 -"),  # 条款部分的末页，只印了几行
        (6, "第3页 共4页"),
    ],
)
def test_page_not_fully_recognized_counts_as_failed(monkeypatch, lines, text):
    # 第 3 页认出的字与页面上的字迹对不上：重试一次还是这样，不能说合同没约定，也不能说全文读完
    ocr = _ocr(set(), {2: _PAYMENT_PAGE, 3: text}, rest=_FULL_PAGE)
    out = _run(monkeypatch, ocr, [_contract(pdf=_pdf([35, 35, lines, 35]))], _PAYMENT_CLAUSES)
    fields = out["extracted_fields"]
    assert [c.args[1] for c in ocr.await_args_list].count(3) == 2
    assert read_and_unread(out["files"][0]) == ([1, 2, 4], [3])
    line = _breach_line(fields)
    assert "第3页因识别失败没有读到" in line and "利率" not in line
    assert "全文读完" not in fields["breach_interest_rate_text"]["src"]


@pytest.mark.parametrize("text", ["合同协议书", "- 3 -", "图中没有任何文字内容。"])
def test_divider_page_is_not_a_failure(monkeypatch, text):
    # 分隔页、空白页本来就没几个字：不重试，照旧按未约定写
    ocr = _ocr(set(), {2: _PAYMENT_PAGE, 3: text}, rest=_FULL_PAGE)
    fields = _run(monkeypatch, ocr, [_contract(pdf=_pdf([35, 35, 2, 35]))], _PAYMENT_CLAUSES)["extracted_fields"]
    assert ocr.await_count == 4
    assert LPR_INTEREST_BASIS in _breach_line(fields)


def test_partly_read_page_in_the_clause_part_is_not_read_by_toc(monkeypatch):
    # 按目录估出的条款页里有一页没认全：不能说条款部分读完了
    monkeypatch.setattr(nodes_mod, "toc_priority_pages", lambda _pages, _total, _targets: [1, 2])
    ocr = _ocr(set(), {2: "- 2 -"}, rest=_FULL_PAGE)
    fields = _run(monkeypatch, ocr, [_contract(pdf=_pdf([35] * 4))])["extracted_fields"]
    assert "第2页因识别失败没有读到" in _breach_line(fields)


def test_head_page_with_only_a_page_number_counts_as_failed(monkeypatch):
    # 认本案合同时识别过的第 1 页没认全：不再重复识别，但同样算没读到
    head = [{"page": 1, "text": "- 1 -", "partial": True}, {"page": 2, "text": _PAYMENT}]
    file = {**_contract(), "head_pages": head}
    fields = _run(monkeypatch, _ocr(set()), [file], _PAYMENT_CLAUSES)["extracted_fields"]
    assert "第1页因识别失败没有读到" in _breach_line(fields)


def _flaky(bad: dict[int, str | Exception], good: str) -> AsyncMock:
    """这些页第一次按 bad 返回 / 抛错，第二次返回 good；其余页正常。"""
    seen: set[int] = set()

    async def fake(_pdf, n):
        if n in bad and n not in seen:
            seen.add(n)
            if isinstance(bad[n], Exception):
                raise bad[n]
            return bad[n]
        return good if n in bad else _FULL_PAGE

    return AsyncMock(side_effect=fake)


@pytest.mark.parametrize("first", [TimeoutError("超时"), RuntimeError("服务出错"), "", "- 3 -"])
def test_failed_page_is_retried_once(monkeypatch, first):
    ocr = _flaky({3: first}, _PAYMENT_PAGE)
    out = _run(monkeypatch, ocr, [_contract(pdf=_pdf([35] * 4))], _PAYMENT_CLAUSES)
    assert out["files"][0]["pages"][2] == {"page": 3, "text": _PAYMENT_PAGE}
    assert ocr.await_count == 5 and out["ocr_pages_used"] == 4  # 重试不占页数预算
    assert LPR_INTEREST_BASIS in _breach_line(out["extracted_fields"])


def test_single_page_batch_is_retried(monkeypatch):
    # 最后一批只有第 6 页：这一页超时不等于服务不可用，照样重试
    out = _run(monkeypatch, _flaky({6: TimeoutError("超时")}, _PAYMENT), [_contract(6)])
    assert [p["page"] for p in out["files"][0]["pages"]] == [1, 2, 3, 4, 5, 6]


def test_dead_batch_is_not_retried(monkeypatch):
    ocr = _ocr({1, 2, 3, 4})
    _run(monkeypatch, ocr, [_contract()])
    assert ocr.await_count == 4


def test_retry_that_reads_less_keeps_the_first_result(monkeypatch):
    texts = iter(["附件三　报价单", ""])

    async def fake(_pdf, n):
        return next(texts) if n == 3 else _FULL_PAGE

    monkeypatch.setattr(nodes_mod, "ocr_page", fake)
    pages = asyncio.run(nodes_mod._ocr_batch(_pdf([35] * 3), [1, 2, 3]))
    assert pages[2] == {"page": 3, "text": "附件三　报价单", "partial": True}


_DELAY_ONLY = "甲方逾期付款的，则交货期相应顺延。"


@pytest.mark.parametrize(
    ("clause", "read"),
    [
        (_DELAY_ONLY, False),
        ("甲方逾期付款的，乙方有权停工；乙方逾期完工的，每日按合同总价的0.05%支付违约金", False),
        ("乙方逾期完工的，每日按合同总价的0.05%向甲方支付违约金", False),
        ("乙方逾期交货的，按同期贷款利率向甲方支付利息", False),
        ("乙方逾期交货的，应向甲方支付10,000元违约金", False),
        ("乙方逾期交货的，甲方还要求支付违约金10,000元", False),
        ("乙方逾期交货造成损失10,000元以上的，甲方应支付货款并扣除违约金", False),
        ("经向乙方催告后仍未交货的，甲方有权要求支付违约金10,000元", False),
        ("支付乙方预付款后仍未交货的，甲方有权要求支付违约金10,000元", False),
        ("因拖欠乙方工人工资造成停工的，甲方有权要求支付违约金10,000元", False),
        ("因拖欠乙方工人工资造成停工的，甲方有权要求支付违约金10000元", False),
        ("拖欠乙方分包单位工程款的，甲方有权要求支付违约金10,000元", False),
        ("拖欠乙方分包单位工程款的，甲方有权要求支付违约金10000元", False),
        # 由甲方要求 / 扣除违约金的，不看写的是什么违约（#593）
        ("乙方逾期交货的，甲方应扣除违约金", False),
        ("乙方未按甲方要求交货的，甲方有权要求支付违约金10000元", False),
        ("支付乙方预付款10000元后仍未交货的，甲方有权要求支付违约金", False),
        ("拖欠乙方工人工资达到10000元的，甲方有权要求支付违约金", False),
        ("甲方逾期付款的，应承担违约责任", True),
        ("甲方逾期付款的，乙方有权要求甲方赔偿损失", True),
    ],
)
def test_clause_without_any_payment_does_not_hide_the_failed_page(monkeypatch, clause, read):
    # 违约责任那一条在没读到的第 3 页上，模型拿别处一句「交货期顺延」当违约条款：仍算没读到
    got = {"breach_clause_text": {"value": clause, "src": f"《{_NAME}》第2页"}}
    fields = _run(monkeypatch, _ocr({3}, {2: _PAYMENT}), [_contract()], {**_PAYMENT_CLAUSES, **got})["extracted_fields"]
    line = _breach_line(fields)
    assert (LPR_INTEREST_BASIS in line) == read
    assert "第3页因识别失败没有读到" in (fields["interest_rate_basis"]["src"] if read else line)
    assert clause.startswith(fields["breach_clause_text"]["value"])  # 抽到的原文照旧给律师看（乙方的那句抽取时已去掉）
    if not read:
        assert "违约金" not in line and "依据合同" not in line  # 乙方的违约金不引用、不当成甲方的
        assert "抽到的条款没写甲方逾期付款要付什么" in fields["interest_term"]["src"]
        assert "没有读到" in fields["breach_clause_sentence"]["src"]


def test_plaintiff_rate_does_not_hide_the_failed_page(monkeypatch):
    # 连费率也抽了乙方那句的（#569）：甲方逾期付款的约定可能在没读到的第 3 页上，照样留【待补充】，抽到的费率留给律师看
    src = f"《{_NAME}》第2页"
    got = {
        "breach_clause_text": {"value": "乙方逾期完工的，每日按合同总价的0.05%向甲方支付违约金", "src": src},
        "breach_interest_rate_text": {"value": "每日按合同总价的0.05%", "src": src},
    }
    fields = _run(monkeypatch, _ocr({3}, {2: _PAYMENT}), [_contract()], {**_PAYMENT_CLAUSES, **got})["extracted_fields"]
    line = _breach_line(fields)
    assert "第3页因识别失败没有读到" in line
    assert LPR_INTEREST_BASIS not in line and "违约金" not in line and "0.05%" not in line
    assert fields["breach_interest_rate_text"]["value"] == "每日按合同总价的0.05%"


def test_plaintiff_rate_is_left_to_the_lawyer_when_only_the_toc_clauses_were_read(monkeypatch):
    # 按目录读完了条款部分、其余页因页数上限没读到：抽没抽出乙方那句的费率，都留【待补充】并写明原因
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_TOTAL_OCR_PAGES", 5)
    monkeypatch.setattr(nodes_mod, "toc_priority_pages", lambda _pages, _total, _targets: [1, 2])
    src = f"《{_NAME}》第2页"
    clause = {"breach_clause_text": {"value": "乙方逾期完工的，每日按合同总价的0.05%向甲方支付违约金", "src": src}}
    rate = {"breach_interest_rate_text": {"value": "每日按合同总价的0.05%", "src": src}}
    for got in (clause, {**clause, **rate}):
        fields = _run(monkeypatch, _ocr(set()), [_contract(9)], got)["extracted_fields"]
        assert fields["breach_interest_rate_text"]["value"] == (rate["breach_interest_rate_text"]["value"] if len(got) > 1 else None)
        assert OCR_BUDGET_HINT in fields["breach_interest_rate_text"]["src"]
        assert ("费率没写明是甲方逾期付款的，没有采用" in fields["breach_interest_rate_text"]["src"]) == (len(got) > 1)  # 不断言是乙方的
        line = _breach_line(fields)
        assert f"【待补充】（{OCR_BUDGET_HINT}" in line and "0.05%" not in line and "利率" not in line
        for key in ("interest_term", "interest_rate_basis"):
            assert fields[key]["value"] is None and OCR_BUDGET_HINT in fields[key]["src"]


def test_clause_without_any_payment_does_not_hide_unread_pages(monkeypatch):
    # 页数用完没读完的同理
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_TOTAL_OCR_PAGES", 5)
    got = {"breach_clause_text": {"value": _DELAY_ONLY, "src": f"《{_NAME}》第2页"}}
    line = _breach_line(_run(monkeypatch, _ocr(set()), [_contract(9)], got)["extracted_fields"])
    assert f"【待补充】（{OCR_BUDGET_HINT}" in line and "利率" not in line


def test_clause_without_any_payment_is_not_agreed_when_all_pages_were_read(monkeypatch):
    got = {"breach_clause_text": {"value": _DELAY_ONLY, "src": f"《{_NAME}》第2页"}}
    assert LPR_INTEREST_BASIS in _breach_line(_run(monkeypatch, _ocr(set()), [_contract()], got)["extracted_fields"])


def test_lost_upload_is_not_written_as_not_agreed(monkeypatch):
    ocr = _ocr(set())
    fields = _run(monkeypatch, ocr, [_contract(stored=False)])["extracted_fields"]
    ocr.assert_not_awaited()
    assert f"《{_NAME}》第1–4页因上传材料取不到没有读到" in _breach_line(fields)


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
    assert OCR_BUDGET_HINT in derived_fields.payment_cite_text_field(fields)["src"]
    line = _breach_line(fields)
    assert f"【待补充】（《{_NAME}》第3页因识别失败没有读到；{OCR_BUDGET_HINT}，请查看上传材料）" in line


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


def test_dispute_page_read_only_for_counting_is_not_absent(monkeypatch):
    # 没有识别失败：读完第 1–5 页就停、争议条款没抽到；之后补读台数才读到第 6–8 页，条款没有再抽
    ocr = _ocr(set(), {2: _PAYMENT, 4: _DISPUTE})
    out = _run(monkeypatch, ocr, [_contract(8)], _PAYMENT_CLAUSES)
    fields, files = out["extracted_fields"], out["files"]
    assert ocr.await_count == 5
    asyncio.run(_reread(monkeypatch, files))
    assert len(files[0]["pages"]) == 8
    mark_dispute_absent(fields, files)
    assert "全文读完" not in str(fields.get("dispute_clause_text"))


def test_sign_date_court_and_split_clause_name_the_failed_page(monkeypatch):
    clause = {"breach_clause_text": {"value": "甲方逾期付款的，应按下列标准支付逾期付款利息", "src": f"《{_NAME}》"}}
    fields = _run(monkeypatch, _ocr({3}, {2: _PAYMENT}), [_contract()], {**_PAYMENT_CLAUSES, **clause})["extracted_fields"]
    apply_derived_fields(fields)
    failed = f"《{_NAME}》第3页因识别失败没有读到"
    for key in ("contract_sign_date", "court_district", "interest_rate_basis"):
        assert failed in fields[key]["src"], key
    assert fields["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS and "待核实" in fields["interest_rate_basis"]["src"]


def test_pages_beyond_the_limit_are_listed_after_a_dead_batch(monkeypatch):
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_TOTAL_OCR_PAGES", 10)
    fields = _run(monkeypatch, _ocr(set(range(1, 81))), [_contract(80)])["extracted_fields"]
    assert "第1–80页因识别失败没有读到" in fields["breach_interest_rate_text"]["src"]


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
    assert f"（《{_NAME}》第2页因识别失败没有读到；《虚构补充合同.pdf》第2页因识别失败没有读到，请查看上传材料）" in _breach_line(fields)


def test_failure_note_round_trip():
    two = f"{page_failure_note('甲.pdf', [3, 4, 8])}；{page_failure_note('乙.pdf', [], lost=True)}，请查看"
    assert page_failures(two) == "《甲.pdf》第3–4、8页因识别失败没有读到；《乙.pdf》全部页因上传材料取不到没有读到"
    assert page_failures("《虚构合同.pdf》第3页") == page_failures(None) == ""


@pytest.mark.parametrize(
    ("name", "shown"),
    [("《虚构安装合同》扫描件.pdf", "〈虚构安装合同〉扫描件.pdf"), ("虚构《安装》合同》.pdf", "虚构〈安装〉合同〉.pdf")],
)
def test_filename_with_title_marks_still_names_the_failed_page(monkeypatch, name, shown):
    # 文件名自带书名号：提示整句仍要认得出来，不能悄悄写 LPR
    note = f"《{shown}》第3页因识别失败没有读到"
    assert page_failures(f"《{name}》合同第1页已识别（其中{page_failure_note(name, [3])}）") == note
    fields = _run(monkeypatch, _ocr({3}), [{**_contract(), "filename": name}])["extracted_fields"]
    line = _breach_line(fields)
    assert f"【待补充】（{note}，请查看上传材料）" in line and "利率" not in line
