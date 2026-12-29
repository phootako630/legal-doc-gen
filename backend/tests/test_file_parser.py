# file_parser、material_type 单测：按文件名 / 正文归类；坏文件报中文错误，环境故障不说成文件损坏
import asyncio
import errno
import io
import re
import zipfile

import docx
import fitz
import pytest
from fastapi import UploadFile

from app.services import file_parser, material_type
from app.services.error_category import UnsupportedFileError
from app.services.file_parser import parse_file
from app.services.material_type import identify_type


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("KA大客户诉讼审批表.pdf", "审批表"),
        ("电梯安装合同.pdf", "合同"),
        ("验收报告.pdf", "验收报告"),
        # 实务中的验收材料是《电梯监督检验报告》，应归为验收报告
        ("电梯监督检验报告.pdf", "验收报告"),
        ("其他材料.pdf", "未知"),
    ],
)
def test_identify_type(filename, expected):
    assert identify_type(filename) == expected


@pytest.mark.parametrize(
    ("filename", "text", "expected"),
    [
        # 审批表以流程名命名：文件名没有「审批」，正文标题才是审批表（正文里也有「合同」）
        (
            "AH0000001某某置业有限公司安装诉讼流程.pdf",
            ("1/5\nAH0000001某某置业有限公司诉讼流程\n编号\nKASS2026-000001\n"
            "KA大客户收款不良合同诉讼审批表\n合同号\nAH0000001"),
            "审批表",
        ),
        ("报告扫描.pdf", "第 1 页 共 8 页\n电梯监督检验报告\n报告编号：XX-2023-001", "验收报告"),
        ("材料一.pdf", "某某项目\n电梯设备\n安装合同\n委托方（甲方）：某某置业有限公司", "合同"),
        # 正文后文才提到「合同」：不据此归类
        ("说明.pdf", "情况说明" + "。" * 400 + "依据合同约定", "未知"),
        # 文件名能认出时以文件名为准
        ("电梯安装合同.pdf", "KA大客户收款不良合同诉讼审批表", "合同"),
    ],
)
def test_identify_type_by_content(filename, text, expected):
    assert identify_type(filename, text) == expected


# ── 电子签章平台水印行（#343）：文字层开头一行行「万象签   万象签 …」，把标题挤出标题区和正文开头 300 字 ──
_NO_KEYWORD_FILENAME = "XX0000000-A_20240101000000.pdf"  # 编号加时间戳，文件名里没有类型关键词
_MARK_LINE = "         ".join(["万象签"] * 9)
_WATERMARKED_CONTRACT = "\n".join(
    [_MARK_LINE] * 12
    + ["某某项目电梯设备采购合同", "合同编号：XG-0000-001", "发包方（甲方）：虚构置业有限公司", "承包方（乙方）：虚构电梯有限公司"]
)


def test_watermark_lines_push_title_past_content_head():
    """样例本身成立：水印占满标题区，第一个「合同」落在去空白后第 300 字之后（真实案卷是第 303 字）。"""
    assert re.sub(r"\s+", "", _WATERMARKED_CONTRACT).index("合同") >= material_type._CONTENT_HEAD_CHARS


def test_watermark_lines_ignored_when_identifying_type():
    assert identify_type(_NO_KEYWORD_FILENAME, _WATERMARKED_CONTRACT) == "合同"
    # 水印下面是补充协议标题：标题区同样跳过水印行
    supplement = _WATERMARKED_CONTRACT.replace("某某项目电梯设备采购合同", "某某项目电梯设备采购合同补充协议")
    assert identify_type(_NO_KEYWORD_FILENAME, supplement) == "补充协议"


@pytest.mark.parametrize(
    "line",
    [
        "合同书",
        "电梯安装合同",
        "某某项目电梯设备采购合同",
        "万象签",  # 一行里只出现一次的短词不算重复
        "万象签 某某项目电梯设备采购合同",  # 水印与正文在同一行：不在 #343 范围内，整行保留
        "甲方：虚构置业有限公司",
        "万象签 万象签",  # 完整单元只出现 2 次
        "合同审批表 合同审批表 合同审批表",  # 单元里有类型关键词：可能就是标题
        "———— ———— ————",  # 分隔线：单元里没有汉字或字母
        "合同审批表合同审批表",  # 没有按空白分段
    ],
)
def test_normal_lines_are_not_watermarks(line):
    assert not material_type._is_watermark_line(line)


