# 扫描主合同按需 OCR 后仍没有甲方逾期付款违约条款时，违约条款字段出处的写法（#344）。
# 上传阶段模型写的「扫描件暂未识别」要换掉：全文读完 →「合同已全文读完，未见甲方逾期付款违约条款」；找到目标条款
# 就停了（不论找的是违约还是付款 / 争议条款）→「合同第1–5页已识别，……；第6–25页未识别，待核实」，超时、返回空、
# 只回来页码的页也列进未识别。没有提前停（某一批整批失败、读到最后仍有页没读到）、页数上限、按目录读完、违约条款
# 原文已抽到的照旧不改。OCR 与 LLM 一律打桩，材料为虚构数据。
import asyncio
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.services import file_store
from app.services.clause_absence import BREACH_ABSENT_NOTE, mark_breach_absent
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import (
    OCR_BUDGET_HINT,
    TOC_CLAUSES_READ_NOTE,
    apply_derived_fields,
)
from app.services.extraction import (
    RETENTION_CLAUSE_DROPPED_NOTE,
    SELLER_RATE_DROPPED_NOTE,
)
from app.services.page_reads import format_page_ranges

_NAME = "虚构安装合同.pdf"
_UNREAD = f"《{_NAME}》为扫描件暂未识别（OCR识别，请核实）"
_ABSENT = f"《{_NAME}》{BREACH_ABSENT_NOTE}"
_BREACH_KEYS = ("breach_clause_text", "breach_interest_rate_text", "breach_interest_clause_location")

# OCR 读出的合同正文：有付款、争议条款，违约责任只写了乙方的，没有甲方逾期付款的约定
_PAGES = {
    1: "电梯安装合同\n甲方：虚构置业有限公司\n乙方：虚构电梯安装有限公司",
    2: "第五条　付款：验收合格后３０日内，甲方支付合同总价的９５％；余款５％为质保金。",
    3: "第六条　乙方逾期完工的，每逾期一日按合同总价的万分之三向甲方支付违约金。",
    4: "第八条　争议：协商不成的，向工程所在地人民法院起诉。\n（以下无正文）",
}
# 已识别的页按 `page_reads.known_pages` 的严格口径算：至少 SCANNED_PAGE_TEXT_THRESHOLD（20）个字，只有页码的页不算读到
_LONG = "第一条　工程概况：虚构小区１＃楼电梯两台的安装、调试及验收。"
_CLAUSES = {
    "payment_clause_location": {"value": "第五条", "src": f"《{_NAME}》"},
    "payment_clause_text": {"value": "验收合格后３０日内，甲方支付合同总价的９５％", "src": f"《{_NAME}》"},
    "dispute_clause_location": {"value": "第八条", "src": f"《{_NAME}》"},
    "dispute_clause_text": {"value": "协商不成的，向工程所在地人民法院起诉", "src": f"《{_NAME}》"},
}


def _scanned(page_count: int = 4, name: str = _NAME, kind: str = "合同") -> dict:
    return {
        "filename": name,
        "identified_type": kind,
        "is_scanned": True,
        "text": "",
        "pages": [],
        "page_count": page_count,
        "file_id": file_store.put(f"%PDF-{name}".encode()),
    }


def _upload_fields() -> dict:
    """上传阶段的抽取结果：扫描合同还没正文，违约条款三个字段出处是模型写的「暂未识别」。"""
    return {
        "total_amount": {"value": 100000, "src": "《虚构审批表.pdf》"},
        "payment_clause_text": {"value": None, "src": _UNREAD},
        "dispute_clause_text": {"value": None, "src": _UNREAD},
        **{k: {"value": None, "src": _UNREAD} for k in _BREACH_KEYS},
    }


def _run(monkeypatch, ocr, files=None, fields=None, clauses=_CLAUSES) -> dict:
    monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    monkeypatch.setattr(nodes_mod, "_extract_clauses", AsyncMock(return_value=clauses))
    state = {"files": files or [_scanned()], "extracted_fields": fields or _upload_fields()}
    return asyncio.run(nodes_mod.ocr_augment_node(state))


async def _ocr_all(_pdf, n):
    return _PAGES.get(n, "附件：电梯技术参数表")


