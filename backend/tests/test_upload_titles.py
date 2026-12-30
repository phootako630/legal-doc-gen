# 上传时按首页标题认扫描件类型（#604）：各份合在一起分批并发识别，识别服务一直不可用时提前停下，材料的顺序、编号、提示不受
# 识别先后影响。都走真正的 /api/upload；识别服务打桩，材料为虚构数据。
import asyncio
import io
import logging

import fitz
import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient

from app import config
from app.main import app
from app.services import file_parser, file_store, upload_progress

CONTRACT = "电梯安装合同"
REPORT = "电梯监督检验报告"
PLEADING = "民事起诉状"
DOWN = TimeoutError("第 1 页 OCR 超时")


def _scan(k: int) -> bytes:
    """第 k 份扫描件：一页没有文字层，靠文档标题区分是哪一份。"""
    doc = fitz.open()
    doc.new_page()
    doc.set_metadata({"title": f"scan-{k}"})
    return doc.tobytes()


def _which(content: bytes) -> int:
    with fitz.open(stream=content, filetype="pdf") as doc:
        return int(doc.metadata["title"].removeprefix("scan-"))


def _stub(monkeypatch, answer) -> list[int]:
    """识别服务打桩：answer(第几份, 第几次调用（1 起）) 给出首页文字，是异常就抛出，可以是协程。返回每次识别的是第几份。"""
    calls: list[int] = []

    async def ocr_page(content: bytes, page: int, prompt=None) -> str:
        assert page == 1
        k = _which(content)
        calls.append(k)
        got = answer(k, len(calls))
        if asyncio.iscoroutine(got):
            got = await got
        if isinstance(got, Exception):
            raise got
        return got

    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr_page)
    return calls


def _upload(files: list[tuple[str, bytes]], **data) -> dict:
    res = TestClient(app).post(
        "/api/upload", files=[("files", (n, c, "application/pdf")) for n, c in files], data=data
    )
    assert res.status_code == 200
    return res.json()


def _scans(count: int) -> list[tuple[str, bytes]]:
    return [(f"{k:03}.pdf", _scan(k)) for k in range(count)]


def _types(body: dict) -> list[str]:
    return [f["identified_type"] for f in body["files"]]


def test_titles_are_read_five_at_a_time(monkeypatch):
    # 每批到齐才放行，不靠计时：一份接一份识别时第一批永远到不齐，等满上限后按识别失败处理
    running = peak = finished = 0
    held: list[int] = []  # 每次开始识别时，取回了、还没识别完的份数
    fetched: list[str] = []
    full = [asyncio.Event() for _ in range(3)]
    sizes = [5, 5, 2]
    real_get = file_store.get
    monkeypatch.setattr(file_store, "get", lambda fid: fetched.append(fid) or real_get(fid))

    async def answer(_k, call):
        nonlocal running, peak, finished
        running += 1
        peak = max(peak, running)
        held.append(len(fetched) - finished)
        batch = (call - 1) // 5
        if call == sum(sizes[: batch + 1]):
            full[batch].set()
        try:
            await asyncio.wait_for(full[batch].wait(), 3)
            await asyncio.sleep(0.02)  # 要是多放了页进来，留点时间让它露面
        finally:
            running -= 1
            finished += 1
        return CONTRACT

    calls = _stub(monkeypatch, answer)
    assert _types(_upload(_scans(12))) == ["合同"] * 12
    assert sorted(calls) == list(range(12))
    assert peak == 5
    assert max(held) <= 5  # 轮到那一批才取回字节，不把全部文件同时留在内存里


def test_dead_service_stops_after_reading_one_batch_twice(monkeypatch):
    calls = _stub(monkeypatch, lambda *_: DOWN)
    body = _upload(_scans(23))
    assert len(calls) == 10 and set(calls) == set(range(5))
    assert _types(body) == ["未知"] * 23
    assert body["warnings"] == []


def test_service_dies_halfway_keeps_what_was_read(monkeypatch):
    calls = _stub(monkeypatch, lambda _k, call: CONTRACT if call <= 5 else DOWN)
    assert _types(_upload(_scans(23))) == ["合同"] * 5 + ["未知"] * 18
    assert len(calls) == 15


def test_batch_that_recovers_on_retry_goes_on(monkeypatch):
    calls = _stub(monkeypatch, lambda _k, call: DOWN if call <= 5 else REPORT)
    assert _types(_upload(_scans(8))) == ["验收报告"] * 8
    assert len(calls) == 13


def test_partly_failed_batch_does_not_stop(monkeypatch):
    calls = _stub(monkeypatch, lambda k, _call: CONTRACT if k % 5 == 3 else DOWN)
    assert _types(_upload(_scans(14))) == [
        "合同" if k % 5 == 3 else "未知" for k in range(14)
    ]
    assert len(calls) == 14


