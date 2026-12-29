# 导出 eval 案卷时带上定稿（#454）：线上流程（上传 → 分析 → 断点 → 生成）→ 提交定稿 → 导出，检查导出目录与 eval 报告。
# 与线上案件快照端到端测试（test_snapshot_export）、定稿端到端测试（test_final_draft）同一做法。全部虚构数据。
import asyncio
import io
import json
import re
import resource
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import docx
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from app import config
from app.services import case_snapshot, final_draft, llm_client, ocr_engine
from app.services.complaint_renderer import render_complaint
from scripts import export_snapshots
from scripts.case_eval.complaint_diff import strip_marks
from scripts.case_eval.draft_hints import maybe_filled
from scripts.case_eval.report import write_report
from scripts.case_eval.runner import run_case
from scripts.case_eval.snapshot_export import (
    add_final_draft,
    completed_runs,
    export_case,
)
from tests.test_complaint_docx import _fields
from tests.test_final_draft import (  # noqa: F401 — drafts_on、online 是夹具
    _analyzed,
    _case,
    _client,
    _generate,
    _saved,
    _submit,
    _url,
    drafts_on,
    online,
)

pytestmark = pytest.mark.usefixtures("accounts")
SKILL_SCRIPTS = Path(__file__).resolve().parents[2] / ".claude" / "skills" / "case-review" / "scripts"
CLAUSE = "设备款100,000元于2024年5月6日前付清；安装款80,000元于7月8日前付清"
DRAFT_FILES = {"final_draft.docx", "final_draft.txt", "final_draft_system.txt", "final_draft_diff.md"}


@pytest.fixture
def no_model(monkeypatch):
    """上线流程走完之后调用：导出、回放一旦调用模型或 OCR 就失败。"""

    def forbid() -> None:
        monkeypatch.setattr(llm_client, "_get_client", lambda: pytest.fail("不该调用模型"))
        monkeypatch.setattr(ocr_engine, "_post_with_fallback", lambda payload: pytest.fail("不该调用 OCR"))

    return forbid


def _export(tmp_path: Path, run_id: str, to: str = "exported") -> Path:
    return tmp_path / to / export_case(config.SNAPSHOT_DIR, run_id, str(tmp_path / to))["case"]


def _add(tmp_path: Path, run_id: str, to: str = "exported") -> dict:
    return add_final_draft(config.SNAPSHOT_DIR, run_id, str(tmp_path / to))


def _meta(case_dir: Path) -> dict:
    return json.loads((case_dir / "snapshot.json").read_text(encoding="utf-8"))["final_draft"]


def _mark(case_dir: Path, status: str) -> None:
    """维护者手工改 snapshot.json 里的核对状态。"""
    path = case_dir / "snapshot.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta["final_draft"]["status"] = status
    path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _read(case_dir: Path, name: str) -> str:
    return (case_dir / name).read_text(encoding="utf-8")


def _differences(case_dir: Path) -> list[str]:
    """差异文件里逐句差异的各行。"""
    return re.findall(r"^\| \d+ \| .*$", _read(case_dir, "final_draft_diff.md"), re.MULTILINE)


def _edit(word: bytes, *changes: tuple[str, str]) -> bytes:
    """律师在下载的 Word 里把文字换掉（每处都换），版式不动。"""
    document = docx.Document(io.BytesIO(word))
    for old, new in changes:
        hit = False
        for paragraph in document.paragraphs:
            if old in paragraph.text:
                hit = True
                text = paragraph.text.replace(old, new)
                for run in paragraph.runs[1:]:
                    run.text = ""
                paragraph.runs[0].text = text
        assert hit, old
    return _saved(document)


def _edit_lines(word: bytes, change) -> bytes:
    """律师整行地改：change 收到各段文字的列表，原地增删、调换。"""
    document = docx.Document(io.BytesIO(word))
    lines = [p.text for p in document.paragraphs]
    change(lines)
    rewritten = docx.Document()
    for line in lines:
        rewritten.add_paragraph(line)
    return _saved(rewritten)


def _exported_draft(tmp_path: Path, *changes: tuple[str, str], **fields: str) -> Path:
    c = _client()
    run_id, word = _case(c, **fields)
    assert _submit(c, run_id, _edit(word, *changes)).status_code == 200
    return _export(tmp_path, run_id)


# ── 差异与字段提示 ─────────────────────────────────────────────────────────────