def test_scanned_contract_fully_read_without_breach_clause(monkeypatch):
    out = _run(monkeypatch, AsyncMock(side_effect=_ocr_all))
    fields = out["extracted_fields"]
    assert out["ocr_pages_used"] == 4
    for key in _BREACH_KEYS:
        assert fields[key]["value"] is None
        assert fields[key]["src"] == _ABSENT
    # 派生规则与起诉状写法不变：按合同未约定写逾期付款利息 + 一年期 LPR
    apply_derived_fields(fields)
    assert fields["interest_term"]["value"] == "逾期付款利息"
    assert fields["interest_term"]["src"] == "合同未约定甲方逾期付款违约金"
    assert fields["interest_rate_basis"]["src"] == "常规话术（合同未约定甲方逾期付款利率）"
    breach_line = next(ln for ln in render_complaint(fields).splitlines() if "被告逾期支付合同款已构成违约" in ln)
    assert "逾期付款利息" in breach_line and "一年期贷款市场报价利率" in breach_line


def test_targets_found_in_last_batch_lists_timed_out_page(monkeypatch):
    # 4 页合同第一批就读完、付款 / 争议 / 签章页都找到了：也是因找到目标而停，超时的第 3 页列进未识别
    async def ocr(_pdf, n):
        if n == 3:
            raise TimeoutError("第 3 页 OCR 超时")
        return _PAGES[n]

    fields = _run(monkeypatch, AsyncMock(side_effect=ocr))["extracted_fields"]
    for key in _BREACH_KEYS:
        assert fields[key]["src"] == f"《{_NAME}》合同第1–2、4页已识别，未见甲方逾期付款违约条款；第3页未识别，待核实（其中《{_NAME}》第3页因识别失败没有读到）"


def test_budget_hit_keeps_budget_hint(monkeypatch):
    # 前 10 页都没有条款正文，读到上限仍有 30 页没读
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_TOTAL_OCR_PAGES", 10)
    out = _run(monkeypatch, AsyncMock(return_value="附件：电梯技术参数表"), files=[_scanned(page_count=40)])
    fields = out["extracted_fields"]
    assert out["ocr_pages_used"] == 10
    assert OCR_BUDGET_HINT in fields["breach_interest_rate_text"]["src"]
    assert all(BREACH_ABSENT_NOTE not in fields[k]["src"] for k in _BREACH_KEYS)


def test_breach_clause_extracted_without_rate_is_not_absent(monkeypatch):
    # 违约条款原文已抽到、只差利率：不是「没有违约条款」，照旧
    clause = {"value": "甲方逾期付款的，应支付逾期付款利息。", "src": f"《{_NAME}》"}
    fields = _run(monkeypatch, AsyncMock(side_effect=_ocr_all), clauses={**_CLAUSES, "breach_clause_text": clause})[
        "extracted_fields"
    ]
    assert fields["breach_clause_text"]["value"] == "甲方逾期付款的，应支付逾期付款利息。"
    assert fields["breach_interest_rate_text"]["src"] == _UNREAD


def test_every_main_contract_named():
    text = {"filename": "虚构补充合同.pdf", "identified_type": "合同", "is_scanned": False, "text": "第一条　总则……"}
    scanned = dict(_scanned(page_count=2), pages=[{"page": 1, "text": _LONG}, {"page": 2, "text": _LONG}])
    fields = _upload_fields()
    assert mark_breach_absent(fields, [text, scanned])
    assert fields["breach_clause_text"]["src"] == f"《虚构补充合同.pdf》、《{_NAME}》{BREACH_ABSENT_NOTE}"
    assert not mark_breach_absent(fields, [text, scanned])  # 已改过：不算改动


def test_other_cases_left_unchanged():
    full = dict(_scanned(page_count=2), pages=[{"page": 1, "text": _LONG}, {"page": 2, "text": _LONG}])
    half = dict(full, pages=[{"page": 1, "text": _LONG}])

    def marked(files, **override) -> bool:
        fields = {**_upload_fields(), **override}
        return mark_breach_absent(fields, files)

    assert marked([full])
    assert not marked([])  # 没有主合同
    # 主合同都是文字版：上传阶段模型已读过全文，保留它写的出处
    assert not marked([{"filename": "虚构合同.pdf", "identified_type": "合同", "is_scanned": False, "text": "第一条　总则"}])
    assert not marked([full, dict(half, filename="虚构合同二.pdf")])  # 有一份没读完
    # 扫描的战略合同可能补出违约条款：没读完不下结论
    assert not marked([full, dict(half, filename="虚构战略合同.pdf", identified_type="战略合同")])
    assert marked([full, dict(full, filename="虚构战略合同.pdf", identified_type="战略合同")])
    toc = f"{TOC_CLAUSES_READ_NOTE}，未见甲方逾期付款违约条款；合同其余页（技术规范等）未全部识别，待核实"
    assert not marked([full], breach_interest_rate_text={"value": None, "src": toc})
    dropped = {"value": None, "raw_value": "乙方逾期交货每日万分之三", "src": f"《{_NAME}》第3页{SELLER_RATE_DROPPED_NOTE}"}
    assert not marked([full], breach_interest_rate_text=dropped)
    assert not marked([full], breach_interest_clause_location={"value": "第九条", "src": f"《{_NAME}》"})


