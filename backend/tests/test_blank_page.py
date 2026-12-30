# 扫描件的空白页（全白，或只有很淡的透印）不送识别、也不采用识别文字（#570）：识别服务会给空白页编出整段合同。空白页算读过，
# 不算识别失败，不让「合同已全文读完」失效。页面由代码生成，识别服务与 LLM 打桩，材料为虚构数据。
import asyncio
import io
import json

import fitz  # PyMuPDF
import pytest
from fastapi import UploadFile

from app.agent import nodes as nodes_mod
from app.services import cost_summary, file_parser, file_store, ocr_engine
from app.services.case_contract import pick_case_contract
from app.services.clause_absence import BREACH_ABSENT_NOTE, mark_dispute_absent
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import LPR_INTEREST_BASIS, apply_derived_fields
from app.services.page_reads import fully_read, read_and_unread

_NAME = "虚构安装合同.pdf"
_FAKE = (
    "电梯安装合同\n第八条　违约责任：甲方逾期付款的，每逾期一日按合同总价的千分之九支付违约金。\n"
    "第九条　争议解决：向虚构仲裁委员会申请仲裁。\n签订日期：2001年1月1日"
)
_BODY = "第五条 付款：验收合格后30日内，甲方支付合同总价的100%。\n第六条 工期：具备安装条件后60日内完成安装。\n（以下无正文）"


def _page(doc: fitz.Document, text: str = "", gray: float = 0.0, paper: float | tuple = 1.0) -> None:
    """一页扫描图：纸的底色 paper（灰度或颜色）、字的颜色 gray（0 黑，1 白），存成图片，没有文字层。"""
    drawn = fitz.open()
    page = drawn.new_page()
    page.draw_rect(page.rect, color=None, fill=paper if isinstance(paper, tuple) else (paper,) * 3)
    for i, line in enumerate(text.split("\n") if text else []):
        page.insert_text((80, 120 + i * 20), line, fontsize=10.5, fontname="china-s", color=(gray,) * 3)
    target = doc.new_page()
    target.insert_image(target.rect, stream=page.get_pixmap(dpi=150).tobytes("jpeg"))


def _pdf(*pages: dict) -> bytes:
    doc = fitz.open()
    for page in pages:
        _page(doc, **page)
    return doc.tobytes()


_WHITE: dict = {}
_SHOW_THROUGH = {"text": _BODY * 6, "gray": 0.92, "paper": 0.98}  # 背面透过来的字，比纸色只深一点
_NORMAL = {"text": _BODY}
_ORANGE = (0.95, 0.55, 0.15)


@pytest.fixture
def service(monkeypatch):
    """识别服务打桩：每次调用记下来，一律返回编造的合同；返回调用记录。"""
    calls: list[str | None] = []

    def fake(_img, prompt=None):
        calls.append(prompt)
        return _FAKE if prompt is None else json.dumps(
            {"parties": [{"role": "乙方", "date": "2001年1月1日", "date_legible": True}]}, ensure_ascii=False
        )

    monkeypatch.setattr(ocr_engine, "_keys", lambda: ["test-key"])
    monkeypatch.setattr(ocr_engine, "_ocr_image_b64", fake)
    return calls


@pytest.mark.parametrize(
    ("page", "blank"),
    [
        (_WHITE, True),
        ({"paper": 0.85}, True),  # 发灰的纸
        (_SHOW_THROUGH, True),
        ({"text": "- 3 -"}, True),  # 只有页码：没有内容可丢
        ({"text": _BODY, "gray": 0.8}, False),  # 浅灰的字也是内容
        ({"text": "（以下无正文）"}, False),  # 只有一行字
        (_NORMAL, False),
        ({"text": _BODY, "gray": 1.0, "paper": 0.0}, False),  # 黑底白字：判断不了
        # 中等底色上印白字：字比底色浅
        ({"text": _BODY, "gray": 1.0, "paper": 150 / 255}, False),
        ({"text": _BODY, "gray": 1.0, "paper": 200 / 255}, False),
        ({"text": _BODY, "gray": 1.0, "paper": _ORANGE}, False),
        ({"paper": _ORANGE}, True),
    ],
)
def test_blank_page_is_not_sent(service, page, blank):
    pdf = _pdf(page)
    text = asyncio.run(ocr_engine.ocr_page(pdf, 1))
    seal = asyncio.run(ocr_engine.ocr_signature_page(pdf, 1))
    assert (text, seal, len(service)) == ("", "", 0) if blank else (text == _FAKE and "2001" in seal and len(service) == 2)
    assert asyncio.run(ocr_engine.page_under_read(pdf, 1, "")) != blank  # 空白页的空串算读过，有字迹的页返回空串仍算没读到