def test_amount_changed_in_word_is_pointed_out_and_the_answers_stay(tmp_path, no_model):
    c = _client()
    run_id, word = _case(c)
    before = _export(tmp_path, run_id, "before")
    assert _meta(before)["status"] == "没有定稿" and not DRAFT_FILES & {p.name for p in before.iterdir()}

    draft = _edit(word, ("300", "310"))
    _submit(c, run_id, draft)
    no_model()
    case_dir = _export(tmp_path, run_id)

    assert (case_dir / "final_draft.docx").read_bytes() == draft
    assert "¥310元" in _read(case_dir, "final_draft.txt") and "310" not in _read(case_dir, "final_draft_system.txt")
    rows = _differences(case_dir)
    assert rows and all("310" in row and "300" in row for row in rows)
    meta = _meta(case_dir)
    assert meta["status"] == "待核对" and meta["maybe_filled"] == [] and meta["warnings"] == []
    assert set(meta["maybe_edited"]) == {"claim_amount", "unpaid_amount"}
    assert re.search(r"`claim_amount`.*可能在 Word 里改过", _read(case_dir, "final_draft_diff.md"))
    assert (case_dir / "expected.json").read_bytes() == (before / "expected.json").read_bytes()


def test_filled_placeholders_are_pointed_out(tmp_path):
    case_dir = _exported_draft(
        tmp_path,
        ("法定代表人：【待补充】", "法定代表人：虚构人甲"),
        ("联系人：【待补充】", "联系人：虚构人乙 13800000000"),
    )
    meta = _meta(case_dir)
    assert meta["maybe_filled"] == ["defendant_legal_rep", "contacts"] and meta["maybe_edited"] == []
    assert re.search(r"`contacts`.*可能已补填", _read(case_dir, "final_draft_diff.md"))
    assert "【待补充】" in _read(case_dir, "final_draft.txt")  # 别的还空着，不提示


def _swap(lines: list[str], a: str, b: str) -> None:
    i, j = lines.index(a), lines.index(b)
    lines[i], lines[j] = lines[j], lines[i]


@pytest.mark.parametrize(
    ("change", "filled"),
    [
        pytest.param(lambda x: x.remove("联系人：【待补充】"), ["contacts"], id="删掉空行"),
        pytest.param(
            lambda x: (x.remove("法定代表人：【待补充】"), x.__setitem__(x.index("联系人：【待补充】"), "联系人：虚构人乙")),
            ["defendant_legal_rep", "contacts"],
            id="删一行、补一行",
        ),
        # 下面几种，空着的还是空着，或分不清是哪一处：不提示，不能指到别的字段
        pytest.param(
            lambda x: x.__setitem__(x.index("联系人：【待补充】"), "联系电话：【待补充】"), [], id="改行首标签"
        ),
        pytest.param(lambda x: _swap(x, "法定代表人：【待补充】", "联系人：【待补充】"), [], id="调换两行"),
        pytest.param(lambda x: x.remove("住址：【待补充】"), [], id="两方写法相同只少一处"),
    ],
)
def test_empty_lines_are_never_blamed_on_another_field(tmp_path, change, filled):
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, _edit_lines(word, change))
    case_dir = _export(tmp_path, run_id)
    assert _meta(case_dir)["maybe_filled"] == filled and _meta(case_dir)["maybe_edited"] == []


@pytest.mark.parametrize(
    ("changes", "fields"),
    [
        pytest.param([("经原告多次催付未果", "经原告多次书面催告仍未支付")], {}, id="措辞"),
        pytest.param([("256266.8", "256,266.80")], {"claim_amount": "256266.80"}, id="千分位"),
        pytest.param([("¥256266.8元", "¥256,266.80")], {"claim_amount": "256266.80"}, id="补小数、没写元"),
        pytest.param([("¥256266.8元", "25.62668万元")], {"claim_amount": "256266.80"}, id="万元"),
        pytest.param(
            [("2024年3月5日", "2024-03-05")], {"contract_sign_date": "2024年3月5日"}, id="日期",
        ),
        pytest.param([("100,000元", "100000.00元")], {"payment_cite_text": CLAUSE}, id="条款里的金额补小数"),
        pytest.param([("100,000元", "10万元")], {"payment_cite_text": CLAUSE}, id="条款里的金额写成万元"),
        pytest.param([("100,000元", "10 万元")], {"payment_cite_text": CLAUSE}, id="数字与万元之间有空格"),
        pytest.param([("100,000元", "100,000元整")], {"payment_cite_text": CLAUSE}, id="元整"),
        pytest.param([("100,000元", "100,000.00 元")], {"payment_cite_text": CLAUSE}, id="数字与元之间有空格"),
        pytest.param([("2024年5月6日", "2024年05月06日"), ("7月8日", "07月08日")], {"payment_cite_text": CLAUSE},
                     id="条款里的日期补零"),
    ],
)
def test_wording_and_number_format_get_no_hint(tmp_path, changes, fields):
    case_dir = _exported_draft(tmp_path, *changes, **fields)
    meta = _meta(case_dir)
    assert _differences(case_dir)
    assert meta["maybe_edited"] == [] and meta["maybe_filled"] == []


