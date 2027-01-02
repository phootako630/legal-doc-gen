# 审核工作区 S2（#252）：案件结果的材料定位里，出处在文字页上的字段带命中位置的高亮框（PDF 坐标，跨行每行一个）。
# 画框 / 只跳页的规则见 services/material_highlight.py 文件头（#252 维护者决定）。
# 材料、账号均为虚构；扫描件用 PyMuPDF 现场生成：第 1 页纯图片（扫描页），第 2 页是电子版文字（文字页），
# 第 3 页是整页图片上叠隐形文字（带扫描文字层的扫描页）。扫描页的识别文字直接放进 pages。
import asyncio
import json
import sys
from collections.abc import Callable
from pathlib import Path
from unittest.mock import AsyncMock

import fitz
import pytest
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.services import auth_store, file_store, material_highlight, run_log
from app.services.anchoring import anchor_value, literal_hits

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
    # 以下几行让等价命中的值按字面能在别处搜到（#252 评审）：金额 90000 与账号、台数「3」与「13台」、
    # 条款 4.1 与转引它的「按第4.1条」
    (205, "合同总价：人民币90,000.00元（玖万元整）"),
    (225, "乙方开户账号：6222 0219 0000 1234"),
    (245, "签约台数：3"),
    (265, "附件：虚构小区13台电梯报价单"),
    (285, "4.1 甲方应于验收合格后付款"),
    (305, "逾期付款按第4.1条约定计付"),
    # 「虚构青桐大道99号」出现两处：一处在一行里，一处在「虚构青桐」处断行、跨两行
    (330, "收货地址：虚构青桐大道99号"),
    (350, "备注：另送至虚构青桐"),
    (365, "大道99号仓库"),
    # 「ABAB」在「HT-ABABABA」里能从第 4、6 个字各命中一次，两次重叠，只算一处（用字母：数字值在更长的数字串里
    # 不算命中，#278）
    (385, "设备编号：HT-ABABABA"),
    # 填空式日期两边带空格（#280）：与值「2026年9月1日」只差空白
    (396, "验收日期：2026 年 9 月 1 日"),
]
_FONT_SIZE = 10
_PAGE_H = 400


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


def _start_case(
    monkeypatch, fields: dict, text_page: Callable[[str], str] | None = None
) -> str:
    """
    text_page 改写第 2 页交给 agent 的逐页文字（默认就是文字层原文），用来模拟锚定所用文字与文字层不一致。
    """
    # 第一次是抽取，第二次（没有断点时）是校验报告
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields]))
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
                {
                    "page": 2,
                    "text": (text_page or (lambda t: t))(_text_page_layer(pdf)),
                },
                {"page": 3, "text": f"项目名称：{_SITE}"},
            ],
            "file_id": file_store.put(pdf),
        },
    ]
    return asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id


def _case(
    monkeypatch,
    run_id: str | None = None,
    text_page: Callable[[str], str] | None = None,
    **fields: dict,
) -> dict:
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    run_id = run_id or _start_case(monkeypatch, _fields(**fields), text_page)
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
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


# material_highlight 日志事件允许出现的键：只有字段 key、页码、结果和计数，没有取值、文件名
_EVENT_KEYS = {"ts", "run_id", "event", "field", "page", "result", "hits", "user"}


def _highlight_events() -> list[dict]:
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    return [
        json.loads(line) for line in raw.splitlines() if '"material_highlight"' in line
    ]


def test_single_line_value_on_text_page_gets_one_box(monkeypatch):
    # 合同编号在文字页第 2 行：一个框，PDF 坐标（左下角原点、单位 pt）落在这一行的「合同编号：」之后。
    # 文字页上的 OCR 字段照样画框（#252 维护者决定）：整份文字很少、按扫描件处理的 PDF 里，字段通道是 ocr、
    # 出处带「OCR识别，请核实」附注；出处页是文字页、值在文字层里逐字命中就画框——框只说明原文这里写着这个值，
    # 附注照常保留，律师照常核实
    body = _case(monkeypatch)
    node = body["extracted_fields"]["contract_no"]
    assert node["channel"] == "ocr"
    assert "OCR识别，请核实" in node["src"]
    loc = body["material_locations"]["contract_no"]
    assert loc["page"] == 2 and loc["reason"] == "ocr_uncertain"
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