def test_page_that_cannot_be_judged_is_sent_as_before(service, monkeypatch):
    monkeypatch.setattr(ocr_engine, "_render_page_b64", lambda _pdf, _n: "img")
    assert asyncio.run(ocr_engine.ocr_page(b"%PDF-broken", 1)) == _FAKE
    assert asyncio.run(ocr_engine.page_under_read(b"%PDF-broken", 1, ""))


def test_blank_first_page_does_not_decide_the_file_type(service):
    # 文件名认不出类型的扫描件按首页标题认：首页空白时不能凭编出来的「电梯安装合同」认成合同
    upload = UploadFile(filename="001.pdf", file=io.BytesIO(_pdf(_WHITE, _NORMAL)))
    assert asyncio.run(file_parser.parse_file(upload))["identified_type"] == "未知"
    assert service == []


_PENALTY = "甲方逾期付款的，每逾期一日按应付未付款项的万分之八支付违约金"


def _contract(pdf: bytes, page_count: int) -> dict:
    return {
        "filename": _NAME, "identified_type": "合同", "is_scanned": True, "page_count": page_count,
        "pages": [], "text": "", "file_id": file_store.put(pdf),
    }


def _analyze(monkeypatch, pdf: bytes, page_count: int, texts: dict[int, str]) -> tuple[dict, dict, list[str]]:
    """按需读完一份扫描合同：有字的页按 texts 识别；LLM 照给它的文字抽，返回（字段，材料，给 LLM 的提示词）。"""
    images = {ocr_engine._render_page_b64(pdf, n): t for n, t in texts.items()}
    fake_service = ocr_engine._ocr_image_b64
    monkeypatch.setattr(
        ocr_engine, "_ocr_image_b64", lambda img, prompt=None: images.get(img) or fake_service(img, prompt)
    )
    prompts: list[str] = []

    async def chat(messages, **_):
        prompts.append(messages[0]["content"])
        src = {"src": f"《{_NAME}》"}
        out = {"payment_clause_text": {"value": "验收合格后30日内，甲方支付合同总价的100%", **src}}
        if "2001年1月1日" in prompts[-1]:
            out["contract_sign_date"] = {"value": "2001年1月1日", **src}
            out["breach_interest_rate_text"] = {"value": "每逾期一日按合同总价的千分之九支付违约金", **src}
        if _PENALTY in prompts[-1]:
            out["breach_clause_text"] = {"value": _PENALTY, **src}
        return out

    monkeypatch.setattr(nodes_mod, "chat", chat)
    state = {"files": [_contract(pdf, page_count)], "extracted_fields": {}}
    out = asyncio.run(nodes_mod.ocr_augment_node(state))
    return out["extracted_fields"], out["files"][0], prompts


def test_blank_pages_in_a_contract_count_as_read(service, monkeypatch):
    texts = {1: "电梯安装合同，甲方虚构置业有限公司，乙方虚构电梯安装有限公司，安装电梯两台。", 3: _BODY}
    pdf = _pdf(_NORMAL, _WHITE, {"text": _BODY + "\n"}, _SHOW_THROUGH)
    fields, file, prompts = _analyze(monkeypatch, pdf, 4, texts)
    assert service == []  # 两页空白页都没有请求，也没有重试
    assert file["pages"][1] == {"page": 2, "text": "", "blank": True} and file["pages"][3]["blank"]
    assert fully_read(file) and read_and_unread(file) == ([1, 2, 3, 4], [])
    assert not any("2001年1月1日" in p or "千分之九" in p for p in prompts)
    # 合同读完了、没约定违约条款和争议条款：照常下结论，不说有页没读到
    assert fields["breach_interest_rate_text"]["src"] == f"《{_NAME}》{BREACH_ABSENT_NOTE}"
    mark_dispute_absent(fields, [file])
    assert "全文读完" in fields["dispute_clause_text"]["src"]
    apply_derived_fields(fields)
    text = render_complaint(fields)
    assert LPR_INTEREST_BASIS in text and "没有读到" not in text
    assert "2001" not in text and "千分之九" not in text


