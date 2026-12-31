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
    contract_pages,
    fail,
    graph_values,
    materials,
    report_text,
    supplement,
    word,
)
from tests.test_my_cases import _client
from tests.test_pleading_upload import SCAN, _pdf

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
    assert found.type == "未知" and found.pleading is None and found.is_handover_list


@pytest.mark.parametrize("head", [
    "虚构小区项目移交单", "电梯钥匙交接清单", "电梯交接单", "移 交 清 单", "移\n交\n清\n单", "资料移交清单：", "资料移交清单（一）",
    "电梯移交单 编号：XX-001", "# **虚构小区的移交清单**", "XUGOU\n虚构电梯有限公司\n项目名称：虚构小区\n资料移交清单",
    "安装合同编号：XX9000050\n资料移交清单", "安装合同资料移交清单", "合同、图纸移交清单", "检验报告、合格证移交清单",
    "电梯部件及资料移交清单", "技术资料及钥匙移交清单", "安装合同编号：XX9000050\n电梯部件及资料移交清单",
    "资料移交清单\n根据双方签订的电梯安装合同，现移交以下资料：",
])
@pytest.mark.parametrize("table", [
    "1\n电梯监督检验报告\n2份", "序号\n名称\n电梯安装合同", "|序号|名称|\n|1|电梯监督检验报告|", "移交日期：2099年1月1日\n电梯监督检验报告",
    "1、报价单\n2、安装合同",
])
def test_whole_line_titles_are_recognized(head, table):
    """文字版 PDF 的表格一格一行：标题下面第二三行就可能是「电梯监督检验报告」。"""
    found = identify("001.pdf", f"{head}\n{table}")
    assert found.type == "未知" and found.is_handover_list


@pytest.mark.parametrize("text", [
    # 标题前后有栏目
    "项目名称：虚构小区电梯安装合同项目\n资料移交清单\n1\n安装合同",
    "资料移交清单\n项目名称：虚构小区电梯安装合同项目\n验收日期：２０９９年１月１日\n合同号：XX-1\n序号 名称\n1 检验报告",
    "资料移交清单\n移交单位（盖章）：\n合同名称：电梯安装合同\n1 检验报告",
    # 说明句没有冒号
    "资料移交清单\n根据双方签订的电梯安装合同，现将以下资料移交物业单位\n1\n安装合同",
    # 全角、圈码、识别错字的表头
    "Ｎｏ．１２\n资料移交清单（２）\n１　电梯监督检验报告　２份", "资料移交清单\n①钥匙\n②安装合同",
    "资料移交清单\n予号　名祢　数最\n1 电梯监督检验报告 2份",
])
def test_lists_with_columns_or_misread_characters(text):
    assert identify("001.pdf", text) == Identified("未知", is_handover_list=True)


