# 争议条款转引战略合同时以战略合作合同原文为准，补充协议只作确认（确认单（六）第 5 题，#141）。虚构材料。
import asyncio
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.agent.nodes import _clause_ocr_targets
from app.services import file_store
from app.services.extraction import (
    STRATEGIC_ORIGINAL_NOTE,
    is_strategic_supplement,
    mark_strategic_supplement,
    prefer_strategic_original,
)
from app.services.validators import run_all_checks

ORIGINAL = {"filename": "虚构战略合作合同.pdf", "identified_type": "战略合同", "text": "战略合作合同", "is_scanned": False}
SUPPLEMENT = {
    "filename": "虚构战略合作协议补充协议（七）.pdf", "identified_type": "战略合同", "text": "补充协议", "is_scanned": False,
}
MAIN = {
    "filename": "虚构买卖合同.pdf", "identified_type": "合同", "is_scanned": True, "file_id": "m",
    "pages": [{"page": 1, "text": "合同首页"}, {"page": 3, "text": "2、争议的解决按战略合同执行。"}],
}


def _dispute(filename, loc="第2条及战略合同第三条"):
    return {
        "dispute_clause_text": {"value": "提交虚构仲裁委员会仲裁", "src": f"《{filename}》"},
        "dispute_clause_location": {"value": loc, "src": f"《{filename}》"},
    }


def test_supplement_detected_by_title():
    assert is_strategic_supplement(SUPPLEMENT)
    assert not is_strategic_supplement(ORIGINAL)
    assert is_strategic_supplement({**ORIGINAL, "filename": "a.pdf", "text": "战略合作协议补充协议\n…"})
    assert is_strategic_supplement({**ORIGINAL, "filename": "虚构战略合作合同补充合同.pdf"})
    # 只有类型为战略合同的才算：本案合同的补充协议另按补充协议规则
    assert not is_strategic_supplement({**SUPPLEMENT, "identified_type": "补充协议"})


def test_original_read_before_supplement():
    targets = _clause_ocr_targets([MAIN, SUPPLEMENT, ORIGINAL])
    assert [f["filename"] for f in targets] == ["虚构买卖合同.pdf", "虚构战略合作合同.pdf", "虚构战略合作协议补充协议（七）.pdf"]


def test_both_uploaded_clause_from_supplement_is_cleared_for_original():
    fields = _dispute(SUPPLEMENT["filename"])
    prefer_strategic_original(fields, [MAIN, ORIGINAL, SUPPLEMENT])
    assert fields["dispute_clause_text"]["value"] is None and fields["dispute_clause_text"]["strategic_ref"]
    # 主合同的转引条款保留，出处改到主合同转引句所在页（#146 评审）
    assert fields["dispute_clause_location"] == {
        "value": "第2条", "src": "《虚构买卖合同.pdf》第3页争议解决转引战略合同（OCR识别，请核实）"
    }


def test_main_ref_not_found_marked_for_review():
    fields = _dispute(SUPPLEMENT["filename"])
    main = {**MAIN, "pages": [{"page": 1, "text": "合同首页"}]}
    prefer_strategic_original(fields, [main, ORIGINAL, SUPPLEMENT])
    assert fields["dispute_clause_location"]["value"] == "第2条"
    assert fields["dispute_clause_location"]["src"].endswith("待核实")


def test_mixed_sources_location_from_supplement_cleared():
    # 正文取自原文、位置取自补充协议：位置也要以原文为准（#146 评审）
    fields = _dispute(ORIGINAL["filename"], loc="战略合同第三条")
    fields["dispute_clause_location"]["src"] = f"《{SUPPLEMENT['filename']}》"
    prefer_strategic_original(fields, [MAIN, ORIGINAL, SUPPLEMENT])
    assert fields["dispute_clause_text"]["value"] == "提交虚构仲裁委员会仲裁"
    assert fields["dispute_clause_location"]["value"] is None


