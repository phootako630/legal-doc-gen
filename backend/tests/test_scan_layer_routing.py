# 扫描文字层的页按扫描页处理（#202）：解析时不当原文用；按需 OCR 照常重新识别，页数上限用完才退回去用扫描文字层、
# 仍标「没读过」。OCR 与 LLM 一律打桩，材料为虚构数据，PDF 用 PyMuPDF 现场合成。
import asyncio
from unittest.mock import AsyncMock

import fitz

from app.agent import nodes as nodes_mod
from app.services import file_parser, file_store
from app.services.complaint_renderer import OCR_BUDGET_HINT

_CONTRACT = "某某项目电梯安装合同"
_BODY = "第五条 合同总价：人民币叁拾万元整（¥300000元），甲方应于验收合格后三十日内支付至合同总价的95%。"


def _scan_page(doc: fitz.Document, text: str) -> None:
    """扫描页 + 扫描仪叠的隐形文字层。"""
    page = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), False)
    pix.clear_with(220)
    page.insert_image(page.rect, pixmap=pix, keep_proportion=False)
    page.insert_text((50, 100), text, fontname="china-s", fontsize=9, render_mode=3)


def _text_page(doc: fitz.Document, text: str) -> None:
    doc.new_page().insert_text((50, 100), text, fontname="china-s", fontsize=9)


def _parse(filename: str, doc: fitz.Document) -> dict:
    content = doc.tobytes()
    return asyncio.run(
        file_parser._parse_pdf(filename, content, file_parser._identify_type(filename))
    )


def test_pdf_with_scan_layer_on_every_page_is_scanned(monkeypatch):
    # 整份是扫描仪 OCR 过的 PDF：现行会当文字版材料，改为扫描件；类型按扫描文字层认，不为认类型多花一页 OCR
    ocr = AsyncMock(side_effect=AssertionError("不应 OCR"))
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr)
    doc = fitz.open()
    _scan_page(doc, _CONTRACT + "\n" + _BODY)
    _scan_page(doc, _BODY)
    out = _parse("001.pdf", doc)

    assert out["is_scanned"] is True
    assert out["file_id"]
    assert out["text"] == "" and out["pages"] == []
    assert [p["page"] for p in out["scan_layer_pages"]] == [1, 2]
    assert "300000" in out["scan_layer_pages"][1]["text"]
    assert out["identified_type"] == "合同"
    ocr.assert_not_awaited()


def test_mostly_scan_layer_pdf_keeps_only_original_text_pages():
    doc = fitz.open()
    _scan_page(doc, _BODY)
    _scan_page(doc, _BODY)
    _text_page(
        doc, "附件：电子版设备清单，本页文字层是原文，长度足够判定为文字页。" * 2
    )
    out = _parse("某项目电梯安装合同.pdf", doc)

    assert out["is_scanned"] is True
    assert [p["page"] for p in out["pages"]] == [3]
    assert [p["page"] for p in out["scan_layer_pages"]] == [1, 2]
    assert "300000" not in out["text"]  # 扫描文字层不进首轮抽取看的正文


def test_scan_layer_page_inside_text_pdf_is_dropped():
    # 文字版材料里零星一页扫描文字层：和没有文字层的扫描页一样不用，不以「正常」写进起诉状
    doc = fitz.open()
    _text_page(
        doc, _CONTRACT + "：本页是电子版正文，文字层是原文，长度足够判定为文字页。"
    )
    _text_page(
        doc, "第三条 工期：本页是电子版正文，文字层是原文，长度足够判定为文字页。"
    )
    _scan_page(doc, _BODY)
    out = _parse("某项目电梯安装合同.pdf", doc)

    assert out["is_scanned"] is False
    assert out["pages"][2]["text"] == ""
    assert "300000" not in out["text"]
    assert "scan_layer_pages" not in out


def test_garbled_page_is_ocred_without_fallback(monkeypatch):
    # 乱码文字层：按扫描页处理，但乱码本身不能当兜底（#202 决定 Q9）
    long = "本页是电子版正文，文字层是原文，长度足够判定为文字页。" * 2
    monkeypatch.setattr(
        file_parser,
        "_pdf_page_texts",
        lambda _c: [("" * 40, "garbled"), ("" * 40, "garbled"), (long, "text")],
    )
    out = asyncio.run(
        file_parser._parse_pdf("某项目电梯安装合同.pdf", b"%PDF-x", "合同")
    )
    assert out["is_scanned"] is True
    assert [p["page"] for p in out["pages"]] == [3]
    assert out["scan_layer_pages"] == []
    assert "" not in out["text"]


