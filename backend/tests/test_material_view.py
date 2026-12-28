# 审核工作区 S1（#246）的后端接口：案件结果里的材料定位、材料下载接口、「查看字段材料」事件。
# 材料下载供 PDF.js 分段读取：支持 Range；只有发起分析的账号能取（别人的、过期的会话一律 404，不透露是否存在）；
# 禁止缓存；URL 只含会话内的不透明材料引用，不含文件名，也不接受客户端传入的暂存编号。
# 材料、账号均为虚构；扫描件用 PyMuPDF 现场生成的纯图片页模拟，扫描页的识别文字直接放进 pages。
import asyncio
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock

import fitz
import pytest
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.services import auth_store, file_store, run_log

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


def _start_case(
    monkeypatch, owner: str | None = "lawyer01", fields: dict | None = None
) -> str:
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields or _FIELDS]))
    files = [
        {
            "filename": _TEXT,
            "identified_type": "审批表",
            "text": "虚构审批表",
            "file_id": None,
        },
        # 「未知」类型的扫描件：agent 不会对它按需 OCR，测试不发外部请求；识别文字按页给出
        {
            "filename": _SCAN,
            "identified_type": "未知",
            "text": f"虚构安装合同\n合同编号：{_CONTRACT_NO}",
            "is_scanned": True,
            "page_count": 3,
            "pages": [
                {"page": 1, "text": "虚构安装合同"},
                {"page": 2, "text": f"合同编号：{_CONTRACT_NO}"},
                {"page": 3, "text": "（以下无正文）"},
            ],
            "file_id": file_store.put(_scan_pdf(3)),
        },
    ]
    return asyncio.run(runner.run_analyze(files, True, owner=owner)).run_id


def _client(monkeypatch, user: str) -> TestClient:
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    auth_store.create_user(user, "虚构的足够长密码123")
    from app.main import app

    client = TestClient(app)
    client.cookies.update({"session": auth_store.create_session(user)})
    return client


def test_scanned_normal_field_located_to_material_page(monkeypatch):
    # 出处为扫描件、值在原文命中、审核页显示「正常」的字段：给出材料引用和页码；文字版材料见 test_material_text_pdf.py（#253）。
    # 模型出处没写文件名时系统不补标 OCR 附注（补出处时才写上命中的扫描件），审核页显示「正常」
    fields = {**_FIELDS, "contract_no": {"value": _CONTRACT_NO, "src": "第2页"}}
    run_id = _start_case(monkeypatch, fields=fields)
    res = _client(monkeypatch, "lawyer01").get(f"/api/case/{run_id}")
    assert res.status_code == 200
    body = res.json()
    assert body["extracted_fields"]["contract_no"]["src"] == f"《{_SCAN}》第2页"
    locations = body["material_locations"]
    loc = locations["contract_no"]
    assert loc["reason"] == "normal"
    assert loc["page"] == 2
    assert isinstance(loc["material"], str) and loc["material"]
    # 文字版材料上的字段不给页（#253）。这里金额三项不勾稽、审核页显示冲突，按来源列出（#255），
    # 唯一的来源在文字版审批表上，定不到页
    total = locations["total_amount"]
    assert total["reason"] == "conflict"
    assert [(s["field"], s["material"], s["page"]) for s in total["sources"]] == [
        ("total_amount", None, None)
    ]


def test_ocr_annotated_scanned_field_located_as_ocr_uncertain(monkeypatch):
    # 扫描件来源的出处由系统补标「（OCR识别，请核实）」，审核页显示「待核实」：照常跳页，
    # 但定位依据与审核页状态一致，记为 ocr_uncertain（给不给框看出处页是不是文字页，见 test_material_highlight.py）
    run_id = _start_case(monkeypatch)
    body = _client(monkeypatch, "lawyer01").get(f"/api/case/{run_id}").json()
    assert "OCR识别，请核实" in body["extracted_fields"]["contract_no"]["src"]
    loc = body["material_locations"]["contract_no"]
    assert loc["reason"] == "ocr_uncertain"
    assert loc["page"] == 2