@pytest.mark.parametrize(
    ("field", "value", "changed"),
    [
        ("contract_sign_date", "2024年3月5日", "2024年3月6日"),
        ("contract_no", "XG-2099-1", "XG-2099-2"),
        ("defendant_name", "虚构丁戊置业有限公司", "虚构丁己置业有限公司"),
        ("claim_amount", "300", "1,300"),  # 原来的数字成了新数字的一段
        ("claim_amount", "256266.85", "256266.86"),  # 差一分也是改了
        ("claim_amount", "300", "300.01"),
        ("defendant_credit_code", "910000000000000017", "910000000000000018"),  # 整段是数字的代码、编号只改末位
        ("contract_no", "20990000000000001", "20990000000000002"),
        ("contract_no", "0012", "12"),  # 编号前后的 0 不是写法，只有金额才是
        ("contract_no", "2024.10", "2024.1"),
        ("payment_cite_location", "第2条", "第9条"),  # 「2、判令」不是第 2 条
    ],
)
def test_other_kinds_of_value_changed_in_word(tmp_path, field, value, changed):
    assert field in _meta(_exported_draft(tmp_path, (value, changed), **{field: value}))["maybe_edited"]


def test_qty_in_chinese_numerals_changed_in_word(tmp_path):
    """写进文书的台数不带「台」，认的时候仍要挨着「台」：只找「一」会在「一年期」里命中（#561）。"""
    case_dir = _exported_draft(tmp_path, ("一台电梯", "二台电梯"), elevator_qty="一台")
    assert "⟦一⟧台电梯" in _read(case_dir, "final_draft_system.txt") and "一年期" in _read(case_dir, "final_draft.txt")
    assert "elevator_qty" in _meta(case_dir)["maybe_edited"]


@pytest.mark.parametrize("clause", [CLAUSE, "1. " + CLAUSE.replace("；", "；2. ") + "。"], ids=["原样", "带条目编号"])
def test_amount_changed_inside_a_clause(tmp_path, clause):
    """条款写进文书时会去掉条目编号，金额带不带千分位都要认得。"""
    case_dir = _exported_draft(tmp_path, ("100,000元", "200,000元"), payment_cite_text=clause)
    assert "payment_cite_text" in _meta(case_dir)["maybe_edited"]


def test_labels_added_for_review_are_not_differences(tmp_path):
    """审核阶段的标注只在预览里有，下载的 Word 里没有：原样交回来不该有差异，也没有提示。"""
    c = _client()
    case = _analyzed(c)
    edits = {"contract_no": "XG-2099-0002", "defendant_name": "虚构丁戊置业有限公司"}
    final = dict(case["extracted_fields"])
    final |= {k: {"value": v, "src": "《001.pdf》第1页（扫描件，待核实）"} for k, v in edits.items()}
    final["total_amount"] = {"value": "1000", "src": "律师填写"}  # 与已付、未付对不上：标冲突
    res = c.post("/api/generate", json={"validated_json": final, "run_id": case["run_id"]}).json()
    assert "待核实" in res["complaint_text"] and "【高亮冲突：" in res["complaint_text"]
    from base64 import b64decode

    _submit(c, case["run_id"], b64decode(res["docx_base64"]))
    case_dir = _export(tmp_path, case["run_id"])
    assert _read(case_dir, "final_draft_system.txt") == res["complaint_text"]
    assert _differences(case_dir) == []
    meta = _meta(case_dir)
    assert meta["status"] == "待核对" and meta["maybe_edited"] == [] and meta["maybe_filled"] == []


