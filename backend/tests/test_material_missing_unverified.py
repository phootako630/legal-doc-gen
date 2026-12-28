# 审核工作区 S4（#254）：缺失字段与原文未找到的待核实字段在案件结果里的材料定位。
#   缺失     —— 附每份上传材料读过 / 没读过的页（口径同 agent 判断「读到」：有文字且不是退回去用的扫描文字层），
#               能在材料面板查看的材料带材料引用，律师点页码可跳过去。
#   原文未找到 —— 跳到模型在出处里写的那份材料、那一页，只给页码，不给高亮框。
# 材料、账号均为虚构；扫描件用 PyMuPDF 现场生成的纯图片页模拟，扫描页的识别文字直接放进 pages。
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import fitz
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.services import auth_store, file_store, run_log
from app.services.material_location import locate_fields

_SCAN = "虚构梧桐项目安装合同.pdf"
_TEXT = "虚构审批表.pdf"
_CONTRACT_NO = "WTAZ20260815"
_FIELDS = {
    "total_amount": {"value": 900000, "src": "《虚构审批表.pdf》"},
    "paid_amount": {"value": 638667.2, "src": "《虚构审批表.pdf》"},
    "unpaid_amount": {"value": 256266.8, "src": "《虚构审批表.pdf》"},
    "contract_no": {"value": _CONTRACT_NO, "src": f"《{_SCAN}》第2页"},
}


def _scan_pdf(pages: int) -> bytes:
    """纯图片页的 PDF（模拟扫描件：没有文字层）。"""
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=200, height=200)
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
        pix.set_rect(pix.irect, (i * 60 % 256, 120, 200))
        page.insert_image(page.rect, pixmap=pix)
    return doc.tobytes()


def _files() -> list[dict]:
    return [
        # 文字版审批表：没有暂存文件，材料面板打不开，只列页、不带材料引用
        {
            "filename": _TEXT,
            "identified_type": "审批表",
            "text": "虚构审批表",
            "is_scanned": False,
            "page_count": 1,
            "pages": [{"page": 1, "text": "虚构审批表"}],
            "file_id": None,
        },
        # 「未知」类型的扫描件：agent 不对它按需 OCR，测试不发外部请求。共 4 页：第 1、2 页已识别；
        # 第 3 页因页数上限没重新识别、退回去用扫描文字层（不算读过）；第 4 页因页数上限没读
        {
            "filename": _SCAN,
            "identified_type": "未知",
            "text": f"虚构安装合同\n合同编号：{_CONTRACT_NO}",
            "is_scanned": True,
            "page_count": 4,
            "pages": [
                {"page": 1, "text": "虚构安装合同"},
                {"page": 2, "text": f"合同编号：{_CONTRACT_NO}"},
                {"page": 3, "text": "扫描仪识别的文字", "scan_layer": True},
            ],
            "file_id": file_store.put(_scan_pdf(4)),
        },
    ]


def _case(monkeypatch, **fields: dict) -> dict:
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[{**_FIELDS, **fields}]))
    run_id = asyncio.run(runner.run_analyze(_files(), True, owner="lawyer01")).run_id
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    auth_store.create_user("lawyer01", "虚构的足够长密码123")
    from app.main import app

    client = TestClient(app)
    client.cookies.update({"session": auth_store.create_session("lawyer01")})
    res = client.get(f"/api/case/{run_id}")
    assert res.status_code == 200
    return res.json()


def _scan_ref(body: dict) -> str:
    """扫描件的材料引用（取自正常定位的合同编号）。"""
    return body["material_locations"]["contract_no"]["material"]


def test_missing_field_lists_read_and_unread_pages_of_each_material(monkeypatch):
    body = _case(monkeypatch, contract_title={"value": None, "src": ""})
    loc = body["material_locations"]["contract_title"]
    assert loc["reason"] == "missing"
    assert loc["materials"] == [
        {"name": _TEXT, "material": None, "read": [1], "unread": []},
        # 退回去用的扫描文字层页（第 3 页）与页数上限没读的页（第 4 页）都列为没读过
        {"name": _SCAN, "material": _scan_ref(body), "read": [1, 2], "unread": [3, 4]},
    ]
    assert "page" not in loc and "boxes" not in loc


def test_blank_field_is_missing_but_blank_optional_sentence_is_not(monkeypatch):
    # 空白串同缺失（起诉状写【待补充】）；可选句字段为空串是规则判定「不写这句」，不是缺失（口径同审核页）
    body = _case(
        monkeypatch,
        contract_title={"value": "  ", "src": ""},
        supplement_sentence={"value": "", "src": "未见补充协议，不写这句"},
    )
    assert body["material_locations"]["contract_title"]["reason"] == "missing"
    assert "supplement_sentence" not in body["material_locations"]


