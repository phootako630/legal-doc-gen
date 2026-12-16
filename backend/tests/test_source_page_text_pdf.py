# 查看原件与材料面板同一口径（#309，PR #308 维护者决定第 1 点）：「查看原件」接口 POST /api/case/{run_id}/page 与审核页
# 「材料第 N 页」按钮用的 source_page_filenames，都按 material_location.is_viewable 判断，暂存开关按当前值判断。
#   扫描件（暂存了文件）—— 不论开关都能看，与现在一致。
#   文字版 PDF —— 开关打开且暂存了文件才能看；开关关闭（含开着时暂存过、后来关掉）或没暂存的，接口返回「文字版」提示
#                 （TEXT_ONLY），按钮列表里没有它。
# 材料与账号均为虚构；PDF 用 PyMuPDF 现场合成。
import asyncio

import fitz
import pytest
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.routers.source_page import TEXT_ONLY
from app.services import auth_store, file_store

_SCAN = "虚构梧桐项目安装合同.pdf"
_TEXT_PDF = "虚构梧桐项目补充协议.pdf"
_UNSTAGED = "虚构审批表.pdf"
_FIELDS = {
    "total_amount": {"value": 900000, "src": f"《{_UNSTAGED}》"},
    "paid_amount": {"value": 638667.2, "src": f"《{_UNSTAGED}》"},
    "unpaid_amount": {"value": 261332.8, "src": f"《{_UNSTAGED}》"},
}


def _pdf(pages: int) -> bytes:
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page(width=200, height=200).insert_text(
            (20, 40), "虚构补充协议正文", fontname="china-s", fontsize=9
        )
    return doc.tobytes()


def _case(monkeypatch, staging_now: bool) -> tuple[TestClient, str, dict]:
    """
    分析一个案件：暂存了的扫描件、暂存了的文字版 PDF（开关打开时上传的）、没暂存的文字版 PDF（开关关闭时上传的）；
    分析前把开关设成 staging_now，再以发起账号取案件结果。
    """
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", staging_now)

    async def chat(_messages, json_mode: bool = False):
        return dict(_FIELDS) if json_mode else "无冲突\n---HIGHLIGHT---\n"

    monkeypatch.setattr(nodes_mod, "chat", chat)
    # 「未知」类型：agent 不对它们按需 OCR、不做额外的模型调用
    base = {"identified_type": "未知", "page_count": 2}
    files = [
        base | {"filename": _SCAN, "text": "", "is_scanned": True, "file_id": file_store.put(_pdf(2))},
        base
        | {
            "filename": _TEXT_PDF,
            "text": "虚构补充协议正文",
            "is_scanned": False,
            "file_id": file_store.put(_pdf(2)),
        },
        base | {"filename": _UNSTAGED, "text": "虚构审批表", "is_scanned": False, "file_id": None},
    ]
    run_id = asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    auth_store.create_user("lawyer01", "虚构的足够长密码123")
    from app.main import app

    client = TestClient(app)
    client.cookies.update({"session": auth_store.create_session("lawyer01")})
    res = client.get(f"/api/case/{run_id}")
    assert res.status_code == 200
    return client, run_id, res.json()


def _page(client: TestClient, run_id: str, file: str):
    return client.post(f"/api/case/{run_id}/page", json={"file": file, "page": 2})


@pytest.mark.parametrize("staging", [True, False], ids=["staging_on", "staging_off"])
def test_scanned_material_viewable_regardless_of_switch(monkeypatch, staging):
    client, run_id, body = _case(monkeypatch, staging)
    assert _SCAN in body["source_page_filenames"]
    res = _page(client, run_id, _SCAN)
    assert res.status_code == 200 and res.headers["content-type"] == "image/png"


def test_staged_text_pdf_viewable_when_switch_on(monkeypatch):
    client, run_id, body = _case(monkeypatch, True)
    assert body["source_page_filenames"] == [_SCAN, _TEXT_PDF]
    res = _page(client, run_id, _TEXT_PDF)
    assert res.status_code == 200 and res.headers["content-type"] == "image/png"


def test_staged_text_pdf_not_viewable_when_switch_off(monkeypatch):
    # 开关打开时暂存过、后来关掉：文件还在，也按不可查看处理，与材料面板一致
    client, run_id, body = _case(monkeypatch, False)
    assert body["source_page_filenames"] == [_SCAN]
    res = _page(client, run_id, _TEXT_PDF)
    assert res.status_code == 404 and res.json()["detail"] == TEXT_ONLY


def test_switch_turned_off_after_analysis_hides_text_pdf(monkeypatch):
    # 开关按取用时的值判断：分析时开着、之后关掉，刷新取回的案件与接口都不再给文字版 PDF
    client, run_id, body = _case(monkeypatch, True)
    assert _TEXT_PDF in body["source_page_filenames"]
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", False)
    assert client.get(f"/api/case/{run_id}").json()["source_page_filenames"] == [_SCAN]
    res = _page(client, run_id, _TEXT_PDF)
    assert res.status_code == 404 and res.json()["detail"] == TEXT_ONLY


@pytest.mark.parametrize("staging", [True, False], ids=["staging_on", "staging_off"])
def test_unstaged_text_pdf_never_viewable(monkeypatch, staging):
    client, run_id, body = _case(monkeypatch, staging)
    assert _UNSTAGED not in body["source_page_filenames"]
    res = _page(client, run_id, _UNSTAGED)
    assert res.status_code == 404 and res.json()["detail"] == TEXT_ONLY
