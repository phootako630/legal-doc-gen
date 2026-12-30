# 一个案件有多份验收报告文件（每台一份 PDF / 文字版与扫描版混合）：台数与最晚验收日期按全部报告汇总。虚构数据。
import asyncio
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.services import file_store
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields


def _report(no: int, code: str, date: str) -> str:
    return (
        f"电梯监督检验报告\n报告编号：JD2024-{no:03d}\n设备品种：曳引驱动乘客电梯\n"
        f"设备代码：{code}\n安装地点：虚构市虚构区建设路{no}号\n检验结论：合格\n"
        f"批准：王某某 日期：{date}\n"
    )


def _text_file(name: str, *reports: str) -> dict:
    pages = [{"page": i + 1, "text": t} for i, t in enumerate(reports)]
    return {"filename": name, "identified_type": "验收报告", "is_scanned": False,
            "text": "\n\n".join(reports), "pages": pages, "file_id": None}


_FILES = [
    _text_file("1号梯监检报告.pdf", _report(1, "31104401002024000001", "2024年3月5日")),
    _text_file("2号梯监检报告.pdf", _report(2, "31104401002024000002", "2024年4月18日")),
    _text_file("3-4号梯监检报告.pdf",
               _report(3, "31104401002024000003", "2024年3月20日"),
               _report(4, "31104401002024000004", "2024年3月21日")),
]


def _extract(monkeypatch, llm_fields, files):
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=llm_fields))
    return asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))["extracted_fields"]


def test_text_reports_across_files_count_and_latest_date(monkeypatch):
    # LLM 只看了第一份报告的日期：代码按全部报告的「批准」日期取最晚
    f = _extract(monkeypatch, {"acceptance_latest_date": {"value": "2024年3月5日", "src": "《1号梯监检报告.pdf》"}}, _FILES)
    assert f["elevator_qty_by_acceptance"]["value"] == 4
    assert f["acceptance_latest_date"]["value"] == "2024年4月18日"
    assert f["acceptance_latest_date"]["src"].startswith("《2号梯监检报告.pdf》")


def test_duplicate_report_uploaded_twice_counts_once(monkeypatch):
    dup = _FILES + [_text_file("2号梯监检报告(1).pdf", _report(2, "31104401002024000002", "2024年4月18日"))]
    f = _extract(monkeypatch, {}, dup)
    assert f["elevator_qty_by_acceptance"]["value"] == 4


def test_llm_date_kept_when_reports_have_no_approval_date(monkeypatch):
    files = [_text_file("监检报告.pdf", "电梯监督检验报告\n设备代码：31104401002024000009\n检验日期：2024年5月1日")]
    f = _extract(monkeypatch, {"acceptance_latest_date": {"value": "2024年5月1日", "src": "《监检报告.pdf》"}}, files)
    assert f["acceptance_latest_date"]["value"] == "2024年5月1日"
    # 模型给的是有效日期：不加「不是有效日期」的提醒
    assert "不是有效日期" not in f["acceptance_latest_date"]["src"]


@pytest.mark.parametrize("value", ["2024年9月31日", "2024年9月3 1日"])
@pytest.mark.parametrize("cited", ["1号梯监检报告.pdf", "虚构审批表.pdf"])
def test_invalid_llm_date_flagged_when_no_report_date_readable(monkeypatch, value, cited):
    # 唯一一份报告的批准日期断行、没有这一天，模型照抄：原文里找得到这个值，仍要标待核实。
    # 模型把出处写成另一份材料时，回原文核对会换掉整句出处，提醒不能跟着丢
    approval = {"filename": "虚构审批表.pdf", "identified_type": "审批表", "is_scanned": False, "file_id": None,
                "text": "合同类型 安装合同", "pages": [{"page": 1, "text": "合同类型 安装合同"}]}
    report = _text_file("1号梯监检报告.pdf", _report(1, "31104401002024000001", "2024年9月3\n1日"))
    llm = {"acceptance_latest_date": {"value": value, "src": f"《{cited}》批准日期"}}
    f = _extract(monkeypatch, llm, [approval, report])
    node = f["acceptance_latest_date"]
    assert node["value"] == value
    assert node["verified"] is True and node["src"].startswith("《1号梯监检报告.pdf》")
    assert "不是有效日期，待核实" in node["src"]
    assert f"⚠️ 待核实：{value}" in render_complaint(f)