def test_fullwidth_space_separated_watermark_line():
    """全角空格（U+3000）分隔的水印行同样认得出。"""
    assert material_type._is_watermark_line("\u3000".join([_MARK] * 4))
    assert material_type._is_watermark_line("签\u3000" + "\u3000".join([_MARK] * 3) + "\u3000万象")


def test_only_watermark_lines_before_title_removed():
    """标题前的水印行去掉；标题（第一行含类型关键词的行）及以后的行原样保留，其中的重复行不动。"""
    text = f"文件编号XN2024000001\n{_MARK_LINE}\n{_MARK_LINE}\n电梯采购合同\n{_MARK_LINE}\n同意 同意 同意"
    assert material_type.without_watermark_lines(text) == f"文件编号XN2024000001\n电梯采购合同\n{_MARK_LINE}\n同意 同意 同意"


def test_watermark_after_header_line_ignored():
    """第 1 行是不含类型关键词的页眉类普通行，水印从第 2 行开始：照样去掉，标题认出合同。"""
    text = "\n".join(["文件编号XN2024000001", *[_MARK_LINE] * 12, "某某项目电梯设备采购合同", "发包方（甲方）：虚构置业有限公司"])
    assert re.sub(r"\s+", "", text).index("合同") >= material_type._CONTENT_HEAD_CHARS  # 不去水印就认成「未知」
    assert identify_type(_NO_KEYWORD_FILENAME, text) == "合同"


def test_short_title_still_identified_after_watermark_filter():
    """正常短标题不能被当成水印去掉：「合同书」单独一行仍按标题认出合同。"""
    assert identify_type("001.pdf", "合同书\n甲方：虚构置业有限公司") == "合同"
    assert identify_type("001.pdf", "补充协议\n甲方：虚构置业有限公司\n第一条 未尽事宜另行约定。") == "补充协议"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 分隔线、标题重复不当水印去掉：认类型结果与不去水印时相同
        ("KA大客户收款不良合同诉讼审批表\n————————\n————————\n是否签订补充协议", "审批表"),
        ("KA大客户收款不良合同诉讼审批表\n--------\n========\n是否签订补充协议", "审批表"),
        ("电梯监督检验报告\n————————\n————————\n战略合作项目", "验收报告"),
        ("合同审批表合同审批表\n甲方：虚构置业有限公司", "审批表"),
        # 标题后面表格里的整行重复（「同意 同意 同意」）不是水印：删了后面的行会挤进标题区，认成别的类型
        ("KA大客户收款不良合同诉讼审批表\n流程编号\n同意 同意 同意\n是否签订补充协议", "审批表"),
        ("电梯监督检验报告\n曳引驱动乘客电梯\n合格 合格 合格\n战略合作项目", "验收报告"),
        ("电梯采购合同\n万元 万元 万元\n付款比例\n双方另签补充协议", "合同"),
        # 标题字间有空格：去空白后再判断是不是标题行
        ("合 同 审 批 表\n流程编号\n同意 同意 同意\n是否签订补充协议", "审批表"),
        ("电 梯 监 督 检 验 报 告\n曳引电梯\n合格 合格 合格\n战略合作项目", "验收报告"),
        ("采 购 合 同\n万元 万元 万元\n付款比例\n双方另签补充协议", "合同"),
    ],
)
def test_separator_and_repeated_title_lines_kept(text, expected):
    assert identify_type("001.pdf", text) == expected


_MARK = "万象签"


def _cut_marks(lines: int, cut: str) -> list[str]:
    """水印行，文字层按版面换行截断：first —— 只有首行行首截断；last —— 只有末行行尾截断；each —— 每行首尾都截断。"""
    rows = ["   ".join([_MARK] * 9) for _ in range(lines)]
    if cut == "first":
        rows[0] = "签   " + rows[0]
    elif cut == "last":
        rows[-1] = rows[-1] + "   万象"
    else:
        rows = [f"签   {row}   万象" for row in rows]
    return rows


