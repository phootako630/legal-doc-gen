# 签证、报价、结算资料（#609）：不认成「合同」，内容不读，不影响认本案合同；律师改了类型的按改后的走。材料全部虚构，OCR 与 LLM 打桩
import asyncio
import io
import json
from itertools import cycle, product
from unittest.mock import AsyncMock

import fitz
import pytest
from docx import Document
from fastapi import UploadFile
from fastapi.testclient import TestClient

from app.agent import nodes
from app.agent.runner import run_analyze, run_resume
from app.main import app
from app.routers.analyze import FileInput
from app.services import file_parser
from app.services.case_contract import case_files, pick_case_contract
from app.services.extraction import is_registry_file
from app.services.file_parser import parse_file
from app.services.material_type import Identified, identify, identify_type
from app.services.page_reads import read_and_unread
from app.services.pdf_segments import suggest_segments, title_type

UNREAD = "签证报价结算资料"
VARIATION = (
    "虚构电梯有限公司\n工程施工联系单 编号：XXXX-011\n| 工程名称 | 虚构小区电梯安装工程 |\n"
    "| 合同金额 | 200000 | 工程部位 | 电梯井道 |\n增加钢梁，签证金额 7777 元"
)
SETTLEMENT = "虚构小区电梯安装工程合同\n结\n算\n书\n施工单位：虚构电梯有限公司\n编制日期：2024年9月1日\n结算金额 8888 元"
QUOTE = (
    "XUGOU ELEVATOR\n虚构电梯有限公司\n# **维护修理 工程业务报价确认书**\n合同编号：XX9000050\n"
    "报价 9999 元，合同签订后五日内一次付清，逾期每日按万分之八支付违约金"
)
# 报价确认书的页首（仿真实版式，文字虚构）：标题前有商标、标语、表单编号、公司名四行
LETTERHEAD_QUOTE = (
    "XUGOU\nRide the Next\nXG-XX00-GC-0000 第1版\n虚构电梯(中国)有限公司虚构分公司\n维护修理工程业务报价确认书\n"
    "致：虚构置业有限公司\n公司的报价如下：\n首先感谢您选用我司产品，报价 9999 元，合同签订后五日内付清\n"
    "项目名称：维护修理\n电梯型号：\nXXX-1000-C000\n报价日期：\n2099/6/24\n合同编号：XX9000050"
)
REPAIR_QUOTE = LETTERHEAD_QUOTE.replace("维护修理工程业务", "一般(重大)修理工程业务").replace("\n合同编号：XX9000050", "")
TEMPORARY = (
    "电梯临时使用协议\n甲方：虚构置业有限公司\n乙方：虚构电梯有限公司\n安装合同项下的电梯尚未移交，甲方申请临时使用电梯，"
    "双方约定如下：\n一、甲方负责临时使用期间的安全管理，费用由甲方承担。"
)
INSTALL = [
    "虚构小区电梯安装合同\n合同编号：\n甲方：虚构置业有限公司\n乙方：虚构电梯有限公司，共1台电梯，签证与结算按实际发生",
    "第二条 付款方式：安装完成后甲方支付合同总价的100%\n第三条 现场签证单经双方签字后并入结算书。",
    "第四条 甲方逾期付款的，每逾期一日按未付款的万分之三支付违约金\n第五条 争议向工程所在地人民法院起诉",
]
APPROVAL = "诉讼审批表\n合同号\nXX9000050\n合同总额 200000 已付 150000 未付 50000\n工程地点：虚构市虚构区虚构路1号"


# ── 认类型 ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(("filename", "text"), [
    ("AH9000001安装签证资料3.pdf", ""), ("虚构公司-AH9000001结算资料.pdf", ""), ("虚构小区 报价单.pdf", ""), ("现场签证单（2）.pdf", ""),
    ("工程施工联系单.pdf", ""), ("报价确认书.docx", "合同编号：XX9000050\n合同总价"),
    ("1.pdf", VARIATION), ("1.pdf", SETTLEMENT), ("1.pdf", QUOTE), ("签订单（7份）.pdf", QUOTE),
    ("1.pdf", QUOTE.replace("维护修理 工程业务报价确认书", "电梯工程业务报价单")),
    ("1.pdf", SETTLEMENT.replace("结\n算\n书", "# 结\n\n# 算\n\n# 书")),
    ("1.pdf", "增加工程现场签证单\n合同金额 200000"), ("1.pdf", "三 方 签 证 工 程 量 确 认 单\n合同编号：1"),
    ("1.pdf", "**认价签证单**（一）\n合同编号：1"),
    ("2.pdf", LETTERHEAD_QUOTE), ("2.pdf", REPAIR_QUOTE),
    # 文件名写成「合同……结算书」、标题写明是结算书
    ("虚构小区安装合同结算书.pdf", SETTLEMENT), ("虚构小区安装合同签证资料.pdf", VARIATION),
    ("1.pdf", "虚构小区电梯供应及安装合同结算书"), ("1.pdf", "虚构小区安装合同签证单及结算书"),
    # 栏目里写着合同的编号、名称、金额，不是合同名
    ("报价单.pdf", "合同编号：1\n合同总价 1"), ("签证资料.pdf", "工程变更说明\n合同名称：虚构小区电梯安装合同\n合同金额 1"),
])
def test_variation_quote_and_settlement_are_not_contracts(filename, text):
    assert identify_type(filename, text) == UNREAD