def test_text_and_scanned_reports_combined(monkeypatch):
    # 文字版 2 份（各 1 台）+ 扫描版 1 份（拍照 2 台，批准日期更晚）：台数 4、日期取扫描版的
    scanned_pages = {
        1: "电梯监督检验报告 | 设备品种 | 曳引驱动乘客电梯 | 批准 | 李某 | 日期：2024年6月2日",
        2: "电梯监督检验报告 | 设备品种 | 曳引驱动乘客电梯 | 批准 | 李某 | 日期：2024年6月1日",
    }

    async def fake_ocr(_pdf, n):
        return scanned_pages[n]

    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(side_effect=fake_ocr))
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value={}))
    scanned = {"filename": "5-6号梯报告照片.pdf", "identified_type": "验收报告", "is_scanned": True,
               "text": "", "pages": [], "page_count": 2, "file_id": file_store.put(b"%PDF-fake")}
    files = _FILES[:2] + [scanned]
    fields = asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))["extracted_fields"]
    assert fields["elevator_qty_by_acceptance"]["value"] == 2
    assert fields["acceptance_latest_date"]["value"] == "2024年4月18日"
    out = asyncio.run(nodes_mod.report_ocr_node({"extracted_fields": fields, "files": files}))
    f = out["extracted_fields"]
    assert f["elevator_qty_by_acceptance"]["value"] == 4
    assert f["acceptance_latest_date"]["value"] == "2024年6月2日"


# 第三份报告的设备代码写成「设备注册代码」、带空格，没认出（虚构，#209）
_UNCODED_REPORT = (
    "电梯监督检验报告\n报告编号：JD2024-009\n设备品种：曳引驱动乘客电梯\n"
    "设备注册代码 3110 4401 0020 2400 0009\n检验结论：合格\n批准：王某某 日期：2024年3月9日\n"
)


def test_report_without_code_marks_qty_pending_review_in_complaint(monkeypatch):
    # 文字版报告 3 份、第三份没认出设备代码、合同台数也没读到：台数仍按设备代码 2 台（qty_check 不暂停），
    # 出处标可能不全、待核实，沿派生台数带到审核页与起诉状（⚠️ 待核实）
    from app.services.complaint_renderer import render_complaint
    from app.services.derived_fields import apply_derived_fields

    files = _FILES[:2] + [_text_file("9号梯监检报告.pdf", _UNCODED_REPORT)]
    f = _extract(monkeypatch, {}, files)
    hint = "《9号梯监检报告.pdf》报告编号 1 个、设备代码 0 个，有报告没认出设备代码，台数可能不全，待核实"
    assert f["elevator_qty_by_acceptance"]["value"] == 2
    assert f["elevator_qty_by_acceptance"]["src"].count(hint) == 1
    apply_derived_fields(f)
    assert f["elevator_qty"]["value"] == 2
    assert f["elevator_qty"]["src"].count("台数可能不全，待核实") == 1
    assert "⚠️ 待核实：2台电梯均于" in render_complaint(f)


def test_report_without_code_hint_kept_when_merged_with_scanned(monkeypatch):
    # 文字版报告与扫描报告一起汇总（report_ocr）：文字版报告那一项带上提示，只出现一次
    monkeypatch.setattr(
        nodes_mod, "ocr_page",
        AsyncMock(return_value="电梯监督检验报告 | 设备品种 | 曳引驱动乘客电梯 | 批准 | 李某 | 日期：2024年6月2日"),
    )
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value={}))
    scanned = {"filename": "5号梯报告照片.pdf", "identified_type": "验收报告", "is_scanned": True,
               "text": "", "pages": [], "page_count": 1, "file_id": file_store.put(b"%PDF-fake")}
    files = _FILES[:2] + [_text_file("9号梯监检报告.pdf", _UNCODED_REPORT), scanned]
    fields = asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))["extracted_fields"]
    out = asyncio.run(nodes_mod.report_ocr_node({"extracted_fields": fields, "files": files}))
    node = out["extracted_fields"]["elevator_qty_by_acceptance"]
    assert node["value"] == 3
    assert node["src"].startswith("文字版报告 2 台（《9号梯监检报告.pdf》报告编号 1 个、设备代码 0 个，")
    assert node["src"].count("台数可能不全，待核实") == 1


