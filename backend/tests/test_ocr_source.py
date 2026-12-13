# 出处里的 OCR / 扫描标记只认《文件名》之外的（#205）：文件名含「扫描件」「(OCR)」的文字版材料不标待核实，
# 扫描件（系统补了「（OCR识别，请核实）」或通道是 ocr）照样标。文件名、主体、日期全部虚构。
from app.agent import nodes
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import (
    OCR_BUDGET_HINT,
    _source_risk_note,
    elevator_qty_contract_field,
    elevator_qty_field,
)
from app.services.extraction import mark_ocr_fields
from app.services.ocr_source import has_ocr_mark, is_ocr_src, strip_cited_filenames
from app.services.run_log import field_summary
from app.services.validators import check_sign_date_ocr
from scripts.case_eval.attribution import NOT_OCR, attribute
from scripts.case_eval.scoring import SHOWN_NORMAL, SHOWN_REVIEW, shown_status
from scripts.case_eval.snapshot_quality import review_status

# 文字版材料，文件名里碰巧带「扫描」「OCR」
TEXT_SCAN_NAME = "《某项目电梯安装合同扫描件.pdf》第3页第五条"
TEXT_OCR_NAME = "《某合同(OCR).pdf》第2页"
# 扫描件：系统在书名号外补了标记
SCANNED_OCR_NAME = "《某合同(OCR).pdf》第2页（OCR识别，请核实）"


def test_is_ocr_src_ignores_cited_filenames():
    assert not is_ocr_src(TEXT_SCAN_NAME)
    assert not is_ocr_src(TEXT_OCR_NAME)
    assert not is_ocr_src("《甲.pdf》；《乙扫描件.pdf》第1页")
    assert not is_ocr_src(None) and not is_ocr_src("")
    # 系统 / 模型写在书名号外的标记照样认（不分大小写）
    assert is_ocr_src(SCANNED_OCR_NAME)
    assert is_ocr_src("《某合同.pdf》第2页（ocr识别）")
    assert is_ocr_src("按验收报告台数（扫描验收报告；OCR识别，请核实）")
    assert is_ocr_src("合同为扫描件，OCR识别，请核实")
    # 没闭合的书名号不当文件名
    assert is_ocr_src("《某合同扫描件.pdf 第2页")
    assert strip_cited_filenames("《甲(OCR).pdf》第2页；《乙.pdf》") == "第2页；"


def test_has_ocr_mark_only_counts_ocr_outside_filenames():
    # 「OCR」标记（区分大小写，同改动前）：系统写的「扫描验收报告未识别」「扫描识别页数已达上限」不算（#211 评审）
    assert has_ocr_mark(SCANNED_OCR_NAME)
    assert not has_ocr_mark(TEXT_OCR_NAME)
    assert not has_ocr_mark("《监检报告1.pdf》设备代码计数（扫描验收报告未识别（可能不全），待核实）")
    assert not has_ocr_mark(OCR_BUDGET_HINT)
    assert not has_ocr_mark(None)
    # 区分大小写，同改动前：小写「ocr」不算 OCR 标记（is_ocr_src 不分大小写，照样标待核实）
    assert not has_ocr_mark("第3页（ocr识别）")
    assert is_ocr_src("第3页（ocr识别）")


# ── 起诉状渲染 ───────────────────────────────────────────────────────────────
TEMPLATE = "被告{{defendant_name}}；签订{{contract_sign_date}}；联系人{{contacts}}。"


def _fields(**overrides):
    base = {
        "defendant_name": {"value": "某某置业有限公司", "src": "《虚构审批表.pdf》"},
        "contract_sign_date": {"value": "2023年5月1日", "src": "《虚构审批表.pdf》"},
    }
    base.update(overrides)
    return base


