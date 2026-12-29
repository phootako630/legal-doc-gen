# 拆分合并文件：分段建议、拆分接口、没识别的扫描页提醒、原页码进会话结果。PDF 用 PyMuPDF 现场合成，材料全部虚构；
# OCR 一律打桩
import hashlib
import io
import json
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import AsyncMock

import fitz
import pytest
from fastapi.testclient import TestClient

from app.agent import nodes
from app.main import app
from app.routers.analyze import FileInput
from app.services import (
    case_snapshot,
    file_parser,
    file_store,
    material_location,
    material_type,
    pdf_split,
)
from app.services.pdf_segments import page_title_type, suggest_segments, title_type
from app.services.provenance import SRC_PAGE_RE

APPROVAL = "KA大客户收款不良合同诉讼审批表\n合同总额 300000 元\n未付款金额 150000 元，请审批后移交律师处理"
CONTRACT = "虚构梧桐项目电梯设备安装合同\n甲方：虚构甲方有限公司\n第一条 本合同总价为人民币叁拾万元整，验收报告出具后付款"
REPORT = "电梯监督检验报告\n使用单位 虚构甲方有限公司\n检验结论 合格，批准日期 2023年11月19日，共一台"


def _text_page(doc: fitz.Document, text: str) -> None:
    page = doc.new_page()
    for i, line in enumerate(text.splitlines()):
        page.insert_text((50, 80 + 20 * i), line, fontname="china-s", fontsize=9)


def _scan_page(doc: fitz.Document) -> None:
    page = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), False)
    pix.clear_with(200)
    page.insert_image(page.rect, pixmap=pix, keep_proportion=False)


def _merged(*kinds: str) -> bytes:
    """依次加页：审 = 审批表文字页，合 = 合同文字页，扫 = 扫描页，空 = 空白页，短 = 只有几个字的文字页。"""
    doc = fitz.open()
    for k in kinds:
        if k == "扫":
            _scan_page(doc)
        elif k == "空":
            doc.new_page()
        else:
            _text_page(doc, {"审": APPROVAL, "合": CONTRACT, "报": REPORT, "短": "虚构花园项目"}[k])
    return doc.tobytes()


def _upload(content: bytes, name: str = "案件材料.pdf") -> dict:
    res = TestClient(app).post(
        "/api/upload", files=[("files", (name, io.BytesIO(content), "application/pdf"))]
    )
    assert res.status_code == 200
    return res.json()["files"][0]


def _piece(doc_type: str, *ranges: tuple[int, int]) -> dict:
    return {"type": doc_type, "ranges": [{"start": a, "end": b} for a, b in ranges]}


def _split(pieces: list[dict], content: bytes | None = None, **request):
    body = {"filename": "案件材料.pdf", "pieces": pieces, **request}
    files = {"file": ("x.pdf", io.BytesIO(content), "application/pdf")} if content else None
    return TestClient(app).post("/api/upload/split", data={"request": json.dumps(body)}, files=files)


# ── 分段建议 ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("line", "expected"), [
    ("KA大客户收款不良合同诉讼审批表", "审批表"),
    ("虚构项目电梯设备安装合同（正本）", "合同"),
    ("电 梯 安 装 合 同", "合同"),
    ("安装合同补充协议二", "补充协议"),
    ("虚构集团战略合作协议补充协议七", "战略合同"),
    ("电梯监督检验报告", "验收报告"),
    ("附件三 电梯验收报告", None),
    ("第三条 验收报告", None),
    ("本合同总价以验收报告为准，双方签订合同", None),
    ("合同总额 300000 元", None),
    ("电梯验收报告........12", None),
    # 审批系统导出的表以流程名作标题
    ("AH0000001虚构丁戊置业有限公司诉讼流程", "审批表"),
    ("虚构丁戊置业有限公司诉讼审批流程", "审批表"),
    ("虚构丁戊置业有限公司诉讼流程表", "审批表"),
    ("诉讼流程说明", None),
    # 正文折行后以报告、协议结尾的半句话
    ("乙方应在安装完成后七日内向甲方提交电梯监督检验报告", None),
    ("内向甲方提交电梯监督检验报告", None),
    ("使用前应取得特种设备检验机构出具的检验报告", None),
    ("未尽事宜由双方协商一致后另行签订补充协议", None),
    ("案涉电梯的监督检验报告", None),
    ("其余条款仍按原合同", None),
    # 标题里本来就有「应」「的」
    ("虚构项目电梯供应及安装合同", "合同"),
    ("虚构美的置业项目电梯安装合同", "合同"),
    ("虚构项目电梯安装合同的补充协议", "补充协议"),
])
def test_title_type(line, expected):
    assert title_type(line) == expected