def test_unverified_field_jumps_to_cited_page_without_boxes(monkeypatch):
    # 原文未找到：跳到模型出处写的那份材料、那一页，不给框，也不在文字层里搜坐标（不记画框日志）
    body = _case(
        monkeypatch,
        contract_title={"value": "虚构的并不存在的标题", "src": f"《{_SCAN}》第2页"},
    )
    assert "原文未找到" in body["extracted_fields"]["contract_title"]["src"]
    loc = body["material_locations"]["contract_title"]
    assert loc == {
        "material": _scan_ref(body),
        "page": 2,
        "reason": "not_found",
        "boxes": [],
        # 原文未找到的不搜坐标：没有命中处数，也不说无框原因（面板另有「这一页没有找到这个值」，#256）
        "hits": 0,
        "no_box": None,
    }
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    assert '"material_highlight' not in raw


def test_unverified_field_without_viewable_cited_page_says_why(monkeypatch):
    # 原文未找到、却没有可跳的页：按原因给出，面板分别提示（PR #299 维护者决定第 3 点）
    #   no_page     —— 出处在这份材料后面没写页码、页码超出材料页数，或写的材料不在本案材料里
    #   cannot_open —— 出处写的材料在本案里，但材料面板打不开（如没有暂存的文字版材料；暂存了的见 test_material_text_pdf.py）
    body = _case(
        monkeypatch,
        contract_title={"value": "虚构的并不存在的标题", "src": f"《{_SCAN}》签署页"},
        handover_clause_text={"value": "虚构的并不存在的移交条款", "src": f"《{_SCAN}》第9页"},
        install_address={"value": "虚构的并不存在的地址", "src": f"《{_TEXT}》第1页"},
        # 出处引了两份材料、页码只写在后一份后面：页码不属于第一份，不拼成「第一份的第 2 页」（PR #299 Codex 评审）
        contract_sign_date={"value": "2099年1月1日", "src": f"《{_SCAN}》封面；《{_TEXT}》第2页"},
    )
    expected = {
        "contract_sign_date": "no_page",
        "contract_title": "no_page",
        "handover_clause_text": "no_page",
        "install_address": "cannot_open",
    }
    for key, cause in expected.items():
        assert "原文未找到" in body["extracted_fields"][key]["src"], key
        assert body["material_locations"][key] == {"reason": "not_found_unviewable", "cause": cause}, key


def test_unverified_without_not_found_note_not_located_as_not_found():
    # 口径同审核页：只有出处写了「原文未找到」的才按原文未找到跳页、提示核对；出处没有这句（如被别的规则改写过）时
    # 审核页不显示「待核实」，面板也不能提示「请核对」
    files = [{**_files()[1], "file_id": "f" * 32}]
    fields = {
        "contract_title": {"value": "虚构标题", "src": f"《{_SCAN}》第2页", "verified": False},
        "project_title": {
            "value": "虚构标题",
            "src": f"《{_SCAN}》第2页（原文未找到，待核实）",
            "verified": False,
        },
    }
    locations = locate_fields("r" * 32, fields, files, [])
    assert "contract_title" not in locations
    assert locations["project_title"]["reason"] == "not_found"


def _analyze_over_http(monkeypatch, files: list[dict], **fields: dict) -> tuple[dict, list[dict]]:
    """经 POST /api/analyze 发起分析（请求内容同前端 startAnalysis），返回 (案件结果, 状态里记下的上传材料)。"""
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[{**_FIELDS, **fields}]))
    from app.main import app

    client = TestClient(app)
    res = client.post("/api/analyze", json={"files": files, "internet_allowed": True})
    assert res.status_code == 200, res.text
    run_id = res.json()["run_id"]
    body = client.get(f"/api/case/{run_id}").json()
    stored = asyncio.run(runner.review_materials(run_id))
    assert stored is not None
    return body, stored[0]


_NOT_FOUND_TITLE = {"value": "虚构的并不存在的标题", "src": f"《{_SCAN}》第2页"}


def test_analyze_request_records_page_count_so_cited_page_jumps(monkeypatch):
    # 分析请求带上材料页数（前端 startAnalysis 的 page_count）：状态里记下真实页数，原文未找到的字段按出处写的页跳过去
    body, stored = _analyze_over_http(monkeypatch, _files(), contract_title=_NOT_FOUND_TITLE)
    assert [f["page_count"] for f in stored] == [1, 4]
    loc = body["material_locations"]["contract_title"]
    assert (loc["reason"], loc["page"]) == ("not_found", 2)


def test_analyze_request_without_page_count_records_zero(monkeypatch):
    # 请求漏传页数（前端曾漏传）：状态里记成 0。出处页是模型写的、页数不知道就无从核对，原文未找到的字段不跳页；
    # 值命中的字段页码来自锚定，照样跳（material_location._page_within）
    files = [{k: v for k, v in f.items() if k != "page_count"} for f in _files()]
    body, stored = _analyze_over_http(monkeypatch, files, contract_title=_NOT_FOUND_TITLE)
    assert [f["page_count"] for f in stored] == [0, 0]
    assert body["material_locations"]["contract_title"] == {"reason": "not_found_unviewable", "cause": "no_page"}
    assert body["material_locations"]["contract_no"]["page"] == 2