@pytest.mark.parametrize("count", [1, 6])
def test_single_page_batch_is_not_retried(monkeypatch, count):
    calls = _stub(monkeypatch, lambda k, _call: DOWN if k == count - 1 else CONTRACT)
    assert _types(_upload(_scans(count))) == ["合同"] * (count - 1) + ["未知"]
    assert len(calls) == count


def test_blank_pages_are_not_failures(monkeypatch):
    # 空白页识别返回空串，是读到了：不重读，也不停
    calls = _stub(monkeypatch, lambda k, _call: "" if k < 5 else CONTRACT)
    assert _types(_upload(_scans(7))) == ["未知"] * 5 + ["合同"] * 2
    assert len(calls) == 7


def test_order_names_and_notes_follow_the_upload(monkeypatch):
    """后上传的先识别完，中间夹着坏文件和文件名认得出的；同名的几份各对各的结果。"""
    titles = {0: CONTRACT, 3: REPORT, 4: PLEADING, 6: "看不出是什么材料"}
    order = list(titles)
    done = {k: asyncio.Event() for k in order}
    finished: list[int] = []

    async def answer(k, _call):
        later = order[order.index(k) + 1 :]
        if later:
            await asyncio.wait_for(done[later[0]].wait(), 3)
        finished.append(k)
        done[k].set()
        return titles[k]

    calls = _stub(monkeypatch, answer)
    body = _upload(
        [
            ("001.pdf", _scan(0)),
            ("虚构坏文件.pdf", b"not a pdf"),
            ("虚构安装合同.pdf", _scan(2)),
            ("001.pdf", _scan(3)),
            ("001.pdf", _scan(4)),
            ("起诉状.pdf", _scan(5)),
            ("002.pdf", _scan(6)),
        ]
    )
    assert finished == order[::-1] and sorted(calls) == order  # 文件名认得出的（含起诉状）不识别
    assert [
        (f["upload_index"], f["filename"], f["identified_type"], f["pleading"]) for f in body["files"]
    ] == [
        (0, "001.pdf", "合同", None),
        (2, "虚构安装合同.pdf", "合同", None),
        (3, "001(2).pdf", "验收报告", None),
        (4, "001(3).pdf", "未知", "起诉状"),
        (5, "起诉状.pdf", "未知", "起诉状"),
        (6, "002.pdf", "未知", None),
    ]
    assert body["renamed_indexes"] == [3, 4] and len(body["renamed"]) == 2
    assert body["warning_indexes"] == [1] and "虚构坏文件.pdf" in body["warnings"][0]
    assert body["missing_materials"] == ["审批表"]  # 按识别后的类型算


def test_staged_file_that_cannot_be_read_back_only_affects_itself(monkeypatch):
    """第一批全都取不回或读盘出错：与识别服务无关，不重读、不停，后面的照常识别。"""
    real_get, fetched = file_store.get, []

    def get(file_id):
        content = real_get(file_id)
        k = _which(content)
        fetched.append(k)
        if k == 1:
            raise MemoryError
        return None if k < 5 else content

    monkeypatch.setattr(file_store, "get", get)
    calls = _stub(monkeypatch, lambda *_: CONTRACT)
    body = _upload(_scans(7))
    assert _types(body) == ["未知"] * 5 + ["合同"] * 2
    assert sorted(calls) == [5, 6] and sorted(fetched) == list(range(7))
    assert body["warnings"] == []


def test_unexpected_error_keeps_parsed_materials(monkeypatch, caplog):
    # 识别代码自己出错（不是识别服务报的错）：材料照常返回；日志不写文件名和异常原文
    _stub(monkeypatch, lambda k, _call: ValueError("虚构条款原文") if k == 1 else CONTRACT)
    files = [("001.pdf", _scan(0)), ("虚构置业.pdf", _scan(1)), ("003.pdf", _scan(2))]
    with caplog.at_level(logging.WARNING):
        body = _upload(files)
    assert _types(body) == ["合同", "未知", "合同"] and body["warnings"] == []
    assert "ValueError" in caplog.text
    assert "虚构置业" not in caplog.text and "虚构条款原文" not in caplog.text


def test_unexpected_errors_do_not_stop_the_rest(monkeypatch):
    # 整批都是代码自己出错：不算识别服务不可用，不重读，后面的照常识别
    calls = _stub(monkeypatch, lambda k, _call: ValueError("虚构") if k < 5 else CONTRACT)
    assert _types(_upload(_scans(8))) == ["未知"] * 5 + ["合同"] * 3
    assert sorted(calls) == list(range(8))


