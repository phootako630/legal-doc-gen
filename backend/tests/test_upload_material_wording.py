# 界面与出处文字的「原件」（#248）：GLOSSARY.md 定下律师上传的文件叫「上传材料」，「原件」只指与复印件相对的
# 证据原件。指上传文件的提示改说「上传材料 / 合同材料」；确实要律师看纸质原件的（签章页日期戳淡、被印章遮挡）
# 保留「原件」。出处文字改了措辞，审核页与 snapshot_quality 按出处文字还原的状态必须不变。
from app.agent import nodes as nodes_mod
from app.routers import source_page
from app.routers.files import unread_pages_warning
from app.services import derived_fields
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import OCR_BUDGET_HINT
from app.services.file_names import renamed_notes
from app.services.validators import check_sign_date_ocr, check_strategic_dispute
from scripts.case_eval.snapshot_quality import review_status

_UNREAD = {"value": None, "src": f"{OCR_BUDGET_HINT}，合同可能未读完，未读到此条款，请查看合同材料"}


def _upload_wording_messages() -> dict[str, str]:
    """指上传文件、改用「上传材料」说法的各处提示（名称 → 实际文字）。"""
    unread_fields = {
        "breach_interest_rate_text": dict(_UNREAD),
        "payment_clause_text": dict(_UNREAD),
        "payment_clause_summary": dict(_UNREAD),
    }
    derived = derived_fields.apply_derived_fields({
        "project_site": {"value": "上海市杨浦区虚构路1号", "src": "《合同.pdf》"},
        "dispute_clause_text": {"value": None, "src": ""},
    })
    qty = nodes_mod._qty_without_acceptance_pending(
        {"elevator_qty_by_approval": {"value": "6", "src": "《虚构审批表.pdf》第1页"}}, []
    )
    return {
        "违约条款未读到": derived_fields.interest_term_field(unread_fields)["src"],
        "付款条款未读到": derived_fields._payment_unread_by_budget(unread_fields)["src"],
        "争议条款未读到": derived["court_district"]["src"],
        "附录未读到": derived_fields._appendix_unresolved_note(""),
        "起诉状页数上限提醒": render_complaint(unread_fields),
        "没有验收报告台数": str(qty),
        "上传页扫描文字层提醒": unread_pages_warning("虚构合同.pdf", [2, 3]),
        "上传页同名改称": renamed_notes([("安装合同.pdf", "安装合同(2).pdf")])[0],
        "查看材料页：会话过期": source_page.NOT_FOUND,
        "查看材料页：文字版": source_page.TEXT_ONLY,
        "查看材料页：同名": source_page.AMBIGUOUS,
        "战略合同未读到（出处）": derived_fields.STRATEGIC_UNRESOLVED_NOTE,
        "战略合同未读到（校验面板）": check_strategic_dispute("", True).message,
    }


def test_upload_file_hints_say_material_not_original():
    for name, text in _upload_wording_messages().items():
        assert "原件" not in text, name
        assert "原文件" not in text, name  # GLOSSARY.md「上传材料」_Avoid_
    msgs = _upload_wording_messages()
    assert "请查看合同材料" in msgs["违约条款未读到"]
    assert "请查看合同材料" in msgs["付款条款未读到"]
    assert "请律师查看合同材料确定管辖法院" in msgs["争议条款未读到"]
    assert "请律师查看合同材料确定" in msgs["附录未读到"]
    assert f"（{OCR_BUDGET_HINT}，可能未读到，请查看上传材料）" in msgs["起诉状页数上限提醒"]
    assert "材料中没有验收报告，验收合格的台数无从印证" in msgs["没有验收报告台数"]
    assert "出处和查看材料按新名称区分" in msgs["上传页同名改称"]
    assert source_page.NOT_FOUND.startswith("材料页不存在")
    # 维护者决定（PR #288）：战略合同可能根本没上传，改说「查看战略合同」
    assert "请上传战略合同，或查看战略合同后确定文书类型与管辖，待核实" in msgs["战略合同未读到（出处）"]
    assert "请上传战略合同，或查看战略合同后确定文书类型" in msgs["战略合同未读到（校验面板）"]


def test_reworded_src_keeps_review_status():
    # 改的只是「原件」→「材料」，审核页按出处文字判的状态（冲突 / 待核实 / 正常）不能跟着变：
    # 新旧措辞都不含冲突、不一致、OCR、扫描、待核实以外的状态词，逐条锁住
    cases = {
        derived_fields._BREACH_UNREAD_SRC: "ocr_uncertain",  # 含「扫描识别页数已达上限」
        _UNREAD["src"]: "ocr_uncertain",
        derived_fields._appendix_unresolved_note(""): "ocr_uncertain",  # 待核实
        derived_fields.STRATEGIC_UNRESOLVED_NOTE: "ocr_uncertain",  # 待核实
        "合同争议解决条款未读到，不能认定未约定，请律师查看合同材料确定管辖法院": "normal",
        "《合同.pdf》第3页（签署栏未复核：合同材料不可用，日期是否被印章遮挡请核对原件），待核实": "ocr_uncertain",
        "《审批表.pdf》第1页；部分扫描报告未识别（《丢失报告.pdf》材料不可用），可能不全，待核实": "ocr_uncertain",
    }
    for src, status in cases.items():
        assert review_status({"value": "x", "src": src}, set(), "k") == status, src


def test_paper_original_hints_keep_original():
    # 日期戳淡、印章遮挡时扫描件可能看不清，要律师看纸质原件：保留「原件」。
    # 争议条款诉讼 / 仲裁没选或认不准时「请办案律师查看原件核对」：确认单（八）第 1 题的写法，选项可能是手写打勾，
    # 维护者决定保留（PR #288）
    from app.services import dispute_choice

    for note in dispute_choice.CHOICE_NOTES.values():
        assert "请办案律师查看原件核对" in note
    check = check_sign_date_ocr("2020年3月3日", "《虚构合同.pdf》第13页（OCR识别，请核实）", "2020-08-03")
    assert "签章页原件" in check.message
    node = nodes_mod._note_unreviewed(
        {"contract_sign_date": {"value": "2021年10月15日", "src": "《合同.pdf》第3页"}}, "合同材料不可用"
    )["contract_sign_date"]
    assert "日期是否被印章遮挡请核对原件" in node["src"]