@pytest.mark.parametrize(("filename", "text", "expected"), [
    # 正文、附件目录里写着签证、报价、结算的合同
    ("1.pdf", "\n".join(INSTALL), "合同"),
    ("1.pdf", "虚构小区电梯安装合同\n目录\n报价单\n结算书", "合同"),
    ("1.pdf", "虚构小区电梯安装合同\n附件一：关于设计变更、工程指令及签证的协议\n附件二：报价单", "合同"),
    ("1.pdf", "附件三\n报价单\n电梯安装合同", "合同"),
    # 标题前的页眉不算行数，合同名、目录、正文仍算
    ("1.pdf", "XUGOU\n虚构电梯有限公司\n电梯安装合同\n目录\n报价单", "合同"),
    ("1.pdf", "XUGOU\n虚构电梯有限公司\n目录\n报价单\n电梯安装合同", "合同"),
    ("1.pdf", "XUGOU\n虚构电梯有限公司\n项目名称：虚构小区\n甲方：虚构置业有限公司\n乙方：虚构电梯有限公司\n报价单\n安装合同", "合同"),
    ("1.pdf", "关于设计变更、工程指令及签证的协议\n本协议是安装合同的附件", "合同"),
    ("1.pdf", "乙方应在竣工后报送结算书\n安装合同", "合同"),
    # 文件名同时写着合同：标题看不出的、文件里还有合同的，都不排除
    ("虚构小区安装合同签证资料.pdf", "", "合同"), ("虚构小区安装合同签证资料.pdf", "虚构小区\n甲方：虚构置业有限公司", "合同"),
    ("虚构小区安装合同结算书.pdf", INSTALL[0], "合同"),
    ("安装合同及报价单.pdf", QUOTE, "合同"), ("安装合同（含报价单）.pdf", QUOTE, "合同"), ("报价单、安装合同.pdf", QUOTE, "合同"),
    ("安装协议及报价单.pdf", "", "未知"),
    # 文件名是签证资料，标题却是合同
    ("签证资料.pdf", INSTALL[0], "合同"),
    ("安装合同暨报价单.pdf", QUOTE, "合同"),
    # 标题写着合同，另带报价单、结算书
    *(("1.pdf", f"虚构小区电梯安装{title}\n合同编号：\n合同总价 1", "合同") for title in (
        "合同及报价单", "合同暨报价单", "合同、报价单", "合同附报价单", "合同及结算书", "合同\n及报价单",
    )),
    *(("报价单.pdf", f"虚构小区电梯安装{title}\n甲方：虚构置业有限公司\n合同总价 1", "合同") for title in (
        "协议", "合同文件", "合同条款", "合同 合同编号：1", "合同及报价单",
    )),
    ("1.pdf", "补充协议及报价单\n原安装合同", "补充协议"), ("1.pdf", "虚构集团战略合同及报价单", "战略合同"),
    # 其他类型照旧
    ("结算方式补充协议.pdf", "", "补充协议"), ("1.pdf", "结算方式补充协议\n原安装合同", "补充协议"),
    ("虚构集团战略合同报价单.pdf", QUOTE, "战略合同"), ("报价审批表.pdf", QUOTE, "审批表"), ("验收及结算资料.pdf", "", "验收报告"),
])
def test_anything_unsure_keeps_its_type(filename, text, expected):
    assert identify_type(filename, text) == expected


def test_title_behind_an_unread_first_page_does_not_exclude_the_file():
    assert identify("1.pdf", QUOTE, first_page="", first_page_unread=True).type == "合同"


def test_pleading_named_with_a_quote_is_not_suggested_for_removal():
    assert identify("起诉状及报价单.pdf") == Identified("未知")


@pytest.mark.parametrize("line", [
    "竣工验收合格后30日内递交结算资料", "经审核的工程结算书", "工程变更以现场签证单", "双方签字的签证单", "附件二 报价单", "报价单..........5",
])
def test_wrapped_contract_sentences_are_not_titles(line):
    assert title_type(line) is None


# ── 合并文件的分段建议 ──────────────────────────────────────────────────────────
def _suggest(*texts: str, images=(), layers=(), outline=()) -> list[tuple[int, str]]:
    return [(s.start, s.type) for s in suggest_segments(texts, outline, identify_type, images, layers)]


def test_merged_file_is_split_at_variations_and_settlements():
    assert _suggest(APPROVAL, *INSTALL, VARIATION, SETTLEMENT, "电梯监督检验报告") == [
        (1, "审批表"), (2, "合同"), (5, UNREAD), (7, "验收报告"),
    ]
    for quote in (QUOTE, LETTERHEAD_QUOTE, REPAIR_QUOTE):
        assert _suggest(APPROVAL, quote, INSTALL[0]) == [(1, "审批表"), (2, UNREAD), (3, "合同")]


