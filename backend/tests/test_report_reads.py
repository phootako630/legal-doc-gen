# 扫描验收报告很多时的读页与断点说明（#597）：每份首页都读到、只受全案总上限约束；没读完时台数断点的问题里写明
# 几份没数出台数、还有多少页没读到、为什么。律师反馈：60 份报告只数出一部分，断点只问「有无漏传」。
# 各份报告的页合在一起分批识别，识别服务一直不可用时提前停下（#601）。
# 数出的台数少于合同台数时接着往后读，60 份报告合并成一个扫描 PDF 也数得全（#610）。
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
_ENOUGH = "数够台数后没有再读"
_DOWN = "识别服务暂时不可用"
_DOWN_SRC = f"{_DOWN}，可稍后新建案件，重新上传全部材料再分析"  # 出处里的说法
_REUPLOAD = "建议稍后新建案件，重新上传全部材料再分析一次。"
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


def _mock_ocr(
    monkeypatch, merged=False, fail=(), partial=(), blank=(), page_text=None, down=None
) -> list[tuple[int, int]]:
    """
    N 号梯报告的首页写明设备代码与批准日期；merged 时每一页都是一份报告的首页。fail / partial / blank 是识别失败、
    没认全、空白的（第几份，页码），都从 0 份、第 1 页数起；page_text(k, n) 另给某页的文字，返回 None 的照默认。
    down(c, k, n) 为真时识别服务超时，c 是第几次调用（从 1 起）。返回调用过的页，按先后，重试的也在内。
    """
    read: list[tuple[int, int]] = []

    def which(pdf: bytes) -> int:
        return 0 if merged else int(pdf.decode().removeprefix("%PDF-").split("号")[0]) - 1

    async def fake(pdf, n):
        if "报告" not in pdf.decode():
            return f"虚构安装合同第{n}页：设备参数与安装要求，与付款、违约条款无关。"
        k = which(pdf)
        read.append((k, n))
        if down and down(len(read), k, n):
            raise TimeoutError(f"第 {n} 页 OCR 超时（超过 60 秒）")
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


def _analyze(monkeypatch, files: list[dict], contract_qty: int):
    """整个分析跑到台数断点，没有暂停的跑完；返回案件状态。"""
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[{
        "elevator_qty_by_contract": {"value": contract_qty, "src": "《合同.docx》"},
        "contract_sign_date": {"value": "2022年2月26日", "src": "《合同.docx》盖章页"},
        "contract_party_b": {"value": "某电梯公司", "src": "《合同.docx》盖章页"},
        "payment_clause_text": {"value": "x", "src": "《合同.docx》"},
        "breach_interest_rate_text": {"value": "x", "src": "《合同.docx》"},
        "dispute_clause_text": {"value": "向工程所在地法院起诉", "src": "《合同.docx》"},
    }]))
    contract = {"filename": "合同.docx", "identified_type": "合同", "text": "虚构安装合同，无设备清单"}
    return asyncio.run(run_analyze([contract, *files], True))


