# 审核工作区 S2（#252）：案件结果的材料定位里，出处在文字页上的字段带命中位置的高亮框（PDF 坐标，跨行每行一个）。
# 画框 / 只跳页的规则见 services/material_highlight.py 文件头（#252 维护者决定）。
# 材料、账号均为虚构；扫描件用 PyMuPDF 现场生成：第 1 页纯图片（扫描页），第 2 页是电子版文字（文字页），
# 第 3 页是整页图片上叠隐形文字（带扫描文字层的扫描页）。扫描页的识别文字直接放进 pages。
import asyncio
import json
from unittest.mock import AsyncMock

import fitz
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.services import auth_store, file_store, run_log

_SCAN = "虚构梧桐项目安装合同.pdf"
_TEXT = "虚构审批表.pdf"
_CONTRACT_NO = "WTAZ20260815"
_ADDRESS = "虚构省梧桐市长林区长林路88号梧桐花园"
_SITE = "虚构梧桐花园二期工程"
# 文字页上的行：(y 基线, 文字)。安装地址在「长林区」处断行，值跨两行
_TEXT_LINES = [
    (40, "虚构梧桐项目电梯安装合同"),
    (70, f"合同编号：{_CONTRACT_NO}"),
    (100, "安装地址：虚构省梧桐市长林区"),
    (115, "长林路88号梧桐花园"),
    (145, "签订日期：2026年8月15日"),
    (175, "甲方：虚构梧桐置业有限公司（以下无正文）"),
]
_FONT_SIZE = 10
_PAGE_H = 300


def _image(page: fitz.Page, shade: int) -> None:
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
    pix.set_rect(pix.irect, (shade, 120, 200))
    page.insert_image(page.rect, pixmap=pix)


def _material_pdf() -> bytes:
    """第 1 页扫描页（无文字层）、第 2 页文字页、第 3 页带扫描文字层的扫描页。"""
    doc = fitz.open()
    _image(doc.new_page(width=300, height=_PAGE_H), 60)
    text_page = doc.new_page(width=300, height=_PAGE_H)
    for y, line in _TEXT_LINES:
        text_page.insert_text((20, y), line, fontname="china-s", fontsize=_FONT_SIZE)
    scan = doc.new_page(width=300, height=_PAGE_H)
    _image(scan, 180)
    # 扫描仪 OCR 叠的隐形文字：按字数像文字页，但它是扫描文字层，坐标搜得到也不能拿来画框
    scan.insert_text(
        (20, 60),
        f"项目名称：{_SITE}（扫描仪识别）",
        fontname="china-s",
        fontsize=10,
        render_mode=3,
    )
    return doc.tobytes()


def _text_page_layer(pdf: bytes) -> str:
    """第 2 页的文字层原文（上传解析时 pages 里就是它）。"""
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        return doc[1].get_text()


def _fields(**extra: dict) -> dict:
    base = {
        "total_amount": {"value": 900000, "src": "《虚构审批表.pdf》"},
        "contract_no": {"value": _CONTRACT_NO, "src": f"《{_SCAN}》第2页"},
    }
    return {**base, **extra}


def _start_case(monkeypatch, fields: dict) -> str:
    # 第一次是抽取，第二次（没有断点时）是校验报告
    report = "虚构校验报告---HIGHLIGHT---虚构高亮列表"
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields, report]))
    pdf = _material_pdf()
    files = [
        {
            "filename": _TEXT,
            "identified_type": "审批表",
            "text": "虚构审批表",
            "file_id": None,
        },
        # 「未知」类型的扫描件：agent 不会对它按需 OCR，测试不发外部请求
        {
            "filename": _SCAN,
            "identified_type": "未知",
            "text": "",
            "is_scanned": True,
            "page_count": 3,
            "pages": [
                {"page": 1, "text": "虚构安装合同（封面）"},
                {"page": 2, "text": _text_page_layer(pdf)},
                {"page": 3, "text": f"项目名称：{_SITE}"},
            ],
            "file_id": file_store.put(pdf),
        },
    ]
    return asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id


def _case(
    monkeypatch, workspace: bool = True, run_id: str | None = None, **fields: dict
) -> dict:
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    run_id = run_id or _start_case(monkeypatch, _fields(**fields))
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    monkeypatch.setattr(config, "REVIEW_WORKSPACE_ENABLED", workspace, raising=False)
    auth_store.create_user("lawyer01", "虚构的足够长密码123")
    from app.main import app

    client = TestClient(app)
    client.cookies.update({"session": auth_store.create_session("lawyer01")})
    res = client.get(f"/api/case/{run_id}")
    assert res.status_code == 200
    return res.json()


def _line_box(index: int, prefix: str, text: str) -> tuple[float, float, float, float]:
    """
    文字页第 index 行里 prefix 之后的 text 所在的 PDF 坐标（左下角原点，x0 / 基线 / x1 / 字顶）：
    PyMuPDF 内置的 china-s 字体里中文、数字、字母、全角标点都占一个字号宽。
    """
    y = _TEXT_LINES[index][0]
    x0 = 20 + len(prefix) * _FONT_SIZE
    return x0, _PAGE_H - y, x0 + len(text) * _FONT_SIZE, _PAGE_H - y + _FONT_SIZE


def _close_to(
    box: dict, expected: tuple[float, float, float, float], slack: float = 4
) -> bool:
    """框把预期的字盖住，四边误差不超过 slack（字框含上下留白）。"""
    x0, base, x1, cap = expected
    return (
        abs(box["x0"] - x0) <= slack
        and abs(box["x1"] - x1) <= slack
        and box["y0"] <= base + 1
        and box["y1"] >= cap - 1
        and box["y1"] - box["y0"] <= _FONT_SIZE * 2
    )