def test_pages_with_an_unsure_title_are_not_split_out():
    """「报价单」下面是合同名的、目录里列着结算书的，说不准，不建议拆成不读的一类。"""
    assert _suggest(APPROVAL, "报价单\n" + INSTALL[0], *INSTALL[1:]) == [(1, "审批表"), (2, "合同")]
    assert _suggest(*INSTALL, "目录\n结算书\n现场签证单") == []


def test_quote_page_after_a_contract_stays_with_it():
    """合同自己的报价单附件：提示拆分的话，拆出去就不读了。"""
    assert _suggest(*INSTALL, "报价单\n设备价 150000 安装价 50000") == []
    assert _suggest(*INSTALL, LETTERHEAD_QUOTE) == []
    assert _suggest("", "", "报价单\n设备价 150000 安装价 50000", images={1, 2}) == []
    # 书签也一样；书签是文件名的，说明是另一份材料
    pages = (*INSTALL, "设备价 150000 安装价 50000")
    assert _suggest(*pages, outline=[(1, "电梯安装合同", 1), (1, "报价单", 4)]) == []
    assert _suggest(*pages, outline=[(1, "报价单.pdf", 4)]) == [(1, "合同"), (4, UNREAD)]


def test_scans_after_a_text_variation_are_another_material():
    """审批表后面夹着文字版签证单：后面的扫描页可能是合同，不能跟着不读。扫描的结算书里没有文字的附图不切开。"""
    scans = {"images": {3, 4, 5}}
    assert _suggest(APPROVAL, VARIATION, "", "", "", **scans) == [(1, "审批表"), (2, UNREAD), (3, "未知")]
    assert _suggest(APPROVAL, SETTLEMENT, "", "", "", **scans, layers={2}) == [(1, "审批表"), (2, UNREAD)]
    assert _suggest(*INSTALL, SETTLEMENT, "工程量明细", "", images={6}) == [(1, "合同"), (4, UNREAD)]
    named = [(1, "审批表.pdf", 1), (1, "签证资料.pdf", 2)]
    assert _suggest(APPROVAL, "", "", "", images={2, 3, 4}, outline=named) == [(1, "审批表"), (2, UNREAD)]


# ── 上传 → 分析 ───────────────────────────────────────────────────────────────
def _pdf(pages: list[str], scanned: bool | set[int] | str) -> bytes:
    """
    文字版直接写字；扫描件每页一张图，灰度各不相同，好按内容认出是哪一份。scanned 也可以只写哪几页是扫描图；
    写 "layer" 时每页扫描图上再叠一层扫描仪识别出的隐形文字。
    """
    doc = fitz.open()
    for n, text in enumerate(pages):
        page = doc.new_page()
        image = n + 1 in scanned if isinstance(scanned, set) else bool(scanned)
        if image:
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), False)
            pix.clear_with(60 + (sum(map(ord, text)) + n) % 120)
            page.insert_image(page.rect, pixmap=pix, keep_proportion=False)
        if scanned == "layer" or not image:
            for i, line in enumerate(text.splitlines()):
                page.insert_text((40, 60 + 20 * i), line, fontname="china-s", fontsize=9, render_mode=3 if image else 0)
    return doc.tobytes()


class _Upload:
    """按真实接口解析几份材料，再跑完整的分析；记下识别了哪些页、初次抽取的提示词、定向抽取了哪些文件。"""

    def __init__(self, monkeypatch, *materials: tuple[str, list[str], bool | set[int] | str]):
        self.ocred: list[tuple[str, int]] = []
        self.prompt, self.extracted = "", []
        self.found: dict = {}
        pdfs = {
            name: _docx("\n".join(pages)) if name.endswith(".docx") else _pdf(pages, scanned) for name, pages, scanned in materials
        }
        pages_of = {pdfs[name]: (name, pages) for name, pages, _ in materials}

        async def ocr(pdf: bytes, page: int) -> str:
            name, pages = pages_of[pdf]
            self.ocred.append((name, page))
            return pages[page - 1]

        async def chat(messages, json_mode: bool = False):
            self.prompt = messages[0]["content"]
            return {"total_amount": {"value": 200000, "src": "《审批表.pdf》"}, **self.found}

        async def extract(file: dict) -> dict:
            self.extracted.append(file["filename"])
            text, src = file["text"], f"《{file['filename']}》"
            rate = next((r for r in ("万分之三", "万分之八") if r in text), None)
            clause = next((line for line in text.splitlines() if "付款方式" in line), None)
            return {
                "payment_clause_text": {"value": clause, "src": src},
                "breach_interest_rate_text": {"value": rate, "src": src},
            }

        monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr)
        monkeypatch.setattr(nodes, "ocr_page", ocr)
        monkeypatch.setattr(nodes, "chat", chat)
        monkeypatch.setattr(nodes, "_extract_clauses", extract)
        self.files = [asyncio.run(parse_file(UploadFile(filename=n, file=io.BytesIO(c)))) for n, c in pdfs.items()]
        self.types = {f["filename"]: f["identified_type"] for f in self.files}
        self.title_pages = self.ocred[:]
        self.ocred.clear()

    def analyze(self, found: dict | None = None) -> dict:
        self.found = found or {}
        case = asyncio.run(run_analyze(self.files, False))
        if case.pending and case.pending.kind == "contract":  # 认不准时问律师是哪一份（#635），这里答「不确定」
            case = asyncio.run(run_resume(case.run_id, {"case_contract": {"choice": "unsure"}}))
        return case.extracted_fields