@pytest.mark.parametrize("cut", ["first", "last", "each"])
@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("某某项目电梯设备采购合同补充协议", "补充协议"),
        ("某某集团电梯采购战略合作协议", "战略合同"),
        ("某某项目电梯设备采购合同", "合同"),
    ],
)
def test_cut_watermark_lines_ignored(cut, title, expected):
    text = "\n".join([*_cut_marks(12, cut), title, "发包方（甲方）：虚构置业有限公司"])
    assert re.sub(r"\s+", "", text).index(title) >= material_type._CONTENT_HEAD_CHARS  # 标题在开头 300 字之外
    assert identify_type(_NO_KEYWORD_FILENAME, text) == expected


def _text_pdf(text: str) -> bytes:
    doc = fitz.open()
    doc.new_page().insert_textbox(fitz.Rect(40, 40, 560, 800), text, fontname="china-s", fontsize=9)
    return doc.tobytes()


def _word(text: str) -> bytes:
    buf = io.BytesIO()
    document = docx.Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    document.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize(
    ("filename", "build"),
    [(_NO_KEYWORD_FILENAME, _text_pdf), (_NO_KEYWORD_FILENAME.replace(".pdf", ".docx"), _word)],
    ids=["text_pdf", "docx"],
)
def test_watermarked_upload_identified_as_contract(filename, build):
    """上传文字版 PDF / Word：认出合同，原文 text 里水印照留（出处定位按原文）。"""
    parsed = _upload(filename, build(_WATERMARKED_CONTRACT))
    assert parsed["identified_type"] == "合同"
    assert parsed["text"].count("万象签") == 12 * 9


def _upload(filename: str, content: bytes) -> dict:
    return asyncio.run(parse_file(UploadFile(filename=filename, file=io.BytesIO(content))))


def _docx(edit: dict[str, bytes] | None = None) -> bytes:
    """空白 Word 文档的字节；edit 按部件名替换 zip 里的内容（模拟损坏 / 改了扩展名的文件）。"""
    buf = io.BytesIO()
    docx.Document().save(buf)
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in src.namelist():
            data = src.read(name)
            if edit and name in edit:
                data = edit[name]
            z.writestr(name, data)
    return out.getvalue()


def _not_word_docx() -> bytes:
    ct = zipfile.ZipFile(io.BytesIO(_docx())).read("[Content_Types].xml")
    return _docx({"[Content_Types].xml": ct.replace(b"wordprocessingml.document.main", b"spreadsheetml.sheet.main")})


def _zip_without_parts() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("readme.txt", "虚构")
    return out.getvalue()


# 旧版 .doc 的文件头（OLE 复合文档，不是 zip）
_LEGACY_DOC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600


def _blank_pdf() -> bytes:
    doc = fitz.open()
    doc.new_page()
    return doc.tobytes()


# 解析库异常类名（BadZipFile、FileDataError、KeyError…）：律师不看英文，报错文字里不能出现
_ASCII_EXC_NAME = re.compile(r"[A-Za-z]+(Error|Exception|File)\b")


# 上传页把解析异常原文给律师看：损坏 / 扩展名不符的文件要给中文说明，不能透出解析库的英文报错或异常类名
@pytest.mark.parametrize(
    ("filename", "content"),
    [
        pytest.param("合同.pdf", b"not a real file", id="pdf_garbage"),
        pytest.param("合同.pdf", b"", id="pdf_empty"),  # EmptyFileError
        pytest.param("合同.pdf", _docx(), id="docx_renamed_pdf"),
        pytest.param("合同.pdf", _blank_pdf()[:200], id="pdf_truncated"),
        pytest.param("合同.docx", b"not a real file", id="docx_garbage"),  # BadZipFile
        # 旧版 .doc（OLE 复合文档，不是 zip）改成了 .docx 扩展名
        pytest.param("合同.docx", _LEGACY_DOC, id="legacy_doc_renamed_docx"),
        pytest.param("合同.docx", _zip_without_parts(), id="zip_not_office"),  # KeyError
        pytest.param("合同.docx", _not_word_docx(), id="xlsx_renamed_docx"),  # ValueError
        # XMLSyntaxError（lxml，SyntaxError 子类）
        pytest.param("合同.docx", _docx({"word/document.xml": b"<w:document"}), id="docx_broken_xml"),
    ],
)
def test_corrupt_file_error_is_chinese(filename, content):
    with pytest.raises(UnsupportedFileError) as exc:
        _upload(filename, content)
    message = str(exc.value)
    assert "无法读取" in message
    assert not _ASCII_EXC_NAME.search(message), f"报错里不能有英文异常类名：{message}"