def test_render_text_file_named_scan_or_ocr_not_uncertain():
    out = render_complaint(
        _fields(
            defendant_name={"value": "某某置业有限公司", "src": TEXT_SCAN_NAME},
            contract_sign_date={"value": "2023年5月1日", "src": TEXT_OCR_NAME},
            contacts=[{
                "name": {"value": "张某", "src": TEXT_OCR_NAME},
                "phone": {"value": "13800000000", "src": TEXT_SCAN_NAME},
            }],
        ),
        TEMPLATE,
    )
    assert "待核实" not in out
    assert "被告某某置业有限公司" in out and "2023年5月1日" in out


def test_render_scanned_file_named_ocr_still_uncertain():
    out = render_complaint(
        _fields(
            defendant_name={"value": "某某置业有限公司", "src": SCANNED_OCR_NAME},
            contacts=[{"name": {"value": "张某", "src": SCANNED_OCR_NAME}}],
        ),
        TEMPLATE,
    )
    assert "⚠️ 待核实：某某置业有限公司" in out
    assert out.count("⚠️ 待核实") == 2


# ── 抽取后补 OCR 标记 ─────────────────────────────────────────────────────────
def test_mark_ocr_fields_marks_scanned_file_named_ocr():
    # 扫描件文件名本身带「(OCR)」：以前当成已有标记不补，现在照样补
    data = {
        "a": {"value": "第五条", "src": "《某合同(OCR).pdf》第2页"},
        "b": {"value": "某某公司", "src": "《某项目电梯安装合同扫描件.pdf》第1页"},
        "c": {"value": "x", "src": "《某合同(OCR).pdf》第2页（OCR识别，请核实）"},
    }
    mark_ocr_fields(data, {"某合同(OCR).pdf"})
    assert data["a"]["src"] == "《某合同(OCR).pdf》第2页（OCR识别，请核实）"
    # 不是扫描件的文字版材料不补
    assert data["b"]["src"] == "《某项目电梯安装合同扫描件.pdf》第1页"
    # 已有标记不重复补
    assert data["c"]["src"].count("OCR识别") == 1


def test_mark_ocr_fields_scanned_src_with_only_scan_word_still_marked():
    # 扫描件的出处在文件名外只写了「扫描」：照改动前追加 OCR 标记（只认「OCR」算已标，#211 评审）
    data = {"a": {"value": "第五条", "src": "《某合同.pdf》扫描件第2页"}}
    mark_ocr_fields(data, {"某合同.pdf"})
    assert data["a"]["src"] == "《某合同.pdf》扫描件第2页（OCR识别，请核实）"
    node = nodes._mark_ocr_src({"value": "第九条", "src": "《某合同.pdf》扫描件第8页"}, "某合同.pdf")
    assert node["src"] == "《某合同.pdf》扫描件第8页（OCR识别，请核实）"


def test_mark_ocr_src_for_on_demand_ocr_file_named_ocr():
    node = nodes._mark_ocr_src({"value": "第九条", "src": "《某合同(OCR).pdf》第8页"}, "某合同(OCR).pdf")
    assert is_ocr_src(node["src"])
    assert node["src"].endswith("（OCR识别，请核实）")


# ── 派生字段 ─────────────────────────────────────────────────────────────────
def test_derived_name_risk_note_ignores_filename():
    assert _source_risk_note({"x": {"value": "某某公司", "src": TEXT_SCAN_NAME}}, "x", "被告名称") == ""
    assert "OCR识别" in _source_risk_note({"x": {"value": "某某公司", "src": SCANNED_OCR_NAME}}, "x", "被告名称")


def test_contract_qty_from_ocr_channel_gets_mark_even_if_filename_has_ocr():
    node = elevator_qty_contract_field(
        {"elevator_qty_by_contract": {"value": 3, "src": "《某合同(OCR).pdf》第4页", "channel": "ocr"}}
    )
    assert node["src"].endswith("（OCR识别，请核实）")


def test_acceptance_qty_from_text_report_named_ocr_not_ocr():
    base = {"value": 3, "src": "《某验收报告(OCR).pdf》", "channel": "text"}
    node = elevator_qty_field({"elevator_qty_by_acceptance": base})
    assert node["channel"] == "text" and not is_ocr_src(node["src"])
    node = elevator_qty_field({"elevator_qty_by_acceptance": {**base, "src": "扫描验收报告（OCR识别，请核实）"}})
    assert node["channel"] == "ocr" and is_ocr_src(node["src"])


