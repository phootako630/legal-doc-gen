# 移交清单（#621）：标题写明的不按清单里列着的材料名认类型，归「未知」；不算「类型不明的材料」，不提醒核对本案合同。
# 认类型的规则、各条解析路径、从上传到分析（含补充材料）。材料、名称全部虚构，OCR 与 LLM 打桩。
import asyncio
import io
import json
from unittest.mock import AsyncMock

import docx
import fitz
import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient

from app.main import app
from app.routers.analyze import FileInput
from app.services import file_parser, file_store
from app.services.case_contract import pick_case_contract
from app.services.clause_source import mark_unknown_materials
from app.services.file_parser import parse_file
from app.services.material_type import Identified, identify
from app.services.pdf_segments import suggest_segments
from tests.supplement_case import (
    CONTRACT_NO,
    World,
    analyze,
    approval,
    graph_values,
    report_text,
    supplement,
    word,
)
from tests.test_my_cases import _client

# issue 里的虚构清单，{} 处是第 2 行列着的材料
LIST = (
    "虚构小区项目\n虚构电梯部件、资料移交清单\n序号  部件、资料名称      数量  备注\n1     特种设备使用标识    2 份  原件\n"
    "2     {}    2 份  原件\n3     钥匙                2 份\n移交单位（盖章）：      物业单位（盖章）："
)
REPORT_LIST, CONTRACT_LIST = LIST.format("电梯监督检验报告"), LIST.format("安装合同")
UNTITLED = REPORT_LIST.replace("虚构电梯部件、资料移交清单", "虚构电梯部件、资料")
REPORT = "电梯监督检验报告\n报告编号：XN-2099-01\n设备代码：31101234202400001\n检验结论：合格"
CONTRACT = "电梯安装合同\n甲方：虚构置业有限公司\n乙方：虚构电梯有限公司\n第八条 电梯移交：验收合格后双方签署移交单、移交清单"
UNKNOWN_HINT = "另有类型不明的材料"


# ── 认类型 ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", [REPORT_LIST, CONTRACT_LIST, LIST.format("补充协议"), LIST.format("起诉状")])
@pytest.mark.parametrize("filename", ["虚构小区项目移交单.pdf", "资料移交清单.pdf", "001.pdf", ""])
def test_listed_materials_do_not_name_the_file(filename, text):
    found = identify(filename, text)
    assert found.type == "未知" and found.pleading is None and found.handover_list


@pytest.mark.parametrize("head", [
    "虚构小区项目移交单", "电梯钥匙交接清单", "电梯交接单", "移 交 清 单", "移\n交\n清\n单", "资料移交清单：", "资料移交清单（一）",
    "电梯移交单 编号：XX-001", "# **虚构小区的移交清单**", "XUGOU\n虚构电梯有限公司\n项目名称：虚构小区\n资料移交清单",
    "安装合同编号：XX9000050\n资料移交清单", "安装合同资料移交清单",
])
@pytest.mark.parametrize("table", [
    "1\n电梯监督检验报告\n2份", "序号\n名称\n电梯安装合同", "|序号|名称|\n|1|电梯监督检验报告|", "移交日期：2099年1月1日\n电梯监督检验报告",
    "1、报价单\n2、安装合同",
])
def test_whole_line_titles_are_recognized(head, table):
    """文字版 PDF 的表格一格一行：标题下面第二三行就可能是「电梯监督检验报告」。"""
    found = identify("001.pdf", f"{head}\n{table}")
    assert found.type == "未知" and found.handover_list