# 文字版报告的设备代码、报告编号都没认出（版式不同，虚构）：代码数不出台数
# 备注里写了台数（同虚构报告台数未数出案AN）：抽取的 2 台回原文能核对到，台数出处只说「可能不全」这一条。
# 台数回原文要挨着「台 / 部 / 数量」，设备代码、日期里的 2 不算（#231）
_UNCOUNTABLE_REPORT = (
    "电梯监督检验报告\n设备注册代码 3110 4401 0020 2400 0007\n检验结论：合格\n批准：王某某 日期：2024年3月7日\n"
    "备注：本项目验收合格电梯共2台\n"
)


def test_text_report_uncountable_keeps_llm_qty_with_hint(monkeypatch):
    # 只有文字版报告、代码数不出台数：保留抽取的台数，出处与扫描报告汇总时同样注明可能不全、待核实，
    # 审核页与起诉状台数都提醒律师
    from app.services.complaint_renderer import render_complaint
    from app.services.derived_fields import apply_derived_fields
    from app.services.extraction import UNCOUNTED_REPORT_HINT

    files = [_text_file("7号梯监检报告.pdf", _UNCOUNTABLE_REPORT)]
    llm = {"elevator_qty_by_acceptance": {"value": 1, "src": "《7号梯监检报告.pdf》"}}
    f = _extract(monkeypatch, llm, files)
    node = f["elevator_qty_by_acceptance"]
    assert node["value"] == 1
    assert node["src"].startswith("《7号梯监检报告.pdf》") and node["src"].count(UNCOUNTED_REPORT_HINT) == 1
    apply_derived_fields(f)
    assert "可能不全，待核实" in f["elevator_qty"]["src"]
    assert "⚠️ 待核实：1台电梯均于" in render_complaint(f)


def test_uncountable_hint_kept_when_llm_qty_anchors_elsewhere(monkeypatch):
    # 保留的抽取台数在报告里找不到、回原文锚定在审批表命中（多是签约台数）：出处改成审批表，提醒照留
    from app.services.extraction import UNCOUNTED_REPORT_HINT

    approval = "电梯项目审批表\n签约台数：6台\n合同总额：600000元\n"
    files = [
        _text_file("7号梯监检报告.pdf", _UNCOUNTABLE_REPORT),
        {"filename": "审批表.pdf", "identified_type": "审批表", "is_scanned": False, "text": approval,
         "pages": [{"page": 1, "text": approval}], "file_id": None},
    ]
    llm = {"elevator_qty_by_acceptance": {"value": 6, "src": "《7号梯监检报告.pdf》"}}
    node = _extract(monkeypatch, llm, files)["elevator_qty_by_acceptance"]
    assert node["src"] == f"《审批表.pdf》；{UNCOUNTED_REPORT_HINT}"


def test_text_report_uncountable_without_llm_qty_not_noted(monkeypatch):
    # 模型也没给台数：不另写提醒（台数由派生规则写待补充），与扫描报告汇总时一致
    f = _extract(monkeypatch, {}, [_text_file("7号梯监检报告.pdf", _UNCOUNTABLE_REPORT)])
    assert "elevator_qty_by_acceptance" not in f or f["elevator_qty_by_acceptance"].get("value") is None
    assert "数不出台数" not in str((f.get("elevator_qty_by_acceptance") or {}).get("src") or "")