def test_acceptance_qty_partial_scan_note_keeps_text_channel():
    # 文字版报告数出台数、扫描报告没读到：走「可能不全」分支，不改成 OCR 通道（#211 评审）
    base = {"value": 2, "src": "《监检报告1(OCR).pdf》设备代码计数；扫描验收报告未识别（可能不全），待核实"}
    node = elevator_qty_field({"elevator_qty_by_acceptance": base})
    assert node["channel"] == "text"
    assert node["src"] == f"按验收报告台数（{base['src']}）"


# ── 校验与签章页复核 ─────────────────────────────────────────────────────────
def test_sign_date_ocr_skips_text_contract_named_scan():
    assert not check_sign_date_ocr("2020年3月3日", "《某合同扫描件.pdf》第5页", "2020-08-03").applicable
    assert check_sign_date_ocr("2020年3月3日", "《某合同扫描件.pdf》第5页（OCR识别，请核实）", "2020-08-03").needs_review


def test_signature_target_ignores_filename_with_ocr():
    files = [{"filename": "某合同(OCR).pdf", "identified_type": "合同", "is_scanned": True, "pages": []}]
    sign = {"value": "2023年5月1日", "page": 5, "channel": "text"}
    assert nodes._signature_target({"contract_sign_date": {**sign, "src": "《某合同(OCR).pdf》第5页"}}, files) is None
    target = nodes._signature_target({"contract_sign_date": {**sign, "src": SCANNED_OCR_NAME}}, files)
    assert target is not None and target[1] == 5


def test_strategic_dispute_location_mark_ignores_filename():
    name = "某战略合作协议(OCR).pdf"
    for text_src, marked in ((f"《{name}》第3页", False), (f"《{name}》第3页（OCR识别，请核实）", True)):
        fields = {"dispute_clause_text": {"value": "提交某仲裁委员会仲裁", "src": text_src}}
        nodes._mark_strategic_dispute_location(fields, {"dispute_clause_location": {"value": "第十条"}}, name)
        assert is_ocr_src(fields["dispute_clause_location"]["src"]) is marked


# ── 运行日志与 eval 的待核实统计 ──────────────────────────────────────────────
def test_run_log_ocr_keys_ignore_filename():
    summary = field_summary({
        "a": {"value": "x", "src": TEXT_OCR_NAME},
        "b": {"value": "y", "src": SCANNED_OCR_NAME},
        # 系统写的「扫描件没读到」提示不是 OCR 识别（#211 评审）
        "c": {"value": "2", "src": "《监检报告1.pdf》设备代码计数；扫描验收报告未识别（扫描识别页数已达上限，可能不全），待核实"},
        "d": {"value": None, "src": OCR_BUDGET_HINT},
    })
    assert summary["ocr_keys"] == ["b"]


def test_eval_review_status_ignores_filename():
    text_node = {"value": "某某公司", "src": TEXT_SCAN_NAME}
    scanned_node = {"value": "某某公司", "src": SCANNED_OCR_NAME}
    assert shown_status("defendant_name", text_node) == SHOWN_NORMAL
    assert shown_status("defendant_name", scanned_node) == SHOWN_REVIEW
    assert review_status(text_node, set(), "defendant_name") == "normal"
    assert review_status(scanned_node, set(), "defendant_name") == "ocr_uncertain"


def test_eval_attribution_text_file_named_ocr_is_not_ocr():
    # 另有一份扫描件里碰巧有标准值：文字版字段不该被当成 OCR 字段去扫描件里找
    files = [
        {"filename": "某合同(OCR).pdf", "is_scanned": False, "text": "某某公司"},
        {"filename": "某验收报告.pdf", "is_scanned": True, "text": "另一公司"},
    ]
    node = {"value": "某某公司", "src": TEXT_OCR_NAME}
    assert attribute("defendant_name", "另一公司", node, files) == NOT_OCR