def test_equivalent_date_on_text_page_falls_back_to_page_and_logs(monkeypatch):
    # 签订日期按日期等价命中（值 2026-08-15，原文「2026年8月15日」）：命中片段只是值本身，不按字面搜坐标，
    # 退回只给页码；运行日志记一条退回（只记字段 key、页码、结果），不记取值和文件名
    body = _case(
        monkeypatch,
        contract_sign_date={"value": "2026-08-15", "src": f"《{_SCAN}》第2页"},
    )
    assert body["extracted_fields"]["contract_sign_date"]["anchor_literal"] is False
    assert body["extracted_fields"]["contract_no"]["anchor_literal"] is True
    loc = body["material_locations"]["contract_sign_date"]
    assert loc["page"] == 2 and loc["boxes"] == []
    events = {e["field"]: e for e in _highlight_events()}
    assert {k: (e["page"], e["result"], e["hits"]) for k, e in events.items()} == {
        "contract_no": (2, "boxed", 1),
        "contract_sign_date": (2, "equivalent", 0),
    }
    assert set(events["contract_sign_date"]) <= _EVENT_KEYS
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    highlight_lines = "\n".join(
        line for line in raw.splitlines() if '"material_highlight"' in line
    )
    for secret in ("2026-08-15", "2026年8月15日", _CONTRACT_NO, "虚构梧桐", ".pdf"):
        assert secret not in highlight_lines


def test_date_differing_only_in_whitespace_is_boxed(monkeypatch):
    # 值「2026年9月1日」，原文「2026 年 9 月 1 日」：锚定走日期等价，但只差空白，按字面命中（#280），画一个框；
    # 核实结论照旧
    body = _case(
        monkeypatch,
        contract_sign_date={"value": "2026年9月1日", "src": f"《{_SCAN}》第2页"},
    )
    node = body["extracted_fields"]["contract_sign_date"]
    assert node["verified"] is True and node["anchor_literal"] is True
    loc = body["material_locations"]["contract_sign_date"]
    assert loc["page"] == 2
    (box,) = loc["boxes"]
    assert _close_to(box, _line_box(len(_TEXT_LINES) - 1, "验收日期：", "2026 年 9 月 1 日")), box
    # 无框原因跟着变：不再说「原文写法与左侧内容不同」（#256 的 equivalent）
    assert (loc["hits"], loc["no_box"]) == (1, None)
    event = {e["field"]: e for e in _highlight_events()}["contract_sign_date"]
    assert (event["page"], event["result"], event["hits"]) == (2, "boxed", 1)


def test_ocr_misread_on_text_page_falls_back_to_page_and_logs(monkeypatch):
    # 字面命中、但在文字层里搜不中坐标：退回只给页码，日志记 not_found（#252 验收「搜不中退回只给页码并记日志」）。
    # 真实路径：整份文字不到 SCANNED_PDF_TEXT_THRESHOLD 的 PDF 上传时判为扫描件，其中的文字页也被按需 OCR；
    # 锚定比的是 OCR 文字（这里 OCR 把 0 认成 O），搜坐标用的是文字层，page_kind 却把这页判为文字页
    misread = _CONTRACT_NO.replace("20260815", "2026O815")
    body = _case(
        monkeypatch,
        text_page=lambda layer: layer.replace(_CONTRACT_NO, misread),
        contract_no={"value": misread, "src": f"《{_SCAN}》第2页"},
    )
    node = body["extracted_fields"]["contract_no"]
    assert node["verified"] is True and node["anchor_literal"] is True
    loc = body["material_locations"]["contract_no"]
    assert loc["page"] == 2 and loc["boxes"] == []
    event = {e["field"]: e for e in _highlight_events()}["contract_no"]
    assert (event["page"], event["result"], event["hits"]) == (2, "not_found", 0)
    assert set(event) <= _EVENT_KEYS
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    highlight_lines = "\n".join(
        line for line in raw.splitlines() if '"material_highlight"' in line
    )
    for secret in (misread, _CONTRACT_NO, "虚构梧桐", ".pdf"):
        assert secret not in highlight_lines