_CASE = (("审批表.pdf", [APPROVAL], False), ("安装合同.pdf", INSTALL, True))


@pytest.mark.parametrize("more", [
    (),
    (("AH9000001安装签证资料3.pdf", [VARIATION], True), ("2.pdf", [SETTLEMENT], True)),
    (("1.pdf", [QUOTE], True),),
    (("1.pdf", [QUOTE], False), ("2.pdf", [SETTLEMENT], False), ("3.pdf", [VARIATION], False)),
], ids=["只有合同", "加签证资料和结算书", "加写着合同编号的报价确认书", "都是文字版"])
def test_the_install_contract_is_the_case_contract(monkeypatch, more):
    """
    合同编号栏空白的安装合同：另有签证、结算、报价资料时照样从它取条款。这些资料除认类型的首页外一页不识别，文字不进提示词。
    """
    run = _Upload(monkeypatch, *_CASE, *more)
    names = [name for name, _, _ in more]
    assert [run.types[name] for name in names] == [UNREAD] * len(names) and run.types["安装合同.pdf"] == "合同"
    # 文件名看不出的扫描件只识别首页
    assert run.title_pages == [(name, 1) for name, _, scanned in more if scanned and "签证" not in name]
    fields = run.analyze()
    assert "安装完成后" in fields["payment_clause_text"]["value"] and "安装合同.pdf" in fields["payment_clause_text"]["src"]
    assert fields["breach_interest_rate_text"]["value"] == "万分之三" and run.extracted == ["安装合同.pdf"]
    assert {name for name, _ in run.ocred} == {"安装合同.pdf"}
    assert not any(word in run.prompt for word in (*names, "7777", "8888", "9999"))


def test_values_found_only_in_unread_materials_are_not_verified(monkeypatch):
    run = _Upload(monkeypatch, *_CASE, ("1.pdf", [QUOTE], False))
    node = run.analyze({"paid_amount": {"value": 9999, "src": "《1.pdf》第1页"}})["paid_amount"]
    assert not node.get("verified") and node.get("source_file") != "1.pdf"


def test_a_type_chosen_by_the_lawyer_wins(monkeypatch):
    """改成合同的照合同读，改成这一类的不读。"""
    run = _Upload(monkeypatch, ("审批表.pdf", [APPROVAL], False), ("1.pdf", [QUOTE], True), ("安装合同.pdf", INSTALL, True))
    for f in run.files:
        f["identified_type"] = {"1.pdf": "合同", "安装合同.pdf": UNREAD}.get(f["filename"], f["identified_type"])
    fields = run.analyze()
    assert run.extracted == ["1.pdf"] and {name for name, _ in run.ocred} == {"1.pdf"}
    assert fields["breach_interest_rate_text"]["value"] == "万分之八"


@pytest.mark.parametrize(("ocr", "expected"), [
    (AsyncMock(return_value=SETTLEMENT), UNREAD),
    (AsyncMock(return_value=INSTALL[0]), "合同"),
    (AsyncMock(side_effect=RuntimeError("OCR 不可用")), "合同"),
], ids=["标题是结算书", "标题是合同", "识别失败"])
def test_scan_named_contract_settlement_goes_by_its_title(monkeypatch, ocr, expected):
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr)
    parsed = _parse("虚构小区安装合同结算书.pdf", _pdf(["图"], True))
    assert parsed["identified_type"] == expected and ocr.await_count == 1


def _parse(filename: str, content: bytes) -> dict:
    return asyncio.run(parse_file(UploadFile(filename=filename, file=io.BytesIO(content))))


def _docx(text: str) -> bytes:
    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    doc.save(buf := io.BytesIO())
    return buf.getvalue()


def test_quote_scan_with_a_text_layer_needs_no_ocr(monkeypatch):
    ocr = AsyncMock()
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr)
    parsed = _parse("2.pdf", _pdf([LETTERHEAD_QUOTE], "layer"))
    assert [p["page"] for p in parsed["scan_layer_pages"]] == [1] and parsed["identified_type"] == UNREAD
    assert not ocr.await_count


# 合同封面：合同名是这一页的最后一行
_COVERS = {
    "公司名": LETTERHEAD_QUOTE.split("维护修理")[0] + "虚构小区电梯安装合同",
    "编号": "工程地点：虚构市虚构区虚构路1号\n合同编号：XX9000050\n虚构小区电梯安装合同",
    "协议": LETTERHEAD_QUOTE.split("维护修理")[0] + "虚构小区电梯安装协议",
}