def test_arbitration_institution_from_supplement_cleared():
    # 仲裁机构同样取自补充协议时一并清空，从原文刷新（#146 评审）
    fields = _dispute(SUPPLEMENT["filename"])
    fields["arbitration_institution"] = {"value": "虚构仲裁委员会", "src": f"《{SUPPLEMENT['filename']}》"}
    prefer_strategic_original(fields, [MAIN, ORIGINAL, SUPPLEMENT])
    assert fields["arbitration_institution"]["value"] is None
    kept = _dispute(ORIGINAL["filename"])
    kept["arbitration_institution"] = {"value": "虚构仲裁委员会", "src": f"《{ORIGINAL['filename']}》"}
    prefer_strategic_original(kept, [MAIN, ORIGINAL, SUPPLEMENT])
    assert kept["arbitration_institution"]["value"] == "虚构仲裁委员会"


def test_both_uploaded_clause_from_original_kept():
    fields = _dispute(ORIGINAL["filename"])
    prefer_strategic_original(fields, [MAIN, ORIGINAL, SUPPLEMENT])
    mark_strategic_supplement(fields, [MAIN, ORIGINAL, SUPPLEMENT])
    assert fields["dispute_clause_text"]["value"] == "提交虚构仲裁委员会仲裁"
    assert STRATEGIC_ORIGINAL_NOTE not in fields["dispute_clause_location"]["src"]


def test_only_supplement_uses_it_and_reminds():
    fields = _dispute(SUPPLEMENT["filename"])
    files = [MAIN, SUPPLEMENT]
    prefer_strategic_original(fields, files)
    mark_strategic_supplement(fields, files)
    assert fields["dispute_clause_location"]["value"] == "第2条及战略合同第三条"
    src = fields["dispute_clause_location"]["src"]
    assert STRATEGIC_ORIGINAL_NOTE in src and src.endswith("待核实")
    mark_strategic_supplement(fields, files)  # 重复运行不叠加
    assert fields["dispute_clause_location"]["src"].count(STRATEGIC_ORIGINAL_NOTE) == 1
    check = next(c for c in run_all_checks(fields) if c.key == "strategic_original")
    assert check.needs_review and not check.is_conflict and "请点「补充材料」加上原文后重新分析" in check.message


def test_only_original_unchanged():
    fields = _dispute(ORIGINAL["filename"])
    prefer_strategic_original(fields, [MAIN, ORIGINAL])
    mark_strategic_supplement(fields, [MAIN, ORIGINAL])
    assert fields["dispute_clause_location"] == {"value": "第2条及战略合同第三条", "src": "《虚构战略合作合同.pdf》"}
    check = next(c for c in run_all_checks(fields) if c.key == "strategic_original")
    assert not check.applicable


# ── 扫描件的文件名看不出哪份是补充协议、补充协议又排在前面（#375）──────────────────────────────
MAIN_NAME, FIRST, SECOND = "虚构买卖合同.pdf", "扫描1.pdf", "扫描2.pdf"
SUPPLEMENT_TEXT = "虚构集团电梯战略合作协议补充协议（三）\n第三条 争议解决：协商不成的，提交虚构北方仲裁委员会仲裁。"
ORIGINAL_TEXT = "虚构集团电梯战略合作合同\n10 争议：协商不成的，提交虚构国际仲裁委员会仲裁。"
NO_DISPUTE_TEXT = "虚构集团电梯战略合作合同\n1 合作范围：甲方下属各项目公司向乙方采购电梯设备，具体以采购合同为准。"


def _clauses(name: str, location: str, text: str, institution: str) -> dict:
    return {key: {"value": value, "src": f"《{name}》"} for key, value in [
        ("dispute_clause_location", location), ("dispute_clause_text", text), ("arbitration_institution", institution)]}


FROM_SUPPLEMENT = _clauses(FIRST, "第三条", "协商不成的，提交虚构北方仲裁委员会仲裁。", "虚构北方仲裁委员会")
FROM_ORIGINAL = _clauses(SECOND, "第10条", "协商不成的，提交虚构国际仲裁委员会仲裁。", "虚构国际仲裁委员会")