def test_uncountable_hint_once_when_merged_with_scanned(monkeypatch):
    # 文字版数不出台数、扫描报告也没数出（首页没读到「设备品种」）：提醒只出现一次；
    # 扫描报告数出台数时汇总出处同样带这条提醒
    from app.services.extraction import UNCOUNTED_REPORT_HINT

    # 扫描报告没数出：保留抽取的 1 台；数出 1 份首页：文字版 0 + 扫描 1 = 1 台
    for ocr_text in (
        "拍照模糊，只认出：检验结论 合格",
        "电梯监督检验报告 | 设备品种 | 曳引驱动乘客电梯 | 批准 | 李某 | 日期：2024年6月2日",
    ):
        monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(return_value=ocr_text))
        monkeypatch.setattr(nodes_mod, "chat", AsyncMock(
            return_value={"elevator_qty_by_acceptance": {"value": 1, "src": "《7号梯监检报告.pdf》"}}
        ))
        scanned = {"filename": "5号梯报告照片.pdf", "identified_type": "验收报告", "is_scanned": True,
                   "text": "", "pages": [], "page_count": 1, "file_id": file_store.put(b"%PDF-fake")}
        files = [_text_file("7号梯监检报告.pdf", _UNCOUNTABLE_REPORT), scanned]
        fields = asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))["extracted_fields"]
        out = asyncio.run(nodes_mod.report_ocr_node({"extracted_fields": fields, "files": files}))
        node = out["extracted_fields"]["elevator_qty_by_acceptance"]
        assert node["value"] == 1
        assert node["src"].count(UNCOUNTED_REPORT_HINT) == 1


_SCANNED_HEAD = "电梯监督检验报告 | 设备品种 | 曳引驱动乘客电梯 | 批准 | 李某 | 日期：2024年6月2日"


def _uncountable_then_report_ocr(monkeypatch, ocr, pages=1, lost=False, used=0, report_cap=None):
    """文字版报告数不出台数（模型给了 2 台）+ 一份扫描报告，跑抽取与 report_ocr，返回台数出处。"""
    import os

    monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(
        return_value={"elevator_qty_by_acceptance": {"value": 2, "src": "《7号梯监检报告.pdf》"}}
    ))
    if report_cap is not None:
        monkeypatch.setattr(nodes_mod, "AGENT_MAX_REPORT_OCR_PAGES", report_cap)
    scanned = {"filename": "8号梯报告照片.pdf", "identified_type": "验收报告", "is_scanned": True,
               "text": "", "pages": [], "page_count": pages, "file_id": file_store.put(b"%PDF-fake")}
    if lost:
        os.remove(os.path.join(file_store.UPLOAD_DIR, scanned["file_id"]))
    files = [_text_file("7号梯监检报告.pdf", _UNCOUNTABLE_REPORT), scanned]
    fields = asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))["extracted_fields"]
    state = {"extracted_fields": fields, "files": files, "ocr_pages_used": used}
    return asyncio.run(nodes_mod.report_ocr_node(state))["extracted_fields"]["elevator_qty_by_acceptance"]


def test_uncountable_hint_merged_when_no_scanned_page_read(monkeypatch):
    # 文字版数不出台数、扫描报告一页没读到（原件全丢 / 识别全失败 / 页数已用完）：两条并成一段，扫描报告
    # 没读到的原因在括号里、「有报告数不出台数」在括号外，台数出处只有一个「待核实」，具体原因照写
    from app.services.complaint_renderer import OCR_BUDGET_HINT

    cases = (
        ({"lost": True}, "《8号梯报告照片.pdf》上传材料取不到"),
        ({"ocr": AsyncMock(side_effect=RuntimeError("OCR 不可用"))}, ""),
        ({"used": nodes_mod.AGENT_MAX_TOTAL_OCR_PAGES}, OCR_BUDGET_HINT),
    )
    for kwargs, reason in cases:
        kwargs.setdefault("ocr", AsyncMock(return_value="不应调用"))
        node = _uncountable_then_report_ocr(monkeypatch, **kwargs)
        assert node["value"] == 2
        assert node["src"].count("待核实") == 1, node["src"]
        assert reason in node["src"] and "有报告数不出台数" in node["src"]
        # 「有报告数不出台数」说的是文字版报告，放在扫描报告原因的括号外
        why = f"（{reason}）" if reason else ""
        assert node["src"] == f"《7号梯监检报告.pdf》；扫描验收报告未识别{why}；有报告数不出台数，可能不全，待核实"