@pytest.mark.parametrize("scanned", [False, "layer"], ids=["文字版", "扫描文字层"])
@pytest.mark.parametrize("title", ["报价单", "结算书", "现场签证单"])
@pytest.mark.parametrize("cover", _COVERS)
def test_contract_cover_and_the_next_page_are_not_one_title(monkeypatch, cover, title, scanned):
    """合同封面单独一页、第 2 页以「结算书」开头：两页连着看会当成「合同名 + 结算书」。"""
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr := AsyncMock())
    pages = [_COVERS[cover], f"{title}\n工程名称：虚构小区，设备价 150000 安装价 50000", *INSTALL[1:]]
    assert _parse("001.pdf", _pdf(pages, scanned))["identified_type"] == "合同"
    assert not ocr.await_count


@pytest.mark.parametrize("scanned", [False, "layer"], ids=["文字版", "扫描文字层"])
def test_settlement_title_on_the_first_page_with_more_pages(scanned):
    pages = [SETTLEMENT, "工程量明细\n增加钢梁 2 根，结算金额 8888 元"]
    assert _parse("001.pdf", _pdf(pages, scanned))["identified_type"] == UNREAD


@pytest.mark.parametrize("text", ["结算书\n合同编号：1", LETTERHEAD_QUOTE, VARIATION], ids=["结算书", "报价确认书", "联系单"])
def test_word_titles_without_a_contract_name(text):
    assert _parse("001.docx", _docx(text))["identified_type"] == UNREAD


# ── 文件名 × 标题写法 × 形态：标题写明的按标题；说不准的看文件名，文件名只写着这一类的才算 ──────────────
_OWN = ("报价确认书", "结算书", "现场签证单", "工程施工联系单")  # 「报价单」常附在合同里，另算
_CONTRACT_NAMES = ("安装合同", "安装协议", "安装合同文件")
_SAME_LINE = ("{c} {x}", "{c}{x}", "{c}-{x}")
_NEXT_LINE = ("{c}\n{x}", "{c}\n合同编号：XX9000050\n{x}")
_CONTRACT_TITLES = (  # 合同名带编号、版本、「的」，都要认得出
    "安装合同 编号：XX9000050", "安装合同 编号GC-001", "安装合同 合同编号GC-001", "安装合同（合同编号：GC-001）", "安装合同 No.GC-001",
    "安装合同 No：GC-001", "安装合同 2024版", "安装合同 2024年版", "安装协议 编号：1", "安装合同书 编号：1", "供应及安装合同 编号：1",
    "的电梯安装合同", "的电梯安装合同 编号：1",
)
_NOT_CONTRACT_TITLES = (  # 栏目行，不是合同名
    "合同编号：1", "合同编号GC-001", "合同编号", "安装合同编号", "合同号：1", "合同号", "所属合同编号：1", "虚构小区 合同编号：1", "本合同编号：1",
    "合同名称：虚构小区电梯安装合同", "合同金额 1", "合同总价 200000 元",
)


def _by_form(form: str, filename: str, title: str, monkeypatch) -> str:
    text = f"虚构小区电梯{title}\n甲方：虚构置业有限公司\n合同总价 200000 元，工程地点在虚构市虚构区虚构路一号，共一台电梯"
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", AsyncMock(return_value=text))
    if form == "Word":
        return _parse(f"{filename}.docx", _docx(text))["identified_type"]
    return _parse(f"{filename}.pdf", _pdf([text], {"文字版": False, "扫描文字层": "layer", "扫描件": True}[form]))["identified_type"]


@pytest.mark.parametrize("form", ["文字版", "扫描文字层", "扫描件", "Word"])
@pytest.mark.parametrize(("filename", "titles", "names", "expected"), [
    # 文件名看不出，或同时写着合同：标题写明才算；写着「报价单」的说不准，归合同
    ("001", _SAME_LINE, _OWN, UNREAD), ("安装合同{x}", _SAME_LINE, _OWN, UNREAD),
    ("001", (*_SAME_LINE, *_NEXT_LINE), ["报价单"], "合同"), ("安装合同{x}", (*_SAME_LINE, *_NEXT_LINE), ["报价单"], "合同"),
    # 文件名只写着这一类，标题里也有
    ("{x}", (*_SAME_LINE, *_NEXT_LINE), ("报价单", *_OWN), UNREAD),
    # 文件名写着合同的，标题写着什么都按文件名
    ("安装合同", (*_SAME_LINE, *_NEXT_LINE), ("报价单", *_OWN), "合同"), ("安装合同及{x}", _SAME_LINE, ("报价单", *_OWN), "合同"),
], ids=["看不出", "两者都写", "看不出-报价单", "两者都写-报价单", "只写这一类", "合同", "合同及"])
def test_name_title_and_form_agree(monkeypatch, form, filename, titles, names, expected):
    wrong = [
        (c, title, x) for c, (title, x) in zip(cycle(_CONTRACT_NAMES), product(titles, names))
        if _by_form(form, filename.format(x=x), title.format(c=c, x=x), monkeypatch) != expected
    ]
    assert not wrong


