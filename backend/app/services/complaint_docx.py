# 起诉状 Word 导出：把分好段的文书（complaint_layout）排成原生 .docx
#
# 版式取自律师写好的诉状（#379）：仿宋 14 磅、固定行距 26 磅、无页眉、页脚「第 X 页 共 Y 页」。
# 律师主要用 WPS：缩进按「字符」设，律师改字号后仍是两个字；请求编号是普通文字，不用自动编号。
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from datetime import datetime

import docx
from docx.document import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX, WD_LINE_SPACING
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from docx.text.paragraph import Paragraph as DocxParagraph
from docx.text.run import Run

from app.services.complaint_layout import Paragraph, ParagraphKind
from app.services.complaint_renderer import (
    CONFLICT_CLOSE,
    CONFLICT_OPEN,
    FILL_CLOSE,
    FILL_OPEN,
    UNCERTAIN_MARK,
)

_CJK_FONT = "仿宋"
_LATIN_FONT = "Times New Roman"
_BODY_PT = 14
_LINE_PT = 26
_FOOTER_PT = 9


@dataclass(frozen=True)
class _Style:
    align: WD_ALIGN_PARAGRAPH = WD_ALIGN_PARAGRAPH.LEFT
    indent_chars: int = 0  # 首行缩进几个字
    bold: bool = False
    size_pt: int = _BODY_PT


_STYLES: dict[ParagraphKind, _Style] = {
    "title": _Style(align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=24),
    "party": _Style(bold=True),
    "party_detail": _Style(indent_chars=3),
    "heading": _Style(bold=True),
    "claim": _Style(indent_chars=2),
    "body": _Style(align=WD_ALIGN_PARAGRAPH.JUSTIFY, indent_chars=2),
    "salutation": _Style(indent_chars=2),
    "addressee": _Style(),
    "signature": _Style(align=WD_ALIGN_PARAGRAPH.RIGHT),
    "date": _Style(align=WD_ALIGN_PARAGRAPH.RIGHT),
    "blank": _Style(),
}

# 冲突标记总是占满整个填空值：连同 ⟦⟧ 一起匹配，值里自带的「】」不会被当成标记的结尾
_CONFLICT_RE = re.compile(
    f"{FILL_OPEN}{CONFLICT_OPEN}([^{FILL_CLOSE}]*){CONFLICT_CLOSE}{FILL_CLOSE}"
)
# XML 1.0 不允许的字符：填写值来自材料识别，混进一个就会让整份文件写不出来
_ILLEGAL_XML_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_FILL_RE = re.compile(f"{FILL_OPEN}([^{FILL_CLOSE}]*){FILL_CLOSE}")
_COURT_SUFFIX = "人民法院"


def _clean(text: str) -> str:
    """去掉审核阶段的提示字样（只给预览页看）和写不进 XML 的字符；【待补充】保留，留给律师手填。"""
    text = _CONFLICT_RE.sub(rf"{FILL_OPEN}\1{FILL_CLOSE}", text)
    # 待核实标记不一定在填空值开头，也可能一句里有几处（质保期句），全文替换
    return _ILLEGAL_XML_RE.sub("", text.replace(UNCERTAIN_MARK, ""))


def _segments(text: str) -> list[tuple[str, bool]]:
    """拆成（文字，是否填写值）的片段。"""
    parts = _FILL_RE.split(_clean(text))  # 奇数位是 ⟦…⟧ 里的填写值
    return [(part, i % 2 == 1) for i, part in enumerate(parts) if part]


def _add_run(p: DocxParagraph, text: str, size_pt: int) -> Run:
    run = p.add_run(text)
    run.font.size = Pt(size_pt)
    run.font.name = _LATIN_FONT
    fonts = run._r.get_or_add_rPr().get_or_add_rFonts()
    fonts.set(qn("w:eastAsia"), _CJK_FONT)
    # 引号、省略号等中英文共用的字符按中文字体显示
    fonts.set(qn("w:hint"), "eastAsia")
    return run


