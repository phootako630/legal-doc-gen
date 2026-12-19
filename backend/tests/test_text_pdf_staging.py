# 文字版 PDF 暂存（#245）：开关打开时文字版 PDF 像扫描件一样暂存、7 天后清除，Word 不暂存；
# 暂存不改变按需 OCR，扫描件行为不变。走上传 / 分析接口，PDF 用 PyMuPDF 现场合成，材料均为虚构。
import asyncio
import io
import os
import time
from unittest.mock import AsyncMock

import fitz
import pytest
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.main import app
from app.services import file_store, ocr_engine

_BODY = (
    "虚构电梯安装合同\n甲方：某某虚构置业有限公司\n乙方：某某虚构电梯工程有限公司\n"
    "第五条 合同总价：人民币叁拾万元整（¥300000元），甲方应于验收合格后三十日内支付至合同总价的95%。"
)


def _add_scan_page(doc: fitz.Document) -> None:
    """扫描页：只有扫描图像，没有文字层。"""
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), False)
    pix.clear_with(220)
    page = doc.new_page()
    page.insert_image(page.rect, pixmap=pix, keep_proportion=False)


def _text_pdf(text: str = _BODY, pages: int = 2, scanned_last: bool = False) -> bytes:
    """文字版 PDF；scanned_last 时末尾再加一页扫描页（如单独扫描的签章页），整份仍是文字版材料。"""
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page().insert_text((50, 100), text, fontname="china-s", fontsize=9)
    if scanned_last:
        _add_scan_page(doc)
    return doc.tobytes()