def test_scanned_field_with_pending_verification_note_located_as_ocr_uncertain(
    monkeypatch,
):
    # 出处没有 OCR 附注、但写了「待核实」（如签署栏未复核）的扫描件字段：审核页显示「待核实」，
    # 照常跳页，定位依据记 ocr_uncertain
    src = "第2页（签署栏未复核：虚构的复核说明），待核实"
    fields = {**_FIELDS, "contract_no": {"value": _CONTRACT_NO, "src": src}}
    run_id = _start_case(monkeypatch, fields=fields)
    body = _client(monkeypatch, "lawyer01").get(f"/api/case/{run_id}").json()
    shown = body["extracted_fields"]["contract_no"]["src"]
    assert shown.startswith(f"《{_SCAN}》第2页")
    assert "待核实" in shown and "OCR" not in shown
    loc = body["material_locations"]["contract_no"]
    assert loc["reason"] == "ocr_uncertain"
    assert loc["page"] == 2


def _material_url(client: TestClient, run_id: str, key: str = "contract_no") -> str:
    loc = client.get(f"/api/case/{run_id}").json()["material_locations"][key]
    return f"/api/case/{run_id}/material/{loc['material']}"


def test_owner_downloads_material_without_caching(monkeypatch):
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    res = client.get(_material_url(client, run_id))
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["accept-ranges"] == "bytes"
    assert "no-store" in res.headers["cache-control"]
    assert fitz.open(stream=res.content, filetype="pdf").page_count == 3


def test_material_download_supports_range(monkeypatch):
    # PDF.js 分段读取：只取请求的字节段，返回 206 与 Content-Range
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    whole = client.get(url).content
    res = client.get(url, headers={"Range": "bytes=100-299"})
    assert res.status_code == 206
    assert res.content == whole[100:300]
    assert res.headers["content-range"] == f"bytes 100-299/{len(whole)}"
    assert "no-store" in res.headers["cache-control"]


def test_multi_range_request_gets_whole_file(monkeypatch):
    # PDF.js 只发单段 Range；多段 Range 忽略，按没有 Range 返回整份（避开多段合并的高开销解析）
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    whole = client.get(url).content
    res = client.get(url, headers={"Range": "bytes=0-9,20-29,40-49"})
    assert res.status_code == 200
    assert res.content == whole
    assert "content-range" not in res.headers
    assert "no-store" in res.headers["cache-control"]
    assert client.get(url, headers={"Range": "bytes=0-9"}).status_code == 206


_NOT_SINGLE_RANGE = ["bytes=0-9 20-29", "bytes=0-9;20-29", "bytes=0-9, 20-29"]


def test_range_not_in_single_form_gets_whole_file(monkeypatch):
    # 只放行 bytes=a-b、bytes=a-、bytes=-n：空格、分号分隔的多段写法同样按没有 Range 返回整份
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    whole = client.get(url).content
    for http_range in _NOT_SINGLE_RANGE:
        res = client.get(url, headers={"Range": http_range})
        assert res.status_code == 200, http_range
        assert res.content == whole, http_range
        assert "content-range" not in res.headers
        assert "no-store" in res.headers["cache-control"]


def test_single_range_forms_get_206(monkeypatch):
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    whole = client.get(url).content
    size = len(whole)
    for http_range, part, content_range in [
        ("bytes=100-299", whole[100:300], f"bytes 100-299/{size}"),
        ("bytes=100-", whole[100:], f"bytes 100-{size - 1}/{size}"),
        ("bytes=-50", whole[-50:], f"bytes {size - 50}-{size - 1}/{size}"),
    ]:
        res = client.get(url, headers={"Range": http_range})
        assert res.status_code == 206, http_range
        assert res.content == part, http_range
        assert res.headers["content-range"] == content_range
        assert "no-store" in res.headers["cache-control"]


def test_unsatisfiable_and_malformed_range_not_cached(monkeypatch):
    # Range 超出文件（416）、起点大于终点（400）：与其他响应一样禁止缓存
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    size = len(client.get(url).content)
    beyond = client.get(url, headers={"Range": f"bytes={size + 10}-"})
    assert beyond.status_code == 416
    assert beyond.headers["content-range"] == f"*/{size}"
    backwards = client.get(url, headers={"Range": "bytes=300-100"})
    assert backwards.status_code == 400
    assert backwards.text == "Range 请求头无效：起点不能大于终点"
    for res in (beyond, backwards):
        assert "no-store" in res.headers["cache-control"]
        assert res.headers["pragma"] == "no-cache"


def test_head_request_not_supported(monkeypatch):
    # 只服务 GET：PDF.js 不发 HEAD，响应类也不处理只发响应头的请求
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    assert client.head(_material_url(client, run_id)).status_code == 405


