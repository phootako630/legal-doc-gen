# 审核工作区 S3（#253）：文字版 PDF 进入材料面板。暂存开关 TEXT_PDF_STAGING_ENABLED（#245）打开时，
# 暂存了的文字版 PDF 与扫描件一样能在材料面板查看：值命中的字段给材料定位（文字页字面命中时带高亮框，#252），
# 缺失字段的材料列表带材料引用，原文未找到的字段跳到出处写的页，材料下载接口能取到文件。
# 开关关闭时与现在一致：文字版 PDF 的字段不给定位、下载接口取不到、原文未找到按「无法在线打开」提示。
# Word 不暂存，不论开关都显示解析出的文字（#247，细节见 test_material_word.py）。文字版 PDF 不送 OCR 由 test_text_pdf_staging.py 守住。
# 材料、账号均为虚构；PDF 用 PyMuPDF 现场合成，经上传接口解析。
import asyncio
import io

import fitz
import pytest
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.services import auth_store, file_store

_PDF = "虚构梧桐项目安装合同.pdf"
_WORD = "虚构审批表.docx"
_CONTRACT_NO = "WTAZ20260815"
_COVER = (
    "虚构梧桐项目电梯安装合同\n甲方：某某虚构置业有限公司\n乙方：某某虚构电梯工程有限公司\n"
    "第五条 合同总价：人民币玖拾万元整，甲方应于验收合格后三十日内支付至合同总价的95%。"
)
_PDF_TEXT = f"{_COVER}\n合同编号：{_CONTRACT_NO}"
_WORD_TEXT = "虚构诉讼流程审批表\n合同总价：900000元\n已付款：638667.2元\n欠款：261332.8元"
_FIELDS = {
    "total_amount": {"value": 900000, "src": f"《{_WORD}》"},
    "paid_amount": {"value": 638667.2, "src": f"《{_WORD}》"},
    "unpaid_amount": {"value": 261332.8, "src": f"《{_WORD}》"},
    "contract_no": {"value": _CONTRACT_NO, "src": f"《{_PDF}》第2页"},
}


def _text_pdf() -> bytes:
    """两页的文字版 PDF：第 1 页封面，第 2 页写着合同编号。"""
    doc = fitz.open()
    doc.new_page().insert_text((50, 100), _COVER, fontname="china-s", fontsize=9)
    doc.new_page().insert_text((50, 100), _PDF_TEXT, fontname="china-s", fontsize=9)
    return doc.tobytes()


def _docx() -> bytes:
    from docx import Document

    doc = Document()
    for line in _WORD_TEXT.splitlines():
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _upload(staging: bool, monkeypatch) -> list[dict]:
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", staging)
    from app.main import app

    res = TestClient(app).post(
        "/api/upload",
        files=[
            ("files", (name, io.BytesIO(data), "application/octet-stream"))
            for name, data in ((_PDF, _text_pdf()), (_WORD, _docx()))
        ],
    )
    assert res.status_code == 200, res.text
    files = res.json()["files"]
    # 「未知」类型：agent 不对它们做补读、条款定位等额外的模型调用，测试只走一次抽取
    for f in files:
        f["identified_type"] = "未知"
    return files


def _case(monkeypatch, staged: bool, staging_now: bool, **fields: dict) -> tuple[TestClient, dict]:
    """上传时暂存开关为 staged；分析后把开关切成 staging_now，再以发起账号取案件结果。"""
    files = _upload(staged, monkeypatch)
    assert files[0]["is_scanned"] is False and bool(files[0]["file_id"]) is staged
    assert files[1]["file_id"] is None

    async def chat(_messages, json_mode: bool = False):
        return {**_FIELDS, **fields} if json_mode else "无冲突\n---HIGHLIGHT---\n"

    monkeypatch.setattr(nodes_mod, "chat", chat)
    run_id = asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", staging_now)
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    monkeypatch.setattr(config, "REVIEW_WORKSPACE_ENABLED", True, raising=False)
    auth_store.create_user("lawyer01", "虚构的足够长密码123")
    from app.main import app

    client = TestClient(app)
    client.cookies.update({"session": auth_store.create_session("lawyer01")})
    res = client.get(f"/api/case/{run_id}")
    assert res.status_code == 200
    body = res.json()
    body["_run_id"] = run_id
    body["_file_id"] = files[0]["file_id"]
    return client, body