def test_combining_characters_on_text_page_are_not_boxed():
    # 文字层里是分解形式的重音字符（e + U+0301）：整段 NFKC 会合成一个字、逐字归一不会，处理后的原文与逐字坐标
    # 对不上，宁可不画框（not_found），不画到偏了的位置
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.insert_font(fontname="F0", fontbuffer=fitz.Font("cjk").buffer)
    page.insert_text((20, 40), "合同编号：WTGH20260901", fontname="F0", fontsize=10)
    page.insert_text(
        (20, 70), "供货方：虚构Socie\u0301te\u0301电梯", fontname="F0", fontsize=10
    )
    assert "\u0301" in page.get_text()
    # 片段在这一页的文字层里恰好命中一处：确保走的是「逐字归一与整段归一长度对不上」，不是「一处都不中」
    layer = "".join(c for c, _, _ in material_highlight._line_chars(page))
    assert len(literal_hits("WTGH20260901", layer)[1]) == 1
    assert material_highlight._search_page(page, "WTGH20260901") == ("not_found", (), 0)


def test_value_appearing_twice_on_text_page_boxes_every_hit(monkeypatch):
    # 片段在这一页逐字命中两处（标题行与甲方行）：两处都框出，按在文字里的先后排列；日志结果记 multiple、
    # 命中处数 hits 为 2，不记取值
    body = _case(
        monkeypatch, contract_party_a={"value": "虚构梧桐", "src": f"《{_SCAN}》第2页"}
    )
    loc = body["material_locations"]["contract_party_a"]
    assert loc["page"] == 2
    title, party_a = loc["boxes"]
    assert _close_to(title, _line_box(0, "", "虚构梧桐")), title
    assert _close_to(party_a, _line_box(5, "甲方：", "虚构梧桐")), party_a
    event = {e["field"]: e for e in _highlight_events()}["contract_party_a"]
    assert (event["result"], event["hits"]) == ("multiple", 2)
    assert set(event) <= _EVENT_KEYS


def test_hits_on_one_line_and_across_lines_each_get_their_boxes(monkeypatch):
    # 一处在一行里（一个框）、一处跨两行（两个框）：共三个框，按在文字里的先后排列
    body = _case(
        monkeypatch,
        contract_sign_place={"value": "虚构青桐大道99号", "src": f"《{_SCAN}》第2页"},
    )
    boxes = body["material_locations"]["contract_sign_place"]["boxes"]
    assert len(boxes) == 3, boxes
    one_line, first_half, second_half = boxes
    assert _close_to(one_line, _line_box(12, "收货地址：", "虚构青桐大道99号")), (
        one_line
    )
    assert _close_to(first_half, _line_box(13, "备注：另送至", "虚构青桐")), first_half
    assert _close_to(second_half, _line_box(14, "", "大道99号")), second_half
    event = {e["field"]: e for e in _highlight_events()}["contract_sign_place"]
    assert (event["result"], event["hits"]) == ("multiple", 2)


def test_overlapping_hits_count_as_one(monkeypatch):
    # 「ABAB」在「HT-ABABABA」里重叠命中两次：同一串字只框一处，结果 boxed、hits 为 1、只有一个框
    body = _case(
        monkeypatch, project_site={"value": "ABAB", "src": f"《{_SCAN}》第2页"}
    )
    (box,) = body["material_locations"]["project_site"]["boxes"]
    assert _close_to(box, _line_box(15, "设备编号：HT-", "ABAB")), box
    event = {e["field"]: e for e in _highlight_events()}["project_site"]
    assert (event["result"], event["hits"]) == ("boxed", 1)


def test_overlapping_hits_count_once_but_separate_hits_still_count():
    # 重叠的命中只算一处，另一行里不重叠的命中照样算：两处、两个框，按先后排列
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((20, 40), "设备编号：HT-ABABABA", fontname="china-s", fontsize=10)
    page.insert_text((20, 70), "备用编号：ABAB", fontname="china-s", fontsize=10)
    result, boxes, hits = material_highlight._search_page(page, "ABAB")
    assert (result, hits, len(boxes)) == ("multiple", 2, 2)
    first, second = boxes
    assert first["y0"] > second["y0"]  # PDF 坐标 y 向上：第一处在上面一行