@pytest.mark.parametrize(("filename", "text", "expected"), [
    # 正文提到移交
    ("001.pdf", CONTRACT, "合同"), ("001.pdf", REPORT + "\n随附资料移交清单", "验收报告"),
    # 开头几行另有材料标题
    ("001.pdf", "电梯安装合同\n资料移交清单\n1\n安装合同", "合同"), ("001.pdf", "电梯监督检验报告\n移交单\n1", "验收报告"),
    ("001.pdf", "资料移交清单\n虚构电梯有限公司\n电梯安装合同\n甲方：虚构置业有限公司", "合同"),
    ("001.pdf", "虚构小区的安装协议\n资料移交清单\n1\n安装合同", "合同"),
    # 附件标题、目录行、正文句子
    ("001.pdf", "附件三 移交清单\n1\n安装合同", "合同"), ("001.pdf", "附件三\n移交清单\n1\n电梯监督检验报告", "验收报告"),
    ("001.pdf", "目录\n移交清单\n安装合同", "合同"), ("001.pdf", "移交清单......12\n安装合同......1", "合同"),
    ("001.pdf", "双方应当在验收后签署移交单\n安装合同", "合同"), ("001.pdf", "附：移交清单\n安装合同", "合同"),
    # 验收移交单可能就是验收材料
    ("001.pdf", "电梯验收移交单\n1\n电梯监督检验报告", "验收报告"), ("001.pdf", "电梯验收及交接单\n电梯监督检验报告", "验收报告"),
    ("001.pdf", "电梯验收合格移交单\n1\n电梯监督检验报告", "验收报告"),
    # 文件名写明是别的材料的，按文件名
    ("虚构安装合同.pdf", REPORT_LIST, "合同"), ("验收资料.pdf", CONTRACT_LIST, "验收报告"), ("虚构补充协议.pdf", REPORT_LIST, "补充协议"),
    ("虚构报价单.pdf", REPORT_LIST, "签证报价结算资料"),
    ("虚构报价单.pdf", "移交清单\n1\n安装合同", "签证报价结算资料"), ("诉讼审批表.pdf", REPORT_LIST, "审批表"),
    # 只有文件名写着移交单：照旧看正文开头
    ("虚构移交单.pdf", UNTITLED, "验收报告"), ("虚构移交单.pdf", "", "未知"), ("虚构移交单.pdf", "钥匙 2 份", "未知"),
])
def test_unsure_ones_keep_their_type(filename, text, expected):
    assert identify(filename, text) == Identified(expected)


# ── 各条解析路径 ──────────────────────────────────────────────────────────────
def _pdf(*pages: str) -> bytes:
    """每个字符串一页，空串是没有文字的页。"""
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        for i, line in enumerate(text.splitlines()):
            page.insert_text((40, 60 + 20 * i), line, fontname="china-s", fontsize=9)
    return doc.tobytes()


def _word(text: str) -> bytes:
    document = docx.Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def _upload(name: str, content: bytes, client: TestClient | None = None) -> dict:
    res = (client or TestClient(app)).post("/api/upload", files=[("files", (name, content, "application/pdf"))])
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.parametrize("text", [REPORT_LIST, CONTRACT_LIST])
@pytest.mark.parametrize(("name", "make"), [
    ("001.pdf", _pdf), ("001.pdf", lambda t: _pdf(t, "")), ("001.docx", _word), ("001.pdf", lambda _t: _pdf("")),
    ("虚构小区项目移交单.pdf", lambda _t: _pdf("")),
], ids=["文字版", "部分扫描", "Word", "扫描件", "扫描件有文件名"])
def test_every_upload_path_reports_the_list(monkeypatch, name, make, text):
    """上传接口（扫描件的首页推迟到最后一起识别）与直接解析结果一致；缺验收报告、合同时照样提醒。"""
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", AsyncMock(return_value=text))
    body = _upload(name, make(text))
    assert (body["files"][0]["identified_type"], body["files"][0]["handover_list"]) == ("未知", True)
    assert {"验收报告", "合同"} <= set(body["missing_materials"])
    parsed = asyncio.run(parse_file(UploadFile(filename=name, file=io.BytesIO(make(text)))))
    assert (parsed["identified_type"], parsed["handover_list"]) == ("未知", True)


@pytest.mark.parametrize(("pages", "expected"), [
    ((REPORT_LIST, REPORT), ("验收报告", False)),
    ((CONTRACT_LIST, CONTRACT, "第九条 争议"), ("合同", False)),
    ((REPORT_LIST, "4     机房钥匙    2 份\n移交单位（盖章）：虚构电梯有限公司"), ("未知", True)),
    ((REPORT_LIST, "2/2\n电梯监督检验报告\n2 份"), ("未知", True)),
    # 标题不是首页的，后面的页不顶替
    (("虚构电梯有限公司", REPORT_LIST), ("验收报告", False)),
], ids=["附着检验报告", "附着合同", "清单接着的一页", "印着页码的第2页", "不在首页"])
def test_materials_bound_behind_the_list_keep_the_type(pages, expected):
    """清单后面的页另有材料标题：整份归「未知」会丢掉附着的检验报告、合同，照旧。"""
    parsed = _upload("001.pdf", _pdf(*pages))["files"][0]
    assert (parsed["identified_type"], parsed["handover_list"]) == expected


