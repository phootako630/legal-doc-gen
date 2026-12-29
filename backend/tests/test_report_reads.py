# 扫描验收报告很多时的读页与断点说明（#597）：每份首页都读到、只受全案总上限约束；没读完时台数断点的问题里写明
# 读了多少、还有多少没读到、为什么。律师反馈：60 份报告只数出一部分，断点只问「有无漏传」。
# 上限用真实配置，不打桩；OCR 与 LLM 一律打桩，材料为虚构数据。
import asyncio
import os
from datetime import date, timedelta
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.agent.runner import run_analyze
from app.services import file_store

_CHECKS = (
    "1、验收报告是否齐全（有无漏传）？\n"
    "2、是否存在补充协议更改了电梯台数？如有，请新建案件，连同补充协议重新上传全部材料。\n"
    "3、是否双方口头默认取消了部分电梯？\n"
    "确认后，请选择起诉状「N 台电梯均于……验收合格」写几台；暂不确定的，提交时让输入框空着，该处写【待补充】。"
)
_LIMIT = "扫描识别页数已达上限"


def _approved(k: int) -> str:
    d = date(2023, 1, 1) + timedelta(days=k)
    return f"{d.year}年{d.month}月{d.day}日"


def _first_page(k: int) -> str:
    return (
        f"电梯监督检验报告\n| 设备品种 | 曳引驱动乘客电梯 | 设备代码 | 3110440100202300{k:04d} |\n"
        f"| 安装地点 | 某某市虚构路{k + 1}号 | 检验结论 | 合格 |\n| 批 准：某某 | 日期：{_approved(k)} |\n"
    )


def _scan(name: str, kind: str, pages: int) -> dict:
    return {
        "filename": name, "identified_type": kind, "is_scanned": True, "text": "", "pages": [],
        "page_count": pages, "file_id": file_store.put(f"%PDF-{name}".encode()),
    }


def _reports(count: int, pages: int = 1) -> list[dict]:
    return [_scan(f"{k + 1}号梯报告.pdf", "验收报告", pages) for k in range(count)]


def _lose(f: dict) -> dict:
    os.remove(os.path.join(file_store.UPLOAD_DIR, f["file_id"]))
    return f


def _mock_ocr(monkeypatch, merged: bool = False, fail: frozenset = frozenset(), first=_first_page) -> list:
    """N 号梯报告的首页写明设备代码与批准日期；merged 时每一页都是一份报告的首页。fail 是识别失败的（第几份，页码）。"""
    read: list[tuple[int, int]] = []

    async def fake(pdf, n):
        name = pdf.decode().removeprefix("%PDF-")
        if "报告" not in name:
            return f"虚构安装合同第{n}页：设备参数与安装要求，与付款、违约条款无关。"
        k = 0 if merged else int(name.split("号")[0]) - 1
        read.append((k, n))
        if (k, n) in fail:
            raise RuntimeError(f"第 {n} 页 OCR 处理失败：连接被重置")
        if merged:
            return first(n - 1)
        return first(k) if n == 1 else f"检验项目及其内容 检验结果 检验结论 第{n}页 层门间隙符合要求"

    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(side_effect=fake))
    return read


def _question(monkeypatch, files: list[dict], contract_qty: int) -> str | None:
    """整个分析跑到台数断点，返回问题文字；没有暂停返回 None。"""
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[{
        "elevator_qty_by_contract": {"value": contract_qty, "src": "《合同.docx》"},
        "contract_sign_date": {"value": "2022年2月26日", "src": "《合同.docx》盖章页"},
        "contract_party_b": {"value": "某电梯公司", "src": "《合同.docx》盖章页"},
        "payment_clause_text": {"value": "x", "src": "《合同.docx》"},
        "breach_interest_rate_text": {"value": "x", "src": "《合同.docx》"},
        "dispute_clause_text": {"value": "向工程所在地法院起诉", "src": "《合同.docx》"},
    }]))
    contract = {"filename": "合同.docx", "identified_type": "合同", "text": "虚构安装合同，无设备清单"}
    state = asyncio.run(run_analyze([contract, *files], True))
    return state.pending.question if state.pending else None