def test_light_text_on_a_coloured_page_is_read(service, monkeypatch):
    # 第 2 页橙底白字，写着违约和争议条款：照常识别、照常抽取，不写「合同已全文读完，未见……」
    clauses = f"第六条 {_PENALTY}。\n第七条 争议协商不成的，向工程所在地人民法院提起诉讼。"
    texts = {1: "电梯安装合同，甲方虚构置业有限公司，乙方虚构电梯安装有限公司，安装电梯两台。", 2: clauses, 3: _BODY}
    pdf = _pdf(_NORMAL, {"text": clauses, "gray": 1.0, "paper": _ORANGE}, {"text": _BODY + "\n"})
    fields, file, prompts = _analyze(monkeypatch, pdf, 3, texts)
    assert service == [] and "blank" not in file["pages"][1] and _PENALTY in prompts[-1]
    assert fields["breach_clause_text"]["value"] == _PENALTY
    assert BREACH_ABSENT_NOTE not in str(fields)
    apply_derived_fields(fields)
    assert fields["interest_term"]["value"] == "违约金"


def test_wholly_blank_contract_proves_nothing(service, monkeypatch):
    # 每页都看不到字迹（多半是扫坏了）：不能说合同没约定，留给律师
    fields, file, _ = _analyze(monkeypatch, _pdf(_WHITE, _WHITE), 2, {})
    assert service == [] and not fully_read(file)
    assert "第1–2页" in fields["breach_interest_rate_text"]["src"]
    mark_dispute_absent(fields, [file])
    assert "全文读完" not in str(fields["dispute_clause_text"])
    apply_derived_fields(fields)
    assert fields["interest_rate_basis"]["value"] is None


def test_wholly_blank_report_leaves_the_latest_date_open(service, monkeypatch):
    # 一份报告整份空白、另一份读到了日期：最晚日期可能漏掉空白的那份，要注明；报告里夹着空白页的不注明
    report = "电梯监督检验报告 设备品种：曳引驱动乘客电梯 设备代码：31101234562024000001 批准：某某 2024年3月5日"
    monkeypatch.setattr(ocr_engine, "_ocr_image_b64", lambda _img, prompt=None: report)

    def date_src(*pdfs: tuple[bytes, int]) -> str:
        files = [
            {**_contract(pdf, n), "filename": f"虚构报告{i}.pdf", "identified_type": "验收报告"}
            for i, (pdf, n) in enumerate(pdfs)
        ]
        out = asyncio.run(nodes_mod.report_ocr_node({"files": files, "extracted_fields": {}}))
        return out["extracted_fields"]["acceptance_latest_date"]["src"]

    assert "可能不全" not in date_src((_pdf(_NORMAL, _WHITE), 2))
    assert "可能不全，待核实" in date_src((_pdf(_NORMAL, _WHITE), 2), (_pdf(_WHITE), 1))


def test_blank_head_pages_of_another_contract():
    # 认本案合同：开头夹着空白页的照常认；开头全是空白的看不出编号，它也可能是本案合同
    def contract(name: str, *texts: str) -> dict:
        pages = [{"page": n, "text": t, **({} if t else {"blank": True})} for n, t in enumerate(texts, 1)]
        return {"filename": name, "identified_type": "合同", "is_scanned": True, "page_count": 3, "head_pages": pages}

    approval = {"filename": "审批表.pdf", "identified_type": "审批表", "text": "合同编号：XX9000050"}
    case = contract("甲.pdf", "电梯安装合同\n合同编号：XX9000050\n虚构小区电梯安装项目", "", _BODY)
    other = contract("乙.pdf", "电梯安装合同，虚构小区电梯安装项目，未写编号的另一份", "", _BODY)
    assert pick_case_contract([approval, case, other]).case is case
    picked = pick_case_contract([approval, case, contract("丙.pdf", "", "", "")])
    assert picked.case is None and "《丙.pdf》没读到合同编号" in picked.why


def test_blank_signature_page_keeps_the_date(service):
    contract = {**_contract(_pdf(_WHITE), 1), "pages": [{"page": 1, "text": "", "blank": True}]}
    sign = {"value": "2024年5月8日", "src": f"《{_NAME}》第1页（OCR识别，请核实）", "page": 1, "channel": "ocr"}
    out = asyncio.run(nodes_mod.signature_ocr_node({"files": [contract], "extracted_fields": {"contract_sign_date": sign}}))
    node = out["extracted_fields"]["contract_sign_date"]
    assert service == [] and node["value"] == "2024年5月8日"
    assert "这一页是空白页" in node["src"] and "识别失败" not in node["src"] and "待核实" in node["src"]


def test_blank_pages_are_not_charged():
    line = json.dumps({"ts": "2026-12-29T10:00:00+08:00", "event": "ocr_batch", "run_id": "r", "requested": 3, "ok": 3, "blank": 2})
    assert cost_summary.summarize([line], None, {"ocr_page": 0.5})["runs"]["r"]["cost"] == 0.5