def test_uncountable_hint_merged_when_scanned_partly_read(monkeypatch):
    # 扫描报告只读了首页就碰到页数上限（首页以外的页上限为 0，#597）：扫描报告没数出（保留模型的 2 台）或数出 1 份首页，
    # 「部分扫描报告未识别（页数上限）」与「有报告数不出台数」并成一句，只有一个「待核实」
    from app.services.complaint_renderer import OCR_BUDGET_HINT

    tail = f"部分扫描报告未识别（{OCR_BUDGET_HINT}）；有报告数不出台数，可能不全，待核实）"
    for ocr_text, value, head in (
        ("拍照模糊，只认出：检验结论 合格", 2, "《7号梯监检报告.pdf》（扫描报告未数出台数；"),
        (_SCANNED_HEAD, 1, "《8号梯报告照片.pdf》按报告首页计数 1 份，共 1 台（OCR识别，请核实；"),
    ):
        node = _uncountable_then_report_ocr(monkeypatch, AsyncMock(return_value=ocr_text), pages=2, report_cap=0)
        assert node["value"] == value
        assert node["src"] == head + tail
        assert node["src"].count("待核实") == 1


def test_text_report_without_readable_date_flags_may_not_be_latest(monkeypatch):
    # 一份的批准日期断行、接上后没有这一天（读不出），另一份读得出：值照取，提醒可能不是最晚
    f = _extract(monkeypatch, {}, [
        _text_file("1号梯监检报告.pdf", _report(1, "31104401002024000001", "2024年2月3 1日")),
        _text_file("2号梯监检报告.pdf", _report(2, "31104401002024000002", "2024年1月20日")),
    ])
    node = f["acceptance_latest_date"]
    assert node["value"] == "2024年1月20日"
    assert "1 份文字版报告未读出批准日期，可能不是最晚，待核实" in node["src"]
    # 出处经过回原文核对仍留着提醒：值核对得上，起诉状仍标待核实
    assert node["verified"] is True
    assert "⚠️ 待核实：2024年1月20日" in render_complaint(f)


@pytest.mark.parametrize("kind, code", [
    ("设 备 品 种", "设备代码"),
    ("设备\n品种", "设备代码"),
    ("设备类别", "设备代码"),
    ("设 备 品 种", "设 备 代 码"),
])
def test_undated_text_report_flagged_when_labels_are_spaced_or_renamed(monkeypatch, kind, code):
    # 文字层的栏目名字间夹空格、换行，或「设备品种」栏换了叫法：仍认得出是报告，照样提醒
    undated = _report(1, "31104401002024000001", "2024年2月3 1日").replace("设备品种", kind).replace("设备代码", code)
    f = _extract(monkeypatch, {}, [
        _text_file("1号梯监检报告.pdf", undated),
        _text_file("2号梯监检报告.pdf", _report(2, "31104401002024000002", "2024年1月20日")),
    ])
    node = f["acceptance_latest_date"]
    assert node["value"] == "2024年1月20日"
    assert "1 份文字版报告未读出批准日期，可能不是最晚，待核实" in node["src"]


def test_no_undated_flag_for_split_pages_attachment_or_scanned_report(monkeypatch):
    # 首页表格与批准日期分在两页的正常报告，「设备品种」「设备代码」栏都没有的附表（只带报告编号），都不算没读出；
    # 部分扫描的报告由 report_ocr 补读后提醒，抽取阶段不提醒
    split = _text_file("1号梯监检报告.pdf", "电梯监督检验报告\n设备品种：曳引驱动乘客电梯", "批准：王某某 日期：2024年1月20日")
    attachment = _text_file("附表.pdf", "监督检验报告附表\n报告编号：JD2024-001\n检验项目：层门间隙 合格")
    scanned = {**_text_file("2号梯监检报告.pdf", "电梯监督检验报告\n设备品种：曳引驱动乘客电梯"), "is_scanned": True}
    f = _extract(monkeypatch, {}, [split, attachment, scanned])
    node = f["acceptance_latest_date"]
    assert node["value"] == "2024年1月20日"
    assert "可能不是最晚" not in node["src"] and "待核实" not in node["src"]


# ── 同一份报告的文字版、扫描件都上传：只算一台（#615）────────────────────────────

_CODES = [f"3110999920990000{n:04d}" for n in range(10)]