def test_body_text_is_not_a_title():
    # 整份文件认类型时看开头 300 字；逐页认只认标题行，合同正文提到「验收报告」不算
    assert page_title_type("乙方提交验收报告后，甲方按本合同付款。\n第五条 付款") is None
    # 上一句写完、下一句折行后只剩「监督检验报告」几个字
    assert page_title_type("付款。安装完成后七日内，乙方提交\n电梯监督检验报告\n原件一份") is None


@pytest.mark.parametrize("text", [
    "附件三\n电梯安装验收报告（样本）\n项目名称",
    "附表 2\n虚构项目\n电梯检验报告",
    "第八条 验收\n电梯验收报告",
])
def test_title_below_annex_number_is_part_of_the_material(text):
    assert page_title_type(text) is None


def test_title_may_follow_company_name_or_labelled_lines():
    assert page_title_type("虚构丁戊置业有限公司\n合同编号：XG-0001\n电梯设备安装合同") == "合同"
    assert page_title_type("甲方：虚构丁戊置业有限公司\n电梯设备安装合同") == "合同"


def test_wrapped_sentence_or_annex_does_not_split_a_contract():
    texts = [CONTRACT, "正文", "乙方应在安装完成后七日内向甲方提交电梯监督检验报告\n原件，甲方收到后付款"]
    texts += ["正文"] * 10 + ["附件三\n电梯安装验收报告（样本）\n项目名称"]
    assert suggest_segments(texts, [], material_type.identify_type) == []


def test_suggest_groups_repeated_headers_and_reports():
    texts = [APPROVAL, "续表", CONTRACT, CONTRACT, "", REPORT, REPORT]
    segs = suggest_segments(texts, [], material_type.identify_type)
    assert [(s.start, s.end, s.type) for s in segs] == [
        (1, 2, "审批表"), (3, 5, "合同"), (6, 7, "验收报告"),
    ]


def test_no_suggestion_for_a_single_material():
    assert suggest_segments([CONTRACT, CONTRACT, "正文"], [], material_type.identify_type) == []
    # 合同自己的章节书签不是另一份材料
    outline = [(1, "第一章 合同价款", 1), (1, "附件一 验收报告", 3)]
    assert suggest_segments([CONTRACT, "正文", "正文"], outline, material_type.identify_type) == []


def test_suggest_from_bookmarks_and_leading_pages():
    # 全扫描件看不到标题，合并工具留下的文件名书签可用；第一份材料之前的页单列，交律师归类
    outline = [(1, "虚构诉讼流程.pdf", 2), (1, "安装合同.pdf", 4), (2, "验收报告.pdf", 5)]
    segs = suggest_segments([""] * 6, outline, material_type.identify_type)
    assert [(s.start, s.end, s.type) for s in segs] == [
        (1, 1, "未知"), (2, 3, "审批表"), (4, 6, "合同"),
    ]


def _suggest(texts: list[str], outline=(), images=()) -> list[tuple[int, int, str]]:
    segs = suggest_segments(texts, outline, material_type.identify_type, images)
    return [(s.start, s.end, s.type) for s in segs]


def test_single_title_after_scans_or_file_bookmark_is_a_boundary():
    # 开头两页是没有标题的扫描材料，后面只有一份文字版合同
    assert _suggest(["", "", CONTRACT, "正文"], images={1, 2}) == [(1, 2, "未知"), (3, 4, "合同")]
    assert _suggest([""] * 4, [(1, "安装合同.pdf", 3)]) == [(1, 2, "未知"), (3, 4, "合同")]