def _format(p: DocxParagraph, style: _Style) -> None:
    p.alignment = style.align
    fmt = p.paragraph_format
    fmt.space_before = fmt.space_after = Pt(0)
    fmt.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    fmt.line_spacing = Pt(_LINE_PT)
    if style.indent_chars:
        fmt.first_line_indent = Pt(_BODY_PT * style.indent_chars)
        # 按字符缩进优先于按磅值；磅值留给不认 firstLineChars 的软件
        p._p.get_or_add_pPr().get_or_add_ind().set(qn("w:firstLineChars"), str(style.indent_chars * 100))


def _add_text(p: DocxParagraph, para: Paragraph, style: _Style) -> None:
    for text, filled in _segments(para.text):
        pieces = [(text, False)]
        if para.kind == "addressee":
            # 律师写法：法院只在地名下划线，仲裁机构整个名称下划线
            place = text.removesuffix(_COURT_SUFFIX)
            pieces = [(place, True), (text[len(place) :], False)]
        for piece, underline in pieces:
            if not piece:
                continue
            run = _add_run(p, piece, style.size_pt)
            run.bold = style.bold or None
            run.underline = underline or None
            if filled:
                run.font.highlight_color = WD_COLOR_INDEX.YELLOW


def _add_field(p: DocxParagraph, code: str) -> None:
    """插入页码域；先写「1」占位，Word / WPS 打开时自动更新。"""
    for kind in ("begin", "instr", "separate", "text", "end"):
        run = _add_run(p, "1" if kind == "text" else "", _FOOTER_PT)
        if kind == "text":
            continue
        if kind == "instr":
            node = OxmlElement("w:instrText")
            node.set(qn("xml:space"), "preserve")
            node.text = f" {code} "
        else:
            node = OxmlElement("w:fldChar")
            node.set(qn("w:fldCharType"), kind)
        run._r.append(node)


def _setup_page(document: Document) -> None:
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin, section.bottom_margin = Cm(2.5), Cm(2.2)
    section.left_margin, section.right_margin = Cm(2.54), Cm(1.95)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_run(footer, "第 ", _FOOTER_PT)
    _add_field(footer, "PAGE")
    _add_run(footer, " 页 共 ", _FOOTER_PT)
    _add_field(footer, "NUMPAGES")
    _add_run(footer, " 页", _FOOTER_PT)


def _setup_defaults(document: Document) -> None:
    """默认字体改成与正文一致、语言设为中文：律师在文件里新打的字也是仿宋，断行按中文规则。"""
    normal = document.styles["Normal"]
    normal.font.name = _LATIN_FONT
    normal.font.size = Pt(_BODY_PT)
    r_pr = normal.element.get_or_add_rPr()
    r_pr.get_or_add_rFonts().set(qn("w:eastAsia"), _CJK_FONT)
    for lang in document.styles.element.iter(qn("w:lang")):
        lang.set(qn("w:eastAsia"), "zh-CN")
    for lang in document.settings.element.iter(qn("w:themeFontLang")):
        lang.set(qn("w:eastAsia"), "zh-CN")


def _setup_properties(document: Document, title: str, now: datetime) -> None:
    """清掉 python-docx 自带模板里的作者、说明、缩略图和软件信息（app.xml），文件会直接对外提交。"""
    core = document.core_properties
    core.title = title
    core.author = core.comments = core.last_modified_by = ""
    core.created = core.modified = now
    rels = document.part.package.rels
    unwanted = (RELATIONSHIP_TYPE.THUMBNAIL, RELATIONSHIP_TYPE.EXTENDED_PROPERTIES)
    for rel_id in [k for k, r in rels.items() if r.reltype in unwanted]:
        del rels[rel_id]


def build_complaint_docx(paragraphs: list[Paragraph], now: datetime) -> bytes:
    """把分好段的起诉状 / 仲裁申请书排成 docx，返回文件内容；now 为生成时间（带时区的 UTC）。"""
    document = docx.Document()
    _setup_defaults(document)
    _setup_page(document)
    title = next((_clean(p.text) for p in paragraphs if p.kind == "title"), "")
    _setup_properties(document, title.replace(" ", ""), now)
    for para in paragraphs:
        style = _STYLES[para.kind]
        p = document.add_paragraph()
        _format(p, style)
        _add_text(p, para, style)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