def _id_page(no: int | None = None, code: int | None = None, head: bool = True) -> str:
    """一页报告：no / code 是第几份的报告编号、设备代码；head=False 时认不出是首页（「设备品种」栏没拍到）。"""
    return "\n".join([
        "电梯监督检验报告", *(["设备品种：曳引驱动乘客电梯"] if head else []),
        *([f"报告编号：TJ2099{no:06d}"] if no is not None else []),
        *([f"设备代码：{_CODES[code]}"] if code is not None else []),
        "批准：王某某 日期：2024年3月5日",
    ])


def _scanned_file(name: str, *texts: str) -> dict:
    return {**_text_file(name, *texts), "is_scanned": True}


def _count(*files: dict) -> dict:
    fields: dict = {}
    nodes_mod._merge_acceptance_qty(fields, list(files), [f for f in files if f["is_scanned"]], "")
    return fields["elevator_qty_by_acceptance"]


@pytest.mark.parametrize("text_ids, scan_ids", [
    ({"no": 1, "code": 1}, {"no": 1, "code": 1}),
    ({"no": 1, "code": 1}, {"no": 1}),
    ({"no": 1, "code": 1}, {"code": 1}),
    ({"no": 1}, {"no": 1, "code": 1}),
    ({"no": 1}, {"no": 1}),
])
@pytest.mark.parametrize("head", [True, False])
def test_same_report_as_text_and_scan_counts_once(text_ids, scan_ids, head):
    # head=False：扫描件认不出首页、退回按代码 / 编号计数，同样要与文字版去重
    node = _count(_text_file("文字版.pdf", _id_page(**text_ids)), _scanned_file("扫描件.pdf", _id_page(**scan_ids, head=head)))
    assert node["value"] == 1
    unit = "页" if head else "台"
    assert f"（另有 1 {unit}与已计数的报告设备代码 / 报告编号相同，不重复计数），共 1 台" in node["src"]


def test_same_scan_without_head_uploaded_twice_counts_once():
    page = _id_page(1, 1, head=False)
    assert _count(_scanned_file("甲.pdf", page), _scanned_file("乙.pdf", page))["value"] == 1
    # 一份认得出首页、一份认不出：也算同一份，先后不影响
    pair = [_scanned_file("甲.pdf", page), _scanned_file("乙.pdf", _id_page(1, 1))]
    assert _count(*pair)["value"] == _count(*pair[::-1])["value"] == 1


@pytest.mark.parametrize("page", [
    f"| 设备代码 | {_CODES[1]} |\n| 报告编号 | TJ2099000001 |",
    f"<table><tr><td>设备代码</td><td>{_CODES[1]}</td></tr><tr><td>报告编号</td><td>TJ2099000001</td></tr></table>",
])
def test_scan_without_head_in_table_style_is_deduplicated(page):
    # 认不出首页的扫描件，设备代码在表格里：重复上传、或另有文字版，都只算一台
    scan = _scanned_file("甲.pdf", page)
    assert _count(scan, _scanned_file("乙.pdf", page))["value"] == 1
    assert _count(_text_file("文字版.pdf", _id_page(1, 1)), scan)["value"] == 1


@pytest.mark.parametrize("jia_head, yi_head", [(True, False), (False, False)])
def test_scan_matching_a_number_on_another_page_is_counted(jia_head, yi_head):
    # 文字版一页只有设备代码、另一页只有报告编号，另有只拍到这个编号的扫描件。甲首页加乙续页，或两页都没有「设备品种」栏：
    # 可能是两份报告，扫描件要算，以前当成重复少数一台。有意的取舍：如果其实是同一份报告，会多算一台，出处带「请核实」
    text = _text_file("文字版.pdf", _id_page(code=1, head=jia_head), _id_page(no=2, head=yi_head))
    node = _count(text, _scanned_file("扫描件.pdf", _id_page(no=2)))
    assert node["value"] == 2 and "不重复计数" not in node["src"] and "请核实" in node["src"]