def _docx(text: str = _BODY) -> bytes:
    from docx import Document

    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _upload(*files: tuple[str, bytes]) -> list[dict]:
    res = TestClient(app).post(
        "/api/upload",
        files=[
            ("files", (name, io.BytesIO(data), "application/octet-stream"))
            for name, data in files
        ],
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["warnings"] == []
    return body["files"]


def _staged() -> list[str]:
    try:
        return os.listdir(file_store.UPLOAD_DIR)
    except FileNotFoundError:
        return []


def test_staging_off_text_pdf_and_word_not_staged(monkeypatch):
    # 开关关闭（默认）：与现在一致，文字版 PDF、Word 都没有暂存编号，上传目录里什么也不存
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", False)
    pdf, word = _upload(
        ("虚构电梯安装合同.pdf", _text_pdf()), ("虚构审批表.docx", _docx())
    )

    assert pdf["is_scanned"] is False and pdf["file_id"] is None
    assert pdf["page_count"] == 2 and "叁拾万元" in pdf["text"]
    assert word["is_scanned"] is False and word["file_id"] is None
    assert _staged() == []


def test_staging_on_text_pdf_gets_file_id_word_does_not(monkeypatch):
    # 开关打开：文字版 PDF 返回暂存编号，存的就是上传的字节，权限与扫描件一致（目录 0700、文件 0600）；
    # 仍是文字版材料（is_scanned 不变）。Word 不暂存：审核时只显示解析文本（#247）
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", True)
    content = _text_pdf()
    pdf, word = _upload(("虚构电梯安装合同.pdf", content), ("虚构审批表.docx", _docx()))

    assert pdf["is_scanned"] is False
    assert pdf["file_id"]
    assert file_store.get(pdf["file_id"]) == content
    assert pdf["page_count"] == 2 and "叁拾万元" in pdf["text"]
    assert word["file_id"] is None
    assert _staged() == [pdf["file_id"]]
    assert (
        os.stat(os.path.join(file_store.UPLOAD_DIR, pdf["file_id"])).st_mode & 0o777
        == 0o600
    )
    assert os.stat(file_store.UPLOAD_DIR).st_mode & 0o777 == 0o700


def _age(file_id: str, days: float) -> None:
    then = time.time() - days * 86400
    os.utime(os.path.join(file_store.UPLOAD_DIR, file_id), (then, then))


def test_staged_text_pdf_purged_after_retention(monkeypatch):
    # 保留期与扫描件一致：定时清理（purge_expired）把超过 7 天的文字版 PDF 删掉，未满 7 天的留着
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", True)
    old, fresh = _upload(
        ("虚构电梯安装合同.pdf", _text_pdf()), ("虚构战略合同.pdf", _text_pdf())
    )
    _age(old["file_id"], 7.1)
    _age(fresh["file_id"], 6.9)

    asyncio.run(runner.purge_expired_cases())

    assert _staged() == [fresh["file_id"]]
    assert file_store.get(old["file_id"]) is None
    assert file_store.get(fresh["file_id"]) is not None


_APPROVAL = "虚构诉讼流程审批表\n合同总价：300000元\n已付款：200000元\n欠款：100000元\n被告：某某虚构置业有限公司"
_REPORT = "虚构电梯验收报告\n验收结论：合格\n检验合格日期：2024年3月1日\n安装台数：2台"
_STRATEGIC = "虚构电梯采购战略合作协议\n第十二条 争议解决：提交某某虚构仲裁委员会仲裁。"
_CONTRACT = _BODY + "\n合同台数：3台\n签订日期：2023年5月6日"
# 合同与验收报告台数不一致：触发台数核对前补读合同剩余页
_QTY = {
    "elevator_qty_by_contract": {"value": "3台", "src": "《虚构电梯安装合同.pdf》"},
    "elevator_qty_by_acceptance": {"value": "2台", "src": "《虚构电梯验收报告.pdf》"},
}


async def _fake_chat(_messages, json_mode: bool = False):
    # 条款、签约日期都抽不到、台数又不一致：按需 OCR 的各条路径
    # （审批表、验收报告、合同补读、签署栏复核、台数核对补读）都会去找可读的材料
    return dict(_QTY) if json_mode else "无冲突\n---HIGHLIGHT---\n"


def _forbid_ocr(monkeypatch) -> list[AsyncMock]:
    mocks = []
    for mod in (nodes_mod, ocr_engine):
        for name in ("ocr_page", "ocr_signature_page"):
            mock = AsyncMock(side_effect=AssertionError("文字版 PDF 不应送 OCR"))
            monkeypatch.setattr(mod, name, mock)
            mocks.append(mock)
    return mocks


def test_staged_text_pdfs_are_not_sent_to_ocr(monkeypatch):
    # 文字版 PDF 有了暂存编号也不送 OCR：现有按需 OCR 路径都同时判断「是扫描件」和暂存编号。
    # 每份末尾都有一页扫描的签章页：只凭暂存编号判断的话，这页「没读过」会被送去识别
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", True)
    monkeypatch.setattr(nodes_mod, "chat", _fake_chat)
    ocr = _forbid_ocr(monkeypatch)
    files = _upload(
        ("虚构诉讼流程审批表.pdf", _text_pdf(_APPROVAL, scanned_last=True)),
        ("虚构电梯安装合同.pdf", _text_pdf(_CONTRACT, scanned_last=True)),
        ("虚构电梯验收报告.pdf", _text_pdf(_REPORT, scanned_last=True)),
        ("虚构电梯战略合作协议.pdf", _text_pdf(_STRATEGIC, scanned_last=True)),
    )
    assert [f["identified_type"] for f in files] == [
        "审批表",
        "合同",
        "验收报告",
        "战略合同",
    ]
    assert all(
        f["file_id"] and not f["is_scanned"] and f["page_count"] == 3 for f in files
    )

    res = TestClient(app).post("/api/analyze", json={"files": files})

    assert res.status_code == 200, res.text
    for mock in ocr:
        mock.assert_not_awaited()


def _scanned_pdf(pages: int) -> bytes:
    doc = fitz.open()
    for _ in range(pages):
        _add_scan_page(doc)
    return doc.tobytes()


@pytest.mark.parametrize("staging", [False, True], ids=["staging_off", "staging_on"])
def test_scanned_pdf_unchanged_by_staging_switch(monkeypatch, staging):
    # 扫描件不论开关都照旧：暂存、没有文字、按需 OCR 照常识别合同页
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", staging)
    monkeypatch.setattr(nodes_mod, "chat", _fake_chat)
    ocr = AsyncMock(return_value=_BODY)
    monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    content = _scanned_pdf(2)
    (scan,) = _upload(("虚构电梯安装合同.pdf", content))

    assert scan["is_scanned"] is True and scan["text"] == "" and scan["pages"] == []
    assert scan["identified_type"] == "合同" and scan["page_count"] == 2
    assert file_store.get(scan["file_id"]) == content
    assert _staged() == [scan["file_id"]]

    res = TestClient(app).post("/api/analyze", json={"files": [scan]})

    assert res.status_code == 200, res.text
    assert ocr.await_count >= 1
    assert "source_page_filenames" not in res.json()  # 旧「材料第 N 页」弹窗已删除（#260）