def test_multi_range_branch_never_opens_file_by_path(monkeypatch):
    # 兜底：即使将来改动让多段 Range 走到父类的多段分支，也只拒绝、不按路径打开文件
    from app.routers import material as material_router

    opened: list[object] = []

    async def record_open(*args, **kwargs):
        opened.append(args)
        raise AssertionError("多段分支不应按路径打开文件")

    monkeypatch.setattr(material_router.anyio, "open_file", record_open)
    response = material_router._SingleRangeFileResponse(
        "/nonexistent.pdf", media_type="application/pdf"
    )
    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    with pytest.raises(RuntimeError):
        asyncio.run(
            response._handle_multiple_ranges(send, [(0, 10), (20, 30)], 100, False)
        )
    assert opened == []
    assert sent == []


def _cleanup_once_file_opened(monkeypatch) -> None:
    """过期清理在响应已打开文件、还没发出响应头时删掉文件。"""
    from app.routers import material as material_router

    cls = material_router._SingleRangeFileResponse
    set_stat_headers = cls.set_stat_headers

    def cleanup_then_set(self, stat_result):
        if os.path.exists(self.path):
            os.remove(self.path)
        set_stat_headers(self, stat_result)

    monkeypatch.setattr(cls, "set_stat_headers", cleanup_then_set)


def test_non_single_range_of_material_removed_before_sending(monkeypatch):
    # 非单段写法也不按路径重新打开文件：打开后被清理仍从句柄读完整份（不会连接中断），之后的请求回统一 404
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    whole = client.get(url).content
    missing = client.get(f"/api/case/{run_id}/material/{'0' * 32}").json()
    _cleanup_once_file_opened(monkeypatch)
    res = client.get(url, headers={"Range": "bytes=0-9 20-29"})
    assert res.status_code == 200
    assert res.content == whole
    res = client.get(url, headers={"Range": "bytes=0-9;20-29"})
    assert res.status_code == 404
    assert res.json() == missing
    assert "no-store" in res.headers["cache-control"]


def test_material_removed_by_cleanup_before_sending_gets_404(monkeypatch):
    # 过期清理恰好在「查到暂存文件」之后、发送之前删掉文件：回同一句 404 并禁止缓存，不是 500
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    missing = client.get(f"/api/case/{run_id}/material/{'0' * 32}").json()
    found = file_store.path

    def path_then_cleanup(file_id):
        full = found(file_id)
        if full is not None:
            os.remove(full)
        return full

    monkeypatch.setattr(file_store, "path", path_then_cleanup)
    res = client.get(url)
    assert res.status_code == 404
    assert res.json() == missing
    assert "no-store" in res.headers["cache-control"]


def _cleanup_when_response_starts(monkeypatch) -> None:
    """过期清理在路由已交出响应、还没发出响应头时删掉文件（purge_expired 在线程里并发）。"""
    from app.routers import material as material_router

    cls = material_router._SingleRangeFileResponse
    send_response = cls.__call__

    async def cleanup_then_send(self, scope, receive, send):
        os.remove(self.path)
        await send_response(self, scope, receive, send)

    monkeypatch.setattr(cls, "__call__", cleanup_then_send)


def test_material_removed_when_response_starts_gets_404(monkeypatch):
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    missing = client.get(f"/api/case/{run_id}/material/{'0' * 32}").json()
    _cleanup_when_response_starts(monkeypatch)
    res = client.get(url)
    assert res.status_code == 404
    assert res.json() == missing
    assert "no-store" in res.headers["cache-control"]


def test_range_request_for_material_removed_when_response_starts_gets_404(monkeypatch):
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    missing = client.get(f"/api/case/{run_id}/material/{'0' * 32}").json()
    _cleanup_when_response_starts(monkeypatch)
    res = client.get(url, headers={"Range": "bytes=100-299"})
    assert res.status_code == 404
    assert res.json() == missing
    assert "no-store" in res.headers["cache-control"]


def _cleanup_once_headers_sent(monkeypatch) -> None:
    """过期清理在响应头已发出、正文还没发时删掉文件。"""
    from app.routers import material as material_router

    cls = material_router._SingleRangeFileResponse
    send_response = cls.__call__

    async def cleanup_after_headers(self, scope, receive, send):
        async def send_then_cleanup(message):
            await send(message)
            if message["type"] == "http.response.start":
                os.remove(self.path)

        await send_response(self, scope, receive, send_then_cleanup)

    monkeypatch.setattr(cls, "__call__", cleanup_after_headers)