def test_cover_without_title_is_not_a_merged_file():
    assert _suggest(["虚构花园项目\n合同编号：AH9000001", CONTRACT, "正文"]) == []  # 文字版封面
    assert _suggest(["", CONTRACT, "正文"]) == []  # 空串但不是扫描页：乱码页
    assert _suggest([""] * 3, [(1, "安装合同", 2)], images={1, 2, 3}) == []  # 整份扫描，只有自己的标题书签


def test_unrecognised_file_bookmark_is_still_a_boundary():
    outline = [(1, "审批表.pdf", 1), (1, "001.pdf", 3), (1, "安装合同.pdf", 6)]
    assert _suggest([""] * 9, outline) == [(1, 2, "审批表"), (3, 5, "未知"), (6, 9, "合同")]
    # 每个文件名书签各是一份；页首标题认得出类型时用标题的
    outline = [(1, "001.pdf", 1), (1, "002.pdf", 3), (1, "003.pdf", 5)]
    assert _suggest(["", "", "", "", REPORT, ""], outline) == [
        (1, 2, "未知"), (3, 4, "未知"), (5, 6, "验收报告"),
    ]
    # 一页一个的图片书签合成一段，不切成几十份
    outline = [(1, "安装合同.pdf", 1), *((1, f"IMG_{n}.jpg", n) for n in range(3, 9))]
    assert _suggest([""] * 8, outline) == [(1, 2, "合同"), (3, 8, "未知")]


# 审批系统导出的审批表：第一行是页码，第二行是流程名，「审批表」字样在后面；续页的表格内容像标题
FLOW = [
    "1/3\nAH0000001虚构丁戊置业有限公司诉讼流程\n编号\nXG-0001\n创建人\n张三",
    "2/3\n电梯监督检验报告\n电梯安装合同\n原件",
    "3/3\n审批记录\n同意",
]


def test_scans_after_text_approval_become_their_own_segment():
    # 文字版审批表 + 扫描合同 + 文字版验收报告（夹着一页扫描的）
    texts = [*FLOW, "", "", "", REPORT, "", REPORT]
    assert _suggest(texts, images={4, 5, 6, 8}) == [(1, 3, "审批表"), (4, 6, "未知"), (7, 9, "验收报告")]
    # 后面全是扫描页，也要分开
    assert _suggest([*FLOW, "", ""], images={4, 5}) == [(1, 3, "审批表"), (4, 5, "未知")]
    # 单独一份审批表不提示拆分
    assert _suggest(FLOW) == []


def test_scans_elsewhere_do_not_split():
    # 文字版合同里夹扫描的签字页很常见
    assert _suggest([APPROVAL, CONTRACT, "", "正文", ""], images={3, 5}) == [(1, 1, "审批表"), (2, 5, "合同")]
    # 审批表本身就是扫描件（靠书签认出）：后面的扫描页说明不了什么
    outline = [(1, "审批表.pdf", 1), (1, "安装合同.pdf", 4)]
    assert _suggest([""] * 6, outline, images=set(range(1, 7))) == [(1, 3, "审批表"), (4, 6, "合同")]


# ── 上传：建议与没识别的扫描页 ──────────────────────────────────────────────────


def test_upload_suggests_split_and_reports_unread_scan_pages():
    body = _upload(_merged("审", "审", "合", "合", "合", "空", "扫", "扫"))
    assert body["is_scanned"] is False and body["upload_index"] == 0
    assert body["suggested_segments"] == [
        {"start": 1, "end": 2, "type": "审批表"}, {"start": 3, "end": 8, "type": "合同"},
    ]
    # 真正的空白页（第 6 页）不提醒
    assert body["unread_note"].startswith("第 7–8 页是扫描页，系统没有识别。")


def test_watermark_lines_do_not_hide_the_title():
    """电子签章平台的水印行排在标题前面（#343）：认分界前先去掉。"""
    doc = fitz.open()
    _text_page(doc, APPROVAL)
    _text_page(doc, "\n".join(["虚构签   虚构签   虚构签   虚构签"] * 5) + "\n" + CONTRACT)
    assert [(s["start"], s["type"]) for s in _upload(doc.tobytes())["suggested_segments"]] == [
        (1, "审批表"), (2, "合同"),
    ]