def _highlight_events() -> list[dict]:
    raw = open(run_log.RUN_LOG_PATH, encoding="utf-8").read()
    return [
        json.loads(line) for line in raw.splitlines() if '"material_highlight"' in line
    ]


def test_single_line_value_on_text_page_gets_one_box(monkeypatch):
    # 合同编号在文字页第 2 行：一个框，PDF 坐标（左下角原点、单位 pt）落在这一行的「合同编号：」之后。
    # 扫描件来源的出处照样补标了 OCR 附注，但出处页是文字页、值在文字层里搜得到，照样画框
    body = _case(monkeypatch)
    assert "OCR识别，请核实" in body["extracted_fields"]["contract_no"]["src"]
    loc = body["material_locations"]["contract_no"]
    assert loc["page"] == 2
    (box,) = loc["boxes"]
    assert _close_to(box, _line_box(1, "合同编号：", _CONTRACT_NO)), box


def test_value_wrapped_across_lines_gets_one_box_per_line(monkeypatch):
    # 安装地址在「长林区」处断行：文字层里断行处没有空格，按锚定口径（去空白后比）照样命中，每行一个框
    body = _case(
        monkeypatch, install_address={"value": _ADDRESS, "src": f"《{_SCAN}》第2页"}
    )
    loc = body["material_locations"]["install_address"]
    assert loc["page"] == 2
    first, second = loc["boxes"]
    assert _close_to(first, _line_box(2, "安装地址：", "虚构省梧桐市长林区")), first
    assert _close_to(second, _line_box(3, "", "长林路88号梧桐花园")), second


def test_text_page_value_not_found_by_coordinates_falls_back_to_page_and_logs(
    monkeypatch,
):
    # 签订日期按日期等价命中（值 2026-08-15，原文「2026年8月15日」）：锚定片段原样在文字层里搜不中，
    # 退回只给页码；运行日志记一条退回（只记字段 key、页码、结果），不记取值和文件名
    body = _case(
        monkeypatch,
        contract_sign_date={"value": "2026-08-15", "src": f"《{_SCAN}》第2页"},
    )
    loc = body["material_locations"]["contract_sign_date"]
    assert loc["page"] == 2 and loc["boxes"] == []
    events = {e["field"]: e for e in _highlight_events()}
    assert {k: (e["page"], e["result"]) for k, e in events.items()} == {
        "contract_no": (2, "boxed"),
        "contract_sign_date": (2, "not_found"),
    }
    assert set(events["contract_sign_date"]) <= {
        "ts",
        "run_id",
        "event",
        "field",
        "page",
        "result",
        "user",
    }
    raw = open(run_log.RUN_LOG_PATH, encoding="utf-8").read()
    highlight_lines = "\n".join(
        line for line in raw.splitlines() if '"material_highlight"' in line
    )
    for secret in ("2026-08-15", "2026年8月15日", _CONTRACT_NO, "虚构梧桐", ".pdf"):
        assert secret not in highlight_lines


def test_value_appearing_twice_on_text_page_falls_back_to_page(monkeypatch):
    # 片段在这一页出现不止一处，说不清锚定用的是哪一处：不乱框，退回只给页码，日志结果记 multiple
    body = _case(
        monkeypatch, contract_party_a={"value": "虚构梧桐", "src": f"《{_SCAN}》第2页"}
    )
    loc = body["material_locations"]["contract_party_a"]
    assert loc["page"] == 2 and loc["boxes"] == []
    results = {e["field"]: e["result"] for e in _highlight_events()}
    assert results["contract_party_a"] == "multiple"


def test_scan_page_field_with_ocr_note_gets_no_box(monkeypatch):
    # 扫描页上带「OCR识别，请核实」附注的字段：只跳页，不画框——即使这一页的扫描文字层里搜得到这个值
    body = _case(monkeypatch, project_site={"value": _SITE, "src": f"《{_SCAN}》第3页"})
    assert "OCR识别，请核实" in body["extracted_fields"]["project_site"]["src"]
    loc = body["material_locations"]["project_site"]
    assert loc["page"] == 3 and loc["boxes"] == []
    # 扫描页不搜坐标，也不算文字页上的退回
    assert "project_site" not in {e["field"] for e in _highlight_events()}


def test_unverified_field_not_found_in_source_gets_no_box(monkeypatch):
    # 原文未找到的待核实字段：不给框（本片也不给定位，缺失 / 待核实的提示见 #254）
    body = _case(
        monkeypatch,
        contract_title={"value": "虚构的并不存在的标题", "src": f"《{_SCAN}》第2页"},
    )
    assert "原文未找到" in body["extracted_fields"]["contract_title"]["src"]
    assert not body["material_locations"].get("contract_title", {}).get("boxes")
    assert "contract_title" not in {e["field"] for e in _highlight_events()}


def test_switch_off_gives_no_boxes(monkeypatch):
    # 开关关闭：案件结果不带材料定位（也就没有框），与旧版一致；不搜坐标、不记日志
    run_id = _start_case(
        monkeypatch,
        _fields(install_address={"value": _ADDRESS, "src": f"《{_SCAN}》第2页"}),
    )
    body = _case(monkeypatch, workspace=False, run_id=run_id)
    assert body["material_locations"] == {}
    assert _highlight_events() == []
