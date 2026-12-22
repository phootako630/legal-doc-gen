# 拆分合并文件：分段建议、拆分接口、没识别的扫描页提醒、原页码进会话结果。PDF 用 PyMuPDF 现场合成，材料全部虚构；
# OCR 一律打桩
import asyncio
import io
import json
import os
from unittest.mock import AsyncMock

import fitz
import pytest
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes
from app.main import app
from app.routers.analyze import FileInput
from app.services import case_snapshot, file_parser, file_store, material_location, pdf_split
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
    """依次加页：审 = 审批表文字页，合 = 合同文字页，扫 = 扫描页，空 = 空白页。"""
    doc = fitz.open()
    for k in kinds:
        if k == "扫":
            _scan_page(doc)
        elif k == "空":
            doc.new_page()
        else:
            _text_page(doc, {"审": APPROVAL, "合": CONTRACT, "报": REPORT}[k])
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
])
def test_title_type(line, expected):
    assert title_type(line) == expected


def test_body_text_is_not_a_title():
    # 整份文件认类型时看开头 300 字；逐页认只认标题行，合同正文提到「验收报告」不算
    assert page_title_type("乙方提交验收报告后，甲方按本合同付款。\n第五条 付款") is None


def test_suggest_groups_repeated_headers_and_reports():
    texts = [APPROVAL, "续表", CONTRACT, CONTRACT, "", REPORT, REPORT]
    segs = suggest_segments(texts, [], file_parser._identify_type)
    assert [(s.start, s.end, s.type) for s in segs] == [
        (1, 2, "审批表"), (3, 5, "合同"), (6, 7, "验收报告"),
    ]


def test_no_suggestion_for_a_single_material():
    assert suggest_segments([CONTRACT, CONTRACT, "正文"], [], file_parser._identify_type) == []
    # 合同自己的章节书签不是另一份材料
    outline = [(1, "第一章 合同价款", 1), (1, "附件一 验收报告", 3)]
    assert suggest_segments([CONTRACT, "正文", "正文"], outline, file_parser._identify_type) == []


def test_suggest_from_bookmarks_and_leading_pages():
    # 全扫描件看不到标题，合并工具留下的文件名书签可用；第一份材料之前的页单列，交律师归类
    outline = [(1, "虚构诉讼流程.pdf", 2), (1, "安装合同.pdf", 4), (2, "验收报告.pdf", 5)]
    segs = suggest_segments([""] * 6, outline, file_parser._identify_type)
    assert [(s.start, s.end, s.type) for s in segs] == [
        (1, 1, "未知"), (2, 3, "审批表"), (4, 6, "合同"),
    ]


# ── 上传：建议与没识别的扫描页 ──────────────────────────────────────────────────


def test_upload_suggests_split_and_reports_unread_scan_pages():
    body = _upload(_merged("审", "审", "合", "合", "合", "空", "扫", "扫"))
    assert body["is_scanned"] is False and body["upload_index"] == 0
    assert body["suggested_segments"] == [
        {"start": 1, "end": 2, "type": "审批表"}, {"start": 3, "end": 8, "type": "合同"},
    ]
    # 真正的空白页（第 6 页）不提醒
    assert body["unread_note"].startswith("第 7–8 页是扫描页，系统没有识别。")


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
    assert contract["origin"] == {"filename": "案件材料.pdf", "pages": [2, 3, 4], "source_id": None}
    assert "叁拾万元" in contract["pages"][0]["text"] and contract["pages"][0]["page"] == 1
    # 文字版仍不暂存（等律所书面确认），扫描的那份暂存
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


def test_split_runs_off_the_event_loop(monkeypatch):
    seen = []
    real = pdf_split.cut_pages

    def spy(*args):
        import threading

        seen.append(threading.current_thread().name)
        return real(*args)

    monkeypatch.setattr(pdf_split, "cut_pages", spy)
    pieces = [pdf_split.SplitPiece(**_piece("合同", r)) for r in ((1, 1), (2, 2))]
    asyncio.run(pdf_split.split_pdf("a.pdf", _merged("审", "合"), pieces))
    assert seen[0].startswith("pdf-split")


# ── 原页码进会话 ───────────────────────────────────────────────────────────────


def test_origin_only_enters_state_for_split_materials():
    # 没拆过的材料不带 origin：升级前落盘的请求编号重试时摘要不变，不会误报「编号用于另一组材料」
    assert "origin" not in FileInput(filename="a.pdf", text="").as_state()
    piece = FileInput(filename="a.pdf", text="", origin={"filename": "合并.pdf", "pages": [4, 5]})
    assert piece.as_state()["origin"] == {"filename": "合并.pdf", "pages": [4, 5], "source_id": None}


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


# ── 补传与快照 ─────────────────────────────────────────────────────────────────


def test_supplementary_upload_does_not_reuse_existing_names():
    res = TestClient(app).post(
        "/api/upload",
        data={"taken_names": ["验收报告.pdf", "其他.pdf"]},
        files=[("files", ("验收报告.pdf", io.BytesIO(_merged("报")), "application/pdf"))],
    )
    assert [f["filename"] for f in res.json()["files"]] == ["验收报告(2).pdf"]


def test_merged_snapshot_is_dropped_once_only_pieces_are_used(monkeypatch, tmp_path):
    # 合并文件一份可达 200MB，快照留 180 天：案件只引用拆出的各份时不再留它
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    monkeypatch.setattr(config, "SNAPSHOT_DIR", str(tmp_path / "snap"))
    merged = _upload(_merged("审", "合", "合", "合", "扫", "扫"))
    parts = _split(
        PIECES, _merged("审", "合", "合", "合", "扫", "扫"), source_id=merged["source_id"]
    ).json()["files"]
    path = case_snapshot.material_path(merged["source_id"])
    case_snapshot.start("a" * 32, [merged], True, None)
    case_snapshot.start("b" * 32, parts, True, None)
    assert os.path.exists(path)  # 另一个案件没拆、直接用了它：保留
    os.remove(case_snapshot._case_path("a" * 32))
    case_snapshot.start("c" * 32, parts, True, None)
    assert not os.path.exists(path)
    assert all(os.path.exists(case_snapshot.material_path(p["source_id"])) for p in parts)