def test_upload_separates_scans_after_text_approval():
    body = _upload(_merged("审", "审", "扫", "扫", "扫", "报"))
    assert [(s["start"], s["end"], s["type"]) for s in body["suggested_segments"]] == [
        (1, 2, "审批表"), (3, 5, "未知"), (6, 6, "验收报告"),
    ]


@pytest.mark.parametrize("pages", ["空合合合", "短合合合", "审审审空", "审审短"])
def test_blank_or_nearly_blank_page_is_not_another_material(pages):
    # 单独一份材料的空白首页、只有几个字的封面，审批表末尾的空白页、字很少的末页
    assert _upload(_merged(*pages))["suggested_segments"] == []


@pytest.mark.parametrize(("pages", "starts"), [
    ("扫扫合合", [(1, "未知"), (3, "合同")]),  # 扫描页占一半：整份算扫描件
    ("扫扫合合合合", [(1, "未知"), (3, "合同")]),
    ("审审扫扫扫", [(1, "审批表"), (3, "未知")]),
])
def test_scans_beside_text_material_are_still_suggested(monkeypatch, pages, starts):
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", AsyncMock(return_value=""))
    segs = _upload(_merged(*pages))["suggested_segments"]
    assert [(s["start"], s["type"]) for s in segs] == starts


@pytest.mark.parametrize(("rect", "noted"), [
    ((0, 197, 595, 645), True),  # 横着拍的照片居中放在竖版 A4 上，约占 53%
    ((60, 100, 535, 400), True),  # 约 28%
    ((40, 30, 240, 80), False),  # 页眉徽标，约 2%
])
def test_photo_not_filling_the_page_is_still_noted(rect, noted):
    doc = fitz.open(stream=_merged("合", "合", "合"), filetype="pdf")
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 60), False)
    pix.clear_with(200)
    doc.new_page().insert_image(fitz.Rect(rect), pixmap=pix, keep_proportion=False)
    note = _upload(doc.tobytes(), "虚构安装合同.pdf")["unread_note"]
    assert (note or "").startswith("第 4 页是扫描页，系统没有识别。") is noted


def test_plain_material_has_no_note_or_suggestion():
    body = _upload(_merged("合", "合"), "虚构安装合同.pdf")
    assert body["unread_note"] is None and body["suggested_segments"] == []


# ── 拆分 ───────────────────────────────────────────────────────────────────────

PIECES = [_piece("审批表", (1, 1)), _piece("合同", (2, 4)), _piece("验收报告", (5, 6))]


def test_split_text_pdf_makes_scanned_part_readable():
    # 合并后整份算文字版，扫描的验收报告不会被识别；拆开后它自成一份扫描件，有暂存字节可按需 OCR
    content = _merged("审", "合", "合", "合", "扫", "扫")
    res = _split(PIECES, content)
    assert res.status_code == 200
    approval, contract, report = res.json()["files"]
    assert [f["identified_type"] for f in (approval, contract, report)] == ["审批表", "合同", "验收报告"]
    assert [f["page_count"] for f in (approval, contract, report)] == [1, 3, 2]
    assert [f["filename"] for f in (approval, contract, report)] == [
        "案件材料(原1页).pdf", "案件材料(原2-4页).pdf", "案件材料(原5-6页).pdf",
    ]
    assert contract["origin"] == {"filename": "案件材料.pdf", "pages": [2, 3, 4]}
    assert "叁拾万元" in contract["pages"][0]["text"] and contract["pages"][0]["page"] == 1
    # 暂存开关关着时文字版不暂存，扫描的那份暂存
    assert approval["file_id"] is None and contract["file_id"] is None
    assert report["is_scanned"] and file_store.get(report["file_id"])


def test_split_scanned_pdf_reuses_staged_bytes(monkeypatch):
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", AsyncMock(return_value=APPROVAL))
    merged = _upload(_merged(*["扫"] * 6), "全套材料.pdf")
    assert merged["identified_type"] == "审批表"  # 整份只认首页
    assert nodes._clause_ocr_targets([merged]) == []  # 合同条款读不到
    res = _split(PIECES, filename="全套材料.pdf", file_id=merged["file_id"])
    files = res.json()["files"]
    targets = nodes._clause_ocr_targets(files)
    assert [t["filename"] for t in targets] == ["全套材料(原2-4页).pdf"]