@pytest.mark.parametrize(("chosen", "expected"), [("未知", ("未知", True)), ("合同", ("合同", False))])
def test_split_piece_reports_the_list_unless_the_lawyer_chose_a_type(chosen, expected):
    ranges = [{"type": t, "ranges": [{"start": n, "end": n}]} for n, t in ((1, chosen), (2, "合同"))]
    res = TestClient(app).post(
        "/api/upload/split", data={"request": json.dumps({"filename": "虚构案件材料.pdf", "pieces": ranges})},
        files={"file": ("虚构案件材料.pdf", _pdf(REPORT_LIST, CONTRACT), "application/pdf")},
    )
    assert res.status_code == 200, res.text
    piece = res.json()["files"][0]
    assert (piece["identified_type"], piece["handover_list"]) == expected


def test_merged_pdf_suggestions_do_not_change():
    """分段建议仍按原来的标题规则，不为移交清单另起一段。"""
    segments = suggest_segments([REPORT, REPORT_LIST, CONTRACT], [], lambda _: "未知")
    assert [(s.start, s.end, s.type) for s in segments] == [(1, 2, "验收报告"), (3, 3, "合同")]


# ── 从上传到分析 ──────────────────────────────────────────────────────────────
@pytest.fixture
def world(monkeypatch, model, accounts) -> World:
    return World(monkeypatch, model)


def _handover(monkeypatch, world: World, text: str, scanned: bool, name: str = "虚构移交单.pdf") -> dict:
    """经上传接口认过类型的清单，照前端原样带回分析接口；扫描件的暂存换成假 OCR 认得的。"""
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", AsyncMock(return_value=text))
    f = _upload(name, _pdf("" if scanned else text), _client())["files"][0]
    if scanned:
        assert f["text"] == "" and f["pages"] == []  # 首页识别出的文字不留，分析时只能靠标记
        world.texts[name] = {1: text}
        f["file_id"] = file_store.put(f"%PDF-{name}".encode())
    return {k: v for k, v in f.items() if k in FileInput.model_fields}


def _src(case: dict, key: str) -> str:
    return str((case["extracted_fields"].get(key) or {}).get("src") or "")


def _written(case: dict) -> dict:
    """各字段的值与出处；不比其他：清单上也写着合同编号时，命中同一个编号的材料会多一份。"""
    return {k: (n.get("value"), n.get("src")) for k, n in case["extracted_fields"].items() if isinstance(n, dict)}


def _hinted(case: dict) -> set[str]:
    return {k for k in case["extracted_fields"] if UNKNOWN_HINT in _src(case, k)}


FROM_CONTRACT = {"payment_clause_text", "contract_sign_date", "contract_party_b", "elevator_qty_by_contract"}


@pytest.mark.parametrize("scanned", [False, True], ids=["文字版", "扫描件"])
@pytest.mark.parametrize("text", [
    REPORT_LIST, CONTRACT_LIST.replace("\n虚构电梯部件", f"\n合同编号：{CONTRACT_NO}\n虚构电梯部件"),
], ids=["列着检验报告", "列着合同、写着合同编号"])
def test_adding_a_handover_list_changes_nothing(monkeypatch, world, scanned, text):
    """
    两份验收报告 + 扫描合同，再加一份移交清单：台数、取自合同的字段、出处都和没有清单时一样。清单认成验收报告时台数出处多出
    「有报告数不出台数」；认成合同、又写着合同编号时，认不准哪份是本案合同。
    """
    files = [approval(), world.contract(qty=2), world.report(1), world.report(2)]
    alone = analyze(files)
    case = analyze([*files, _handover(monkeypatch, world, text, scanned)])
    assert FROM_CONTRACT <= {k for k in case["extracted_fields"] if "安装合同.pdf" in _src(case, k)}
    assert _hinted(case) == set() and "数不出台数" not in _src(case, "elevator_qty_by_acceptance")
    assert _written(case) == _written(alone)