@pytest.mark.parametrize("text", [
    "{}：\n移交清单\n1", "{}:\n移交清单\n1", "移交清单\n{}：\n1", "{}：虚构小区\n移交清单\n1",
    "移交清单\n项目名称：虚构小区\n{}\n1", "移交清单\n虚构电梯有限公司\n项目名称：虚构小区\n地址：虚构路\n{}：\n1",
    "移交清单\n3号{}\n1", "移交清单\n2099年度{}\n1",
])
@pytest.mark.parametrize(("name", "expected"), [("电梯安装合同", "合同"), ("电梯监督检验报告", "验收报告")])
def test_material_titles_next_to_the_list_title_keep_the_type(text, name, expected):
    """合同、报告的标题带冒号、后面写着项目名、和清单标题隔着栏目，仍是标题，不是栏目。"""
    assert identify("001.pdf", text.format(name)) == Identified(expected)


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
    # 标题前面的行说到别的材料
    ("001.pdf", "电梯监督检验报告 No.1\n移交单\n1", "验收报告"), ("001.pdf", "检验报告 报告编号：1\n移交单\n1", "验收报告"),
    ("001.pdf", "检验报告 第1页 共6页\n移交单\n1", "验收报告"), ("001.pdf", "电梯安装合同正本\n资料移交清单\n1", "合同"),
    # 标题里还有别的材料
    *[("001.pdf", f"虚构小区电梯安装合同{joint}移交清单\n甲方：虚构置业有限公司", "合同") for joint in "及和与暨、"],
    ("001.pdf", "电梯安装协议及移交清单\n1\n安装合同", "合同"), ("001.pdf", "电梯安装合同书的及移交单", "合同"),
    ("001.pdf", "电梯安装\n合同及移交清单\n甲方：虚构置业有限公司", "合同"), ("001.pdf", "电梯安装合同及\n移交清单\n1", "合同"),
    ("001.pdf", "战略合同及移交清单\n1\n电梯", "战略合同"), ("001.pdf", "补充协议及移交清单\n1\n电梯", "补充协议"),
    ("001.pdf", "审批表及移交清单\n1\n安装合同", "审批表"), ("001.pdf", "电梯监督检验报告及移交单\n检验结论：合格", "验收报告"),
    ("001.pdf", "竣工验收报告暨移交清单\n1", "验收报告"), ("001.pdf", "电梯监督检验报告、\n移交单\n1", "验收报告"),
    *[("001.pdf", f"电梯安装合同{rest}移交清单\n1", "合同") for rest in ("及资料", "及附件", "、附件及", "书暨随附")],
    ("001.pdf", "电梯监督检验报告及资料移交清单\n1", "验收报告"), ("001.pdf", "电梯监督检验报告\n及附件移交清单\n1", "验收报告"),
    ("001.pdf", "竣工验收及资料移交单\n1\n检验报告", "验收报告"), ("001.pdf", "验收合格证明暨移交单\n1\n检验报告", "验收报告"),
    ("001.pdf", "电梯安装合同及\n附件移交清单\n1", "合同"),
    # 同一页下方接着报告、合同的正文
    ("001.pdf", f"{REPORT_LIST}\n电梯监督检验报告 第1页 共6页\n检验结论：合格", "验收报告"),
    ("001.pdf", f"{CONTRACT_LIST}\n{CONTRACT}", "合同"),
    # 扫描识别错字
    ("001.pdf", "电梯安装台同及资料移交清单\n本合同约定安装电梯5台", "合同"),
    ("001.pdf", "电梯安装台同：\n移交清单\n本合同约定安装电梯5台", "合同"), ("001.pdf", "资料移交请单\n1\n检验报告", "验收报告"),
    # 没有关键词的材料标题
    ("001.pdf", "虚构公司诉讼流程\n移交清单\n1\n安装合同", "合同"), ("001.pdf", "移交清单\n工程联系单\n1\n安装合同", "签证报价结算资料"),
    # 写成一段话的、没有表头和序号的：里面的检验报告照旧认
    ("001.pdf", "电梯移交单\n项目名称：虚构小区\n3号梯经检验合格（检验报告编号：XN-2099-03），现移交物业单位使用", "验收报告"),
    ("001.pdf", "资料移交清单\n钥匙\n电梯监督检验报告", "验收报告"),
    # 验收移交单可能就是验收材料
    ("001.pdf", "电梯验收移交单\n1\n电梯监督检验报告", "验收报告"), ("001.pdf", "电梯验收及交接单\n电梯监督检验报告", "验收报告"),
    ("001.pdf", "电梯验收合格移交单\n1\n电梯监督检验报告", "验收报告"),
    # 文件名写明是别的材料的，按文件名
    ("虚构安装合同.pdf", REPORT_LIST, "合同"), ("验收资料.pdf", CONTRACT_LIST, "验收报告"), ("虚构补充协议.pdf", REPORT_LIST, "补充协议"),
    ("虚构报价单.pdf", REPORT_LIST, "签证报价结算资料"),
    ("虚构报价单.pdf", "移交清单\n1\n安装合同", "合同"), ("诉讼审批表.pdf", REPORT_LIST, "审批表"),
    ("起诉状及安装合同.pdf", REPORT_LIST, "未知"),
    # 只有文件名写着移交单：照旧看正文开头
    ("虚构移交单.pdf", UNTITLED, "验收报告"), ("虚构移交单.pdf", "", "未知"), ("虚构移交单.pdf", "钥匙 2 份", "未知"),
])
def test_unsure_ones_keep_their_type(filename, text, expected):
    assert identify(filename, text) == Identified(expected)