# 同一文字页上既有合同总价、又有包含同一串数字的账号（#278）：账号在前，按字面搜「90000」会在账号里也命中
_AMOUNT_AND_ACCOUNT_LINES = [
    (40, "虚构梧桐项目电梯安装合同"),
    (70, "乙方开户账号：6222021900001234"),
    (100, "合同总价：90000元"),
]


def test_amount_also_inside_account_on_same_page_boxes_only_the_amount(monkeypatch):
    # 值 90000 的字段只有一个框、落在总价那一行；账号里的那串数字不框。日志 boxed、hits 为 1
    monkeypatch.setattr(
        sys.modules[__name__], "_TEXT_LINES", _AMOUNT_AND_ACCOUNT_LINES
    )
    body = _case(
        monkeypatch, total_amount={"value": "90000", "src": f"《{_SCAN}》第2页"}
    )
    node = body["extracted_fields"]["total_amount"]
    assert node["verified"] is True and node["anchor_literal"] is True
    (box,) = body["material_locations"]["total_amount"]["boxes"]
    assert _close_to(box, _line_box(2, "合同总价：", "90000")), box
    event = {e["field"]: e for e in _highlight_events()}["total_amount"]
    assert (event["page"], event["result"], event["hits"]) == (2, "boxed", 1)


# 同一文字页上既有带小数的「90000.50」、又有整数的「90000」（#289）：前一处的「90000」只是整数部分
_DECIMAL_AND_INTEGER_LINES = [
    (40, "虚构梧桐项目电梯安装合同"),
    (70, "设备暂估价：90000.50元"),
    (100, "合同总价：90000元"),
]


def test_amount_with_decimal_part_on_same_page_boxes_only_the_integer_amount(monkeypatch):
    # 值 90000 的字段按字面命中后一处、已核实；只框总价那一行，暂估价里的整数部分不框
    monkeypatch.setattr(
        sys.modules[__name__], "_TEXT_LINES", _DECIMAL_AND_INTEGER_LINES
    )
    body = _case(
        monkeypatch, total_amount={"value": "90000", "src": f"《{_SCAN}》第2页"}
    )
    node = body["extracted_fields"]["total_amount"]
    assert node["verified"] is True and node["anchor_literal"] is True
    (box,) = body["material_locations"]["total_amount"]["boxes"]
    assert _close_to(box, _line_box(2, "合同总价：", "90000")), box
    event = {e["field"]: e for e in _highlight_events()}["total_amount"]
    assert (event["page"], event["result"], event["hits"]) == (2, "boxed", 1)


def test_search_page_skips_hits_inside_longer_numbers():
    # 画框搜坐标时同样看数字边界：账号里的「90000」与全角账号里的都不框，只框总价
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((20, 40), "账号：6222021900001234", fontname="china-s", fontsize=10)
    page.insert_text((20, 70), "账号：６２２２０２１９００００１２３４", fontname="china-s", fontsize=10)
    page.insert_text((20, 100), "合同总价：90000元", fontname="china-s", fontsize=10)
    result, boxes, hits = material_highlight._search_page(page, "90000")
    assert (result, hits, len(boxes)) == ("boxed", 1, 1)
    assert boxes[0]["y0"] < 200 - 90  # 在第三行（PDF 坐标 y 向上）


def test_amount_at_line_end_followed_by_digit_on_next_line_is_boxed():
    # 行尾的金额、下一行行首是数字：两行之间断开，与锚定第 1 步（换行算空白）一致，照样画框（自评 Spec 1）
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((20, 40), "合同总价：90000", fontname="china-s", fontsize=10)
    page.insert_text((20, 70), "2 付款方式", fontname="china-s", fontsize=10)
    layer = "".join(c for c, _, _ in material_highlight._line_chars(page))
    assert anchor_value("90000", layer).literal is True
    result, boxes, hits = material_highlight._search_page(page, "90000")
    assert (result, hits, len(boxes)) == ("boxed", 1, 1)