def test_staging_on_text_pdf_field_located_with_box_and_downloadable(monkeypatch):
    # 开关打开：文字版 PDF 的字段跳到命中页，文字页上字面命中带高亮框；下载接口取回的就是上传的那份
    client, body = _case(monkeypatch, staged=True, staging_now=True)
    assert body["extracted_fields"]["contract_no"]["verified"] is True
    loc = body["material_locations"]["contract_no"]
    assert loc["reason"] == "normal" and loc["page"] == 2
    assert len(loc["boxes"]) == 1
    # 出处是 Word 的字段显示 Word 解析文字（#247），不受暂存开关影响
    assert body["material_locations"]["total_amount"]["word"]["mark"] is not None

    res = client.get(f"/api/case/{body['_run_id']}/material/{loc['material']}")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/pdf"
    assert res.content == file_store.get(body["_file_id"])
    # 只给引用，不暴露暂存编号
    assert body["_file_id"] not in str({k: v for k, v in body.items() if k != "_file_id"})


@pytest.mark.parametrize(
    ("staged", "staging_now"),
    [(False, False), (True, False)],
    ids=["never_staged", "staged_then_switched_off"],
)
def test_staging_off_text_pdf_field_not_located_nor_downloadable(monkeypatch, staged, staging_now):
    # 开关关闭：与现在一致，文字版 PDF 的字段不给定位（前端显示「暂无可查看的材料页」）；
    # 开关打开时暂存过、后来关掉的，文件虽还在，也不给定位、下载接口取不到
    client, body = _case(monkeypatch, staged=staged, staging_now=staging_now)
    assert body["extracted_fields"]["contract_no"]["verified"] is True
    assert "contract_no" not in body["material_locations"]
    if staged:
        # 拿开关打开时会给出的引用去取，也取不到
        from app.services.material_location import material_ref

        ref = material_ref(body["_run_id"], body["_file_id"])
        res = client.get(f"/api/case/{body['_run_id']}/material/{ref}")
        assert res.status_code == 404


@pytest.mark.parametrize("staging", [True, False], ids=["staging_on", "staging_off"])
def test_missing_field_lists_text_pdf_as_viewable_only_when_staging_on(monkeypatch, staging):
    # 缺失字段：开关打开时文字版 PDF 带材料引用（律师点页码可跳），关闭时为 None（标「无法在线打开」）；Word 都带引用、标 word（显示解析文字，#247）。
    # 上传时都暂存：关闭的情形是暂存过、后来关掉开关——文件还在、有暂存编号，也不能当作可查看
    _, body = _case(
        monkeypatch, staged=True, staging_now=staging, contract_title={"value": None, "src": ""}
    )
    loc = body["material_locations"]["contract_title"]
    assert loc["reason"] == "missing"
    pdf, word = loc["materials"]
    assert pdf["name"] == _PDF and pdf["read"] == [1, 2] and pdf["unread"] == []
    if staging:
        assert pdf["material"] == body["material_locations"]["contract_no"]["material"]
    else:
        assert pdf["material"] is None
    assert word["name"] == _WORD and word["material"] and word["word"] is True


@pytest.mark.parametrize("staging", [True, False], ids=["staging_on", "staging_off"])
def test_unverified_text_pdf_field_follows_staging_switch(monkeypatch, staging):
    # 原文未找到：开关打开时文字版 PDF 能打开——写了页码的跳到那一页（不画框），没写页码的是 no_page；
    # 开关关闭时文字版 PDF 打不开（上传时暂存过也一样），一律 cannot_open。出处写 Word 的不论开关都显示 Word 解析文字、不标位置（#247）
    _, body = _case(
        monkeypatch,
        staged=True,
        staging_now=staging,
        contract_title={"value": "虚构的并不存在的标题", "src": f"《{_PDF}》第1页"},
        handover_clause_text={"value": "虚构的并不存在的移交条款", "src": f"《{_PDF}》签署页"},
        install_address={"value": "虚构的并不存在的地址", "src": f"《{_WORD}》"},
    )
    locations = body["material_locations"]
    for key in ("contract_title", "handover_clause_text", "install_address"):
        assert "原文未找到" in body["extracted_fields"][key]["src"], key
    word_loc = locations["install_address"]
    assert word_loc["reason"] == "not_found" and word_loc["page"] == 1
    assert word_loc["word"] == {"mark": None, "others": 0, "unmarked": None}
    if staging:
        assert locations["contract_title"] == {
            "material": locations["contract_no"]["material"],
            "page": 1,
            "reason": "not_found",
            "boxes": [],
            "hits": 0,
            "no_box": None,
        }
        assert locations["handover_clause_text"] == {
            "reason": "not_found_unviewable",
            "cause": "no_page",
        }
    else:
        for key in ("contract_title", "handover_clause_text"):
            assert locations[key] == {"reason": "not_found_unviewable", "cause": "cannot_open"}, key