def test_untyped_piece_is_identified_by_its_own_title(monkeypatch):
    # 合并文件名里的「合同」不能带到每一份上
    ocr = AsyncMock(return_value=REPORT)
    monkeypatch.setattr(file_parser.ocr_engine, "ocr_page", ocr)
    pieces = [_piece("未知", (1, 2)), _piece("未知", (3, 4))]
    res = _split(pieces, _merged("审", "审", "扫", "扫"), filename="虚构安装合同全套材料.pdf")
    assert [f["identified_type"] for f in res.json()["files"]] == ["审批表", "验收报告"]
    assert ocr.await_count == 1


def test_misplaced_page_goes_back_to_its_material():
    # 客户合并时把合同的一页错放到报告里：律师归回合同，按合并文件里的先后排在后面
    content = _merged("审", "合", "合", "扫", "合", "扫")
    pieces = [_piece("审批表", (1, 1)), _piece("合同", (2, 3), (5, 5)), _piece("验收报告", (6, 6), (4, 4))]
    _, contract, report = _split(pieces, content).json()["files"]
    assert contract["filename"] == "案件材料(原2-3、5页).pdf" and contract["is_scanned"] is False
    assert contract["origin"]["pages"] == [2, 3, 5] and contract["page_count"] == 3
    assert report["origin"]["pages"] == [4, 6] and report["is_scanned"]


@pytest.mark.parametrize("ranges", [
    [[(1, 6)]],
    [[(1, 2)], [(4, 6)]],
    [[(1, 3)], [(3, 6)]],
    [[(1, 2)], [(3, 5)]],
    [[(1, 2)], [(3, 9)]],
    [[(1, 2)], [(6, 3)]],
])
def test_every_page_belongs_to_exactly_one_material(ranges):
    res = _split([_piece("合同", *r) for r in ranges], _merged(*["审"] * 6))
    assert res.status_code == 400 and "请" in res.json()["detail"]


def test_split_errors_are_chinese():
    assert _split(PIECES, file_id="0" * 32).json()["detail"] == "这份材料已过期清除，请重新上传后再拆分"
    assert "无法读取" in _split(PIECES, b"not a pdf").json()["detail"]
    bad = _split([_piece("收据", (0, 1))])
    assert bad.status_code == 400 and "格式不正确" in bad.json()["detail"]


def test_piece_name_avoids_other_materials_and_cited_page_format():
    name = pdf_split.piece_filename("案件材料.pdf", [5])
    # 出处文字按「第N页」取页码：文件名里不能有这种写法
    assert SRC_PAGE_RE.findall(f"《{name}》第3页") == ["3"]
    assert pdf_split.piece_filename("材料.pdf", range(1, 60, 2)) == "材料(原1等30页).pdf"
    res = _split(PIECES, _merged("审", "合", "合", "合", "扫", "扫"), taken_names=["案件材料(原1页).pdf"])
    assert res.json()["files"][0]["filename"] == "案件材料(原1页)(2).pdf"


def test_cut_keeps_annotations():
    # 电子签章常以批注形式盖在页上，拆开后不能丢
    doc = fitz.open()
    for _ in range(3):
        _text_page(doc, CONTRACT)
    doc[2].add_stamp_annot(fitz.Rect(300, 600, 400, 700))
    pieces = [pdf_split.SplitPiece(**_piece("合同", r)) for r in ((1, 1), (2, 3))]
    (first, _), (second, _) = pdf_split.cut_pages(doc.tobytes(), pieces)
    with fitz.open(stream=second, filetype="pdf") as out:
        assert out.page_count == 2 and len(list(out[1].annots())) == 1
    with fitz.open(stream=first, filetype="pdf") as out:
        assert out.page_count == 1


def _looping_bookmarks_pdf() -> bytes:
    """书签的「下一个」指向自己的损坏文件：打得开、读得出文字。"""
    doc = fitz.open(stream=_merged("合", "合", "合"), filetype="pdf")
    doc.set_toc([[1, "甲", 1], [1, "乙", 3]])
    doc = fitz.open(stream=doc.tobytes(), filetype="pdf")
    outlines = int(doc.xref_get_key(doc.pdf_catalog(), "Outlines")[1].split()[0])
    first = int(doc.xref_get_key(outlines, "First")[1].split()[0])
    doc.xref_set_key(first, "Next", f"{first} 0 R")
    return doc.tobytes()