# ── 各条解析路径 ──────────────────────────────────────────────────────────────
def _word(text: str, table: tuple[str, ...] = (), image: bool = False) -> bytes:
    """table 是接在第一段后面的表格，一项一行，表格里的字不进材料文字；image 是末尾贴一张图片。"""
    document = docx.Document()
    for i, line in enumerate(text.splitlines()):
        document.add_paragraph(line)
        if i == 0 and table:
            grid = document.add_table(rows=len(table), cols=2)
            for row, name in zip(grid.rows, table):
                row.cells[0].text, row.cells[1].text = name, "2 份"
    if image:
        document.add_picture(io.BytesIO(fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), False).tobytes("png")))
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def _upload(name: str, content: bytes, client: TestClient | None = None) -> dict:
    res = (client or TestClient(app)).post("/api/upload", files=[("files", (name, content, "application/pdf"))])
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.parametrize("text", [REPORT_LIST, CONTRACT_LIST])
@pytest.mark.parametrize(("name", "make"), [
    ("001.pdf", _pdf), ("001.docx", _word), ("001.pdf", lambda _t: _pdf("")),
    ("虚构小区项目移交单.pdf", lambda _t: _pdf("")),
], ids=["文字版", "Word", "扫描件", "扫描件有文件名"])
def test_every_upload_path_reports_the_list(monkeypatch, name, make, text):
    """上传接口（扫描件的首页推迟到最后一起识别）与直接解析结果一致；缺验收报告、合同时照样提醒。"""
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", AsyncMock(return_value=text))
    body = _upload(name, make(text))
    assert (body["files"][0]["identified_type"], body["files"][0]["is_handover_list"]) == ("未知", True)
    assert {"验收报告", "合同"} <= set(body["missing_materials"])
    parsed = asyncio.run(parse_file(UploadFile(filename=name, file=io.BytesIO(make(text)))))
    assert (parsed["identified_type"], parsed["is_handover_list"]) == ("未知", True)


STAMP = "虚构项目案件证据材料卷宗 虚构编号第0002册 第2页 共9页"


def _drawn(first: str, behind: str) -> bytes:
    """文字版首页后面接一页：扫描图上盖着页码章，或只有矢量图形（转曲的字）、没有文字也没有图片。"""
    doc = fitz.open(stream=_pdf(first, SCAN if behind == "页码章" else ""))
    if behind == "页码章":
        doc[1].insert_text((40, 60), STAMP, fontname="china-s", fontsize=9)
    else:
        for i in range(100):
            doc[1].draw_line((40, 60 + 6 * i), (500, 61 + 6 * i))
    return doc.tobytes()


@pytest.mark.parametrize("make", [
    lambda t: _pdf(t, REPORT.replace("电梯监督检验报告", "电梯监督检验报告 第1页 共6页")),
    lambda t: _pdf(t, "2/6\n电梯监督检验报告\n检验结论：合格"), lambda t: _drawn(t, "页码章"), lambda t: _drawn(t, "矢量"),
    lambda t: _pdf(t, "4 机房钥匙 2 份\n移交单位（盖章）：虚构电梯有限公司"), lambda t: _pdf(t, ""), lambda t: _pdf(t, SCAN),
    lambda _t: _pdf(SCAN, SCAN), lambda _t: _pdf("", ""),
], ids=["第1页共6页", "页首2/6", "盖页码章的扫描页", "矢量页", "清单接着的一页", "空白页", "扫描页", "扫描两页", "空白两页"])
def test_lists_with_more_pages_keep_the_type(monkeypatch, make):
    """不止一页的不认：后面可能附着真的检验报告、合同，看着空白的页也可能是。拆分出来的一份也一样。"""
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", AsyncMock(return_value=REPORT_LIST))
    parsed = _upload("001.pdf", make(REPORT_LIST))["files"][0]
    assert (parsed["identified_type"], parsed["is_handover_list"]) == ("验收报告", False)
    piece = asyncio.run(file_parser.parse_pdf_piece("虚构案件材料.pdf", make(REPORT_LIST), "未知"))
    assert (piece["identified_type"], piece["is_handover_list"]) == ("验收报告", False)