def _question(monkeypatch, files: list[dict], contract_qty: int) -> str | None:
    """整个分析跑到台数断点，返回问题文字；没有暂停返回 None。"""
    state = _analyze(monkeypatch, files, contract_qty)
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
    # 220 份报告合并成一个扫描 PDF：接着读到全案总上限仍没读完，按页数说，不写份数
    _mock_ocr(monkeypatch, merged=True)
    q = _question(monkeypatch, [_scan("验收报告合并.pdf", "验收报告", 220)], 220)
    assert q == (
        "合同约定 220 台，验收报告 200 台，两者不一致。\n"
        f"系统没有读完扫描的验收报告：共 220 页，读了 200 页，还有 20 页没读到（{_LIMIT}）。"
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
    q = _question(monkeypatch, _reports(60, 4), 61)
    assert q == (
        "合同约定 61 台，验收报告 60 台，两者不一致。\n"
        f"{_HEAD}共 60 份，每份都数出了台数，还有 40 页没读到（{_LIMIT}）。{_MAY_MISS}\n"
        "请核对：\n" + _CHECKS
    )


def test_cover_pages_read_but_device_pages_over_limit(monkeypatch):
    # 首页是封面、「设备品种」在第 2 页：首页都读到了，台数仍少数了，不能说「台数一般不受影响」
    _mock_ocr(monkeypatch, page_text=lambda k, n: {1: _COVER, 2: _first_page(k)}.get(n))
    q = _question(monkeypatch, _reports(120, 4), 120)
    assert q.startswith(
        "合同约定 120 台，验收报告 80 台，两者不一致。\n"
        f"{_HEAD}共 120 份，80 份数出了台数，还有 40 份没有数出（{_LIMIT}）{_NOT_COUNTED}"
        f"数出台数的 80 份里，还有 160 页没读到（{_LIMIT}）。\n请核对："
    )
    assert "一般不受影响" not in q


def test_mixed_forty_reports_add_up_to_counted_qty(monkeypatch):
    # 40 份里 1 份整份失败、1 份首页失败、其余的后页到上限：份数与台数对得上，没数出的写数台数那页没读到的原因
    _mock_ocr(monkeypatch, fail={(0, 1), (0, 2), (38, 1)})
    q = _question(monkeypatch, _reports(40, 6), 40)
    assert q.startswith(
        "合同约定 40 台，验收报告 38 台，两者不一致。\n"
        f"{_HEAD}共 40 份，38 份数出了台数，还有 2 份没有数出（识别失败）{_NOT_COUNTED}"
        f"数出台数的 38 份里，还有 36 页没读到（{_LIMIT}）。\n请核对："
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
    # 台数全部来自文字版报告，扫描的 3 份一起识别、全都失败
    _mock_ocr(monkeypatch, fail={(k, 1) for k in range(3)})
    q = _question(monkeypatch, [_typed_report(90), _typed_report(91), *_reports(3)], 5)
    assert q.startswith(
        "合同约定 5 台，验收报告 2 台，两者不一致。\n"
        f"{_HEAD}共 3 份，都没有数出台数（{_DOWN}）{_NOT_COUNTED}{_REUPLOAD}\n请核对："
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
    q = _question(monkeypatch, [_scan("验收报告合并.pdf", "验收报告", 220)], 220)
    assert f"共 220 页，读了 199 页，还有 21 页没读到（{_LIMIT} 20 页，识别失败 1 页）。" in q


def test_no_acceptance_qty_question_tells_unread(monkeypatch):
    # 没数出验收台数的断点同样写明没读完；台数一台没数出，不再说「没有算进去」
    def blurry(_k, n):
        return f"拍照模糊，只认出：检验结论 合格，第{n}张照片，字迹不清"

    _mock_ocr(monkeypatch, merged=True, page_text=blurry)
    q = _question(monkeypatch, [_scan("验收报告合并.pdf", "验收报告", 220)], 60)
    assert q.startswith(
        "已上传验收报告，但没有数出验收台数。\n"
        f"{_HEAD}共 220 页，读了 200 页，还有 20 页没读到（{_LIMIT}）。\n合同写 60 台："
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
    ([[1, 2, 3], [1, 2, 3], [1]], 100, 2, [(0, 1), (1, 1), (2, 1), (0, 2), (1, 2)]),
    ([[1, 2, 3], [1, 2, 3], [1]], 100, 3, [(0, 1), (1, 1), (2, 1), (0, 2), (1, 2), (0, 3)]),
    # 总页数不够：先保首页，还不够时后几份不读
    ([[1, 2], [1, 2], [1, 2]], 4, 30, [(0, 1), (1, 1), (2, 1), (0, 2)]),
    ([[1, 2], [1, 2], [1, 2]], 2, 30, [(0, 1), (1, 1)]),
    ([[1, 2]], 0, 30, []),
    # 第 1 页已有文字：剩下的页不算首页，排在别的报告首页之后，占其余页的上限
    ([[2, 3], [1, 2]], 100, 1, [(1, 1), (0, 2)]),
    ([[2, 3], [1, 2]], 1, 30, [(1, 1)]),
    ([], 100, 30, []),
])
def test_plan_pages(unread, left, rest_cap, plan):
    assert report_reads.plan_pages(unread, left, rest_cap) == plan


def _run(files: list[dict]) -> dict:
    return asyncio.run(nodes_mod.report_ocr_node({"extracted_fields": {}, "files": files}))


def test_reports_are_read_together_with_same_result(monkeypatch):
    # 60 份各 1 页：几份一起读、最多 5 页，先读完的先后不定；台数、最晚批准日期、安装地点、来源说明与逐页读一致
    _mock_ocr(monkeypatch)
    answer = nodes_mod.ocr_page
    running: list[int] = []
    now = 0

    async def slow(pdf, n):
        nonlocal now
        now += 1
        running.append(now)
        for _ in range(5 - len(running) % 5):
            await asyncio.sleep(0)
        now -= 1
        return await answer(pdf, n)

    monkeypatch.setattr(nodes_mod, "ocr_page", slow)
    together = _run(_reports(60))
    assert len(running) == 60 and 1 < max(running) <= 5

    running.clear()
    monkeypatch.setattr(report_reads, "OCR_MAX_CONCURRENCY", 1)
    one_by_one = _run(_reports(60))
    assert max(running) == 1
    f = together["extracted_fields"]
    assert f == one_by_one["extracted_fields"]
    assert [p["pages"] for p in together["files"]] == [p["pages"] for p in one_by_one["files"]]
    counted = " + ".join(f"《{k + 1}号梯报告.pdf》按报告首页计数 1 份" for k in range(60))
    assert f["elevator_qty_by_acceptance"]["src"] == f"{counted}，共 60 台（OCR识别，请核实）"
    assert f["acceptance_latest_date"] == {
        "value": _approved(59), "src": "《60号梯报告.pdf》第1页批准日期（多份取最晚；OCR识别，请核实）", "page": 1, "channel": "ocr",
    }
    assert f["install_address"]["value"] == "某某市虚构路1号"


def test_first_pages_of_all_reports_go_first(monkeypatch):
    # 先读完各份首页，再读各份第 2 页，最后读其余页
    read = _mock_ocr(monkeypatch)
    _run(_reports(7, 3))
    assert read == [(k, n) for n in (1, 2, 3) for k in range(7)]


@pytest.mark.parametrize("pages", [1, 3])
def test_dead_service_stops_after_reading_one_batch_twice(monkeypatch, pages):
    # 识别服务一直超时：第一批 5 页隔几秒再读一次就停，不逐份等满；原因写识别服务，并提示重新上传
    waits: list[float] = []
    real_sleep = asyncio.sleep

    async def sleep(seconds):
        waits.append(seconds)
        await real_sleep(0)

    read = _mock_ocr(monkeypatch, down=lambda *_: True)
    with monkeypatch.context() as m:
        m.setattr(asyncio, "sleep", sleep)
        m.setattr(report_reads, "RETRY_WAIT_S", 7)
        out = _run(_reports(60, pages))
    assert read == [(k, 1) for k in range(5)] * 2
    assert waits == [7]
    assert out["ocr_pages_used"] == 5  # 重读不另占页数，没去读的不算
    # 其余页超过 30 页上限、本来就不读的，两个原因都写
    note = f"扫描验收报告未识别（{f'{_LIMIT}；' if pages == 3 else ''}{_DOWN_SRC}，可能不全），待核实"
    assert out["extracted_fields"]["elevator_qty_by_acceptance"]["src"] == note
    assert out["extracted_fields"]["acceptance_latest_date"]["src"] == note

    q = _question(monkeypatch, _reports(60), 60)
    assert q.startswith(
        f"已上传验收报告，但没有数出验收台数（扫描验收报告未识别（{_DOWN_SRC}，可能不全），待核实）。\n"
        f"{_HEAD}共 60 份，一页也没读到（{_DOWN}）。{_REUPLOAD}\n合同写 60 台："
    )


def test_service_dies_halfway_keeps_what_was_read(monkeypatch):
    # 读完 3 批后服务断了：已数出的照常使用，来源说明与断点都写这个原因
    read = _mock_ocr(monkeypatch, down=lambda c, *_: c > 15)
    out = _run(_reports(60))
    f = out["extracted_fields"]
    assert len(read) == 25 and out["ocr_pages_used"] == 20
    assert (f["elevator_qty_by_acceptance"]["value"], f["acceptance_latest_date"]["value"]) == (15, _approved(14))
    for key in ("elevator_qty_by_acceptance", "acceptance_latest_date"):
        assert f"部分扫描报告未识别（{_DOWN_SRC}），可能不全，待核实" in f[key]["src"]

    _mock_ocr(monkeypatch, down=lambda c, *_: c > 15)
    assert _question(monkeypatch, _reports(60), 60) == (
        "合同约定 60 台，验收报告 15 台，两者不一致。\n"
        f"{_HEAD}共 60 份，15 份数出了台数，还有 45 份没有数出（{_DOWN}）{_NOT_COUNTED}{_REUPLOAD}\n"
        "请核对：\n" + _CHECKS
    )


def test_service_dies_inside_a_batch_is_told(monkeypatch):
    # 服务在一批读到一半时断掉：第 2、3 份的首页在这一批里记识别失败，后面的页服务不可用，断点照样写服务并提示重新上传
    _mock_ocr(monkeypatch, down=lambda _c, k, n: (k, n) != (0, 1))
    files = [*_reports(1), *_reports(3, 3)[1:]]
    assert _question(monkeypatch, files, 3) == (
        "合同约定 3 台，验收报告 1 台，两者不一致。\n"
        f"{_HEAD}共 3 份，1 份数出了台数，还有 2 份没有数出（{_DOWN}）{_NOT_COUNTED}{_REUPLOAD}\n"
        "请核对：\n" + _CHECKS
    )


@pytest.mark.parametrize("kind", ["partial", "blank"])
def test_unclear_first_page_then_service_down(monkeypatch, kind):
    # 5 号的首页没认全 / 是空白页，各份其余页服务断了没读到：5 号没数出台数，写服务的原因
    _mock_ocr(
        monkeypatch, down=lambda _c, _k, n: n > 1, **{kind: {(4, 1)}},
        page_text=lambda k, n: "- 1 -" if (k, n) == (4, 1) else None,
    )
    q = _question(monkeypatch, _reports(5, 3), 5)
    assert q.startswith(
        "合同约定 5 台，验收报告 4 台，两者不一致。\n"
        f"{_HEAD}共 5 份，4 份数出了台数，还有 1 份没有数出（{_DOWN}）{_NOT_COUNTED}"
        f"数出台数的 4 份里，还有 8 页没读到（{_DOWN}）。{_REUPLOAD}\n请核对："
    )


def test_service_down_without_question_is_told_in_source(monkeypatch):
    # 首页都读到、台数与合同一致，不停断点：来源说明里写明原因，并提示可以重新上传
    _mock_ocr(monkeypatch, down=lambda _c, _k, n: n > 1)
    state = _analyze(monkeypatch, _reports(5, 3), 5)
    assert state.pending is None
    for key in ("elevator_qty_by_acceptance", "acceptance_latest_date"):
        assert f"部分扫描报告未识别（{_DOWN_SRC}），可能不全，待核实" in state.extracted_fields[key]["src"]


def test_batch_read_again_successfully_goes_on(monkeypatch):
    # 第二批 5 页全部超时，隔几秒重读时有 1 页仍要再试一次：都读到了，接着读完，一页不丢、不提醒
    read = _mock_ocr(monkeypatch, down=lambda c, *_: 6 <= c <= 11)
    out = _run(_reports(12))
    f = out["extracted_fields"]
    assert len(read) == 12 + 5 + 1 and out["ocr_pages_used"] == 12
    assert f["elevator_qty_by_acceptance"]["value"] == 12
    assert f["acceptance_latest_date"]["value"] == _approved(11)
    assert "可能不全" not in f["elevator_qty_by_acceptance"]["src"]


def test_stopped_failed_and_over_limit_pages_add_up(monkeypatch):
    # 60 份各 4 页：4 号的首页一直失败；首页读完、又读了 5 份的第 2 页后服务断了。台数不够，服务没断的话会读到总上限 200 页，
    # 所以剩下的 135 页写服务的原因（其中 4 号的 2 页算在没数出的那份里），只有总上限以外的 40 页写页数上限
    _mock_ocr(monkeypatch, fail={(3, 1)}, down=lambda _c, k, n: n == 2 and k >= 5)
    q = _question(monkeypatch, _reports(60, 4), 60)
    assert q.startswith(
        "合同约定 60 台，验收报告 59 台，两者不一致。\n"
        f"{_HEAD}共 60 份，59 份数出了台数，还有 1 份没有数出（{_DOWN}）{_NOT_COUNTED}"
        f"数出台数的 59 份里，还有 173 页没读到（{_DOWN} 133 页，{_LIMIT} 40 页）。{_REUPLOAD}\n请核对："
    )

    # 只有合并的一份时按页数说：第 3 页失败，读完 10 页后服务断了
    _mock_ocr(monkeypatch, merged=True, fail={(0, 3)}, down=lambda _c, _k, n: n > 10)
    q = _question(monkeypatch, [_scan("验收报告合并.pdf", "验收报告", 220)], 220)
    assert (
        f"共 220 页，读了 9 页，还有 211 页没读到（{_DOWN} 190 页，{_LIMIT} 20 页，识别失败 1 页）。"
        f"没读到的页里如果还有别的电梯，可能没有算进验收报告台数。{_REUPLOAD}\n请核对："
    ) in q


@pytest.mark.parametrize("count", [1, 6])
def test_single_page_batch_failure_is_not_blamed_on_service(monkeypatch, count):
    # 一批只有 1 页、重试后仍失败：分不清是服务还是这一页的问题，写识别失败，不提示重新上传
    read = _mock_ocr(monkeypatch, down=lambda _c, k, _n: k == count - 1)
    q = _question(monkeypatch, _reports(count), 7)
    assert read.count((count - 1, 1)) == 2
    assert "（识别失败）" in q
    assert _DOWN not in q and "重新上传全部材料再分析" not in q


def test_program_error_in_a_batch_is_raised(monkeypatch):
    # 程序错误不当成识别服务不可用，也不重读
    ocr = AsyncMock(side_effect=ValueError("程序错误"))
    monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    with pytest.raises(ValueError, match="程序错误"):
        _run(_reports(6))
    assert ocr.await_count == 5


def _merged_scan(pages: int, name: str = "验收报告合并.pdf") -> dict:
    return _scan(name, "验收报告", pages)


def _qty(**values: int) -> dict:
    """抽取出的台数：contract 合同、approval 审批表。"""
    return {f"elevator_qty_by_{k}": {"value": v, "src": f"《{k}.pdf》"} for k, v in values.items()}


def _run_with(files: list[dict], fields: dict, used: int = 0) -> dict:
    return asyncio.run(nodes_mod.report_ocr_node({"extracted_fields": fields, "files": files, "ocr_pages_used": used}))


def test_sixty_reports_merged_into_one_scan_all_counted(monkeypatch):
    # 律师反馈的那种：60 份报告合并成一个扫描 PDF、合同 60 台 → 接着读到底，数出 60 台、不停断点，最晚批准日期在最后一页
    read = _mock_ocr(monkeypatch, merged=True)
    state = _analyze(monkeypatch, [_merged_scan(60)], 60)
    assert read == [(0, n) for n in range(1, 61)]
    assert state.pending is None
    f = state.extracted_fields
    assert f["elevator_qty_by_acceptance"]["value"] == 60
    assert (f["acceptance_latest_date"]["value"], f["acceptance_latest_date"]["page"]) == (_approved(59), 60)
    for key in ("elevator_qty_by_acceptance", "acceptance_latest_date"):
        assert "可能不全" not in f[key]["src"]


@pytest.mark.parametrize(("files", "contract", "plan"), [
    (lambda: [_merged_scan(60)], 31, [(0, n) for n in range(1, 32)]),
    (lambda: _reports(60, 4), 60, [*((k, 1) for k in range(60)), *((k, 2) for k in range(30))]),
    (lambda: [*(_typed_report(100 + k) for k in range(40)), _merged_scan(60)], 71, [(0, n) for n in range(1, 32)]),
])
def test_enough_units_read_the_same_pages_as_before(monkeypatch, files, contract, plan):
    # 按原来的页数已经数够（含文字版报告的台数）：逐页照旧、不多读；没读到的页仍按页数上限提醒，最晚日期可能在里面
    files = files()
    merged = any(f["filename"] == "验收报告合并.pdf" for f in files)
    read = _mock_ocr(monkeypatch, merged=merged)
    f = _run_with(files, _qty(contract=contract))["extracted_fields"]
    assert read == plan
    assert f["elevator_qty_by_acceptance"]["value"] == contract
    assert f"（{_LIMIT}" in f["acceptance_latest_date"]["src"] and "可能不全，待核实" in f["acceptance_latest_date"]["src"]


@pytest.mark.parametrize(("contract", "read_pages"), [(32, 36), (36, 36), (37, 41)])
def test_stops_at_the_batch_that_reaches_contract_qty(monkeypatch, contract, read_pages):
    # 第一段 31 页，之后每批 5 页数一次，够了就停
    read = _mock_ocr(monkeypatch, merged=True)
    out = _run_with([_merged_scan(60)], _qty(contract=contract))
    assert len(read) == out["ocr_pages_used"] == read_pages
    assert out["files"][0]["report_unread"] == [[n, _ENOUGH] for n in range(read_pages + 1, 61)]


def test_stopped_when_enough_is_not_told_as_over_limit(monkeypatch):
    # 60 页合并、合同 40 台：读到 41 页数出 41 台就停，剩下 19 页不是到了页数上限，断点和来源说明都照实写
    _mock_ocr(monkeypatch, merged=True)
    state = _analyze(monkeypatch, [_merged_scan(60)], 40)
    assert state.pending.question == (
        "合同约定 40 台，验收报告 41 台，两者不一致。\n"
        f"{_HEAD}共 60 页，读了 41 页，还有 19 页没读到（{_ENOUGH}）。"
        "没读到的页里如果还有别的电梯，可能没有算进验收报告台数。\n"
        "请核对：\n" + _CHECKS
    )
    for key in ("elevator_qty_by_acceptance", "acceptance_latest_date"):
        src = state.extracted_fields[key]["src"]
        assert f"部分扫描报告未识别（{_ENOUGH}），可能不全，待核实" in src
        assert _LIMIT not in src

    # 其中一页识别失败：两种原因各写各的页数
    _mock_ocr(monkeypatch, merged=True, fail={(0, 5)})
    q = _question(monkeypatch, [_merged_scan(60)], 39)
    assert f"共 60 页，读了 40 页，还有 20 页没读到（{_ENOUGH} 19 页，识别失败 1 页）。" in q


def test_stopped_when_enough_across_several_reports(monkeypatch):
    # 60 份各 4 页、首页是封面，按审批表接着读到第 45 份的第 2 页时够了：后 15 份没数出，写数够了没有再读
    _mock_ocr(monkeypatch, page_text=lambda k, n: {1: _COVER, 2: _first_page(k)}.get(n))
    out = _run_with(_reports(60, 4), _qty(approval=45))
    assert out["extracted_fields"]["elevator_qty_by_acceptance"]["value"] == 45
    note = report_reads.unread_reports_note(out["files"])
    assert note == (
        f"{_HEAD}共 60 份，45 份数出了台数，还有 15 份没有数出（{_ENOUGH}）{_NOT_COUNTED}"
        f"数出台数的 45 份里，还有 90 页没读到（{_ENOUGH}）。"
    )


def test_enough_after_first_part_keeps_old_wording(monkeypatch):
    # 第一段就数够了（没有接着读）：断点与来源说明照旧写页数上限
    _mock_ocr(monkeypatch, merged=True)
    state = _analyze(monkeypatch, [_merged_scan(60)], 30)
    assert state.pending.question == (
        "合同约定 30 台，验收报告 31 台，两者不一致。\n"
        f"{_HEAD}共 60 页，读了 31 页，还有 29 页没读到（{_LIMIT}）。"
        "没读到的页里如果还有别的电梯，可能没有算进验收报告台数。\n"
        "请核对：\n" + _CHECKS
    )
    for key in ("elevator_qty_by_acceptance", "acceptance_latest_date"):
        assert f"部分扫描报告未识别（{_LIMIT}），可能不全，待核实" in state.extracted_fields[key]["src"]


@pytest.mark.parametrize(("qty", "counted"), [
    ({"approval": 60}, 60),
    ({}, 31),
    ({"contract": 31, "approval": 60}, 31),  # 合同台数取到了就不看审批表
])
def test_approval_qty_only_decides_how_far_to_read(monkeypatch, qty, counted):
    # 合同台数没取到：按审批表签约台数接着读；审批表也没有，照原来的页数读。审批表台数不写进别的台数
    read = _mock_ocr(monkeypatch, merged=True)
    fields = _qty(**qty)
    out = _run_with([_merged_scan(60)], fields)["extracted_fields"]
    assert len(read) == out["elevator_qty_by_acceptance"]["value"] == counted
    assert {k: v for k, v in out.items() if k in fields} == fields
    assert not ({"elevator_qty_by_contract", "elevator_qty_by_approval", "elevator_qty"} - set(fields)) & set(out)


def test_repeated_reports_do_not_stop_reading_early(monkeypatch):
    # 前 20 份另外又单独上传了一遍：按去重后的台数判断够不够，数满 60 台才停
    _mock_ocr(monkeypatch, page_text=lambda k, n: _first_page(n - 1) if k == 99 else None)
    out = _run_with([*_reports(20), _merged_scan(60, "100号梯报告合并.pdf")], _qty(contract=60))
    assert out["extracted_fields"]["elevator_qty_by_acceptance"]["value"] == 60
    assert out["ocr_pages_used"] == 80


def test_text_copies_of_scanned_reports_do_not_stop_reading_early(monkeypatch):
    # 前 19 份另有文字版：按去重后的台数判断够不够。以前文字版 19 台 + 扫描件 41 页就停，后 19 页不读，
    # 台数还恰好等于合同台数、不停断点，最晚批准日期也漏掉
    read = _mock_ocr(monkeypatch, merged=True)
    out = _run_with([*(_typed_report(k) for k in range(19)), _merged_scan(60)], _qty(contract=60))
    f = out["extracted_fields"]
    assert len(read) == 60
    assert f["elevator_qty_by_acceptance"]["value"] == 60
    assert "（另有 19 页与已计数的报告设备代码 / 报告编号相同，不重复计数）" in f["elevator_qty_by_acceptance"]["src"]
    assert f["acceptance_latest_date"]["value"] == _approved(59)


@pytest.mark.parametrize("same_page", [False, True])
def test_long_numbers_do_not_stop_reading_early(monkeypatch, same_page):
    # 20 份文字版各印一个 20 位防伪码（在续页上，或在有两处「设备品种」的同一页上）：不算台数。
    # 以前文字版数成 40 台，扫描件读到第 41 页就停，写 81 台
    def typed(k: int) -> dict:
        code = f"防伪码 2099000000000000{k:04d}"
        texts = [_typed_text(100 + k), f"检验项目\n设备代码\n检验结论\n{code}"]
        if same_page:
            texts = [f"{texts[0]}\n设备品种\n{code}"]
        return {**_typed_report(100 + k), "page_count": len(texts), "text": "\n\n".join(texts),
                "pages": [{"page": i, "text": t} for i, t in enumerate(texts, 1)]}

    read = _mock_ocr(monkeypatch, merged=True)
    f = _run_with([*(typed(k) for k in range(20)), _merged_scan(60)], _qty(contract=80))["extracted_fields"]
    assert len(read) == 60 and f["elevator_qty_by_acceptance"]["value"] == 80


@pytest.mark.parametrize(("contract", "merged_pages"), [(40, 41), (60, 60)])
def test_enough_is_judged_with_spaced_and_cut_report_numbers(monkeypatch, contract, merged_pages):
    # 合并的 60 页：前 20 页只有编号、横杠旁多了空格，后 40 页设备代码不同、编号断行截成一样（#607），都各算一份；
    # 前 10 份又单独上传了一遍，编号没有空格，只算一次。既不因重复上传提前停，也不因编号截得一样多读
    def text(k, n):
        if k < 10:
            return _first_page(k) + f"报告编号：XN-TJ-2023-{10001 + k}"
        if n > 20:
            return _first_page(n - 1) + "报告编号：XN-TJ-2023-\n00036"
        return f"电梯监督检验报告\n设备品种：曳引驱动乘客电梯\n报告编号：XN-TJ-2023 -{10000 + n}\n批准：某某 日期：{_approved(n - 1)}"

    _mock_ocr(monkeypatch, page_text=text)
    out = _run_with([*_reports(10), _merged_scan(60, "100号梯报告合并.pdf")], _qty(contract=contract))
    assert out["ocr_pages_used"] == 10 + merged_pages
    assert out["extracted_fields"]["elevator_qty_by_acceptance"]["value"] == merged_pages


def test_several_merged_scans_with_a_single_report(monkeypatch):
    # 两份合并的加一份单独的多页报告：同一规则
    _mock_ocr(monkeypatch, page_text=lambda k, n: _first_page(k * 100 + n + 10) if k < 2 else None)
    files = [_merged_scan(40, "1号梯报告合并.pdf"), _merged_scan(40, "2号梯报告合并.pdf"), _scan("3号梯报告.pdf", "验收报告", 4)]
    f = _run_with(files, _qty(contract=81))["extracted_fields"]
    assert f["elevator_qty_by_acceptance"]["value"] == 81
    assert f["acceptance_latest_date"]["value"] == _approved(150)


def test_service_dies_while_reading_on(monkeypatch):
    # 接着读到第 41 页后服务断了：那一批重读一次仍失败就停，剩下的页写服务的原因、不写页数上限
    read = _mock_ocr(monkeypatch, merged=True, down=lambda c, *_: c > 41)
    q = _question(monkeypatch, [_merged_scan(60)], 60)
    assert read[41:] == [(0, n) for n in range(42, 47)] * 2
    assert q == (
        "合同约定 60 台，验收报告 41 台，两者不一致。\n"
        f"{_HEAD}共 60 页，读了 41 页，还有 19 页没读到（{_DOWN}）。"
        f"没读到的页里如果还有别的电梯，可能没有算进验收报告台数。{_REUPLOAD}\n"
        "请核对：\n" + _CHECKS
    )


def test_service_dead_from_first_part_does_not_read_on(monkeypatch):
    # 第一段就断了：不接着读；台数不够、本来要接着读的页也写服务的原因
    read = _mock_ocr(monkeypatch, merged=True, down=lambda c, *_: c > 10)
    out = _run_with([_merged_scan(60)], _qty(contract=60))
    assert read[10:] == [(0, n) for n in range(11, 16)] * 2 and out["ocr_pages_used"] == 15
    assert out["files"][0]["report_unread"] == [[n, _DOWN] for n in range(11, 61)]
    assert _LIMIT not in out["extracted_fields"]["elevator_qty_by_acceptance"]["src"]


_VGE_LIST = "设备清单\n| 序号 | 型号 | 数量 |\n|---|---|---|\n| 1 | VGE-320 | 1 |\n| 2 | LGE-1000 | 249 |"


def _half_read_contract() -> dict:
    """扫描合同 30 页，读过前 20 页，设备清单在最后一页。"""
    pages = [{"page": n, "text": f"虚构安装合同第{n}页：设备参数与安装要求，与付款、违约条款无关。"} for n in range(1, 21)]
    return {**_scan("安装合同.pdf", "合同", 30), "pages": pages, "text": "\n\n".join(p["text"] for p in pages)}


# 签约日期出自扫描合同第 20 页：签署栏复核要用 1 页
_SIGN_DATE = {
    "contract_sign_date": {
        "value": "2022年2月26日", "src": "《安装合同.pdf》第20页（OCR识别，请核实）", "page": 20, "channel": "ocr",
        "source_file": "安装合同.pdf",
    },
}


def test_reading_on_leaves_pages_for_signature_and_contract(monkeypatch):
    # 合并的报告读到页数用完，仍给签署栏复核留 1 页、给合同没读的 10 页留 10 页：之后照样数得出 VGE
    read = _mock_ocr(monkeypatch, merged=True)
    fake = nodes_mod.ocr_page.side_effect

    async def with_list(pdf, n):
        return _VGE_LIST if "合同" in pdf.decode() and n == 30 else await fake(pdf, n)

    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(side_effect=with_list))
    sign = AsyncMock(return_value="{}")
    monkeypatch.setattr(nodes_mod, "ocr_signature_page", sign)
    fields = {**_qty(contract=250), **_SIGN_DATE}
    state = {"files": [_half_read_contract(), _merged_scan(250)], "extracted_fields": fields, "ocr_pages_used": 20}
    state = {**state, **asyncio.run(nodes_mod.report_ocr_node(state))}
    assert len(read) == 200 - 20 - 1 - 10
    assert state["extracted_fields"]["elevator_qty_by_acceptance"]["value"] == 169
    for node in (nodes_mod.signature_ocr_node, nodes_mod.contract_scan_node):
        state = {**state, **asyncio.run(node(state))}
    assert sign.await_count == 1
    assert state["extracted_fields"]["elevator_qty_vge"]["value"] == 1
    assert state["ocr_pages_used"] == 200


def test_reserved_pages_do_not_shrink_first_part(monkeypatch):
    # 单独的 190 份报告：第一段照旧把剩下的 180 页都用来读首页，不为后面的步骤少读
    read = _mock_ocr(monkeypatch)
    _run_with([_half_read_contract(), *_reports(190)], _qty(contract=190), used=20)
    assert read == [(k, 1) for k in range(180)]


@pytest.mark.parametrize(("qty", "reserved"), [
    ({"approval": 250}, 1),
    ({"contract": 250}, 11),
    ({"contract": 250, "approval": 250}, 11),
])
def test_contract_pages_reserved_only_with_contract_qty(monkeypatch, qty, reserved):
    # 没有合同台数时之后不会补读合同：合同没读的 10 页给报告用，只留签署栏复核的 1 页；有合同台数的照留
    read = _mock_ocr(monkeypatch, merged=True)
    state = {
        "files": [_half_read_contract(), _merged_scan(250)], "extracted_fields": {**_qty(**qty), **_SIGN_DATE},
        "ocr_pages_used": 20,
    }
    state = {**state, **asyncio.run(nodes_mod.report_ocr_node(state))}
    assert len(read) == 200 - 20 - reserved
    # 留的页正好是之后补读合同用的
    after = {**state, **asyncio.run(nodes_mod.contract_scan_node(state))}
    assert after["ocr_pages_used"] - state["ocr_pages_used"] == reserved - 1


def test_no_pages_reserved_when_case_contract_unclear(monkeypatch):
    # 两份扫描合同认不准哪份是本案的：之后不补读合同，不给合同留页
    read = _mock_ocr(monkeypatch, merged=True)
    contracts = [{**_scan(f"安装合同{i}.pdf", "合同", 30), "contract_unclear": "两份合同的编号都对不上"} for i in (1, 2)]
    state = {"files": [*contracts, _merged_scan(250)], "extracted_fields": _qty(contract=250), "ocr_pages_used": 20}
    state = {**state, **asyncio.run(nodes_mod.report_ocr_node(state))}
    assert len(read) == 180 and state["ocr_pages_used"] == 200