def test_tracked_changes_are_compared_as_accepted_and_comments_ignored(tmp_path):
    c = _client()
    run_id, word = _case(c)
    document = docx.Document(io.BytesIO(word))
    for paragraph in document.paragraphs:
        for run in paragraph.runs:
            if run.text != "300":
                continue
            who = f'{nsdecls("w")} w:id="1" w:author="虚构律师"'
            run._r.addprevious(parse_xml(f"<w:del {who}><w:r><w:delText>300</w:delText></w:r></w:del>"))
            run._r.addprevious(parse_xml(f"<w:ins {who}><w:r><w:t>310</w:t></w:r></w:ins>"))
            run._r.addprevious(parse_xml(f'<w:r {nsdecls("w")}><w:commentReference w:id="7"/></w:r>'))
            run._r.getparent().remove(run._r)
    buf = io.BytesIO(_saved(document))
    comment = f'<w:comments {nsdecls("w")}><w:comment w:id="7"><w:p><w:r><w:t>虚构批注</w:t></w:r></w:p></w:comment></w:comments>'
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("word/comments.xml", comment)
    _submit(c, run_id, buf.getvalue())

    case_dir = _export(tmp_path, run_id)
    assert "¥310元" in _read(case_dir, "final_draft.txt")
    assert "虚构批注" not in _read(case_dir, "final_draft.txt") + _read(case_dir, "final_draft_diff.md")
    assert set(_meta(case_dir)["maybe_edited"]) == {"claim_amount", "unpaid_amount"}


def test_blank_wording_without_fill_marks_is_still_recognized():
    # 以前存下的系统全文里，措辞类留空没有填空标记（#409 之后才有）：文字没变，补填提示照样给
    final = _fields(interest_term={"value": "", "src": "律师人工确认修改"})
    now = render_complaint(final, mark_fills=True)
    before = now.replace("支付⟦【待补充】⟧（以", "支付【待补充】（以")
    assert before != now
    draft = strip_marks(before).replace("支付【待补充】（以", "支付违约金（以")
    assert maybe_filled(final, before, draft) == maybe_filled(final, now, draft) == ["interest_term"]


# ── 交的是哪一份、对应哪一次生成 ───────────────────────────────────────────────


def test_unmodified_has_the_system_text_and_no_differences(tmp_path):
    c = _client()
    case = _analyzed(c)
    text = _generate(c, case)["complaint_text"]
    c.post(f"{_url(case['run_id'])}/unmodified")
    case_dir = _export(tmp_path, case["run_id"])
    meta = _meta(case_dir)
    assert meta["status"] == "未修改" and meta["maybe_edited"] == meta["maybe_filled"] == []
    assert DRAFT_FILES & {p.name for p in case_dir.iterdir()} == {"final_draft_system.txt"}
    assert _read(case_dir, "final_draft_system.txt") == text


def test_draft_is_compared_with_the_generation_it_belongs_to(tmp_path):
    c = _client()
    case = _analyzed(c)
    first = _generate(c, case, claim_amount="256266.8")
    from base64 import b64decode

    _submit(c, case["run_id"], _edit(b64decode(first["docx_base64"]), ("催付未果", "催告未果")))
    _generate(c, case, claim_amount="777777")  # 交上之后又改了金额，重新生成
    case_dir = _export(tmp_path, case["run_id"])
    assert _read(case_dir, "final_draft_system.txt") == first["complaint_text"]
    assert "777777" not in _read(case_dir, "final_draft_diff.md")
    [warning] = _meta(case_dir)["warnings"]
    assert "重新生成" in warning


@pytest.mark.parametrize(("again", "status"), [("300", "未修改"), ("777777", "待核对")])
def test_unmodified_then_regenerated(tmp_path, again, status):
    """标记「未修改」之后又重新生成：字段没变的仍算未修改；变了的，标准答案对应的那一份律师没有确认过。"""
    c = _client()
    case = _analyzed(c)
    _generate(c, case, claim_amount="300")
    c.post(f"{_url(case['run_id'])}/unmodified")
    _generate(c, case, claim_amount=again)
    assert _meta(_export(tmp_path, case["run_id"]))["status"] == status