def _scan(name: str, pages: int = 1) -> dict:
    return {"filename": name, "identified_type": "战略合同", "is_scanned": True, "text": "", "pages": [],
            "page_count": pages, "file_id": file_store.put(name.encode())}


def _read(monkeypatch, texts: dict[str, object], extracted: list[dict], scans: list[dict] | None = None, **fields):
    """主合同（文字版）已读过、争议条款转引战略合同，按需读取各份战略合同；返回（字段, 识别过的页）。"""
    read: list[str] = []

    async def ocr(pdf, page):
        read.append(pdf.decode())
        text = texts[pdf.decode()]
        if isinstance(text, Exception):
            raise text
        return text

    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(side_effect=ocr))
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=extracted))
    main_text = "第2条 争议的解决按战略合同执行。付款：验收后付清。违约金每日万分之五。签订日期：2024年2月26日 乙方：虚构电梯公司"
    main = {"filename": MAIN_NAME, "identified_type": "合同", "is_scanned": False, "text": main_text,
            "pages": [{"page": 1, "text": main_text}]}
    base = {
        "contract_sign_date": {"value": "2024年2月26日", "src": f"《{MAIN_NAME}》"},
        "contract_party_b": {"value": "虚构电梯公司", "src": f"《{MAIN_NAME}》"},
        "payment_clause_text": {"value": "验收后付清", "src": f"《{MAIN_NAME}》"},
        "breach_interest_rate_text": {"value": "每日万分之五", "src": f"《{MAIN_NAME}》"},
        "dispute_clause_location": {"value": "第2条", "src": f"《{MAIN_NAME}》"},
        "dispute_clause_text": {"value": None, "src": "主合同约定争议解决按战略 / 框架合同执行", "strategic_ref": True},
        **fields,
    }
    files = [main, *(scans or [_scan(FIRST), _scan(SECOND)])]
    out = asyncio.run(nodes_mod.ocr_augment_node({"extracted_fields": base, "files": files}))
    got = out.get("extracted_fields", base)
    mark_strategic_supplement(got, out.get("files", files))
    return got, read


def test_original_wins_over_the_supplement_read_first(monkeypatch):
    got, read = _read(monkeypatch, {FIRST: SUPPLEMENT_TEXT, SECOND: ORIGINAL_TEXT}, [FROM_SUPPLEMENT, FROM_ORIGINAL])
    assert read == [FIRST, SECOND]
    assert got["dispute_clause_text"]["value"] == "协商不成的，提交虚构国际仲裁委员会仲裁。"
    assert got["dispute_clause_location"]["value"] == "第2条及战略合同第10条"
    assert got["arbitration_institution"]["value"] == "虚构国际仲裁委员会"
    for key in ("dispute_clause_text", "dispute_clause_location", "arbitration_institution"):
        assert FIRST not in got[key]["src"] and STRATEGIC_ORIGINAL_NOTE not in got[key]["src"]
    assert "strategic_supplement" not in got["dispute_clause_text"]


def test_original_without_location_or_institution_does_not_borrow_them(monkeypatch):
    only_text = {"dispute_clause_text": FROM_ORIGINAL["dispute_clause_text"]}
    got, _ = _read(monkeypatch, {FIRST: SUPPLEMENT_TEXT, SECOND: ORIGINAL_TEXT}, [FROM_SUPPLEMENT, only_text])
    assert got["dispute_clause_location"]["value"] == "第2条及战略合同"
    assert "arbitration_institution" not in got