def _contract(pages: int) -> dict:
    return {
        "filename": "安装合同.pdf",
        "identified_type": "合同",
        "is_scanned": True,
        "page_count": pages,
        "file_id": file_store.put(b"%PDF-scan-layer"),
        "text": "",
        "pages": [],
        "scan_layer_pages": [
            {"page": n, "text": f"第{n}页扫描仪识别的文字，与条款无关"}
            for n in range(1, pages + 1)
        ],
    }


def _augment(
    monkeypatch, pages: int, total_cap: int
) -> tuple[dict, AsyncMock, AsyncMock]:
    ocr = AsyncMock(
        side_effect=lambda _pdf,
        n: f"第{n}页重新识别的正文，与付款、争议条款无关，长度足够判定为已读"
    )
    clauses = AsyncMock(return_value={})
    monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    monkeypatch.setattr(nodes_mod, "_extract_clauses", clauses)
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_TOTAL_OCR_PAGES", total_cap)
    state = {"files": [_contract(pages)], "extracted_fields": {}}
    return asyncio.run(nodes_mod.ocr_augment_node(state)), ocr, clauses


def test_scan_layer_pages_are_reocred_within_budget(monkeypatch):
    out, ocr, _ = _augment(monkeypatch, pages=6, total_cap=80)

    assert ocr.await_count == 6  # 扫描文字层不算读过，每页都重新识别
    pages = out["files"][0]["pages"]
    assert all("重新识别" in p["text"] and not p.get("scan_layer") for p in pages)
    assert nodes_mod._fully_read(out["files"][0])


def test_unread_scan_layer_pages_fall_back_when_budget_runs_out(monkeypatch):
    out, ocr, clauses = _augment(monkeypatch, pages=10, total_cap=4)

    assert ocr.await_count == 4
    f = out["files"][0]
    by_page = {p["page"]: p for p in f["pages"]}
    assert [n for n, p in by_page.items() if not p.get("scan_layer")] == [1, 2, 3, 4]
    assert all(
        by_page[n]["scan_layer"] and "扫描仪识别" in by_page[n]["text"]
        for n in range(5, 11)
    )
    # 条款抽取看得到兜底页
    seen = clauses.await_args.args[0]["pages"]
    assert len(seen) == 10
    # 兜底页不算读过：不能下「合同全文读完」的结论，缺的条款照样写明页数上限
    assert not nodes_mod._fully_read(f)
    assert sorted(nodes_mod._known_pages(f)) == [1, 2, 3, 4]
    assert OCR_BUDGET_HINT in out["extracted_fields"]["payment_clause_text"]["src"]


def test_ocr_replaces_fallback_page_when_merged():
    f = _contract(3)
    f["pages"] = [
        {"page": n, "text": "扫描仪识别的文字", "scan_layer": True} for n in (1, 2, 3)
    ]
    nodes_mod._merge_pages(
        f, [{"page": 2, "text": "重新识别的第2页正文，长度足够判定为已读"}]
    )

    assert [p.get("scan_layer", False) for p in f["pages"]] == [True, False, True]
    assert "重新识别" in f["text"]


def test_approval_form_falls_back_when_truncated(monkeypatch):
    monkeypatch.setattr(
        nodes_mod,
        "ocr_page",
        AsyncMock(side_effect=lambda _pdf, n: f"审批表第{n}页重新识别的正文"),
    )
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_APPROVAL_OCR_PAGES", 2)
    approval = {**_contract(4), "filename": "审批表.pdf", "identified_type": "审批表"}
    out = asyncio.run(
        nodes_mod.approval_ocr_node({"files": [approval], "extracted_fields": {}})
    )

    pages = out["files"][0]["pages"]
    assert [p["page"] for p in pages] == [1, 2, 3, 4]
    assert [bool(p.get("scan_layer")) for p in pages] == [False, False, True, True]


def test_reading_rest_of_contract_replaces_fallback_pages(monkeypatch):
    # 台数核对补读合同剩余页（contract_scan）：兜底页不算读过，照样补读、读到就替换
    monkeypatch.setattr(
        nodes_mod,
        "ocr_page",
        AsyncMock(
            side_effect=lambda _pdf, n: f"第{n}页重新识别的正文，长度足够判定为已读"
        ),
    )
    f = _contract(3)
    f["pages"] = [
        {"page": 1, "text": "第1页已重新识别的正文，长度足够判定为已读"},
        {"page": 2, "text": "扫描仪识别的文字", "scan_layer": True},
        {"page": 3, "text": "扫描仪识别的文字", "scan_layer": True},
    ]
    did, spent = asyncio.run(nodes_mod._ocr_rest_of_contracts([f], total_left=80))

    assert did and spent == 2
    assert [p.get("scan_layer", False) for p in f["pages"]] == [False, False, False]
    assert nodes_mod._fully_read(f)