@pytest.mark.parametrize(("form", "expected"), [("文字版", UNREAD), ("扫描文字层", UNREAD), ("扫描件", UNREAD), ("Word", "合同")])
def test_settlement_below_the_contract_name(monkeypatch, form, expected):
    """文件名看不出、合同名下一行才写「结算书」：同一页上的算，Word 看不出是不是同一页，归合同。"""
    assert {
        _by_form(form, "001", title.format(c=c, x=x), monkeypatch)
        for c, (title, x) in zip(cycle(_CONTRACT_NAMES), product(_NEXT_LINE, _OWN))
    } == {expected}


@pytest.mark.parametrize(("filename", "text", "expected"), [
    # 先写「报价单」、再写合同名的，也说不准
    ("1.pdf", "报价单\n虚构小区电梯安装合同", "合同"), ("1.pdf", "报价单编号：XX-1\n虚构小区电梯安装合同", "合同"),
    ("报价单.pdf", "报价单\n虚构小区电梯安装合同", UNREAD), ("1.pdf", "结算书\n虚构小区电梯安装工程合同", UNREAD),
    ("1.pdf", "工程业务报价单\n项目名称：虚构小区电梯安装合同", UNREAD),
    # 文件名写着这一类，标题区里却有单独的合同名：前面有正文句、目录的也一样
    ("报价单.pdf", "根据双方签订的文件，说明如下\n虚构小区电梯安装合同\n甲方：", "合同"),
    ("报价单.pdf", "目录\n报价单\n虚构小区电梯安装合同", "合同"), ("结算书.pdf", "虚构小区电梯安装合同\n及结算书", "合同"),
    ("结算书.pdf", "虚构小区电梯安装合同\n甲方：虚构置业有限公司\n结算书", "合同"),
    ("签证资料.pdf", "目录\n现场签证单\n工程施工联系单", UNREAD),
    ("结算书.pdf", "虚构小区的电梯安装合同签证单及结算书", UNREAD), ("1.pdf", "虚构小区的电梯安装合同\n结算书", UNREAD),
    # 编号夹在中间，也是一个标题
    ("结算书.pdf", "虚构小区电梯安装合同 编号：1 结算书", UNREAD), ("1.pdf", "虚构小区电梯安装合同 编号：1 报价单", "合同"),
])
def test_contract_name_and_unread_name_in_one_title(filename, text, expected):
    assert identify_type(filename, text) == expected


@pytest.mark.parametrize("title", _CONTRACT_TITLES)
def test_numbered_contract_names_are_contracts(monkeypatch, title):
    """合同名认不出的话，真合同整份不读（#609）。"""
    kept = {
        form: [_by_form(form, name, text, monkeypatch) for name, text in (
            ("1", f"{title}\n报价单"), ("结算书", title), ("报价单", title),
        )] for form in ("文字版", "扫描文字层")
    } | {"扫描件": [_by_form("扫描件", "1", f"{title}\n报价单", monkeypatch)]}
    assert {found for types in kept.values() for found in types} == {"合同"}, kept


@pytest.mark.parametrize("line", _NOT_CONTRACT_TITLES)
def test_contract_fields_do_not_turn_a_quote_into_a_contract(line):
    assert identify_type("1.pdf", f"虚构小区报价单\n{line}\n报价日期") == UNREAD
    assert identify_type("报价单.pdf", f"{line}\n报价日期") == UNREAD


@pytest.mark.parametrize("names", ["签证单及结算书", "结算书、签证单", "结算书及结算资料"])
@pytest.mark.parametrize("gap", ["", " ", "\n", "\n合同编号：XX9000050\n"], ids=["连写", "空格", "换行", "隔编号"])
def test_joined_unread_names_after_the_contract_name(names, gap):
    """下一行以「及」开头的，里面还有合同；名称中间有「及」的不是。"""
    assert identify_type("1.pdf", f"虚构小区电梯安装工程合同{gap}{names}\n甲方：") == UNREAD
    assert identify_type("1.pdf", f"虚构小区电梯安装工程合同{gap}及{names}\n甲方：") == "合同"


def test_later_pages_only_rule_out_a_name(monkeypatch):
    """文件名写着「报价单」，首页是扫描图：第 2 页是合同正文的，仍是合同。"""
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", AsyncMock())
    assert _parse("报价单.pdf", _pdf(["图", *INSTALL], {1}))["identified_type"] == "合同"


_WATERMARK = "万象签   万象签   万象签   万象签\n" * 8
_QUOTES_BEHIND_SCAN = _pdf(["图", LETTERHEAD_QUOTE, _WATERMARK + TEMPORARY], {1})


