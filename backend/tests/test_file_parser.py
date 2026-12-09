# file_parser 单测：按文件名 / 正文归类；坏文件报中文错误，环境故障不说成文件损坏
import asyncio
import errno
import io
import re
import zipfile

import docx
import fitz
import pytest
from fastapi import UploadFile

from app.services import file_parser
from app.services.error_category import UnsupportedFileError
from app.services.file_parser import _identify_type, parse_file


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
    assert _identify_type(filename) == expected


@pytest.mark.parametrize(
    ("filename", "text", "expected"),
    [
        # 审批表以流程名命名：文件名没有「审批」，正文标题才是审批表（正文里也有「合同」）
        (
            "AH0000001某某置业有限公司安装诉讼流程.pdf",
            "1/5\nAH0000001某某置业有限公司诉讼流程\n编号\nKASS2026-000001\n"
            "KA大客户收款不良合同诉讼审批表\n合同号\nAH0000001",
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
    assert _identify_type(filename, text) == expected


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


def _blank_pdf() -> bytes:
    doc = fitz.open()
    doc.new_page()
    return doc.tobytes()


# 上传页把解析异常原文给律师看：损坏 / 扩展名不符的文件要给中文说明，不能透出解析库的英文报错
@pytest.mark.parametrize(
    ("filename", "content"),
    [
        pytest.param("合同.pdf", b"not a real file", id="pdf_garbage"),
        pytest.param("合同.pdf", b"", id="pdf_empty"),  # EmptyFileError
        pytest.param("合同.pdf", _docx(), id="docx_renamed_pdf"),
        pytest.param("合同.pdf", _blank_pdf()[:200], id="pdf_truncated"),
        pytest.param("合同.docx", b"not a real file", id="docx_garbage"),  # BadZipFile
        # 旧版 .doc（OLE 复合文档，不是 zip）
        pytest.param("合同.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600, id="legacy_doc"),
        pytest.param("合同.docx", _zip_without_parts(), id="zip_not_office"),  # KeyError
        pytest.param("合同.docx", _not_word_docx(), id="xlsx_renamed_docx"),  # ValueError
        # XMLSyntaxError（lxml，SyntaxError 子类）
        pytest.param("合同.docx", _docx({"word/document.xml": b"<w:document"}), id="docx_broken_xml"),
    ],
)
def test_corrupt_file_error_is_chinese(filename, content):
    with pytest.raises(UnsupportedFileError) as exc:
        _upload(filename, content)
    assert re.search(r"[一-鿿]", str(exc.value))
    assert "无法读取" in str(exc.value)


def _fail_fitz_open(monkeypatch, exc):
    def boom(*args, **kwargs):
        raise exc
    monkeypatch.setattr(fitz, "open", boom)


def _fail_docx_open(monkeypatch, exc):
    def boom(*args, **kwargs):
        raise exc
    monkeypatch.setattr(docx, "Document", boom)


def _fail_file_store(monkeypatch, exc):
    def boom(*args, **kwargs):
        raise exc
    monkeypatch.setattr(file_parser.file_store, "put", boom)


# 磁盘写满、内存不足是服务器的问题，不是律师的文件坏了：照原样抛出，不能说成「文件可能已损坏」
@pytest.mark.parametrize(
    "env_error",
    [OSError(errno.ENOSPC, "No space left on device"), MemoryError()],
    ids=["disk_full", "out_of_memory"],
)
@pytest.mark.parametrize(
    ("filename", "content", "fail"),
    [
        pytest.param("合同.pdf", b"%PDF-1.7", _fail_fitz_open, id="pdf_open"),
        pytest.param("合同.docx", b"PK", _fail_docx_open, id="docx_open"),
        # 扫描件暂存原件时写盘失败
        pytest.param("合同.pdf", _blank_pdf(), _fail_file_store, id="scanned_store"),
    ],
)
def test_environment_error_is_not_called_corrupt_file(monkeypatch, filename, content, fail, env_error):
    fail(monkeypatch, env_error)
    with pytest.raises(type(env_error)) as exc:
        _upload(filename, content)
    assert exc.value is env_error
    assert not isinstance(exc.value, UnsupportedFileError)
