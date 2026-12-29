# 起诉状、仲裁申请书上传后归「未知」并注明是哪种文书（#572）：各条解析路径、上传与拆分接口。材料全部虚构，OCR 打桩
import asyncio
import io
import json
from unittest.mock import AsyncMock

import docx
import fitz
import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient

from app.main import app
from app.services import file_parser, material_type
from app.services.file_parser import parse_file
from app.services.material_type import identify_type

PLEADING = (
    "民事起诉状\n原告：虚构电梯有限公司\n被告：虚构置业有限公司\n"
    "事实与理由：原被告签订《电梯安装合同》，合同编号：AH0000001，验收报告已出具。"
)
CONTRACT = "电梯设备安装合同\n甲方：虚构置业有限公司\n乙方：虚构电梯有限公司"
ARBITRATION = PLEADING.replace("民事起诉状", "仲裁申请书").replace("原告", "申请人").replace("被告", "被申请人")


@pytest.mark.parametrize(
    ("filename", "text", "pleading"),
    [
        ("起诉状-虚构置业有限公司.pdf", PLEADING, "起诉状"),
        ("起诉状-安装合同纠纷.pdf", "", "起诉状"),
        ("虚构置业补充协议纠纷 起 诉 状.pdf", "", "起诉状"),
        ("起诉状-安装协议纠纷.pdf", "", "起诉状"),
        ("虚构置业诉状.docx", "", "起诉状"),
        ("仲裁申请书（安装合同纠纷）.pdf", "", "仲裁申请书"),
        # 文件名认不出，看标题
        ("001.pdf", PLEADING, "起诉状"),
        ("001.pdf", ARBITRATION, "仲裁申请书"),
        ("001.pdf", "# 民 事 起 诉 状\n\n原告：虚构电梯有限公司，安装合同", "起诉状"),
        ("001.pdf", "**民事起诉状（正本）**\n原告：虚构电梯有限公司，安装合同", "起诉状"),
        ("001.pdf", "民\n事\n起\n诉\n状\n原告：虚构电梯有限公司，安装合同", "起诉状"),
        ("001.pdf", "电梯安装合同纠纷\n民事起诉状\n原告：虚构电梯有限公司", "起诉状"),
        ("001.pdf", "\n".join(["万象签   万象签   万象签   万象签"] * 5) + "\n" + PLEADING, "起诉状"),
        ("001.pdf", "民事起诉状：\n原告：虚构电梯有限公司，签订《电梯安装合同》", "起诉状"),
        ("001.pdf", "案号：\n民事起诉状\n原告：虚构电梯有限公司，签订《电梯安装合同》", "起诉状"),
        # 文件名还写着别的材料，标题写明是起诉状
        ("起诉状及安装合同.pdf", PLEADING, "起诉状"),
        # 文件名带案由「合同」，标题写明是起诉状
        ("虚构置业安装合同纠纷.pdf", PLEADING, "起诉状"),
    ],
)
def test_pleading_is_not_a_material(filename, text, pleading):
    assert identify_type(filename, text) == "未知"
    assert material_type.identify(filename, text).pleading == pleading