def test_material_removed_after_headers_sent_still_arrives_whole(monkeypatch):
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    whole = client.get(url).content
    _cleanup_once_headers_sent(monkeypatch)
    res = client.get(url)
    assert res.status_code == 200
    assert res.content == whole


def test_range_of_material_removed_after_headers_sent_still_arrives_whole(monkeypatch):
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    whole = client.get(url).content
    _cleanup_once_headers_sent(monkeypatch)
    res = client.get(url, headers={"Range": "bytes=100-299"})
    assert res.status_code == 206
    assert res.content == whole[100:300]


def test_other_account_gets_404(monkeypatch):
    run_id = _start_case(monkeypatch)
    url = _material_url(_client(monkeypatch, "lawyer01"), run_id)
    other = _client(monkeypatch, "lawyer02")
    res = other.get(url)
    assert res.status_code == 404
    assert "no-store" in res.headers["cache-control"]
    # 与根本不存在的材料同一句提示，不透露材料是否存在
    missing = other.get(f"/api/case/{run_id}/material/{'0' * 32}")
    assert res.json() == missing.json()


def test_expired_case_gets_404(monkeypatch):
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    monkeypatch.setattr(config, "CASE_RETENTION_DAYS", -1)
    assert client.get(url).status_code == 404


def test_cannot_fetch_other_sessions_material_or_by_file_id(monkeypatch):
    # 同一账号的两个会话：A 会话的材料引用放到 B 会话的 URL 上取不到；直接传暂存编号也取不到
    first = _start_case(monkeypatch)
    second = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    ref = client.get(f"/api/case/{first}").json()["material_locations"]["contract_no"][
        "material"
    ]
    assert client.get(f"/api/case/{first}/material/{ref}").status_code == 200
    assert client.get(f"/api/case/{second}/material/{ref}").status_code == 404
    for file_id in os.listdir(file_store.UPLOAD_DIR):
        assert client.get(f"/api/case/{first}/material/{file_id}").status_code == 404
    assert client.get(f"/api/case/{first}/material/..%2F..%2Fetc").status_code == 404


def test_filename_and_file_id_never_in_url_or_headers(monkeypatch):
    # 访问日志记完整请求行：材料 URL 里只有会话编号和不透明引用，没有文件名、暂存编号；响应头也不带文件名
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    (file_id,) = os.listdir(file_store.UPLOAD_DIR)
    assert url.startswith(f"/api/case/{run_id}/material/")
    assert file_id not in url and "虚构" not in url and ".pdf" not in url
    headers = json.dumps(dict(client.get(url).headers), ensure_ascii=False)
    assert "虚构" not in headers and "filename" not in headers.lower()
    assert file_id not in json.dumps(client.get(f"/api/case/{run_id}").json())


def _views(raw: str) -> list[dict]:
    return [
        json.loads(line) for line in raw.splitlines() if '"field_material_view"' in line
    ]


def test_field_material_view_logged_once_per_report_with_key_only(monkeypatch):
    # 律师每选中一个字段，前端报一次「查看字段材料」；运行日志只记字段 key，不记文件名、取值；
    # PDF.js 的分段请求不计数
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    url = _material_url(client, run_id)
    view = f"/api/case/{run_id}/material-view"
    assert client.post(view, json={"field": "contract_no"}).status_code == 204
    client.get(url, headers={"Range": "bytes=0-99"})
    client.get(url, headers={"Range": "bytes=100-199"})
    assert client.post(view, json={"field": "非法 key"}).status_code == 204
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    assert [(v["run_id"], v["field"]) for v in _views(raw)] == [
        (run_id, "contract_no"),
        (run_id, None),
    ]
    assert "虚构梧桐" not in raw and "WTAZ20260815" not in raw


