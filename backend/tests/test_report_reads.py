# 扫描验收报告很多时的读页与断点说明（#597）：每份首页都读到、只受全案总上限约束；没读完时台数断点的问题里写明
# 几份没数出台数、还有多少页没读到、为什么。律师反馈：60 份报告只数出一部分，断点只问「有无漏传」。
# 上限用真实配置，不打桩；OCR 与 LLM 一律打桩，材料为虚构数据。
import asyncio
import os
from datetime import date, timedelta
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.agent.runner import run_analyze
from app.services import file_store, report_reads

_CHECKS = (
    "1、验收报告是否齐全（有无漏传）？\n"
    "2、是否存在补充协议更改了电梯台数？如有，请新建案件，连同补充协议重新上传全部材料。\n"
    "3、是否双方口头默认取消了部分电梯？\n"
    "确认后，请选择起诉状「N 台电梯均于……验收合格」写几台；暂不确定的，提交时让输入框空着，该处写【待补充】。"
)
_LIMIT = "扫描识别页数已达上限"
_HEAD = "系统没有读完扫描的验收报告："
_NOT_COUNTED = "，没有算进验收报告台数。"
_MAY_MISS = "一份只有一台电梯的，台数一般不受影响；几台合在一份里的，没读到的可能没有算进去。"
_COVER = "特种设备监督检验报告 封面 使用单位：某某市虚构物业管理有限公司 检验机构：某某市虚构检验院"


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


def _typed_text(k: int) -> str:
    return _first_page(k).replace("设备代码 | ", "设备代码：")  # 文字层里抽取阶段认得出的写法


def _typed_first_page(f: dict, k: int) -> dict:
    """部分扫描的报告：第 1 页有文字层，其余页是扫描页。"""
    return {**f, "text": _typed_text(k), "pages": [{"page": 1, "text": _typed_text(k)}]}


def _typed_report(k: int) -> dict:
    return {"filename": f"文字版{k}.pdf", "identified_type": "验收报告", "is_scanned": False, "page_count": 1,
            "text": _typed_text(k), "pages": [{"page": 1, "text": _typed_text(k)}]}


def _lose(f: dict) -> dict:
    os.remove(os.path.join(file_store.UPLOAD_DIR, f["file_id"]))
    return f


def _mock_ocr(monkeypatch, merged=False, fail=(), partial=(), blank=(), page_text=None) -> list[tuple[int, int]]:
    """
    N 号梯报告的首页写明设备代码与批准日期；merged 时每一页都是一份报告的首页。fail / partial / blank 是识别失败、
    没认全、空白的（第几份，页码），都从 0 份、第 1 页数起；page_text(k, n) 另给某页的文字，返回 None 的照默认。
    """
    read: list[tuple[int, int]] = []

    def which(pdf: bytes) -> int:
        return 0 if merged else int(pdf.decode().removeprefix("%PDF-").split("号")[0]) - 1

    async def fake(pdf, n):
        if "报告" not in pdf.decode():
            return f"虚构安装合同第{n}页：设备参数与安装要求，与付款、违约条款无关。"
        k = which(pdf)
        read.append((k, n))
        if (k, n) in fail:
            raise RuntimeError(f"第 {n} 页 OCR 处理失败：连接被重置")
        if (k, n) in blank:
            return ""
        if page_text and (text := page_text(k, n)):
            return text
        if merged:
            return _first_page(n - 1)
        return _first_page(k) if n == 1 else f"检验项目及其内容 检验结果 检验结论 第{n}页 层门间隙符合要求"

    async def under_read(pdf, n, _text):
        return bool(partial) and (which(pdf), n) in partial

    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(side_effect=fake))
    monkeypatch.setattr(nodes_mod, "page_under_read", under_read)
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
    # 超过全案总上限：没数出台数的按份数说，放在「有无漏传」之前
    _mock_ocr(monkeypatch)
    q = _question(monkeypatch, _reports(210), 210)
    assert q == (
        "合同约定 210 台，验收报告 200 台，两者不一致。\n"
        f"{_HEAD}共 210 份，200 份数出了台数，还有 10 份没有数出（{_LIMIT}）{_NOT_COUNTED}\n"
        "请核对：\n" + _CHECKS
    )


def test_over_total_limit_also_tells_unread_pages_of_counted_reports(monkeypatch):
    # 数出台数的那些份也没读完：不能说成读完了
    _mock_ocr(monkeypatch)
    q = _question(monkeypatch, _reports(210, 2), 210)
    assert (
        f"200 份数出了台数，还有 10 份没有数出（{_LIMIT}）{_NOT_COUNTED}"
        f"数出台数的 200 份里，还有 200 页没读到（{_LIMIT}）。\n请核对："
    ) in q


def test_every_report_counted_but_later_pages_unread(monkeypatch):
    # 每份都数出了台数、只剩后面的页：台数多半已数全，不说漏数，也不说读完
    _mock_ocr(monkeypatch)
    q = _question(monkeypatch, _reports(40, 4), 41)
    assert q == (
        "合同约定 41 台，验收报告 40 台，两者不一致。\n"
        f"{_HEAD}共 40 份，每份都数出了台数，还有 90 页没读到（{_LIMIT}）。{_MAY_MISS}\n"
        "请核对：\n" + _CHECKS
    )