def test_progress_counts_each_first_page_once(monkeypatch):
    # 第 0 份文件名认得出；其余 7 份分两批，第一批整批失败后重读，不重复计数
    seen: list[tuple] = []
    real_update = upload_progress._table.update

    def update(*args, **fields):
        real_update(*args, **fields)
        s = upload_progress.snapshot("虚构进度")
        now = (s["stage"], s["file_index"], s["filename"], s["done_pages"], s["total_pages"])
        if not seen or seen[-1] != now:
            seen.append(now)

    monkeypatch.setattr(upload_progress._table, "update", update)
    _stub(monkeypatch, lambda _k, call: DOWN if call <= 5 else CONTRACT)
    files = [("虚构安装合同.pdf", _scan(0)), *((f"{k:03}.pdf", _scan(k)) for k in range(1, 8))]
    _upload(files, progress_id="虚构进度")
    assert seen == [
        *(("解析中", i, name, 0, 0) for i, (name, _) in enumerate(files, 1)),
        *(("OCR识别中", 2, "001.pdf", n, 7) for n in range(6)),
        *(("OCR识别中", 7, "006.pdf", n, 7) for n in (5, 6, 7)),
    ]
    assert upload_progress.snapshot("虚构进度")["active"] is False


def test_no_title_to_read_stays_in_parsing_stage(monkeypatch):
    calls = _stub(monkeypatch, lambda *_: CONTRACT)
    stages = []
    monkeypatch.setattr(upload_progress._table, "update", lambda *_, **f: stages.append(f["stage"]))
    _upload([("虚构安装合同.pdf", _scan(0))], progress_id="虚构进度")
    assert calls == [] and stages == ["解析中"]


def test_parse_file_alone_still_reads_the_title(monkeypatch):
    # eval 等单独解析一份的地方：识别结果直接在返回里，不带上传接口内部用的标记
    _stub(monkeypatch, lambda *_: CONTRACT)
    out = asyncio.run(file_parser.parse_file(UploadFile(filename="001.pdf", file=io.BytesIO(_scan(0)))))
    assert out["identified_type"] == "合同" and "title_unread" not in out


# ── 签证、报价、结算资料多识别的首页（#609）：与「001.pdf」走同一套分批与提前停 ──────────────────
UNREAD = "签证报价结算资料"
SETTLEMENT = "虚构小区电梯安装工程合同\n结算书"
QUOTE = "维护修理工程业务报价确认书\n致：虚构置业有限公司\n合同编号：XX9000050\n报价 9999 元，合同签订后五日内付清"


def _quotes(k: int) -> bytes:
    """第 k 份：几份报价单合成的 PDF，首页是没有文字的扫描图，后面是文字版。"""
    doc = fitz.open()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), False)
    pix.clear_with(120)
    page = doc.new_page()
    page.insert_image(page.rect, pixmap=pix, keep_proportion=False)
    for _ in range(2):
        doc.new_page().insert_text((40, 60), QUOTE, fontname="china-s", fontsize=9)
    doc.set_metadata({"title": f"scan-{k}"})
    return doc.tobytes()


def _mixed() -> list[tuple[str, bytes]]:
    """「某某安装合同结算书」、几份报价单、5 份普通扫描件；第 6 份起在第二批。"""
    return [
        ("虚构安装合同结算书.pdf", _scan(0)), ("签订单.pdf", _quotes(1)),
        *((f"{k:03}.pdf", _scan(k)) for k in range(2, 7)),
        ("虚构安装合同签证资料.pdf", _scan(7)), ("签订单（2）.pdf", _quotes(8)),
    ]


@pytest.mark.parametrize("staging", [True, False], ids=["文字版也暂存", "文字版不暂存"])
def test_unread_material_titles_are_read_in_the_same_batches(monkeypatch, staging):
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", staging)
    titles = {0: SETTLEMENT, 1: QUOTE, 7: CONTRACT, 8: CONTRACT}
    seen = []
    real = upload_progress.reading_titles
    monkeypatch.setattr(upload_progress, "reading_titles", lambda *a: seen.append(a[2:]) or real(*a))
    calls = _stub(monkeypatch, lambda k, _call: titles.get(k, REPORT))
    body = _upload(_mixed())
    # 首页标题是合同的，仍归「合同」
    assert _types(body) == [UNREAD, UNREAD, *["验收报告"] * 5, "合同", "合同"]
    assert sorted(calls) == list(range(9)) and set(calls[:5]) == set(range(5))
    assert seen[0] == (0, 9) and seen[-1] == (9, 9)
    # 为认类型多识别首页，不改变文字版要不要暂存
    assert [f["file_id"] is not None for f in body["files"]] == [True, staging, *[True] * 6, staging]


def test_unread_material_titles_stop_with_the_rest_when_the_service_is_dead(monkeypatch):
    """识别不成的：文件名写着合同的仍归「合同」；几份报价单维持按后面文字认的「合同」；轮不到识别的也一样。"""
    calls = _stub(monkeypatch, lambda *_: DOWN)
    body = _upload(_mixed())
    assert len(calls) == 10 and set(calls) == set(range(5))
    assert _types(body) == ["合同", "合同", *["未知"] * 5, "合同", "合同"]
    assert body["warnings"] == []


def test_unexpected_error_keeps_the_type_known_from_the_name(monkeypatch):
    calls = _stub(monkeypatch, lambda *_: ValueError("虚构"))
    assert _types(_upload(_mixed())) == ["合同", "合同", *["未知"] * 5, "合同", "合同"]
    assert len(calls) == 9  # 代码出错不算识别服务不可用：不重读、不停
