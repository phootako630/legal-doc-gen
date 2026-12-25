# 检查律师交回的 .docx（定稿，#452）并取出正文文字，用来核对是不是本案的。
#
# 文件是不可信输入：只当压缩包读，限制解压后的大小；正文用 expat 逐段读，遇到文档类型声明就拒绝，
# 所以不会展开实体、不读外部链接，更不运行宏。不用 python-docx：它要把所有部件载入内存，也读不到修订里新加的文字。
from __future__ import annotations

import io
import struct
import zipfile
import zlib
from xml.parsers import expat

from app.services.error_category import UnsupportedFileError
from app.services.file_parser import legacy_word_file, unreadable_file

MAX_MB = 20
_MB = 1024 * 1024
MAX_BYTES = MAX_MB * _MB
# 解压后的上限：合计（主要是图片）、单个要解析的 XML、部件个数。律师的文书通常只有几十 KB 文字
_MAX_UNPACKED = 100 * _MB
_MAX_XML = 20 * _MB
_MAX_PARTS = 5000

_OLE_MAGIC = b"\xd0\xcf\x11\xe0"  # 旧版 Office 文件，以及设了打开密码的 .docx
_CONTENT_TYPES = "[Content_Types].xml"
_MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_MACRO_TYPE = "application/vnd.ms-word.document.macroEnabled.main+xml"
# 按「接受全部修订」读：删掉的、移走前的不算；Fallback 是同一段内容给旧版软件看的副本
_SKIPPED = frozenset({"del", "moveFrom", "Fallback"})
# 不在文字里、另用标记写的字符；丢掉的话，前后的字会连成一串（编号后面换行的「2、」接成编号的一部分）
_MARKS = {"br": "\n", "cr": "\n", "tab": "\t", "noBreakHyphen": "-"}


class _Damaged(Exception):
    """压缩包或内部 XML 不合要求。"""


# NotImplementedError：压缩包写的解压版本太高、用了强加密；LookupError：缺部件（KeyError），或 XML 声明了不存在的编码
_UNREADABLE = (
    _Damaged, zipfile.BadZipFile, zlib.error, struct.error, expat.ExpatError, NotImplementedError, LookupError,
    ValueError, EOFError,
)


def docx_text(filename: str, content: bytes) -> str:
    """检查文件并返回正文文字（接受全部修订后的）；不能用的抛 UnsupportedFileError，附给律师看的说明。"""
    name = filename.lower()
    if name.endswith(".doc"):
        raise legacy_word_file(filename)
    if not name.endswith(".docx"):
        raise UnsupportedFileError(f"文件《{filename}》格式不支持：定稿只收 Word（.docx）文件")
    if len(content) > MAX_BYTES:
        raise UnsupportedFileError(
            f"文件《{filename}》超过 {MAX_MB} MB 的上限：请用 Word 或 WPS 打开，删去或压缩图片后再上传"
        )
    if content.startswith(_OLE_MAGIC):
        raise UnsupportedFileError(
            f"文件《{filename}》是旧版 Word 格式，或设了打开密码，系统读不了："
            "请用 Word 或 WPS 打开后「另存为」不带密码的 .docx 再上传"
        )
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            _check_size(filename, z)
            main = _main_part(filename, z)
            text = _body_text(z.read(main))
            if z.testzip() is not None:  # 逐个部件核对校验和：图片等损坏的也不收
                raise _Damaged
            return text
    except UnsupportedFileError:  # 上面已写明原因（它也是 ValueError，不能落到下面说成损坏）
        raise
    except _UNREADABLE as exc:
        raise unreadable_file(filename, exc) from exc


def _check_size(filename: str, z: zipfile.ZipFile) -> None:
    """按目录里写的大小判断。zipfile 读每个部件都不超过这个大小，写小了会对不上校验和，所以不用真的解压就能信。"""
    parts = z.infolist()
    xml = [i.file_size for i in parts if i.filename.lower().endswith((".xml", ".rels"))]
    if len(parts) > _MAX_PARTS or sum(i.file_size for i in parts) > _MAX_UNPACKED or max(xml, default=0) > _MAX_XML:
        raise UnsupportedFileError(
            f"文件《{filename}》解压后过大，系统没有接收：请用 Word 或 WPS 打开，删去大图片后「另存为」.docx 再上传"
        )
    # Word 文件只用这两种压缩方式，也不逐个部件加密
    if any(i.flag_bits & 1 or i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for i in parts):
        raise _Damaged


def _parser() -> expat.XMLParserType:
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True

    def refuse(*_args: object) -> None:
        raise _Damaged  # .docx 里不该有文档类型声明，有就是想定义实体

    parser.StartDoctypeDeclHandler = refuse
    return parser


def _local(name: str) -> str:
    return name.rpartition(" ")[2]


def _main_part(filename: str, z: zipfile.ZipFile) -> str:
    """正文在哪个部件；不是 Word 文档的（如改了扩展名的 .xlsx）算读不了。"""
    types: dict[str, str] = {}

    def start(name: str, attrs: dict[str, str]) -> None:
        kind = attrs.get("ContentType", "")
        if _local(name) == "Override":
            types.setdefault(kind, attrs.get("PartName", "").lstrip("/"))
        elif _local(name) == "Default" and attrs.get("Extension", "").lower() == "xml":
            types.setdefault(kind, "word/document.xml")

    parser = _parser()
    parser.StartElementHandler = start
    parser.Parse(z.read(_CONTENT_TYPES), True)
    if _MACRO_TYPE in types:
        raise UnsupportedFileError(
            f"文件《{filename}》带宏，系统不接收：请用 Word 或 WPS 打开后「另存为」不带宏的 .docx 再上传"
        )
    main = types.get(_MAIN_TYPE, "")
    if not main.endswith(".xml"):  # 别的扩展名没按 XML 的上限查过大小
        raise _Damaged
    return main


def _body_text(xml: bytes) -> str:
    """正文、表格、文本框里的文字，每段一行。"""
    out: list[str] = []
    skipped = 0  # 在不算的内容里第几层
    in_text = False

    def start(name: str, _attrs: dict[str, str]) -> None:
        nonlocal skipped, in_text
        local = _local(name)
        if skipped or local in _SKIPPED:
            skipped += 1
        elif local == "t":
            in_text = True
        elif local in _MARKS:
            out.append(_MARKS[local])

    def end(name: str) -> None:
        nonlocal skipped, in_text
        if skipped:
            skipped -= 1
            return
        local = _local(name)
        if local == "t":
            in_text = False
        elif local == "p":
            out.append("\n")

    def characters(data: str) -> None:
        if in_text and not skipped:
            out.append(data)

    parser = _parser()
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = characters
    parser.Parse(xml, True)
    return "".join(out)