def test_looping_bookmarks_do_not_hang_the_split(tmp_path):
    # 卡住的切页停不下来，还会占住唯一的拆分线程：放子进程里跑，超时就算失败
    path = tmp_path / "loop.pdf"
    path.write_bytes(_looping_bookmarks_pdf())
    code = (
        "import sys, fitz; from app.services.pdf_split import _cut; "
        "out = _cut(open(sys.argv[1], 'rb').read(), [1, 2], False); "
        "print(fitz.open(stream=out, filetype='pdf').page_count)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(path)],
        capture_output=True, text=True, timeout=30, check=True, cwd=Path(__file__).parents[1],
    )
    assert done.stdout.split()[-1] == "2"


def _shared_resources_pdf(pages: int) -> bytes:
    """有些扫描 / 合并工具的写法：所有页共用一个资源字典。第 2 页盖签章批注，第 3 页有表单域，每页有隐形文字层。"""
    doc = fitz.open()
    for n in range(pages):
        page = doc.new_page()
        noise = b"".join(hashlib.sha256(f"{n}-{i}".encode()).digest() for i in range(1500))
        page.insert_image(page.rect, pixmap=fitz.Pixmap(fitz.csRGB, 160, 100, noise, False), keep_proportion=False)
        page.insert_text((50, 80), "虚构扫描文字层", fontname="china-s", render_mode=3)
    images = []
    for n, page in enumerate(doc):
        xref, name = page.get_images()[0][0], page.get_images()[0][7]
        images.append(f"/Im{n} {xref} 0 R")
        for content in page.get_contents():
            stream = doc.xref_stream(content)
            doc.update_stream(content, stream.replace(f"/{name} Do".encode(), f"/Im{n} Do".encode()))
    fonts = {f"/{f[4]} {f[0]} 0 R" for page in doc for f in page.get_fonts()}
    shared = doc.get_new_xref()
    doc.update_object(shared, f"<</XObject<<{' '.join(images)}>>/Font<<{' '.join(sorted(fonts))}>>>>")
    for page in doc:
        doc.xref_set_key(page.xref, "Resources", f"{shared} 0 R")
    doc = fitz.open(stream=doc.tobytes(garbage=1), filetype="pdf")
    doc[1].add_stamp_annot(fitz.Rect(300, 600, 420, 700))
    widget = fitz.Widget()
    widget.field_name, widget.field_type, widget.field_value = "seal", fitz.PDF_WIDGET_TYPE_TEXT, "ABC 123"
    widget.rect, widget.fill_color = fitz.Rect(60, 500, 240, 530), (1, 1, 0.6)
    doc[2].add_widget(widget)
    return doc.tobytes()


def test_pieces_of_a_pdf_sharing_one_resource_dict_drop_other_pages_images():
    content = _shared_resources_pdf(10)
    pieces = [pdf_split.SplitPiece(**_piece("合同", r)) for r in ((1, 3), (4, 10))]
    # 普通切法每份都和原文件一样大
    assert len(pdf_split._cut(content, [1, 2, 3], drop_unused=False)) > 0.9 * len(content)
    cuts = pdf_split.cut_pages(content, pieces)
    assert len(cuts[0][0]) < 0.4 * len(content) and sum(len(c) for c, _ in cuts) < 1.1 * len(content)
    # 显示不变：扫描图、签章批注、表单域逐页逐像素一致，隐形文字层也在
    with fitz.open(stream=content, filetype="pdf") as original:
        for cut, pages in cuts:
            with fitz.open(stream=cut, filetype="pdf") as out:
                for page, n in zip(out, pages, strict=True):
                    before = original[n - 1]
                    assert page.get_pixmap(dpi=50).samples == before.get_pixmap(dpi=50).samples, n
                    assert page.get_text() == before.get_text() != ""
    with fitz.open(stream=cuts[0][0], filetype="pdf") as out:
        assert len(list(out[1].annots())) == 1 and [w.field_value for w in out[2].widgets()] == ["ABC 123"]