@pytest.mark.parametrize("lines", [["90000. 50元"], ["90000 .50元"], ["90000.", "50元"], ["90000", ".50元"]])
def test_spaced_decimal_is_boxed_the_way_anchoring_decides(lines):
    # 小数点旁夹空格、或断行在小数点旁（#302）：锚定不认里面的「90000」，这里也不框；读对的「90000.50」照常画框。
    # 锚定比的文字里换行已折叠成空格，这里传的是保留换行的文字层，两边结论要一样
    doc = fitz.open()
    page = doc.new_page(width=300, height=300)
    for i, line in enumerate(["暂估价：", *lines]):
        page.insert_text((20, 40 + 30 * i), line, fontname="china-s", fontsize=10)
    layer = "".join(c for c, _, _ in material_highlight._line_chars(page))
    assert anchor_value("90000", layer).hit is False
    assert material_highlight._search_page(page, "90000") == ("not_found", (), 0)
    assert anchor_value("90000.50", layer).literal is True
    result, boxes, hits = material_highlight._search_page(page, "90000.50")
    assert (result, hits, len(boxes)) == ("boxed", 1, len(lines))
    # 后面另有一处完整的「90000」：两边都只认那一处
    page.insert_text((20, 250), "合同总价：90000元", fontname="china-s", fontsize=10)
    layer = "".join(c for c, _, _ in material_highlight._line_chars(page))
    assert anchor_value("90000", layer).literal is True
    result, boxes, hits = material_highlight._search_page(page, "90000")
    assert (result, hits, len(boxes)) == ("boxed", 1, 1)
    assert boxes[0]["y0"] < 300 - 230


def test_amount_after_list_number_is_boxed_whole():
    # 序号后面自带千分位的金额：锚定认整个金额、不认里面的「500」，画框也一样
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((20, 40), "已付款：", fontname="china-s", fontsize=10)
    page.insert_text((20, 70), "1. 234,500.00元", fontname="china-s", fontsize=10)
    layer = "".join(c for c, _, _ in material_highlight._line_chars(page))
    assert anchor_value("234,500.00", layer).literal is True
    result, boxes, hits = material_highlight._search_page(page, "234,500.00")
    assert (result, hits, len(boxes)) == ("boxed", 1, 1)
    assert anchor_value("500", layer).hit is False
    assert material_highlight._search_page(page, "500") == ("not_found", (), 0)


def test_decimal_amount_before_another_amount_is_boxed_whole():
    # 表格同一行的三格，取出的文字各占一行：框整个「45,000.50」，不框里面的「45,000」
    doc = fitz.open()
    page = doc.new_page()
    for i, cell in enumerate(["未付款金额", "45,000.50", "5,000.00"]):
        page.insert_text((40 + i * 130, 60), cell, fontname="china-s", fontsize=10)
    text = page.get_text()
    assert anchor_value("45,000", text).hit is False
    assert material_highlight._search_page(page, "45,000") == ("not_found", (), 0)
    assert anchor_value("45,000.50", text).literal is True
    result, boxes, hits = material_highlight._search_page(page, "45,000.50")
    assert (result, hits, len(boxes)) == ("boxed", 1, 1)


def test_scan_page_field_with_ocr_note_gets_no_box(monkeypatch):
    # 扫描页上带「OCR识别，请核实」附注的字段：只跳页，不画框——即使这一页的扫描文字层里搜得到这个值
    body = _case(monkeypatch, project_site={"value": _SITE, "src": f"《{_SCAN}》第3页"})
    assert "OCR识别，请核实" in body["extracted_fields"]["project_site"]["src"]
    loc = body["material_locations"]["project_site"]
    assert loc["page"] == 3 and loc["boxes"] == []
    # 扫描页不搜坐标，也不算文字页上的退回
    assert "project_site" not in {e["field"] for e in _highlight_events()}