@pytest.mark.parametrize(
    "content",
    [_LEGACY_DOC, _docx()],  # 真的旧版 .doc，或其实是 .docx 内容：都按扩展名说明，不去读
    ids=["real_legacy_doc", "docx_content"],
)
def test_legacy_doc_asks_to_save_as_docx(monkeypatch, content):
    """旧版 .doc python-docx 读不了：按扩展名直接让律师另存为 .docx，不说成「文件可能已损坏」。"""
    _fail(monkeypatch, docx, "Document", AssertionError("不应去读 .doc 文件"))
    with pytest.raises(UnsupportedFileError) as exc:
        _upload("合同.DOC", content)
    message = str(exc.value)
    assert "旧版" in message and "另存为" in message and ".docx" in message
    assert "损坏" not in message


def _fail(monkeypatch, target, attr: str, exc: BaseException) -> None:
    """把 target.attr 换成一调用就抛 exc 的函数（模拟解析库 / 写盘在服务器上出故障）。"""
    def boom(*args, **kwargs):
        raise exc
    monkeypatch.setattr(target, attr, boom)


# 磁盘写满、内存不足是服务器的问题，不是律师的文件坏了：照原样抛出，不能说成「文件可能已损坏」
@pytest.mark.parametrize(
    "env_error",
    [OSError(errno.ENOSPC, "No space left on device"), MemoryError()],
    ids=["disk_full", "out_of_memory"],
)
@pytest.mark.parametrize(
    ("filename", "content", "target", "attr"),
    [
        pytest.param("合同.pdf", b"%PDF-1.7", fitz, "open", id="pdf_open"),
        pytest.param("合同.docx", b"PK", docx, "Document", id="docx_open"),
        # 扫描件暂存原件时写盘失败
        pytest.param("合同.pdf", _blank_pdf(), file_parser.file_store, "put", id="scanned_store"),
    ],
)
def test_environment_error_is_not_called_corrupt_file(monkeypatch, filename, content, target, attr, env_error):
    _fail(monkeypatch, target, attr, env_error)
    with pytest.raises(type(env_error)) as exc:
        _upload(filename, content)
    assert exc.value is env_error
    assert not isinstance(exc.value, UnsupportedFileError)


@pytest.mark.parametrize(
    "env_error",
    [OSError(errno.ENOSPC, "No space left on device"), MemoryError()],
    ids=["disk_full", "out_of_memory"],
)
def test_upload_shows_chinese_hint_for_server_errors(monkeypatch, env_error):
    """上传接口：服务器故障不把英文异常原文给律师看，给中文通用提示；文件本身的问题照旧显示具体中文说明。"""
    from fastapi.testclient import TestClient

    from app import config
    from app.main import app

    monkeypatch.setattr(config, "AUTH_ENABLED", False)
    _fail(monkeypatch, file_parser.file_store, "put", env_error)
    res = TestClient(app).post("/api/upload", files=[
        ("files", ("虚构扫描合同.pdf", io.BytesIO(_blank_pdf()), "application/pdf")),
        ("files", ("虚构旧合同.doc", io.BytesIO(_LEGACY_DOC), "application/msword")),
    ])
    assert res.status_code == 200
    server, legacy = res.json()["warnings"]
    assert res.json()["warning_indexes"] == [0, 1]  # 每条提示对应第几个文件，移除那个文件时前端据此去掉
    assert server == "虚构扫描合同.pdf：解析失败 — 服务器处理该文件时出错，请稍后重试或联系管理员"
    assert "另存为" in legacy