def _threads(monkeypatch, module, name: str, seen: dict[str, str]) -> None:
    """记下 module.name 在哪个线程里跑。"""
    real = getattr(module, name)

    def spy(*args, **kwargs):
        seen[name] = threading.current_thread().name
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, spy)


def test_reading_and_writing_large_files_stays_off_the_event_loop(monkeypatch):
    # 一份可达 200MB：读盘、写暂存、算哈希存快照、切页都不能占着事件循环
    seen: dict[str, str] = {}
    _threads(monkeypatch, file_store, "put", seen)
    _threads(monkeypatch, case_snapshot, "put_material", seen)
    merged = _upload(_merged("审", "合", "扫", "扫", "扫", "扫"))
    assert {k: v.rsplit("_", 1)[0] for k, v in seen.items()} == {"put": "parse", "put_material": "parse"}
    seen.clear()
    _threads(monkeypatch, file_store, "get", seen)
    _threads(monkeypatch, pdf_split, "cut_pages", seen)
    assert _split(PIECES, file_id=merged["file_id"]).status_code == 200
    assert {k: v.rsplit("_", 1)[0] for k, v in seen.items()} == {
        "get": "pdf-split", "cut_pages": "pdf-split", "put_material": "pdf-split", "put": "parse",
    }


# ── 原页码进会话 ───────────────────────────────────────────────────────────────


def test_origin_only_enters_state_for_split_materials():
    # 没拆过的材料不带 origin：升级前落盘的请求编号重试时摘要不变，不会误报「编号用于另一组材料」
    assert "origin" not in FileInput(filename="a.pdf", text="").as_state()
    piece = FileInput(filename="a.pdf", text="", origin={"filename": "合并.pdf", "pages": [4, 5]})
    assert piece.as_state()["origin"] == {"filename": "合并.pdf", "pages": [4, 5]}


def test_merged_materials_lists_only_split_ones():
    fid = "a" * 32
    files = [
        {"filename": "单独.pdf", "is_scanned": True, "file_id": "b" * 32},
        {"filename": "案件材料(原4-9页).pdf", "is_scanned": True, "file_id": fid,
         "origin": {"filename": "案件材料.pdf", "pages": [4, 5, 9]}},
        {"filename": "案件材料(原1-3页).pdf", "is_scanned": False, "file_id": None,
         "origin": {"filename": "案件材料.pdf", "pages": [1, 2, 3]}},
    ]
    scanned, text = material_location.merged_materials("run", files)
    assert scanned == {
        "name": "案件材料(原4-9页).pdf", "material": material_location.material_ref("run", fid),
        "merged_name": "案件材料.pdf", "pages": [4, 5, 9],
    }
    assert text["material"] is None and text["pages"] == [1, 2, 3]


# ── 补传 ─────────────────────────────────────────────────────────────────


def test_supplementary_upload_does_not_reuse_existing_names():
    res = TestClient(app).post(
        "/api/upload",
        data={"taken_names": ["验收报告.pdf", "其他.pdf"]},
        files=[("files", ("验收报告.pdf", io.BytesIO(_merged("报")), "application/pdf"))],
    )
    body = res.json()
    assert [f["filename"] for f in body["files"]] == ["验收报告(2).pdf"]
    assert len(body["renamed"]) == 1 and body["renamed_indexes"] == [0]


def test_renamed_notes_only_cover_files_of_this_upload():
    # 序号按本次上传的文件算（解析失败的也占一个）；已有材料之间重名不是本次的事
    report = ("files", ("验收报告.pdf", io.BytesIO(_merged("报")), "application/pdf"))
    broken = ("files", ("坏.pdf", io.BytesIO(b"not a pdf"), "application/pdf"))
    res = TestClient(app).post(
        "/api/upload", data={"taken_names": ["案件材料.pdf", "案件材料.pdf"]}, files=[broken, report, report]
    )
    body = res.json()
    assert body["warning_indexes"] == [0] and body["renamed_indexes"] == [2]
    assert len(body["renamed"]) == 1 and "验收报告(2).pdf" in body["renamed"][0]