def test_unverified_field_not_found_in_source_gets_no_box(monkeypatch):
    # 原文未找到的待核实字段：不给框，只跳到出处写的页（#254，见 test_material_missing_unverified.py）
    body = _case(
        monkeypatch,
        contract_title={"value": "虚构的并不存在的标题", "src": f"《{_SCAN}》第2页"},
    )
    assert "原文未找到" in body["extracted_fields"]["contract_title"]["src"]
    assert not body["material_locations"].get("contract_title", {}).get("boxes")
    assert "contract_title" not in {e["field"] for e in _highlight_events()}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        # 金额等价命中（原文「90,000.00元」）：按字面搜「90000」会框到账号「6222 0219 0000 1234」
        ("total_amount", "90000"),
        # 台数只认「台数：3」；按字面搜「3台」会框到「13台」
        ("elevator_qty_by_contract", "3台"),
        # 条款号按「4.1 甲方……」命中；按字面搜「第4.1条」会框到转引它的「按第4.1条约定」
        ("dispute_clause_location", "第4.1条"),
    ],
)
def test_equivalent_match_is_never_boxed_elsewhere(monkeypatch, key, value):
    body = _case(monkeypatch, **{key: {"value": value, "src": f"《{_SCAN}》第2页"}})
    node = body["extracted_fields"][key]
    assert node["verified"] is True and node["anchor_literal"] is False
    loc = body["material_locations"][key]
    assert loc["page"] == 2 and loc["boxes"] == []
    results = {e["field"]: e["result"] for e in _highlight_events()}
    assert results[key] == "equivalent"


def test_value_with_extra_space_matched_ignoring_whitespace_is_boxed(monkeypatch):
    # 值里多一个空格、去空白后命中（fuzzy）：与 literal_hits 同一口径，按字面命中，照样画框
    body = _case(
        monkeypatch,
        delivery_place={"value": "长林路 88号梧桐花园", "src": f"《{_SCAN}》第2页"},
    )
    assert body["extracted_fields"]["delivery_place"]["anchor_literal"] is True
    (box,) = body["material_locations"]["delivery_place"]["boxes"]
    assert _close_to(box, _line_box(3, "", "长林路88号梧桐花园")), box


def _strip_literal_flag(node: object) -> None:
    if isinstance(node, dict):
        node.pop("anchor_literal", None)
        for v in node.values():
            _strip_literal_flag(v)
    elif isinstance(node, list):
        for v in node:
            _strip_literal_flag(v)


def test_field_from_before_upgrade_without_literal_flag_gets_no_box(monkeypatch):
    # 升级前的会话：字段出处没有 anchor_literal，分不清是不是字面命中，一律只跳页，日志结果记 legacy
    anchored = nodes_mod.enrich_provenance

    def enrich_like_before(fields, files):
        anchored(fields, files)
        _strip_literal_flag(fields)

    monkeypatch.setattr(nodes_mod, "enrich_provenance", enrich_like_before)
    body = _case(monkeypatch)
    assert "anchor_literal" not in body["extracted_fields"]["contract_no"]
    loc = body["material_locations"]["contract_no"]
    assert loc["page"] == 2 and loc["boxes"] == []
    results = {e["field"]: e["result"] for e in _highlight_events()}
    assert results["contract_no"] == "legacy"


def _broken_text_layer(page):
    raise RuntimeError(f"模拟读文字层出错：{_SCAN} {_CONTRACT_NO}")


def test_text_layer_error_keeps_case_and_page_without_boxes(monkeypatch):
    # 读文字层出了意外的错：分析照常完成、取案件照常 200，这份材料的字段照常给页码、不给框；
    # 日志只记字段 key 与异常类型名，不记异常原文、取值、文件名
    monkeypatch.setattr(material_highlight, "_line_chars", _broken_text_layer)
    body = _case(monkeypatch)
    loc = body["material_locations"]["contract_no"]
    assert loc["page"] == 2 and loc["boxes"] == []
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    failed = [
        json.loads(line)
        for line in raw.splitlines()
        if '"material_highlight_failed"' in line
    ]
    assert failed and all(e["error"] == "RuntimeError" for e in failed)
    assert all("contract_no" in e["fields"] for e in failed)
    failed_lines = "\n".join(json.dumps(e, ensure_ascii=False) for e in failed)
    for secret in ("模拟", _CONTRACT_NO, "虚构梧桐", ".pdf"):
        assert secret not in failed_lines