# ── 找到目标条款就停（25 页的扫描合同读了第 1–5 页）────────────────────────────────
# 付款、争议条款和签章页都已从别处读到，只剩违约条款这个目标：第 3 页只有乙方的逾期支付违约金，
# 正文特征认作违约条款已找到，第一批读完即停；抽取认不出甲方逾期付款的约定
_STOP_PAGES = {
    1: "电梯安装合同\n甲方：虚构置业有限公司\n乙方：虚构电梯安装有限公司",
    2: "第五条　付款：验收合格后３０日内，甲方支付合同总价的９５％。",
    3: "第六条　违约责任：乙方逾期支付农民工工资的，按每日万分之三向甲方支付违约金。",
    4: "第七条　争议：协商不成的，向工程所在地人民法院起诉。",
    5: "第八条　其他：本合同一式肆份，甲乙双方各执贰份，自双方盖章之日起生效。",
}


def _breach_only_fields() -> dict:
    return {
        "total_amount": {"value": 100000, "src": "《虚构审批表.pdf》"},
        "contract_sign_date": {"value": "2024年3月5日", "src": f"《{_NAME}》盖章页"},
        "contract_party_b": {"value": "虚构电梯安装有限公司", "src": f"《{_NAME}》盖章页"},
        **{k: dict(v, src=f"《{_NAME}》") for k, v in _CLAUSES.items()},
        **{k: {"value": None, "src": _UNREAD} for k in _BREACH_KEYS},
    }


def test_stopped_at_breach_page_lists_unread_pages(monkeypatch):
    async def ocr(_pdf, n):
        return _STOP_PAGES.get(n, "附件：电梯技术参数表")

    out = _run(monkeypatch, AsyncMock(side_effect=ocr), files=[_scanned(page_count=25)], fields=_breach_only_fields(),
               clauses={})
    fields = out["extracted_fields"]
    assert out["ocr_pages_used"] == 5
    want = f"《{_NAME}》合同第1–5页已识别，未见甲方逾期付款违约条款；第6–25页未识别，待核实"
    for key in _BREACH_KEYS:
        assert fields[key]["value"] is None
        assert fields[key]["src"] == want
    # 派生规则与起诉状写法不变
    apply_derived_fields(fields)
    assert fields["interest_term"]["value"] == "逾期付款利息"
    assert fields["interest_term"]["src"] == "合同未约定甲方逾期付款违约金"
    assert fields["interest_rate_basis"]["src"] == "常规话术（合同未约定甲方逾期付款利率）"
    breach_line = next(ln for ln in render_complaint(fields).splitlines() if "被告逾期支付合同款已构成违约" in ln)
    assert "逾期付款利息" in breach_line and "一年期贷款市场报价利率" in breach_line


def test_stopped_with_timed_out_page_lists_it_as_unread(monkeypatch):
    # 第 2 页超时没读到：因找到目标而停，超时的页同停下后没去读的页一样列进未识别（维护者决定，2026-12-22）
    async def ocr(_pdf, n):
        if n == 2:
            raise TimeoutError("第 2 页 OCR 超时")
        return _STOP_PAGES.get(n, "附件：电梯技术参数表")

    out = _run(monkeypatch, AsyncMock(side_effect=ocr), files=[_scanned(page_count=25)], fields=_breach_only_fields(),
               clauses={})
    for key in _BREACH_KEYS:
        assert out["extracted_fields"][key]["src"] == (
            f"《{_NAME}》合同第1、3–5页已识别，未见甲方逾期付款违约条款；第2、6–25页未识别，待核实（其中《{_NAME}》第2页因识别失败没有读到）"
        )