def test_quote_named_file_with_a_contract_behind_the_list_is_still_read():
    """文件名写着「报价单」、首页是清单、后面是合同：不能归签证报价结算资料，那一类整份不读。"""
    parsed = _upload("虚构报价单.pdf", _pdf("移交清单\n1\n机房钥匙", CONTRACT))["files"][0]
    assert (parsed["identified_type"], parsed["is_handover_list"]) == ("合同", False)


SIGNED = "移交单位（盖章）：      物业单位（盖章）："


@pytest.mark.parametrize(("body", "expected"), [
    (CONTRACT, "合同"), (REPORT, "验收报告"), ("电梯安装协议\n甲方：虚构置业有限公司\n附安装合同一份", "合同"),
    ("电梯监督检验报告 第1页 共6页\n设备品种：曳引驱动乘客电梯", "验收报告"), ("附件一 电梯安装合同正本\n总价叁拾万元", "合同"),
])
@pytest.mark.parametrize("table", [(), ("特种设备使用标识", "钥匙")], ids=["没有表格", "有表格"])
def test_word_list_with_other_materials_keeps_the_type(body, expected, table):
    """Word 看不出分页、表格不在文字里：清单后面接着合同、检验报告的，照旧。"""
    parsed = _upload("001.docx", _word(f"资料移交清单\n{SIGNED}\n{body}", table))["files"][0]
    assert (parsed["identified_type"], parsed["is_handover_list"]) == (expected, False)


@pytest.mark.parametrize(("listed", "expected"), [("电梯监督检验报告", "验收报告"), ("安装合同", "合同"), ("机房门", "未知")])
def test_word_list_with_images_keeps_the_type(listed, expected):
    """清单后面贴的图片可能是扫描的合同、报告，系统不读 Word 里的图片。"""
    parsed = _upload("001.docx", _word(LIST.format(listed), image=True))["files"][0]
    assert (parsed["identified_type"], parsed["is_handover_list"]) == (expected, False)


@pytest.mark.parametrize("text", [REPORT_LIST, CONTRACT_LIST, f"资料移交清单\n{SIGNED}"])
def test_word_with_only_the_list(text):
    parsed = _upload("001.docx", _word(text, ("电梯监督检验报告", "电梯安装合同")))["files"][0]
    assert (parsed["identified_type"], parsed["is_handover_list"]) == ("未知", True)


@pytest.mark.parametrize(("chosen", "expected"), [("未知", ("未知", True)), ("合同", ("合同", False))])
def test_split_piece_reports_the_list_unless_the_lawyer_chose_a_type(chosen, expected):
    ranges = [{"type": t, "ranges": [{"start": n, "end": n}]} for n, t in ((1, chosen), (2, "合同"))]
    res = TestClient(app).post(
        "/api/upload/split", data={"request": json.dumps({"filename": "虚构案件材料.pdf", "pieces": ranges})},
        files={"file": ("虚构案件材料.pdf", _pdf(REPORT_LIST, CONTRACT), "application/pdf")},
    )
    assert res.status_code == 200, res.text
    piece = res.json()["files"][0]
    assert (piece["identified_type"], piece["is_handover_list"]) == expected


def test_merged_pdf_suggestions_do_not_change():
    """分段建议仍按原来的标题规则，不为移交清单另起一段。"""
    segments = suggest_segments([REPORT, REPORT_LIST, CONTRACT], [], lambda _: "未知")
    assert [(s.start, s.end, s.type) for s in segments] == [(1, 2, "验收报告"), (3, 3, "合同")]


# ── 从上传到分析 ──────────────────────────────────────────────────────────────
@pytest.fixture
def world(monkeypatch, model, accounts) -> World:
    return World(monkeypatch, model)


def _handover(
    monkeypatch, world: World, text: str, scanned: bool, behind: tuple[str, ...] = (), content: bytes | None = None
) -> dict:
    """
    经上传接口认过类型的清单，照前端原样带回分析接口；扫描件的暂存换成假 OCR 认得的，behind 是它后面各页写的字。
    content 是另外造好的 PDF，不给就按 text 和扫描页造。
    """
    name = "虚构移交单.pdf"
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", AsyncMock(return_value=text))
    f = _upload(name, content or _pdf("" if scanned else text, *[SCAN] * len(behind)), _client())["files"][0]
    if f["is_scanned"]:
        assert not scanned or (f["text"] == "" and f["pages"] == [])  # 首页识别出的文字不留，分析时只能靠标记
        world.texts[name] = dict(enumerate((text, *behind), 1))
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