def test_case_from_before_the_feature_is_rendered_again(tmp_path, monkeypatch, no_model):
    """功能打开之前生成的没有系统全文：按最终字段、当时的原告信息表和生成那天重新生成，并警告。"""
    table = Path(config.BRANCH_INFO_PATH)
    now = {"value": "日立电梯（中国）有限公司虚构分公司", "src": "《审批表.pdf》"}
    row = {"name": now["value"], "credit_code": "91320100000000001Y", "person_in_charge": "虚构人甲", "address": "虚构路 1 号"}
    table.write_text(json.dumps({"entries": [row]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr("app.services.branch_registry.BRANCH_INFO_PATH", str(table))
    monkeypatch.setattr(config, "FINAL_DRAFT_ENABLED", False)
    c = _client()
    case = _analyzed(c)
    generated = _generate(c, case, plaintiff_name_final=now["value"])
    assert "虚构路 1 号" in generated["complaint_text"]

    monkeypatch.setattr(config, "FINAL_DRAFT_ENABLED", True)
    from base64 import b64decode

    _submit(c, case["run_id"], _edit(b64decode(generated["docx_base64"]), ("300", "310")))
    row["address"] = "虚构路 99 号"  # 之后原告信息表更新了
    table.write_text(json.dumps({"entries": [row]}, ensure_ascii=False), encoding="utf-8")
    no_model()
    case_dir = _export(tmp_path, case["run_id"])
    assert _read(case_dir, "final_draft_system.txt") == generated["complaint_text"]
    meta = _meta(case_dir)
    assert any("重新生成" in w and "模板" in w for w in meta["warnings"])
    assert not any("原告信息表" in w for w in meta["warnings"])
    assert set(meta["maybe_edited"]) == {"claim_amount", "unpaid_amount"}

    for stored in (Path(config.SNAPSHOT_DIR) / "branch").iterdir():
        stored.unlink()  # 当时的表过了保留期：只能用现在那份，差异里会混进表的改动
    case_dir = _export(tmp_path, case["run_id"], "without-table")
    assert "虚构路 99 号" in _read(case_dir, "final_draft_system.txt")
    assert any("原告信息表" in w for w in _meta(case_dir)["warnings"])


# ── 给已导出的案卷补定稿 ───────────────────────────────────────────────────────


def test_adding_a_draft_later_keeps_the_corrected_answers(tmp_path, no_model):
    c = _client()
    run_id, word = _case(c)
    case_dir = _export(tmp_path, run_id)
    answers = case_dir / "expected.json"
    corrected = answers.read_text(encoding="utf-8").replace("600", "601").replace("  ", " ")  # 人工改过取值，也改过排版
    answers.write_text(corrected, encoding="utf-8")
    others = {p: p.read_bytes() for p in case_dir.rglob("*") if p.is_file() and p.name != "snapshot.json"}

    _submit(c, run_id, _edit(word, ("300", "310")))
    no_model()
    assert _add(tmp_path, run_id)["final_draft"]["status"] == "待核对"
    assert {p: p.read_bytes() for p in others} == others
    assert {p.name for p in case_dir.rglob("*") if p.is_file()} - {p.name for p in others} == DRAFT_FILES | {"snapshot.json"}
    full = _export(tmp_path, run_id, "again")  # 与这时才导出的一样
    assert _differences(case_dir) == _differences(full)
    for name in ("final_draft.docx", "final_draft.txt", "final_draft_system.txt"):
        assert (case_dir / name).read_bytes() == (full / name).read_bytes()
    assert _meta(case_dir)["maybe_edited"] == _meta(full)["maybe_edited"] != []
    for path in [case_dir, *case_dir.rglob("*")]:
        assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600), path


def test_adding_again_keeps_the_review_until_a_new_draft_arrives(tmp_path):
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, _edit(word, ("300", "310")))
    case_dir = _export(tmp_path, run_id)
    _mark(case_dir, "已核对")
    diff = case_dir / "final_draft_diff.md"
    diff.write_text(diff.read_text(encoding="utf-8") + "\n人工备注", encoding="utf-8")

    before = {p: p.read_bytes() for p in case_dir.rglob("*") if p.is_file()}
    assert _add(tmp_path, run_id)["changed"] is False
    assert {p: p.read_bytes() for p in before} == before  # 同一份定稿：核对状态、备注都不动

    _submit(c, run_id, _edit(word, ("300", "320")))
    info = _add(tmp_path, run_id)
    assert info["changed"] and any("已核对" in w for w in info["final_draft"]["warnings"])
    assert _meta(case_dir)["status"] == "待核对"
    assert "320" in _read(case_dir, "final_draft.txt") and "310" not in _read(case_dir, "final_draft_diff.md")



@pytest.mark.parametrize(("corrected", "status"), [(False, "未修改"), (True, "待核对")])
def test_marked_unmodified_after_a_draft_was_reviewed(tmp_path, corrected, status):
    """标准答案已按上一份定稿改过的，律师改口说「未修改」也要重新核对。"""
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, _edit(word, ("300", "310")))
    case_dir = _export(tmp_path, run_id)
    if corrected:
        answers = case_dir / "expected.json"
        answers.write_text(answers.read_text(encoding="utf-8").replace('"value": 300', '"value": 310'), encoding="utf-8")
    _mark(case_dir, "已核对")
    c.post(f"{_url(run_id)}/unmodified")
    _add(tmp_path, run_id)
    assert _meta(case_dir)["status"] == status and bool(_meta(case_dir)["warnings"]) is corrected
    assert DRAFT_FILES & {p.name for p in case_dir.iterdir()} == {"final_draft_system.txt"}