@pytest.mark.parametrize(
    ("filename", "text", "expected"),
    [
        ("虚构置业起诉审批表.pdf", "", "审批表"),
        ("起诉状审批表.pdf", "", "审批表"),
        ("虚构置业诉讼流程（含起诉状）.pdf", "", "审批表"),
        # 随起诉状提交的材料
        ("起诉状附件2-安装合同.pdf", "", "合同"),
        ("起诉状证据一 验收报告.pdf", "", "验收报告"),
        ("起诉状-附件2-安装合同.pdf", "", "合同"),
        # 文件名写着起诉状，标题是别的材料：以标题为准
        ("起诉状-附件2-安装合同.pdf", CONTRACT, "合同"),
        ("起诉状及安装合同.pdf", CONTRACT, "合同"),
        ("安装合同-附起诉状.pdf", CONTRACT, "合同"),
        ("起诉状及安装合同.pdf", "合同编号：AH0000001\n" + CONTRACT, "合同"),
        ("起诉状.pdf", "电梯监督检验报告\n使用单位：虚构置业有限公司", "验收报告"),
        # 文件名还写着别的材料，标题看不出：不说像起诉状
        ("起诉状及安装合同.pdf", "虚构梧桐项目\n甲方：虚构置业有限公司", "未知"),
        ("起诉状附安装协议.pdf", "电梯安装协议\n甲方：虚构置业有限公司", "未知"),
        ("起诉状及安装协议.pdf", "", "未知"),
        ("起诉状及安装协议（安装合同纠纷）.pdf", "", "未知"),
        # 正文、表格里提到起诉状、仲裁申请书
        ("001.pdf", "KA大客户收款不良合同诉讼审批表\n起诉状\n仲裁申请书\n编号", "审批表"),
        ("001.pdf", "电梯安装合同\n起诉状\n甲方：虚构置业有限公司", "合同"),
        ("001.pdf", "附件\n起诉状\n电梯安装合同", "合同"),
        ("001.pdf", "编号\n起诉状\n虚构公司诉讼审批表", "审批表"),
        ("001.pdf", "附件：起诉状\n甲方：虚构置业有限公司\n乙方：虚构电梯有限公司\n电梯安装合同", "合同"),
        ("001.pdf", "电梯监督检验报告\n使用单位：虚构置业有限公司\n附起诉状", "验收报告"),
        ("001.pdf", "电梯安装合同\n第一条 争议向法院递交起诉状，或向仲裁委提交仲裁申请书", "合同"),
        ("001.pdf", "民事上诉状\n上诉人：虚构置业有限公司", "未知"),
    ],
)
def test_other_materials_keep_their_type(filename, text, expected):
    assert identify_type(filename, text) == expected
    assert material_type.identify(filename, text).pleading is None


SCAN = None  # `_pdf` 的一页：没有文字的扫描图


def _pdf(*pages: str | None) -> bytes:
    """每个字符串一页；空串是空白页（按扫描件处理），SCAN 是铺满一页的扫描图。"""
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        if text is SCAN:
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), False)
            pix.clear_with(200)
            page.insert_image(page.rect, pixmap=pix, keep_proportion=False)
            continue
        for i, line in enumerate(text.splitlines()):
            page.insert_text((40, 60 + 20 * i), line, fontname="china-s", fontsize=9)
    return doc.tobytes()


def _word(text: str) -> bytes:
    document = docx.Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("虚构材料.pdf", _pdf(PLEADING)),
        ("虚构材料.pdf", _pdf(PLEADING, "")),  # 半扫描
        ("虚构材料.docx", _word(PLEADING)),
        ("虚构材料.pdf", _pdf("")),  # 扫描件，首页 OCR
    ],
    ids=["text_pdf", "partial_scan", "docx", "scanned"],
)
def test_every_parse_path_reports_the_pleading(monkeypatch, filename, content):
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", AsyncMock(return_value="# " + PLEADING))
    parsed = asyncio.run(parse_file(UploadFile(filename=filename, file=io.BytesIO(content))))
    assert (parsed["identified_type"], parsed["pleading"]) == ("未知", "起诉状")


def _parsed(filename: str, content: bytes) -> tuple[str, str | None]:
    parsed = asyncio.run(parse_file(UploadFile(filename=filename, file=io.BytesIO(content))))
    return parsed["identified_type"], parsed["pleading"]


# 正文开头只提到合同：不凭标题认诉状时，按关键词归「合同」
PLEADING_ON_CONTRACT = PLEADING.replace("，验收报告已出具", "，被告未按约付款")


@pytest.mark.parametrize(
    "pages",
    [
        (SCAN, SCAN, PLEADING_ON_CONTRACT, PLEADING_ON_CONTRACT),
        (SCAN, PLEADING_ON_CONTRACT, PLEADING_ON_CONTRACT),
        ("", SCAN, PLEADING_ON_CONTRACT),
    ],
    ids=["partial_scan", "text_pdf", "blank_page_first"],
)
@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("虚构安装合同.pdf", ("合同", None)),
        ("001.pdf", ("合同", None)),
        # 文件名写着起诉状：不当合同，但看不到首页，也不说像起诉状
        ("起诉状.pdf", ("未知", None)),
        ("虚构安装合同-附起诉状.pdf", ("未知", None)),
    ],
)
def test_pleading_after_unread_scan_pages_does_not_name_the_file(filename, expected, pages):
    """前面的扫描页可能是真正的合同：不能凭后面页的「民事起诉状」劝律师移除整份。"""
    assert _parsed(filename, _pdf(*pages)) == expected