def test_text_report_ids_on_different_pages_match_scans_by_code_only():
    # 文字版两份，设备代码、报告编号印在不同页：只拍到代码的扫描件认得出是同一份；只拍到编号的认不出，多算一台（有意的取舍）
    text = _text_file("文字版.pdf", _id_page(code=1), _id_page(no=1, head=False), _id_page(code=2), _id_page(no=2, head=False))
    assert _count(text, _scanned_file("扫描1.pdf", _id_page(code=1)))["value"] == 2
    assert _count(text, _scanned_file("扫描1.pdf", _id_page(code=1)), _scanned_file("扫描2.pdf", _id_page(no=2)))["value"] == 3


def test_different_text_and_scanned_reports_all_counted():
    # 不同的报告混着上传，每份都数；读不到标识的首页照旧各算一份
    node = _count(
        _text_file("文字版1.pdf", _id_page(1, 1)), _text_file("文字版2-3.pdf", _id_page(2, 2), _id_page(3, 3)),
        _scanned_file("扫描4.pdf", _id_page(4, 4)), _scanned_file("扫描5.pdf", _id_page(5, 5, head=False)),
        _scanned_file("扫描6.pdf", _id_page()), _scanned_file("扫描7.pdf", _id_page()),
    )
    assert node["value"] == 7 and "不重复计数" not in node["src"]
    # 编号相同、设备代码不同仍是两份（#607 的决定）
    assert _count(_text_file("甲.pdf", _id_page(1, 1)), _scanned_file("乙.pdf", _id_page(1, 2)))["value"] == 2


def test_report_uncounted_in_text_is_counted_from_its_scan():
    # 文字版两份：一份只认出编号，按设备代码计数时没算进去（#209）；它的扫描件读到了，算一份，不当成重复
    text = _text_file("文字版.pdf", _id_page(1, 1), _id_page(2))
    node = _count(text, _scanned_file("扫描件.pdf", _id_page(2, 2)))
    assert node["value"] == 2


@pytest.mark.parametrize("jia_head", [True, False])
def test_scan_of_report_without_code_is_not_a_duplicate(jia_head):
    # 文字版甲页只有设备代码、乙页只有编号，另有乙的扫描件（只有编号）：乙没算进文字版台数，扫描件要算。
    # jia_head=False：甲那一页是续页，没有「设备品种」栏
    text = _text_file("文字版.pdf", _id_page(code=1, head=jia_head), _id_page(no=2))
    node = _count(text, _scanned_file("扫描件.pdf", _id_page(no=2)))
    assert node["value"] == 2 and "不重复计数" not in node["src"] and "可能不全，待核实" in node["src"]


def test_text_only_count_same_as_merged_count(monkeypatch):
    # 只有文字版（抽取阶段数）与另有一份重复的扫描件（汇总时数）：台数、提醒一致，提醒只出现一次
    files = [_text_file("文字版.pdf", _id_page(1, 1), _id_page(2, 2), _id_page())]
    extracted = _extract(monkeypatch, {}, files)["elevator_qty_by_acceptance"]
    merged = _count(*files, _scanned_file("扫描件.pdf", _id_page(1, 1)))
    note = "《文字版.pdf》报告首页 3 份、首页上的设备代码 2 个，有报告没认出编号，台数可能不全，待核实"
    for node in (extracted, merged):
        assert node["value"] == 2 and node["src"].count(note) == 1 and node["src"].count("待核实") == 1


def test_unnumbered_hint_merged_with_other_reasons(monkeypatch):
    # 与「部分扫描报告未识别」「扫描验收报告未识别」并存时原因都写，整段只留一个「可能不全，待核实」
    files = [_text_file("文字版.pdf", _id_page(1, 1), _id_page())]
    scan = _scanned_file("扫描件.pdf", _id_page(2, 2))
    fields: dict = {}
    nodes_mod._merge_acceptance_qty(fields, [*files, scan], [scan], "部分扫描报告未识别")
    src = fields["elevator_qty_by_acceptance"]["src"]
    assert "设备代码 1 个，有报告没认出编号）" in src and src.count("可能不全") == src.count("待核实") == 1

    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(side_effect=RuntimeError("OCR 不可用")))
    unread = {**scan, "text": "", "pages": [], "page_count": 1, "file_id": file_store.put(b"%PDF-fake")}
    fields = _extract(monkeypatch, {}, [*files, unread])
    out = asyncio.run(nodes_mod.report_ocr_node({"extracted_fields": fields, "files": [*files, unread]}))
    node = out["extracted_fields"]["elevator_qty_by_acceptance"]
    assert node["value"] == 1 and "有报告没认出编号；扫描验收报告未识别" in node["src"]
    assert node["src"].count("可能不全") == node["src"].count("待核实") == 1