@pytest.mark.parametrize(("pages", "read_pages"), [(1, 60), (4, 90)])
def test_sixty_scanned_reports_all_counted(monkeypatch, pages, read_pages):
    # 60 份单独的扫描报告：数出 60 台，最晚批准日期在最后一份里也取得到
    read = _mock_ocr(monkeypatch)
    out = asyncio.run(nodes_mod.report_ocr_node({"extracted_fields": {}, "files": _reports(60, pages)}))
    f = out["extracted_fields"]
    assert {(k, 1) for k in range(60)} <= set(read)
    assert out["ocr_pages_used"] == len(read) == read_pages
    assert f["elevator_qty_by_acceptance"]["value"] == 60
    assert f["acceptance_latest_date"]["value"] == _approved(59)
    # 每份 1 页时全部读完，不提醒；每份 4 页时还有页没读，照旧提醒
    for key in ("elevator_qty_by_acceptance", "acceptance_latest_date"):
        assert ("可能不全" in f[key]["src"]) == (pages == 4)


def test_first_pages_all_read_after_contract_used_its_limit(monkeypatch):
    # 合同先用掉 80 页，60 份报告的首页仍然都读到
    read = _mock_ocr(monkeypatch)
    monkeypatch.setattr(nodes_mod, "_extract_clauses", AsyncMock(return_value={}))
    state = {"files": [_scan("安装合同.pdf", "合同", 120), *_reports(60, 4)], "extracted_fields": {}}
    state = {**state, **asyncio.run(nodes_mod.ocr_augment_node(state))}
    assert state["ocr_pages_used"] == 80
    state = {**state, **asyncio.run(nodes_mod.report_ocr_node(state))}
    assert {(k, 1) for k in range(60)} <= set(read)
    assert state["extracted_fields"]["elevator_qty_by_acceptance"]["value"] == 60


def test_first_pages_go_before_pages_of_partly_typed_reports(monkeypatch):
    # 第 1 页有文字层的报告，剩下的页不算首页：总页数紧张时排在别的报告首页之后，也占首页以外的上限
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_REPORT_OCR_PAGES", 1)
    read = _mock_ocr(monkeypatch)
    files = _reports(3, 3)
    files[0]["pages"] = [{"page": 1, "text": _first_page(0)}]
    files[0]["text"] = _first_page(0)
    f = asyncio.run(nodes_mod.report_ocr_node({"extracted_fields": {}, "files": files}))["extracted_fields"]
    assert sorted(read) == [(0, 2), (1, 1), (2, 1)]
    assert f["elevator_qty_by_acceptance"]["value"] == 3


def test_all_read_question_unchanged(monkeypatch):
    _mock_ocr(monkeypatch)
    q = _question(monkeypatch, _reports(3, 2), 5)
    assert q == "合同约定 5 台，验收报告 3 台，两者不一致。请核对：\n" + _CHECKS


def test_merged_scan_not_finished_is_told_in_pages(monkeypatch):
    # 60 份报告合并成一个扫描 PDF：首页 1 页 + 其余 30 页，没读完按页数说，不写份数
    _mock_ocr(monkeypatch, merged=True)
    q = _question(monkeypatch, [_scan("验收报告合并.pdf", "验收报告", 60)], 60)
    assert q == (
        "合同约定 60 台，验收报告 31 台，两者不一致。\n"
        f"系统没有读完扫描的验收报告：共 60 页，读了 31 页，还有 29 页没读到（{_LIMIT}）。"
        "没读到的页里如果还有别的电梯，可能没有算进验收报告台数。\n"
        "请核对：\n" + _CHECKS
    )


def test_over_total_limit_is_told_in_reports(monkeypatch):
    # 超过全案总上限：整份没读到的按份数说，放在「有无漏传」之前
    _mock_ocr(monkeypatch)
    q = _question(monkeypatch, _reports(210), 210)
    assert q == (
        "合同约定 210 台，验收报告 200 台，两者不一致。\n"
        f"系统没有读完扫描的验收报告：共 210 份，读了 200 份，还有 10 份一页也没读到（{_LIMIT}）。"
        "这 10 份里的电梯可能没有算进验收报告台数。\n"
        "请核对：\n" + _CHECKS
    )