def test_regenerated_between_export_and_adding(tmp_path):
    """导出之后律师又改了字段、重新生成，标的「未修改」说的是新的那一份，案卷里还是旧的标准答案。"""
    c = _client()
    case = _analyzed(c)
    _generate(c, case, claim_amount="300")
    case_dir = _export(tmp_path, case["run_id"])
    _generate(c, case, claim_amount="777777")
    c.post(f"{_url(case['run_id'])}/unmodified")
    _add(tmp_path, case["run_id"])
    assert _meta(case_dir)["status"] == "待核对" and _meta(case_dir)["warnings"]


def test_withdrawn_draft_is_removed_from_the_exported_case(tmp_path):
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, word)
    case_dir = _export(tmp_path, run_id)
    answers = (case_dir / "expected.json").read_bytes()
    c.delete(_url(run_id))
    _add(tmp_path, run_id)
    assert _meta(case_dir)["status"] == "没有定稿" and not DRAFT_FILES & {p.name for p in case_dir.iterdir()}
    assert (case_dir / "expected.json").read_bytes() == answers


def _files(case_dir: Path) -> dict[str, bytes]:
    return {p.relative_to(case_dir).as_posix(): p.read_bytes() for p in case_dir.rglob("*") if p.is_file()}


def test_failed_write_keeps_the_provenance(tmp_path):
    """写 snapshot.json 写到一半磁盘满：run_id、代码版本等原内容还在，之后能再补。"""
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, word)
    case_dir = _export(tmp_path, run_id)
    before = (case_dir / "snapshot.json").read_bytes()
    c.delete(_url(run_id))
    limits = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (100, limits[1]))  # 单个文件最多写 100 字节，与磁盘满一样写到一半出错
    try:
        with pytest.raises(OSError):
            _add(tmp_path, run_id)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
    assert (case_dir / "snapshot.json").read_bytes() == before
    _add(tmp_path, run_id)
    assert _meta(case_dir) == {"status": "没有定稿"}


@pytest.mark.parametrize("again", ["换新稿", "撤回"])
def test_interrupted_update_is_unreviewed_and_can_be_redone(tmp_path, again):
    """定稿文件换过、核对状态还没写完就中断：不能还标着「已核对」，再补一次要写全。"""
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, _edit(word, ("300", "310")))
    case_dir, done = _export(tmp_path, run_id), _export(tmp_path, run_id, "done")
    for exported in (case_dir, done):
        _mark(exported, "已核对")
    (case_dir / "final_draft_备注.md").write_text("维护者自己的备注", encoding="utf-8")
    if again == "撤回":
        c.delete(_url(run_id))
    else:
        _submit(c, run_id, _edit(word, ("300", "320")))
    blocked = case_dir / "final_draft_diff.md"  # 最后一个文件换成目录：写它、删它都出错，前面几个已经换过
    blocked.unlink()
    blocked.mkdir()
    with pytest.raises(OSError):
        _add(tmp_path, run_id)
    assert _meta(case_dir)["status"] == "待核对"
    assert not (case_dir / "final_draft.txt").exists() if again == "撤回" else "320" in _read(case_dir, "final_draft.txt")
    blocked.rmdir()

    (case_dir / "final_draft.docx.1.2.tmp").write_bytes(b"half")  # 写定稿文件时被终止留下的
    assert _add(tmp_path, run_id)["changed"]
    _add(tmp_path, run_id, "done")
    left = _files(case_dir)
    assert left.pop("final_draft_备注.md") and left == _files(done)  # 与一次写完的相同，备注没动