@pytest.mark.parametrize("scanned", [False, True], ids=["清单文字版", "清单扫描件"])
@pytest.mark.parametrize("second_scanned", [False, True], ids=["报告都是文字版", "报告一份文字版一份扫描"])
def test_list_is_not_counted_with_text_reports(monkeypatch, world, scanned, second_scanned):
    """文字版报告在各份之间比对编号、和扫描报告一起去重（#611、#615）：清单不参加，台数和出处都和没有清单时一样。"""
    text = REPORT_LIST.replace("钥匙  ", "设备代码 31101234202400099 钥匙")
    files = [approval(), world.contract(qty=2), word("1号梯报告.docx", "验收报告", report_text(1))]
    files.append(world.report(2) if second_scanned else word("2号梯报告.docx", "验收报告", report_text(2)))
    alone = analyze(files)
    assert alone["extracted_fields"]["elevator_qty_by_acceptance"]["value"] == 2
    case = analyze([*files, _handover(monkeypatch, world, text, scanned)])
    assert _written(case) == _written(alone) and "可能不全" not in _src(case, "elevator_qty_by_acceptance")


@pytest.mark.parametrize("scanned", [False, True], ids=["文字版", "扫描件"])
def test_untitled_unknown_material_is_still_hinted(monkeypatch, world, scanned):
    """只有文件名写着移交单、标题认不出的，照旧提醒。"""
    unknown = _handover(monkeypatch, world, "虚构电梯部件\n1\n钥匙 2 份，随附其他物品，由物业单位签收保管", scanned)
    assert unknown["identified_type"] == "未知"
    case = analyze([approval(), world.contract(qty=2), world.report(1), world.report(2), unknown])
    assert FROM_CONTRACT <= _hinted(case)


def test_supplemented_list_is_not_hinted(monkeypatch, world):
    """补充材料时才加的清单，和原来就有、再补充一次的，都带着标记。"""
    files = [approval(), world.contract(qty=2), world.report(1), world.report(2)]
    run_id = analyze(files)["run_id"]
    for extra in (_handover(monkeypatch, world, REPORT_LIST, scanned=True), word("虚构说明.docx", "补充协议")):
        case = supplement(run_id, add=[extra])
        assert case["status"] == "review" and _hinted(case) == set()
        assert [f["filename"] for f in graph_values(run_id)["files"] if f.get("handover_list")] == ["虚构移交单.pdf"]


def _marked(*files: dict) -> bool:
    contract = {"filename": "安装合同.pdf", "identified_type": "合同", "is_scanned": True}
    fields = {"contract_party_a": {"value": "虚构置业有限公司", "src": "《安装合同.pdf》第1页"}}
    return mark_unknown_materials(fields, [contract, *files])


def test_other_unknown_materials_and_old_cases_are_still_hinted():
    listed = {"filename": "虚构移交单.pdf", "identified_type": "未知", "handover_list": True}
    assert not _marked(listed)
    assert _marked(listed, {"filename": "002.pdf", "identified_type": "未知"})
    assert _marked({"filename": "虚构移交单.pdf", "identified_type": "未知"})  # 旧案件没有这个标记


def test_type_chosen_by_the_lawyer_wins():
    listed = {"filename": "虚构移交单.pdf", "identified_type": "合同", "handover_list": True}
    contract = {"filename": "安装合同.pdf", "identified_type": "合同"}
    assert pick_case_contract([contract, listed]).case is None  # 当成合同一起认


def test_request_digest_is_unchanged_for_other_materials():
    """不是清单的材料进会话状态时不带这个标记：升级前发起、升级后重试的同一批材料仍算同一次请求。"""
    old = FileInput(filename="001.pdf", text="").as_state()
    assert "handover_list" not in old and old == FileInput(filename="001.pdf", text="", handover_list=False).as_state()
    assert FileInput(filename="001.pdf", text="", handover_list=True).as_state()["handover_list"] is True