def test_reports_scanned_behind_the_list_are_counted(monkeypatch, world):
    """扫描的「清单 + 2 份报告」，另有 2 份报告、合同 2 台：数出 4 台，与合同不符，停下来问律师。"""
    bound = _handover(monkeypatch, world, REPORT_LIST, scanned=True, behind=(report_text(3), report_text(4)))
    case = analyze([approval(), world.contract(qty=2), world.report(1), world.report(2), bound])
    assert case["status"] == "pending" and case["extracted_fields"]["elevator_qty_by_acceptance"]["value"] == 4


def test_contract_scanned_behind_the_list_is_the_case_contract(monkeypatch, world):
    """扫描的「清单 + 安装合同」，另有一份设备合同：条款不能取自设备合同。"""
    bound = _handover(monkeypatch, world, CONTRACT_LIST, True, tuple(contract_pages(qty=2, total=4).values()))
    other = world.contract("设备合同.pdf", qty=4, no="XX9000999")
    case = analyze([approval(), other, world.report(1), world.report(2), bound])
    assert "虚构移交单.pdf" in _src(case, "payment_clause_text")
    assert not any("设备合同.pdf" in _src(case, k) for k in FROM_CONTRACT)


def test_vector_contract_behind_the_list_is_the_case_contract(monkeypatch, world):
    """清单后面接一页转曲的合同，没有文字也没有图片：看着像空白页，条款仍不能取自另一份设备合同。"""
    body = "\n".join(contract_pages(qty=2, total=4).values())
    bound = _handover(monkeypatch, world, CONTRACT_LIST, False, (body,), _drawn(CONTRACT_LIST, "矢量"))
    other = world.contract("设备合同.pdf", qty=4, no="XX9000999")
    case = analyze([approval(), other, world.report(1), world.report(2), bound])
    assert not any("设备合同.pdf" in _src(case, k) for k in FROM_CONTRACT)


def test_contract_titled_above_the_list_title_is_the_case_contract(monkeypatch, world):
    """一页扫描件，「安装合同：」下一行是「移交清单」，没有「第几条」：仍是本案合同，条款不能取自另一份设备合同。"""
    text = f"电梯安装合同：\n移交清单\n合同编号：{CONTRACT_NO}\n本合同约定安装电梯2台，验收合格后付清总价。\n甲方（盖章） 乙方（盖章）"
    bound = _handover(monkeypatch, world, text, scanned=True)
    other = world.contract("设备合同.pdf", qty=4, no="XX9000999")
    case = analyze([approval(), other, world.report(1), world.report(2), bound])
    assert not any("设备合同.pdf" in _src(case, k) for k in FROM_CONTRACT)
    assert "虚构移交单.pdf" in _src(case, "elevator_qty_by_contract")


@pytest.mark.parametrize("scanned", [False, True], ids=["文字版", "扫描件"])
@pytest.mark.parametrize("text", [
    report_text(3).replace("电梯监督检验报告", "电梯监督检验报告及资料移交清单", 1), f"{REPORT_LIST}\n{report_text(3)}",
], ids=["合写标题", "报告接在清单下面"])
def test_report_on_the_same_page_is_counted(monkeypatch, world, text, scanned):
    """一页里既有清单又有检验报告，另有 2 份报告、合同 2 台：数出 3 台并停下。"""
    bound = _handover(monkeypatch, world, text, scanned)
    case = analyze([approval(), world.contract(qty=2), world.report(1), world.report(2), bound])
    assert case["status"] == "pending" and case["extracted_fields"]["elevator_qty_by_acceptance"]["value"] == 3