@pytest.mark.parametrize(("ocr", "expected"), [
    (AsyncMock(return_value=REPAIR_QUOTE), UNREAD),
    (AsyncMock(return_value=INSTALL[0]), "合同"),
    (AsyncMock(return_value=""), "合同"),
    (AsyncMock(side_effect=RuntimeError("OCR 不可用")), "合同"),
    (AsyncMock(side_effect=TimeoutError), "合同"),
], ids=["首页也是报价单", "首页是合同", "首页没有字", "识别失败", "识别超时"])
def test_quotes_behind_a_scanned_first_page_go_by_both_titles(monkeypatch, ocr, expected):
    """几份报价单合成一份 PDF，首页是没有文字的扫描图：首页可能是真合同，识别出来也是报价单才归这一类。"""
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr)
    assert _parse("签订单（7份）.pdf", _QUOTES_BEHIND_SCAN)["identified_type"] == expected
    assert [call.args[1] for call in ocr.await_args_list] == [1]


@pytest.mark.parametrize(("ocr", "expected"), [
    (AsyncMock(return_value=INSTALL[0]), "合同"),
    (AsyncMock(side_effect=RuntimeError("OCR 不可用")), "合同"),
    (AsyncMock(return_value=_WATERMARK + REPAIR_QUOTE), UNREAD),
], ids=["首页是合同封面", "识别失败", "首页也是报价单"])
@pytest.mark.parametrize("title", ["报价单", "结算书"])
def test_first_page_with_only_a_watermark_is_read(monkeypatch, title, ocr, expected):
    """扫描的合同封面上只有签章水印是文字：不能拿第 2 页的标题当首页标题，识别首页再定。"""
    ocr.reset_mock()
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr)
    pages = [_WATERMARK, f"{title}\n工程名称：虚构小区\n合同编号：1", *INSTALL[1:]]
    assert _parse("001.pdf", _pdf(pages, False))["identified_type"] == expected
    assert [call.args[1] for call in ocr.await_args_list] == [1]


@pytest.mark.parametrize(("filename", "pages", "scanned", "expected"), [
    ("安装合同.pdf", ["图", LETTERHEAD_QUOTE, TEMPORARY], {1}, "合同"),
    ("1.pdf", ["图", TEMPORARY, LETTERHEAD_QUOTE], {1}, "合同"),
    ("1.pdf", [LETTERHEAD_QUOTE, "图", TEMPORARY], {2}, UNREAD),
], ids=["文件名看得出", "后面先是别的材料", "首页有文字"])
def test_scanned_first_page_is_not_read_otherwise(monkeypatch, filename, pages, scanned, expected):
    ocr = AsyncMock(return_value=LETTERHEAD_QUOTE)
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr)
    assert _parse(filename, _pdf(pages, scanned))["identified_type"] == expected
    assert not ocr.await_count


def test_quotes_and_a_temporary_agreement_leave_the_install_contract_as_the_case(monkeypatch):
    """报价确认书写着与审批表相同的编号：归「合同」的话认不准本案合同。临时使用协议没有编号，仍归「合同」。"""
    install = [INSTALL[0].replace("合同编号：", "合同编号：XX9000050"), *INSTALL[1:]]
    run = _Upload(
        monkeypatch, ("审批表.pdf", [APPROVAL], False), ("安装合同.pdf", install, False),
        ("2.pdf", [LETTERHEAD_QUOTE], False), ("3.pdf", [REPAIR_QUOTE], False),
        ("签订单（7份）.pdf", [QUOTE, LETTERHEAD_QUOTE, TEMPORARY], {1}), ("临时使用协议.pdf", [TEMPORARY], False),
    )
    assert run.types == {
        "审批表.pdf": "审批表", "安装合同.pdf": "合同", "2.pdf": UNREAD, "3.pdf": UNREAD,
        "签订单（7份）.pdf": UNREAD, "临时使用协议.pdf": "合同",
    }
    assert run.title_pages == [("签订单（7份）.pdf", 1)]
    picked = pick_case_contract(run.files)
    assert picked.case and picked.case["filename"] == "安装合同.pdf"
    run.analyze()
    assert "万分之三" in run.prompt and "9999" not in run.prompt


@pytest.mark.parametrize(("filename", "title", "scanned"), [
    ("结算书.docx", "结算书", False), ("现场签证单.docx", "现场签证单", False), ("报价确认书.docx", "报价确认书", False),
    ("1.pdf", "报价确认书", True), ("报价确认书.pdf", "报价确认书", False), ("结算书.pdf", "合同编号：XX9000050\n结算书", False),
    ("1.pdf", "签证单及结算书", True), ("1.pdf", "结算书、签证单", True),
])
def test_contract_name_above_the_title_does_not_replace_the_contract(monkeypatch, filename, title, scanned):
    """首行是合同名、写着审批表上的编号：归「合同」的话，会顶掉编号栏空白的真合同，违约金取自这一份。"""
    text = f"虚构小区电梯安装工程合同\n{title}\n合同编号：XX9000050\n金额 8888 元\n付款方式：签订后五日内付清，逾期每日按万分之八支付违约金"
    run = _Upload(monkeypatch, *_CASE, (filename, [text], scanned))
    assert run.types[filename] == UNREAD
    rate = run.analyze()["breach_interest_rate_text"]
    assert rate["value"] == "万分之三" and "安装合同.pdf" in rate["src"]
    assert run.extracted == ["安装合同.pdf"] and "万分之八" not in run.prompt and "8888" not in run.prompt