def test_first_batch_all_failed_keeps_upload_src(monkeypatch):
    # 第一批整批识别失败：OCR 不可用而停，不是因找到目标而停 → 不写「未见违约条款」；费率出处写明识别失败（#406），另两个整句不改
    out = _run(monkeypatch, AsyncMock(side_effect=TimeoutError("OCR 超时")), files=[_scanned(page_count=25)],
               fields=_breach_only_fields(), clauses={})
    fields = out["extracted_fields"]
    for key in _BREACH_KEYS:
        if key != "breach_interest_rate_text":
            assert fields[key]["src"] == _UNREAD
    assert fields["breach_interest_rate_text"]["src"] == (
        f"《{_NAME}》第1–25页因识别失败没有读到，合同可能未读完，未读到此条款，请查看合同材料"
    )


def test_read_to_end_with_short_page_keeps_upload_src(monkeypatch):
    # 只剩违约条款这个目标、合同里没有违约条款正文：一直读到最后一页，没有提前停；第 6 页只回来页码 → 整句不改
    async def ocr(_pdf, n):
        return "- 6 -" if n == 6 else _PAGES.get(n, "附件：电梯技术参数表，额定载重量一千千克。")

    out = _run(monkeypatch, AsyncMock(side_effect=ocr), files=[_scanned(page_count=6)], fields=_breach_only_fields(),
               clauses={})
    assert out["ocr_pages_used"] == 6
    for key in _BREACH_KEYS:
        assert out["extracted_fields"][key]["src"] == _UNREAD


def test_stopped_for_payment_and_dispute_lists_pages(monkeypatch):
    # 付款、争议条款也缺：违约条款不是停止目标，读到付款、争议条款（第 2、4 页）就停，从没去找违约条款，照样按页码写
    fields = _breach_only_fields()
    for key in _CLAUSES:
        fields[key] = {"value": None, "src": _UNREAD}

    async def ocr(_pdf, n):
        return {3: "第六条　工期：自进场之日起九十日内完成安装。"}.get(n) or _STOP_PAGES.get(n, "附件：电梯技术参数表")

    out = _run(monkeypatch, AsyncMock(side_effect=ocr), files=[_scanned(page_count=25)], fields=fields)
    got = out["extracted_fields"]
    assert out["ocr_pages_used"] == 5
    assert got["payment_clause_text"]["value"] == _CLAUSES["payment_clause_text"]["value"]
    for key in _BREACH_KEYS:
        assert got[key]["value"] is None
        assert got[key]["src"] == f"《{_NAME}》合同第1–5页已识别，未见甲方逾期付款违约条款；第6–25页未识别，待核实"


@pytest.mark.parametrize("rate", [None, "每逾期一日按合同总价的万分之三"])
def test_stopped_with_only_the_plaintiffs_penalty_lists_unread_pages(monkeypatch, rate):
    # 找到付款、争议条款就停，抽到的违约条款只写了乙方的：照旧按未约定写，没识别的页接在条款原文的出处后面，值不动
    fields = _breach_only_fields()
    for key in _CLAUSES:
        fields[key] = {"value": None, "src": _UNREAD}
    clause = "乙方逾期完工的，每逾期一日按合同总价的万分之三向甲方支付违约金。"
    got = {"breach_clause_text": {"value": clause, "src": f"《{_NAME}》"}}
    if rate:
        got["breach_interest_rate_text"] = {"value": rate, "src": f"《{_NAME}》"}

    async def ocr(_pdf, n):
        return {3: _PAGES[3]}.get(n) or _STOP_PAGES.get(n, "附件：电梯技术参数表")

    out = _run(monkeypatch, AsyncMock(side_effect=ocr), files=[_scanned(page_count=9)], fields=fields,
               clauses={**_CLAUSES, **got})
    fields = out["extracted_fields"]
    assert out["ocr_pages_used"] == 5
    node = fields["breach_clause_text"]
    assert node["value"] == clause and node["src"].startswith(f"《{_NAME}》")
    assert node["src"].endswith(f"；《{_NAME}》合同第1–5页已识别，未见甲方逾期付款违约条款；第6–9页未识别，待核实")
    assert (fields["breach_interest_rate_text"]["value"] or None) == rate
    apply_derived_fields(fields)
    assert fields["interest_term"]["value"] == "逾期付款利息" and "只写了乙方" in fields["interest_term"]["src"]


def test_read_pages_listed_as_ranges():
    # 按目录先读了后面的条款页：已识别的页不连续，照样按区间列
    f = dict(_scanned(page_count=12), pages=[{"page": n, "text": _LONG} for n in (1, 2, 3, 9, 10)])
    fields = _upload_fields()
    assert mark_breach_absent(fields, [f], {f["file_id"]})
    assert fields["breach_clause_text"]["src"] == (
        f"《{_NAME}》合同第1–3、9–10页已识别，未见甲方逾期付款违约条款；第4–8、11–12页未识别，待核实"
    )
    # 不是因找到目标而停的（没有记进 stopped_early）：不改
    fields = _upload_fields()
    assert not mark_breach_absent(fields, [f], set())