def test_word_materials_behind_the_list_are_used(world):
    """
    Word 的清单后面接着检验报告：另有 2 份报告、合同 2 台，数出 3 台并停下；接着安装合同的，条款不取自设备合同。标题写成
    「第1页 共6页」「合同正本」的也一样。
    """

    def bound(body: str) -> dict:
        f = _upload("虚构移交单.docx", _word(f"资料移交清单\n{SIGNED}\n{body}"), _client())["files"][0]
        return {k: v for k, v in f.items() if k in FileInput.model_fields}

    reports = [world.report(1), world.report(2)]
    case = analyze([approval(), world.contract(qty=2), *reports, bound(report_text(3).replace("检验报告", "检验报告 第1页 共6页", 1))])
    assert case["status"] == "pending" and case["extracted_fields"]["elevator_qty_by_acceptance"]["value"] == 3
    other = world.contract("设备合同.pdf", qty=4, no="XX9000999")
    contract = "\n".join(contract_pages(qty=2, total=4).values()).replace("电梯安装合同", "电梯安装合同正本", 1)
    case = analyze([approval(), other, *reports, bound(contract)])
    assert not any("设备合同.pdf" in _src(case, k) for k in FROM_CONTRACT)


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
        assert [f["filename"] for f in graph_values(run_id)["files"] if f.get("is_handover_list")] == ["虚构移交单.pdf"]


def _listed(run_id: str) -> list[tuple[str, str, bool]]:
    return [(m["filename"], m["identified_type"], m["is_handover_list"]) for m in materials(run_id)["materials"]]


def test_supplement_page_is_told_which_materials_are_lists(monkeypatch, world):
    """补充材料页据此写提示（#629）：案件原有的、上次没成功的那次加的都带标记；状态里没有标记的（旧案件）是 False。"""
    handover = _handover(monkeypatch, world, REPORT_LIST, scanned=True)
    run_id = analyze([approval(), handover, word("002.docx")])["run_id"]
    before_mark = [f["filename"] for f in graph_values(run_id)["files"] if "is_handover_list" not in f]
    assert before_mark == ["审批表.docx", "002.docx"]
    original = [("审批表.docx", "审批表", False), ("虚构移交单.pdf", "未知", True), ("002.docx", "未知", False)]
    assert _listed(run_id) == original
    fail(world, run_id, [word("虚构另一份清单.docx") | {"is_handover_list": True}, word("003.docx")])
    assert _listed(run_id) == [*original, ("虚构另一份清单.docx", "未知", True), ("003.docx", "未知", False)]


def test_supplement_page_keeps_the_mark_when_the_lawyer_changed_the_type(world):
    """律师改了类型的，标记和系统识别的类型都照原样返回：页面写「已改」，改回来又是移交清单。"""
    chosen = word("虚构移交单.docx", "补充协议") | {"detected_type": "未知", "is_handover_list": True}
    run_id = analyze([approval(), chosen])["run_id"]
    assert _listed(run_id)[1] == ("虚构移交单.docx", "补充协议", True)
    assert materials(run_id)["materials"][1]["detected_type"] == "未知"


def _marked(*files: dict) -> bool:
    contract = {"filename": "安装合同.pdf", "identified_type": "合同", "is_scanned": True}
    fields = {"contract_party_a": {"value": "虚构置业有限公司", "src": "《安装合同.pdf》第1页"}}
    return mark_unknown_materials(fields, [contract, *files])


def test_other_unknown_materials_and_old_cases_are_still_hinted():
    listed = {"filename": "虚构移交单.pdf", "identified_type": "未知", "is_handover_list": True}
    assert not _marked(listed)
    assert _marked(listed, {"filename": "002.pdf", "identified_type": "未知"})
    assert _marked({"filename": "虚构移交单.pdf", "identified_type": "未知"})  # 旧案件没有这个标记


def test_type_chosen_by_the_lawyer_wins():
    listed = {"filename": "虚构移交单.pdf", "identified_type": "合同", "is_handover_list": True}
    contract = {"filename": "安装合同.pdf", "identified_type": "合同"}
    assert pick_case_contract([contract, listed]).case is None  # 当成合同一起认


def test_request_digest_is_unchanged_for_other_materials():
    """不是清单的材料进会话状态时不带这个标记：升级前发起、升级后重试的同一批材料仍算同一次请求。"""
    old = FileInput(filename="001.pdf", text="").as_state()
    assert "is_handover_list" not in old and old == FileInput(filename="001.pdf", text="", is_handover_list=False).as_state()
    assert FileInput(filename="001.pdf", text="", is_handover_list=True).as_state()["is_handover_list"] is True