def test_cover_pages_read_but_device_pages_over_limit(monkeypatch):
    # 首页是封面、「设备品种」在第 2 页：首页都读到了，台数仍少数了一半，不能说「台数一般不受影响」
    _mock_ocr(monkeypatch, page_text=lambda k, n: {1: _COVER, 2: _first_page(k)}.get(n))
    q = _question(monkeypatch, _reports(60, 4), 60)
    assert q.startswith(
        "合同约定 60 台，验收报告 30 台，两者不一致。\n"
        f"{_HEAD}共 60 份，30 份数出了台数，还有 30 份没有数出（{_LIMIT}）{_NOT_COUNTED}"
        f"数出台数的 30 份里，还有 60 页没读到（{_LIMIT}）。\n请核对："
    )
    assert "一般不受影响" not in q


def test_mixed_forty_reports_add_up_to_counted_qty(monkeypatch):
    # 40 份里 1 份整份失败、1 份首页失败、其余的后页到上限：份数与台数对得上，没数出的写数台数那页没读到的原因
    _mock_ocr(monkeypatch, fail={(0, 1), (0, 2), (38, 1)})
    q = _question(monkeypatch, _reports(40, 4), 40)
    assert q.startswith(
        "合同约定 40 台，验收报告 38 台，两者不一致。\n"
        f"{_HEAD}共 40 份，38 份数出了台数，还有 2 份没有数出（识别失败）{_NOT_COUNTED}"
        f"数出台数的 38 份里，还有 85 页没读到（{_LIMIT}）。\n请核对："
    )


def test_failed_blank_and_lost_reports_each_told_with_reason(monkeypatch):
    # 没读到的原因分开说，都不说成页数到了上限
    _mock_ocr(monkeypatch, fail={(1, 1)})
    q = _question(monkeypatch, _reports(3), 3)
    assert f"{_HEAD}共 3 份，2 份数出了台数，还有 1 份没有数出（识别失败）{_NOT_COUNTED}\n" in q
    assert _LIMIT not in q

    _mock_ocr(monkeypatch, blank={(1, 1)}, fail={(2, 1)})
    files = _reports(5)
    _lose(files[4])
    q = _question(monkeypatch, files, 5)
    assert (
        "共 5 份，2 份数出了台数，还有 3 份没有数出（空白页 1 份，识别失败 1 份，上传材料取不到 1 份）" + _NOT_COUNTED
    ) in q
    assert _LIMIT not in q


@pytest.mark.parametrize("by_layer", [False, True])
def test_unread_first_page_already_counted_is_not_called_missing(monkeypatch, by_layer):
    # 首页没认全、或识别失败后退回去用扫描文字层，台数照样数进去了：不能说这份没有算进去
    _mock_ocr(monkeypatch, **({"fail": {(1, 1)}} if by_layer else {"partial": {(1, 1)}}))
    files = _reports(3)
    if by_layer:
        files[1]["scan_layer_pages"] = [{"page": 1, "text": _first_page(1)}]
    q = _question(monkeypatch, files, 5)
    why = "识别失败" if by_layer else "没认全"
    assert q.startswith(
        "合同约定 5 台，验收报告 3 台，两者不一致。\n"
        f"{_HEAD}共 3 份，每份都数出了台数，还有 1 页没读到（{why}）。{_MAY_MISS}\n请核对："
    )


def test_all_blank_reports_told_in_both_questions(monkeypatch):
    # 整份空白（多半是扫坏了）：台数没有算进去，两个断点都要说
    _mock_ocr(monkeypatch, blank={(1, 1), (1, 2)})
    q = _question(monkeypatch, _reports(3, 2), 3)
    assert f"{_HEAD}共 3 份，2 份数出了台数，还有 1 份没有数出（空白页）{_NOT_COUNTED}\n请核对：" in q

    _mock_ocr(monkeypatch, blank={(0, 1), (1, 1)})
    q = _question(monkeypatch, _reports(2), 2)
    assert q.startswith(
        f"已上传验收报告，但没有数出验收台数。\n{_HEAD}共 2 份，一页也没读到（空白页）。\n合同写 2 台："
    )


def test_typed_first_page_with_lost_material(monkeypatch):
    # 首页有文字、其余页的上传材料取不到。别的报告重新汇总台数时没有算它，照实说没算进去
    _mock_ocr(monkeypatch)
    files = _reports(3, 3)
    files[0] = _lose(_typed_first_page(files[0], 0))
    q = _question(monkeypatch, files, 5)
    assert q.startswith(
        "合同约定 5 台，验收报告 2 台，两者不一致。\n"
        f"{_HEAD}共 3 份，2 份数出了台数，还有 1 份没有数出（上传材料取不到）{_NOT_COUNTED}\n请核对："
    )

    # 扫描的都取不到：台数沿用抽取时按首页文字数出的 2 台，不能说没算进去
    files = [_lose(_typed_first_page(f, k)) for k, f in enumerate(_reports(2, 3))]
    q = _question(monkeypatch, files, 5)
    assert q.startswith(
        "合同约定 5 台，验收报告 2 台，两者不一致。\n"
        f"{_HEAD}共 2 份，每份都数出了台数，还有 4 页没读到（上传材料取不到）。{_MAY_MISS}\n请核对："
    )