def test_field_material_view_of_other_account_gets_404(monkeypatch):
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    run_id = _start_case(monkeypatch)
    res = _client(monkeypatch, "lawyer02").post(
        f"/api/case/{run_id}/material-view", json={"field": "contract_no"}
    )
    assert res.status_code == 404
    assert _views(Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")) == []


def _events(raw: str, name: str) -> int:
    return sum(1 for line in raw.splitlines() if f'"{name}"' in line)


def test_field_material_view_does_not_recompute_case(monkeypatch):
    # #331：上报只核对会话归属，不取完整案件状态——不重算材料定位，不再记 run_state 与 material_highlight，
    # 只多一条 field_material_view。material_highlight 只在取案件状态（_collect）里记，这里的扫描件样例
    # 不画框、本就不记；断言 _collect 没被调用即守住它（文字页画框日志见 test_material_highlight.py）
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    run_id = _start_case(monkeypatch)
    client = _client(monkeypatch, "lawyer01")
    client.get(f"/api/case/{run_id}")  # 审核页加载案件：照常定位、记 run_state
    before = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    assert _events(before, "run_state") > 0
    collect = AsyncMock(side_effect=AssertionError("上报不应取完整案件状态"))
    monkeypatch.setattr(runner, "_collect", collect)
    res = client.post(f"/api/case/{run_id}/material-view", json={"field": "contract_no"})
    assert res.status_code == 204
    collect.assert_not_called()
    after = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    for name, added in [
        ("field_material_view", 1),
        ("run_state", 0),
        ("material_highlight", 0),
    ]:
        assert _events(after, name) - _events(before, name) == added, name


_GONE = "上次的案件已过期或不存在，请重新上传材料"


def test_field_material_view_of_gone_case_gets_404_with_same_message(monkeypatch):
    # 别的账号的、过期的、不存在的会话：同一句 404 提示（不透露是否存在），不记日志
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    run_id = _start_case(monkeypatch)
    owner = _client(monkeypatch, "lawyer01")
    other = _client(monkeypatch, "lawyer02")
    body = {"field": "contract_no"}
    responses = [
        other.post(f"/api/case/{run_id}/material-view", json=body),
        owner.post(f"/api/case/{'0' * 32}/material-view", json=body),
        owner.post("/api/case/not-a-run-id/material-view", json=body),
    ]
    monkeypatch.setattr(config, "CASE_RETENTION_DAYS", -1)
    responses.append(owner.post(f"/api/case/{run_id}/material-view", json=body))
    for res in responses:
        assert res.status_code == 404
        assert res.json() == {"detail": _GONE}
    assert _views(Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")) == []


# ── 同名材料（#121）：原「材料第 N 页」接口的同名用例改由材料定位守住（#260）────────────────────────────
_SECOND = "虚构梧桐项目安装合同(2).pdf"


def _same_name_case(monkeypatch, src: str) -> tuple[TestClient, str, dict, bytes]:
    """两份同名扫描件；字段出处为 src。返回客户端、会话编号、案件结果与第二份的字节。"""
    fields = {**_FIELDS, "contract_no": {"value": _CONTRACT_NO, "src": src}}
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields]))
    scan = {"identified_type": "未知", "is_scanned": True, "page_count": 3}
    pages = [{"page": 1, "text": "虚构安装合同"}, {"page": 2, "text": f"合同编号：{_CONTRACT_NO}"},
             {"page": 3, "text": "（以下无正文）"}]
    first, second = _scan_pdf(3), _scan_pdf(3) + b"\n% second"
    files = [
        {"filename": _TEXT, "identified_type": "审批表", "text": "虚构审批表", "file_id": None},
        scan | {"filename": _SCAN, "text": "虚构安装合同", "pages": pages[:1],
                "file_id": file_store.put(first)},
        scan | {"filename": _SCAN, "text": f"合同编号：{_CONTRACT_NO}", "pages": pages,
                "file_id": file_store.put(second)},
    ]
    run_id = asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id
    client = _client(monkeypatch, "lawyer01")
    return client, run_id, client.get(f"/api/case/{run_id}").json(), second


def test_same_name_scans_numbered_and_each_located(monkeypatch):
    # 第二份同名扫描件自动改称「…(2).pdf」，按新名称定位到的就是第二份，材料引用与第一份不同
    client, run_id, body, second = _same_name_case(monkeypatch, f"《{_SECOND}》第2页")
    loc = body["material_locations"]["contract_no"]
    assert loc["page"] == 2 and loc["material"]
    res = client.get(f"/api/case/{run_id}/material/{loc['material']}")
    assert res.status_code == 200 and res.content == second


def test_legacy_same_name_session_not_located(monkeypatch):
    # 升级前的会话里两份材料仍同名：分不清字段出自哪一份，不给可跳的材料页，免得律师核对错材料
    monkeypatch.setattr(runner, "unique_filenames", lambda names: names)
    _client, _run_id, body, _second = _same_name_case(monkeypatch, f"《{_SCAN}》第2页")
    loc = body["material_locations"].get("contract_no")
    assert loc is None or not loc.get("material")