@pytest.mark.parametrize("second, extracted, why", [
    (NO_DISPUTE_TEXT, [FROM_SUPPLEMENT, {"arbitration_institution": FROM_ORIGINAL["arbitration_institution"]}],
     f"《{SECOND}》已全部读过"),
    (RuntimeError("识别超时"), [FROM_SUPPLEMENT], f"《{SECOND}》第1页因识别失败没有读到"),
], ids=["原文没有争议条款", "原文识别失败"])
def test_falls_back_to_the_supplement(monkeypatch, second, extracted, why):
    got, read = _read(monkeypatch, {FIRST: SUPPLEMENT_TEXT, SECOND: second}, extracted)
    assert set(read) == {FIRST, SECOND}
    assert got["dispute_clause_text"]["value"] == "协商不成的，提交虚构北方仲裁委员会仲裁。"
    assert got["dispute_clause_location"]["value"] == "第2条及战略合同第三条"
    assert got["arbitration_institution"]["value"] == "虚构北方仲裁委员会"
    src = got["dispute_clause_text"]["src"]
    assert src.startswith(f"《{FIRST}》") and why in src and STRATEGIC_ORIGINAL_NOTE in src and src.endswith("待核实")
    assert got["dispute_clause_text"]["strategic_supplement"]


def test_original_that_only_refers_elsewhere_does_not_count(monkeypatch):
    referring = _clauses(SECOND, "第10条", "争议按双方另行签订的战略合作协议执行。", "")
    got, _ = _read(monkeypatch, {FIRST: SUPPLEMENT_TEXT, SECOND: "虚构集团电梯战略合作合同\n10 争议按双方另行签订的战略合作协议执行。"},
                   [FROM_SUPPLEMENT, referring])
    assert got["dispute_clause_location"]["value"] == "第2条及战略合同第三条"
    assert got["arbitration_institution"]["value"] == "虚构北方仲裁委员会"


def test_original_mentioning_strategic_cooperation_still_counts(monkeypatch):
    text = "发生争议的，双方应本着战略合作精神协商解决；协商不成的，提交虚构国际仲裁委员会仲裁。"
    original = {**FROM_ORIGINAL, "dispute_clause_text": {"value": text, "src": f"《{SECOND}》"}}
    got, _ = _read(monkeypatch, {FIRST: SUPPLEMENT_TEXT, SECOND: f"虚构集团电梯战略合作合同\n10 {text}"}, [FROM_SUPPLEMENT, original])
    assert got["dispute_clause_text"]["value"] == text
    assert got["dispute_clause_location"]["value"] == "第2条及战略合同第10条"
    assert "没有读到" not in got["dispute_clause_text"]["src"]


def test_payment_is_not_mixed_when_reading_on_for_the_dispute(monkeypatch):
    # 付款条款从「扫描1」补到、没有条款号，为争议条款接着读「扫描2」时不取它的条款号和归纳
    first = {**FROM_SUPPLEMENT, "payment_clause_text": {"value": "签订后支付20%", "src": f"《{FIRST}》"}}
    second = {**FROM_ORIGINAL, **{key: {"value": value, "src": f"《{SECOND}》"} for key, value in [
        ("payment_clause_text", "到货后支付30%"), ("payment_clause_location", "第6条"), ("payment_clause_summary", "到货付30%")]}}
    got, read = _read(
        monkeypatch, {FIRST: SUPPLEMENT_TEXT + "签订后支付20%。", SECOND: ORIGINAL_TEXT + "6 到货后支付30%。"}, [first, second],
        payment_clause_text={"value": None, "src": ""},
    )
    assert read == [FIRST, SECOND]
    assert got["payment_clause_text"]["value"] == "签订后支付20%"
    assert not any((got.get(key) or {}).get("value") for key in ("payment_clause_location", "payment_clause_summary"))
    assert got["dispute_clause_location"]["value"] == "第2条及战略合同第10条"


def test_failed_page_is_named_even_when_the_filename_has_title_marks(monkeypatch):
    name = "《战略合作合同》扫描.pdf"
    got, _ = _read(monkeypatch, {FIRST: SUPPLEMENT_TEXT, name: RuntimeError("识别超时")}, [FROM_SUPPLEMENT],
                   [_scan(FIRST), _scan(name)])
    assert "第1页因识别失败没有读到" in got["dispute_clause_text"]["src"]