def test_typed_reports_counted_while_all_scans_failed(monkeypatch):
    # 台数全部来自文字版报告，扫描的都识别失败
    _mock_ocr(monkeypatch, fail={(k, 1) for k in range(3)})
    q = _question(monkeypatch, [_typed_report(90), _typed_report(91), *_reports(3)], 5)
    assert q.startswith(
        "合同约定 5 台，验收报告 2 台，两者不一致。\n"
        f"{_HEAD}共 3 份，都没有数出台数（识别失败）{_NOT_COUNTED}\n请核对："
    )


def test_read_but_unrecognized_report_is_not_blamed_on_reading(monkeypatch):
    # 一份读完了但认不出台数、另一份没读到：各写各的原因
    _mock_ocr(
        monkeypatch, fail={(2, 1)},
        page_text=lambda k, n: "拍照模糊，只认出：检验结论 合格，其余字迹不清楚" if k == 1 else None,
    )
    q = _question(monkeypatch, _reports(4), 4)
    assert (
        "共 4 份，2 份数出了台数，还有 2 份没有数出（读到了但认不出台数 1 份，识别失败 1 份）" + _NOT_COUNTED
    ) in q


def test_mixed_reasons_counted_separately(monkeypatch):
    # 合并的一份里既有识别失败、又有到上限没读的页：各说各的页数
    _mock_ocr(monkeypatch, merged=True, fail={(0, 5)})
    q = _question(monkeypatch, [_scan("验收报告合并.pdf", "验收报告", 60)], 60)
    assert f"共 60 页，读了 30 页，还有 30 页没读到（{_LIMIT} 29 页，识别失败 1 页）。" in q


def test_no_acceptance_qty_question_tells_unread(monkeypatch):
    # 没数出验收台数的断点同样写明没读完；台数一台没数出，不再说「没有算进去」
    def blurry(_k, n):
        return f"拍照模糊，只认出：检验结论 合格，第{n}张照片，字迹不清"

    _mock_ocr(monkeypatch, merged=True, page_text=blurry)
    q = _question(monkeypatch, [_scan("验收报告合并.pdf", "验收报告", 60)], 60)
    assert q.startswith(
        "已上传验收报告，但没有数出验收台数。\n"
        f"{_HEAD}共 60 页，读了 31 页，还有 29 页没读到（{_LIMIT}）。\n合同写 60 台："
    )

    # 有几份、只读了一部分：按页数说
    _mock_ocr(monkeypatch, page_text=blurry, fail={(0, 1), (1, 2)})
    q = _question(monkeypatch, _reports(3, 2), 3)
    assert f"\n{_HEAD}共 3 份，还有 2 页没读到（识别失败）。\n合同写 3 台：" in q

    # 一页都没读到（上传材料全都取不到）
    q = _question(monkeypatch, [_lose(f) for f in _reports(2)], 2)
    assert f"\n{_HEAD}共 2 份，一页也没读到（上传材料取不到）。\n合同写 2 台：" in q
    # 只有一份、页数也没记下来的，不写共几页
    q = _question(monkeypatch, [{**_lose(f), "page_count": None} for f in _reports(1)], 2)
    assert f"\n{_HEAD}一页也没读到（上传材料取不到）。\n合同写 2 台：" in q


@pytest.mark.parametrize(("unread", "left", "rest_cap", "plan"), [
    # 首页优先、不占其余页的上限；其余页先读各份第 2 页
    ([[1, 2, 3], [1, 2, 3], [1]], 100, 2, {0: [1, 2], 1: [1, 2], 2: [1]}),
    ([[1, 2, 3], [1, 2, 3], [1]], 100, 3, {0: [1, 2, 3], 1: [1, 2], 2: [1]}),
    # 总页数不够：先保首页，还不够时后几份不读
    ([[1, 2], [1, 2], [1, 2]], 4, 30, {0: [1, 2], 1: [1], 2: [1]}),
    ([[1, 2], [1, 2], [1, 2]], 2, 30, {0: [1], 1: [1]}),
    ([[1, 2]], 0, 30, {}),
    # 第 1 页已有文字：剩下的页不算首页，排在别的报告首页之后，占其余页的上限
    ([[2, 3], [1, 2]], 100, 1, {0: [2], 1: [1]}),
    ([[2, 3], [1, 2]], 1, 30, {1: [1]}),
    ([], 100, 30, {}),
])
def test_plan_pages(unread, left, rest_cap, plan):
    assert report_reads.plan_pages(unread, left, rest_cap) == plan