def test_each_main_contract_written_separately():
    full = dict(_scanned(page_count=2, name="虚构补充合同.pdf"),
                pages=[{"page": 1, "text": _LONG}, {"page": 2, "text": _LONG}])
    part = dict(_scanned(page_count=25), pages=[{"page": n, "text": _STOP_PAGES[n]} for n in (1, 2, 3, 4, 5)])
    fields = _upload_fields()
    assert mark_breach_absent(fields, [full, part], {part["file_id"]})
    assert fields["breach_interest_rate_text"]["src"] == (
        f"《虚构补充合同.pdf》{BREACH_ABSENT_NOTE}；"
        f"《{_NAME}》合同第1–5页已识别，未见甲方逾期付款违约条款；第6–25页未识别，待核实"
    )


def test_page_ranges():
    assert format_page_ranges([21, 22, 23, 24, 25, 3]) == "3、21–25"
    assert format_page_ranges([7, 8]) == "7–8"
    assert format_page_ranges([5, 9]) == "5、9"


def test_page_with_only_page_number_listed_as_unread(monkeypatch):
    # 第 5 页 OCR 只回来页码「- 5 -」：不算读到（known_pages 严格口径，与 fully_read 同），列进未识别
    async def ocr(_pdf, n):
        return "- 5 -" if n == 5 else _STOP_PAGES.get(n, "附件：电梯技术参数表")

    out = _run(monkeypatch, AsyncMock(side_effect=ocr), files=[_scanned(page_count=25)], fields=_breach_only_fields(),
               clauses={})
    for key in _BREACH_KEYS:
        assert out["extracted_fields"][key]["src"] == (
            f"《{_NAME}》合同第1–4页已识别，未见甲方逾期付款违约条款；第5–25页未识别，待核实"
        )


def test_page_returned_empty_listed_as_unread(monkeypatch):
    # 第 5 页 OCR 返回空串、页面又判断不了是不是空白：按识别失败处理（#406），列进未识别
    async def ocr(_pdf, n):
        return "" if n == 5 else _STOP_PAGES.get(n, "附件：电梯技术参数表")

    out = _run(monkeypatch, AsyncMock(side_effect=ocr), files=[_scanned(page_count=25)], fields=_breach_only_fields(),
               clauses={})
    for key in _BREACH_KEYS:
        assert out["extracted_fields"][key]["src"] == (
            f"《{_NAME}》合同第1–4页已识别，未见甲方逾期付款违约条款；第5–25页未识别，待核实（其中《{_NAME}》第5页因识别失败没有读到）"
        )


# 违约条款其实是逾期返还保修款的约定：apply_rule_guards 清空违约三字段并写明缘由，全文读完、提前停都不能盖掉
_RETENTION_CLAUSE = {
    "breach_interest_clause_location": {"value": "第九条", "src": f"《{_NAME}》"},
    "breach_clause_text": {"value": "甲方未按时返还保修款的，按同期银行存款利率支付利息。", "src": f"《{_NAME}》"},
    "breach_interest_rate_text": {"value": "同期银行存款利率", "src": f"《{_NAME}》"},
}


def test_retention_clause_reason_kept_when_fully_read(monkeypatch):
    fields = _run(monkeypatch, AsyncMock(side_effect=_ocr_all), clauses={**_CLAUSES, **_RETENTION_CLAUSE})[
        "extracted_fields"
    ]
    for key in _BREACH_KEYS:
        assert fields[key]["value"] is None and fields[key]["src"] == RETENTION_CLAUSE_DROPPED_NOTE


def test_retention_clause_reason_kept_when_stopped_early(monkeypatch):
    async def ocr(_pdf, n):
        return _STOP_PAGES.get(n, "附件：电梯技术参数表")

    out = _run(monkeypatch, AsyncMock(side_effect=ocr), files=[_scanned(page_count=25)], fields=_breach_only_fields(),
               clauses=_RETENTION_CLAUSE)
    assert out["ocr_pages_used"] == 5
    for key in _BREACH_KEYS:
        node = out["extracted_fields"][key]
        assert node["value"] is None and node["src"] == RETENTION_CLAUSE_DROPPED_NOTE