def test_extra_hint_merged_with_unread_scan():
    # 封面的合同号可能多算一台，另有扫描报告没读全：两条依据都写，整段只留一个「待核实」
    cover = _text_file("封面.pdf", "监督检验报告\n合同 HT2099-0012\n设备品种\n报告编号：\n曳引")
    files = [cover, _text_file("文字版.pdf", _id_page(1))]
    scan = _scanned_file("扫描件.pdf", _id_page(2))
    for missed, ending in (("", "台数可能偏多"), ("部分扫描报告未识别", "可能不全")):
        fields: dict = {}
        nodes_mod._merge_acceptance_qty(fields, [*files, scan], [scan], missed)
        node = fields["elevator_qty_by_acceptance"]
        assert node["value"] == 3 and "可能不是报告编号" in node["src"] and missed in node["src"]
        assert node["src"].count("待核实") == node["src"].count(f"{ending}，待核实") == 1


def test_number_printed_twice_in_text_still_matches_its_scan():
    # 文字版同一页「报告编号」印了两遍：与只拍到编号的扫描件是同一份
    text = _text_file("文字版.pdf", _id_page(1, 1) + "\n报告编号：TJ2099000001")
    assert _count(text, _scanned_file("扫描件.pdf", _id_page(no=1)))["value"] == 1


def _year_only(serial: str, head: bool) -> str:
    """流水号只有三位、前面多出空格，编号只读到年份「XN-TJ-2023」。"""
    return f"监督检验报告\n{'设备品种：曳引' if head else ''}\n报告编号：XN-TJ-2023 - {serial}\n检验结论：合格"


_YEAR_ONLY_NOTE = "不重复计数；编号只读到年份，可能不是同一份"


@pytest.mark.parametrize("head", [True, False])
@pytest.mark.parametrize("first_scanned", [True, False])
def test_duplicate_by_number_without_serial_is_flagged(head, first_scanned):
    # 只凭编号当成重复，而编号只读到年份：台数照旧，出处提醒可能不是同一份，整段只留一个「可能不全」
    make = _scanned_file if first_scanned else _text_file
    files = [make("甲.pdf", _year_only("069", head)), *(_scanned_file(f"{n}.pdf", _year_only(n, head)) for n in ("070", "071"))]
    node = _count(*files)
    assert node["value"] == 1 and node["src"].count(_YEAR_ONLY_NOTE) == 2
    assert node["src"].count("台数可能不全，待核实") == 1
    fields = {"elevator_qty_by_acceptance": node}
    apply_derived_fields(fields, files)
    assert "⚠️ 待核实：1" in render_complaint(fields)


@pytest.mark.parametrize("text_page, scan_page, flagged", [
    ({"code": 1}, {"code": 1}, False),  # 设备代码相同，确实是同一份
    ({"code": 1}, {}, True),  # 扫描件只拍到编号，只能凭编号认
    ({}, {"code": 1}, True),
])
@pytest.mark.parametrize("head", [True, False])
def test_year_only_number_is_not_flagged_when_codes_match(text_page, scan_page, flagged, head):
    def page(ids: dict) -> str:
        return _id_page(**ids) + "\n报告编号：XN-TJ-2023 - 069"

    scan = page(scan_page) if head else page(scan_page).replace("设备品种", "")
    node = _count(_text_file("文字版.pdf", page(text_page)), _scanned_file("扫描件.pdf", scan))
    assert node["value"] == 1 and (_YEAR_ONLY_NOTE in node["src"]) == flagged


def test_duplicate_by_full_number_is_not_flagged():
    # 编号读全了的重复，出处不加提醒（防误报：修复前也通过）
    for head in (True, False):
        node = _count(_text_file("文字版.pdf", _id_page(1)), _scanned_file("扫描件.pdf", _id_page(1, head=head)))
        assert node["value"] == 1 and "待核实" not in node["src"]