def test_only_the_case_directory_is_locked_down(tmp_path):
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, word)
    out = tmp_path / "exported"
    out.mkdir(mode=0o755)
    out.chmod(0o755)
    case_dir = _export(tmp_path, run_id)
    _submit(c, run_id, _edit(word, ("300", "310")))
    for _ in range(2):  # 首次导出就带定稿的，和后来补的
        assert DRAFT_FILES <= {p.name for p in case_dir.iterdir()}
        for path in [case_dir, *case_dir.rglob("*")]:
            assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600), path
        assert out.stat().st_mode & 0o777 == 0o755
        _add(tmp_path, run_id)


def test_missing_answers_are_told_apart_from_broken_ones(tmp_path):
    c = _client()
    run_id, word = _case(c)
    case_dir = _export(tmp_path, run_id)
    _submit(c, run_id, word)
    (case_dir / "expected.json").write_text("{改坏了", encoding="utf-8")
    with pytest.raises(ValueError, match="读不了"):
        _add(tmp_path, run_id)
    (case_dir / "expected.json").unlink()
    with pytest.raises(ValueError, match="先找回来再补定稿"):
        _add(tmp_path, run_id)


def test_only_the_chosen_case_records_are_needed(tmp_path):
    """案卷在维护者电脑上的，从服务器只取要补的案件和原告信息表：不用材料和录制，没取的案件不动。"""
    c = _client()
    run_id, word = _case(c)
    other, _ = _case(c)
    _submit(c, other, word)
    case_dir, untouched = _export(tmp_path, run_id), _export(tmp_path, other)
    _mark(untouched, "已核对")
    answers, rest = (case_dir / "expected.json").read_bytes(), _files(untouched)
    _submit(c, run_id, _edit(word, ("300", "310")))
    c.delete(_url(other))  # 没取的案件，律师在这期间撤回了：等取到它的记录再处理

    taken, stored = tmp_path / "taken", Path(config.SNAPSHOT_DIR)
    shutil.copytree(stored / "cases" / run_id, taken / "cases" / run_id)
    shutil.copytree(stored / "branch", taken / "branch")
    assert completed_runs(str(taken)) == [run_id]
    assert add_final_draft(str(taken), run_id, str(tmp_path / "exported"))["changed"]
    assert _meta(case_dir)["maybe_edited"] and DRAFT_FILES <= {p.name for p in case_dir.iterdir()}
    assert (case_dir / "expected.json").read_bytes() == answers
    with pytest.raises(ValueError, match="没有快照"):
        add_final_draft(str(taken), other, str(tmp_path / "exported"))
    assert _files(untouched) == rest


def test_expired_snapshot_leaves_the_exported_case_alone(tmp_path):
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, word)
    case_dir = _export(tmp_path, run_id)
    before = {p: p.read_bytes() for p in case_dir.rglob("*") if p.is_file()}
    case_snapshot.purge_old(retention_days=-1)
    with pytest.raises(ValueError, match="没有快照"):
        _add(tmp_path, run_id)
    assert {p: p.read_bytes() for p in before} == before


def test_command_line(tmp_path, monkeypatch, capsys):
    c = _client()
    run_id, word = _case(c)
    out_dir = tmp_path / "cli"

    def run(*options: str) -> str:
        monkeypatch.setattr(sys, "argv", ["export_snapshots.py", config.SNAPSHOT_DIR, str(out_dir), *options])
        export_snapshots.main()
        return capsys.readouterr().out

    assert "跳过 1 个" in run("--drafts-only")  # 还没导出过的，不在这个用法里导出
    assert not list(out_dir.iterdir())
    assert "没有定稿" in run()
    _submit(c, run_id, _edit(word, ("300", "310"), ("法定代表人：【待补充】", "法定代表人：虚构人甲")))
    added = run("--drafts-only")
    assert "待核对" in added and "claim_amount" in added and "defendant_legal_rep" in added
    assert "没有变化" in run("--drafts-only")
    [case_dir] = out_dir.iterdir()
    renamed = case_dir.rename(out_dir / "虚构安装案2")  # 放进案卷集时改过目录名，照样认得
    assert "没有变化" in run("--drafts-only") and _meta(renamed)["status"] == "待核对"
    for secret in ("虚构丁戊", "XG-2099", "310", "虚构人甲"):
        assert secret not in added