def test_page_limit_still_applies(monkeypatch):
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_STRATEGIC_OCR_PAGES", 1)
    got, read = _read(monkeypatch, {FIRST: SUPPLEMENT_TEXT, SECOND: ORIGINAL_TEXT}, [FROM_SUPPLEMENT])
    assert read == [FIRST]
    assert got["dispute_clause_location"]["value"] == "第2条及战略合同第三条"
    assert "没有全部识别（扫描识别页数已达上限）" in got["dispute_clause_text"]["src"]


def test_second_supplement_does_not_replace_the_first(monkeypatch):
    other = _clauses(SECOND, "第五条", "协商不成的，提交虚构南方仲裁委员会仲裁。", "虚构南方仲裁委员会")
    got, _ = _read(monkeypatch, {FIRST: SUPPLEMENT_TEXT, SECOND: SUPPLEMENT_TEXT}, [FROM_SUPPLEMENT, other])
    assert got["dispute_clause_location"]["value"] == "第2条及战略合同第三条"
    assert got["arbitration_institution"]["value"] == "虚构北方仲裁委员会"
    assert "没有读到争议条款" not in got["dispute_clause_text"]["src"]  # 两份都是补充协议，没有原文


@pytest.mark.parametrize("texts, extracted, scans, expected", [
    ({FIRST: ORIGINAL_TEXT}, [_clauses(FIRST, "第10条", "提交虚构国际仲裁委员会仲裁", "虚构国际仲裁委员会")], None, [FIRST]),
    ({FIRST: SUPPLEMENT_TEXT}, [FROM_SUPPLEMENT], [FIRST, "虚构战略补充协议四.pdf"], [FIRST]),
    ({FIRST: SUPPLEMENT_TEXT}, [FROM_SUPPLEMENT], [FIRST], [FIRST]),
], ids=["先读到的就是原文", "剩下的也是补充协议", "只有补充协议"])
def test_nothing_more_is_read_when_not_needed(monkeypatch, texts, extracted, scans, expected):
    _, read = _read(monkeypatch, texts, extracted, scans and [_scan(name) for name in scans])
    assert read == expected


def test_main_contract_dispute_does_not_trigger_more_reading(monkeypatch):
    # 争议条款来自主合同，只缺付款条款：从补充协议补到付款条款就停
    payment = {"payment_clause_text": {"value": "到货后付清", "src": f"《{FIRST}》"}, **FROM_SUPPLEMENT}
    got, read = _read(
        monkeypatch, {FIRST: SUPPLEMENT_TEXT + "到货后付清。"}, [payment],
        payment_clause_text={"value": None, "src": ""},
        dispute_clause_text={"value": "向工程所在地人民法院起诉", "src": f"《{MAIN_NAME}》"},
    )
    assert read == [FIRST]
    assert got["dispute_clause_text"]["value"] == "向工程所在地人民法院起诉"


def test_model_error_on_the_original_falls_back_to_the_supplement(monkeypatch):
    got, read = _read(monkeypatch, {FIRST: SUPPLEMENT_TEXT, SECOND: ORIGINAL_TEXT}, [FROM_SUPPLEMENT, RuntimeError("模型超时")])
    assert read == [FIRST, SECOND]
    assert got["dispute_clause_location"]["value"] == "第2条及战略合同第三条"
    assert got["arbitration_institution"]["value"] == "虚构北方仲裁委员会"
    src = got["dispute_clause_text"]["src"]
    assert f"读取《{SECOND}》的条款时失败" in src and src.endswith("待核实")


def test_model_error_still_raises_when_other_clauses_are_missing(monkeypatch):
    with pytest.raises(RuntimeError):
        _read(monkeypatch, {FIRST: SUPPLEMENT_TEXT, SECOND: ORIGINAL_TEXT}, [FROM_SUPPLEMENT, RuntimeError("模型超时")],
              payment_clause_text={"value": None, "src": ""})