@pytest.mark.parametrize("title", ["合同及报价单", "合同 报价单", "合同-报价单", "合同报价单", "合同\n报价单"])
def test_contract_with_a_quote_in_its_title_is_the_case_contract(monkeypatch, title):
    """标题写「安装合同及报价单」「安装合同 报价单」的归入不读的一类时，违约金会取自买卖合同。"""
    title = f"虚构小区电梯安装{title}\n合同编号：XX9000050"
    install = [INSTALL[0].replace("虚构小区电梯安装合同\n合同编号：", title), *INSTALL[1:]]
    sales = [page.replace("安装合同", "买卖合同").replace("万分之三", "万分之八") for page in INSTALL]
    run = _Upload(monkeypatch, ("审批表.pdf", [APPROVAL], False), ("1.pdf", install, True), ("买卖合同.pdf", sales, True))
    assert run.types["1.pdf"] == "合同"
    rate = run.analyze()["breach_interest_rate_text"]
    assert rate["value"] == "万分之三" and "1.pdf" in rate["src"]


@pytest.mark.parametrize(("filename", "title", "scanned", "expected"), [
    ("1.pdf", "电梯安装合同 编号：XX9000050\n报价单\n合同编号：XX9000050", True, "万分之三"),
    ("1.pdf", "的电梯安装合同 2024版\n报价单\n合同编号：XX9000050", True, "万分之三"),
    # 文字版的合同与扫描的买卖合同分不清哪份是本案合同，留空交律师
    ("结算书.pdf", "电梯安装合同 编号：XX9000050", False, None), ("报价单.pdf", "电梯安装合同 No.GC-001", False, None),
])
def test_numbered_contract_is_not_replaced_by_another(monkeypatch, filename, title, scanned, expected):
    """合同名和编号写在同一行的真合同归入不读的一类时，违约金会取自买卖合同。"""
    install = [INSTALL[0].replace("电梯安装合同\n合同编号：", title), *INSTALL[1:]]
    sales = [page.replace("安装合同", "买卖合同").replace("万分之三", "万分之八") for page in INSTALL]
    run = _Upload(monkeypatch, ("审批表.pdf", [APPROVAL], False), (filename, install, scanned), ("买卖合同.pdf", sales, True))
    assert run.types[filename] == "合同"
    rate = run.analyze()["breach_interest_rate_text"]
    assert rate["value"] == expected and (expected is None or "1.pdf" in rate["src"])


def test_contract_with_a_cover_page_and_a_quote_is_the_case_contract(monkeypatch):
    install = [_COVERS["编号"], "报价单\n设备价 150000 安装价 50000，以下为各台明细", *INSTALL[1:]]
    sales = [page.replace("安装合同", "买卖合同").replace("万分之三", "万分之八") for page in INSTALL]
    run = _Upload(monkeypatch, ("审批表.pdf", [APPROVAL], False), ("001.pdf", install, "layer"), ("买卖合同.pdf", sales, True))
    assert run.types["001.pdf"] == "合同"
    rate = run.analyze()["breach_interest_rate_text"]
    assert rate["value"] == "万分之三" and "001.pdf" in rate["src"]


# ── 其余用到材料的地方 ────────────────────────────────────────────────────────
def _file(name: str, kind: str, text: str) -> dict:
    return {"filename": name, "identified_type": kind, "is_scanned": False, "text": text, "page_count": 1,
            "pages": [{"page": 1, "text": text}]}


def test_unread_materials_are_left_out_and_listed_as_unread():
    quote, contract = _file("报价单.pdf", UNREAD, QUOTE), _file("合同.pdf", "合同", INSTALL[0])
    assert case_files([quote, contract]) == [contract]
    # 审核页缺失字段列出的「未读取」页：文字版也没有读
    assert read_and_unread(quote) == ([], [1]) and read_and_unread(contract) == ([1], [])


def test_unread_material_is_not_a_registry_record():
    assert not is_registry_file(_file("企查查报价单.pdf", UNREAD, "")) and is_registry_file(_file("企查查.pdf", "未知", ""))


def test_upload_and_analyze_accept_the_type():
    pdf = _pdf([QUOTE.replace("*", "").replace("#", "")], False)
    parsed = TestClient(app).post("/api/upload", files=[("files", ("1.pdf", pdf, "application/pdf"))]).json()["files"][0]
    assert parsed["identified_type"] == UNREAD and FileInput(**parsed).identified_type == UNREAD


def test_extract_api_leaves_them_out(monkeypatch):
    from app.routers import extract

    chat = AsyncMock(return_value={})
    monkeypatch.setattr(extract, "chat", chat)
    files = [_file("报价单.pdf", UNREAD, QUOTE), _file("合同.pdf", "合同", INSTALL[0])]
    assert TestClient(app).post("/api/extract", json={"files": files}).status_code == 200
    prompt = json.dumps(chat.await_args.args[0], ensure_ascii=False)
    assert "合同.pdf" in prompt and "报价单.pdf" not in prompt and "9999" not in prompt