def test_over_total_limit_also_tells_unread_pages_of_read_reports(monkeypatch):
    # 读了首页的那些份也没读完：不能说成读完了
    _mock_ocr(monkeypatch)
    q = _question(monkeypatch, _reports(210, 2), 210)
    assert f"读了 200 份，还有 10 份一页也没读到（{_LIMIT}）" in q
    assert f"读了的 200 份里，还有 200 页没读到（{_LIMIT}）。\n请核对：" in q


def test_first_pages_read_but_later_pages_not(monkeypatch):
    # 每份首页都读到、只剩后面的页：台数多半已数全，不说漏数，也不说读完
    _mock_ocr(monkeypatch)
    q = _question(monkeypatch, _reports(40, 4), 41)
    assert q == (
        "合同约定 41 台，验收报告 40 台，两者不一致。\n"
        f"系统没有读完扫描的验收报告：共 40 份，每份的首页都读了，后面还有 90 页没读到（{_LIMIT}）。"
        "一份只有一台电梯的，台数一般不受影响；几台合在一份里的，后面的可能没有算进去。\n"
        "请核对：\n" + _CHECKS
    )


def test_failed_and_lost_reports_not_blamed_on_limit(monkeypatch):
    # 没读到的原因分开说：识别失败、上传材料取不到都不说成页数到了上限
    _mock_ocr(monkeypatch, fail=frozenset({(1, 1)}))
    q = _question(monkeypatch, _reports(3), 3)
    assert "共 3 份，读了 2 份，还有 1 份一页也没读到（识别失败）。这 1 份里的电梯可能没有算进" in q
    assert _LIMIT not in q

    files = _reports(4)
    _lose(files[3])
    q = _question(monkeypatch, files, 4)
    assert "共 4 份，读了 2 份，还有 2 份一页也没读到（识别失败 1 份，上传材料取不到 1 份）。" in q
    assert _LIMIT not in q


def test_first_page_failed_while_later_page_read(monkeypatch):
    # 首页识别失败、后面的页读到了：按页数说，点明首页没读到
    _mock_ocr(monkeypatch, fail=frozenset({(1, 1)}))
    q = _question(monkeypatch, _reports(3, 2), 3)
    assert (
        "共 3 份，还有 1 页没读到（识别失败），其中 1 份的首页没读到。这 1 份里的电梯可能没有算进验收报告台数。"
    ) in q


def test_mixed_reasons_counted_separately(monkeypatch):
    # 合并的一份里既有识别失败、又有到上限没读的页：各说各的页数
    _mock_ocr(monkeypatch, merged=True, fail=frozenset({(0, 5)}))
    q = _question(monkeypatch, [_scan("验收报告合并.pdf", "验收报告", 60)], 60)
    assert f"共 60 页，读了 30 页，还有 30 页没读到（{_LIMIT} 29 页，识别失败 1 页）。" in q


def test_no_acceptance_qty_question_tells_unread(monkeypatch):
    # 没数出验收台数的断点同样写明没读完；台数一台没数出，不再说「可能没有算进去」
    _mock_ocr(monkeypatch, merged=True, first=lambda k: f"拍照模糊，只认出：检验结论 合格，第{k + 1}张照片，字迹不清")
    q = _question(monkeypatch, [_scan("验收报告合并.pdf", "验收报告", 60)], 60)
    assert q.startswith(
        "已上传验收报告，但没有数出验收台数。\n"
        f"系统没有读完扫描的验收报告：共 60 页，读了 31 页，还有 29 页没读到（{_LIMIT}）。\n合同写 60 台："
    )

    # 一页都没读到（上传材料全都取不到）
    q = _question(monkeypatch, [_lose(f) for f in _reports(2)], 2)
    assert "\n系统没有读完扫描的验收报告：共 2 份，一页也没读到（上传材料取不到）。\n合同写 2 台：" in q
    # 只有一份、页数也没记下来的，不写共几页
    q = _question(monkeypatch, [{**_lose(f), "page_count": None} for f in _reports(1)], 2)
    assert "\n系统没有读完扫描的验收报告：一页也没读到（上传材料取不到）。\n合同写 2 台：" in q