def _user_space_pdf(mediabox: str, cropbox: str | None, rotate: int) -> bytes:
    """在 PDF 用户空间已知位置（x=100，基线 y=300）写一个词；页面框、裁剪框、旋转按参数改。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    font = doc.get_new_xref()
    doc.update_object(font, "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")
    content = doc.get_new_xref()
    doc.update_object(content, "<<>>")
    doc.update_stream(
        content,
        b"BT /F1 12 Tf 100 300 Td (TARGETWORD) Tj ET "
        b"BT /F1 12 Tf 100 200 Td (OTHER LINE OF TEXT) Tj ET",
    )
    doc.xref_set_key(page.xref, "Contents", f"{content} 0 R")
    doc.xref_set_key(page.xref, "Resources", f"<</Font<</F1 {font} 0 R>>>>")
    doc.xref_set_key(page.xref, "MediaBox", mediabox)
    if cropbox:
        doc.xref_set_key(page.xref, "CropBox", cropbox)
    doc.xref_set_key(page.xref, "Rotate", str(rotate))
    return doc.tobytes()


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
@pytest.mark.parametrize(
    ("mediabox", "cropbox"),
    [
        ("[0 0 595 842]", None),
        ("[0 -200 595 642]", None),
        ("[0 0 595 842]", "[50 100 500 700]"),
        ("[0 -200 595 642]", "[50 -100 500 600]"),
        ("[-30 -200 565 642]", "[20 -100 480 600]"),
    ],
)
def test_box_is_in_pdf_user_space_whatever_the_page_boxes_and_rotation(
    rotate, mediabox, cropbox
):
    # 框是 PDF 用户空间坐标：不随旋转变，也不因页面框原点为负、带裁剪框、横向偏移而错位
    with fitz.open(
        stream=_user_space_pdf(mediabox, cropbox, rotate), filetype="pdf"
    ) as doc:
        result, boxes, _ = material_highlight._search_page(doc[0], "TARGETWORD")
    assert result == "boxed"
    (box,) = boxes
    assert abs(box["x0"] - 100) < 1, box
    assert 295 <= box["y0"] <= 300 and 305 <= box["y1"] <= 314, box


def _ink(page: fitz.Page) -> fitz.Rect:
    """页面上渲染出来的字迹范围（页面坐标，pt）。"""
    zoom = 4
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csGRAY)
    dark = [i for i, v in enumerate(pix.samples) if v < 128]
    xs, ys = [i % pix.stride for i in dark], [i // pix.stride for i in dark]
    return fitz.Rect(min(xs), min(ys), max(xs) + 1, max(ys) + 1) / zoom


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
@pytest.mark.parametrize("ascent, descent", [(1058, -262), (1058, 262), (500, -500)])
def test_box_covers_the_glyphs_whatever_the_font_says(rotate, ascent, descent):
    """字体信息里的 Ascent / Descent 写错（如 Descent 写成正数）时，框仍盖住整行字，也不会高出一截压到邻行。"""
    text, size = "虚构路88号（东侧）gp", 20
    with fitz.open() as made:
        page = made.new_page(width=600, height=600)
        page.insert_font(fontname="F0", fontbuffer=fitz.Font("cjk").buffer)
        page.insert_text((300, 300), text, fontname="F0", fontsize=size, rotate=rotate)
        pdf = made.tobytes()
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        for xref in range(1, doc.xref_length()):
            if doc.xref_get_key(xref, "Type")[1] == "/FontDescriptor":
                doc.xref_set_key(xref, "Ascent", str(ascent))
                doc.xref_set_key(xref, "Descent", str(descent))
        pdf = doc.tobytes()
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        page = doc[0]
        result, boxes, _ = material_highlight._search_page(page, text)
        ink = _ink(page)
    assert result == "boxed"
    (b,) = boxes
    box = fitz.Rect(b["x0"], 600 - b["y1"], b["x1"], 600 - b["y0"])
    # 前端画框时四周各多留 2px，这里只容忍 0.5pt 的渲染误差
    assert (box + (-0.5, -0.5, 0.5, 0.5)).contains(ink), (box, ink)
    assert min(box.width, box.height) <= size * 1.2