@pytest.mark.parametrize("options", [(), ("--drafts-only",)], ids=["导出", "只补定稿"])
@pytest.mark.parametrize("error", [PermissionError(13, "denied", "虚构材料.pdf"), ValueError("虚构材料.pdf")])
def test_one_broken_case_does_not_stop_the_others(tmp_path, monkeypatch, capsys, error, options):
    c = _client()
    first, word = _case(c)
    second, _ = _case(c)
    out_dir = tmp_path / "cli"
    argv = ["export_snapshots.py", config.SNAPSHOT_DIR, str(out_dir)]
    monkeypatch.setattr(sys, "argv", argv)
    if options:
        export_snapshots.main()
    for run_id in (first, second):
        _submit(c, run_id, word)
    load = final_draft.load_draft

    def broken(run_id: str):
        if run_id == first:
            raise error
        return load(run_id)

    monkeypatch.setattr(final_draft, "load_draft", broken)
    monkeypatch.setattr(sys, "argv", [*argv, *options])
    capsys.readouterr()
    export_snapshots.main()
    out = capsys.readouterr().out
    assert first in out and type(error).__name__ in out and "虚构材料" not in out and "denied" not in out
    assert "1 个案件，跳过 1 个" in out
    assert _meta(next(out_dir.glob(f"*{second[:8]}")))["status"] == "待核对"
    # 只补定稿时案卷里有人工改过的标准答案，不能叫人删目录
    assert ("请删掉" in out) is not bool(options)


@pytest.mark.parametrize("mark", ["【高亮冲突：", "⟦【高亮冲突："])
def test_unclosed_labels_do_not_stall_the_export(tmp_path, mark):
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, _edit_lines(word, lambda lines: lines.append(mark * 20000)))
    started = time.monotonic()
    _export(tmp_path, run_id)
    assert time.monotonic() - started < 5


# ── 回放与报告 ─────────────────────────────────────────────────────────────────


def _replay(case_dir: Path) -> dict:
    result = asyncio.run(run_case(str(case_dir), mode="replay", strict=True))
    assert result["error"] is None and result["stats"]["misses"] == []
    return result


def test_replay_is_the_same_with_a_draft_and_the_report_lists_unreviewed_cases(tmp_path, monkeypatch, no_model):
    c = _client()
    run_id, word = _case(c)
    case_dir = _export(tmp_path, run_id)
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", False)
    no_model()
    plain = _replay(case_dir)
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    _submit(c, run_id, _edit(word, ("300", "310")))
    _add(tmp_path, run_id)
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", False)
    with_draft = _replay(case_dir)
    assert plain.pop("final_draft") == "没有定稿" and with_draft["final_draft"] == "待核对"
    varying = ("duration_s", "final_draft")
    assert {k: v for k, v in with_draft.items() if k not in varying} == {
        k: v for k, v in plain.items() if k not in varying
    }

    def report(result: dict) -> str:
        meta = {"run": "r", "mode": "replay", "strict": True, "llm_model": "m", "ocr_model": "o", "cases": []}
        return Path(write_report(str(tmp_path / "report"), meta, [result], None)).read_text(encoding="utf-8")

    heading = "## 定稿待核对"
    assert heading not in report(plain)
    text = report(with_draft)
    assert with_draft["title"] in text.split(heading)[1].split("\n## ")[0]
    _mark(case_dir, "已核对")
    assert heading not in report(_replay(case_dir))
    _mark(case_dir, "核对过了")  # 手工写的，认不出就当还没核对
    assert heading in report(_replay(case_dir))
    (case_dir / "snapshot.json").write_text("{改坏了", encoding="utf-8")
    assert heading in report(_replay(case_dir))


# ── 与 case-review skill 共用 ──────────────────────────────────────────────────


def test_skill_script_gives_the_same_differences_on_exported_files(tmp_path):
    case_dir = _exported_draft(tmp_path, ("300", "310"))
    out = tmp_path / "diff.md"
    args = [str(case_dir / "final_draft.txt"), str(case_dir / "final_draft_system.txt"), str(out)]
    subprocess.run([sys.executable, "-I", str(SKILL_SCRIPTS / "compare.py"), *args], check=True, cwd=tmp_path)
    rows = re.findall(r"^\| \d+ \| .*$", out.read_text(encoding="utf-8"), re.MULTILINE)
    assert rows == _differences(case_dir)