def test_later_title_still_names_a_material_behind_scan_pages():
    assert _parsed("起诉状.pdf", _pdf(SCAN, CONTRACT + "\n合同总价叁拾万元整，分三期支付" * 5)) == ("合同", None)


def test_blank_first_page_does_not_hide_the_pleading_title():
    assert _parsed("001.pdf", _pdf("", PLEADING, PLEADING)) == ("未知", "起诉状")


@pytest.mark.parametrize(
    ("kind", "first_page", "expected"),
    [
        # 扫描文字层看得到标题：是起诉状就认，是合同就以合同为准
        ("scan_layer", PLEADING, ("未知", "起诉状")),
        ("scan_layer", CONTRACT, ("合同", None)),
        # 乱码页的字也占着开头几行，后面页的标题排不进来
        ("garbled", "\n".join(["\ue000" * 12] * 5), ("合同", None)),
    ],
)
def test_first_page_with_unreliable_text_layer(monkeypatch, kind, first_page, expected):
    monkeypatch.setattr(file_parser, "_pdf_page_texts", lambda _c: [(first_page, kind), (PLEADING_ON_CONTRACT, "text")])
    assert _parsed("001.pdf", _pdf(SCAN, PLEADING)) == expected


@pytest.mark.parametrize(
    ("ocr", "expected"),
    [
        (AsyncMock(return_value=CONTRACT), ("合同", None)),
        (AsyncMock(return_value=PLEADING), ("未知", "起诉状")),
        (AsyncMock(return_value=""), ("未知", None)),
        (AsyncMock(side_effect=RuntimeError("OCR 不可用")), ("未知", None)),
    ],
    ids=["contract_title", "pleading_title", "nothing_read", "ocr_failed"],
)
def test_scan_named_as_pleading_and_material_goes_by_its_title(monkeypatch, ocr, expected):
    """认错会劝律师移除真正的合同：看首页标题，看不出时不说像起诉状。"""
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr)
    parsed = asyncio.run(parse_file(UploadFile(filename="起诉状及安装合同.pdf", file=io.BytesIO(_pdf("")))))
    assert (parsed["identified_type"], parsed["pleading"]) == expected


@pytest.mark.parametrize("filename", ["起诉状.pdf", "起诉状-安装合同纠纷.pdf"])
def test_scanned_pleading_named_as_such_needs_no_ocr(monkeypatch, filename):
    ocr = AsyncMock(return_value="")
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr)
    parsed = asyncio.run(parse_file(UploadFile(filename=filename, file=io.BytesIO(_pdf("")))))
    assert parsed["pleading"] == "起诉状"
    ocr.assert_not_awaited()


def _post_upload(name: str, content: bytes) -> dict:
    res = TestClient(app).post("/api/upload", files=[("files", (name, content, "application/pdf"))])
    assert res.status_code == 200
    return res.json()


def test_upload_response_carries_the_pleading():
    body = _post_upload("虚构材料.pdf", _pdf(PLEADING))
    assert (body["files"][0]["identified_type"], body["files"][0]["pleading"]) == ("未知", "起诉状")
    assert "合同" in body["missing_materials"]  # 不顶替真正的合同
    contract = _post_upload("虚构安装合同.pdf", _pdf("电梯安装合同\n甲方：虚构置业有限公司，合同总价叁拾万元整"))
    assert contract["files"][0]["pleading"] is None


@pytest.mark.parametrize(("chosen", "expected"), [("未知", ("未知", "起诉状")), ("合同", ("合同", None))])
def test_split_piece_reports_the_pleading_unless_lawyer_chose_a_type(chosen, expected):
    request = {
        "filename": "虚构案件材料.pdf",
        "pieces": [
            {"type": chosen, "ranges": [{"start": 1, "end": 1}]},
            {"type": "合同", "ranges": [{"start": 2, "end": 2}]},
        ],
    }
    content = _pdf(PLEADING, "电梯安装合同\n甲方：虚构置业有限公司，合同总价叁拾万元整")
    res = TestClient(app).post(
        "/api/upload/split",
        data={"request": json.dumps(request)},
        files={"file": ("虚构案件材料.pdf", content, "application/pdf")},
    )
    assert res.status_code == 200
    first = res.json()["files"][0]
    assert (first["identified_type"], first["pleading"]) == expected
