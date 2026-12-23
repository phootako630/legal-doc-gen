# 起诉状分段：把渲染好的全文（complaint_renderer 的输出）拆成带类型的段落，供 Word 导出与网页预览共用
#
# 「哪一行是什么」只在这里判断一次（#379）。模板的行序是固定的：标题 → 双方当事人 → 请求 → 事实和理由 → 此致
# → 受理机构 → 落款 → 日期，所以按「读到第几部分」判断，而不是逐行猜；填写值里出现「此致」之类的字样不会打乱分段。
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.services.complaint_renderer import FILL_CLOSE, FILL_OPEN

ParagraphKind = Literal[
    "title",  # 文书名
    "party",  # 原告 / 被告（申请人 / 被申请人）名称行
    "party_detail",  # 信用代码、负责人、住址等
    "heading",  # 「诉讼请求：」「事实和理由：」
    "claim",  # 各项请求
    "body",  # 事实和理由正文
    "salutation",  # 此致
    "addressee",  # 法院 / 仲裁机构
    "signature",  # 落款
    "date",  # 年 月 日
    "blank",  # 空行
]


@dataclass(frozen=True)
class Paragraph:
    kind: ParagraphKind
    # 保留填空标记 ⟦…⟧ 与缺失 / 冲突 / 待核实标记；⟦⟧ 在每段内成对
    text: str


# 以下几行都是模板的固定文字，不含填写值：整行匹配且行内没有填空标记才算
_PARTY_RE = re.compile(r"^(原告|被告|申请人|被申请人)：")
_CLAIMS_HEADING_RE = re.compile(r"^(诉讼请求|仲裁请求)：$")
_FACTS_HEADING_RE = re.compile(r"^事实和理由：$")
_SALUTATION_RE = re.compile(r"^此致$")
_DATE_RE = re.compile(r"^年\s+月\s+日$")


def _lines_with_balanced_fills(text: str) -> list[str]:
    """按行拆开，去掉空行；填写值跨行时，给每一行各自补上 ⟦⟧，保证高亮不漏、不串行。"""
    lines: list[str] = []
    inside = False
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = (FILL_OPEN if inside else "") + raw.strip()
        inside = line.rfind(FILL_OPEN) > line.rfind(FILL_CLOSE)
        if inside:
            line += FILL_CLOSE
        if line.replace(FILL_OPEN, "").replace(FILL_CLOSE, "").strip():
            lines.append(line)
    return lines


def split_paragraphs(text: str) -> list[Paragraph]:
    """把起诉状 / 仲裁申请书全文拆成带类型的段落；空行按版式重新加，不看原文里有没有。"""
    paras: list[Paragraph] = []
    section = "title"  # title → parties → claims → facts → addressee → signature

    def add(kind: ParagraphKind, line: str, blank_before: bool = False) -> None:
        if blank_before:
            paras.append(Paragraph("blank", ""))
        paras.append(Paragraph(kind, line))

    for line in _lines_with_balanced_fills(text):
        if section == "title":
            add("title", line)
            section = "parties"
        elif section == "parties" and _CLAIMS_HEADING_RE.match(line):
            add("heading", line, blank_before=True)
            section = "claims"
        elif section == "parties":
            is_party = bool(_PARTY_RE.match(line))
            add("party" if is_party else "party_detail", line, blank_before=is_party)
        elif section == "claims" and _FACTS_HEADING_RE.match(line):
            add("heading", line, blank_before=True)
            section = "facts"
        elif section == "claims":
            add("claim", line)
        elif section == "facts" and _SALUTATION_RE.match(line):
            add("salutation", line)
            section = "addressee"
        elif section == "facts":
            add("body", line)
        elif section == "addressee":
            add("addressee", line)
            section = "signature"
        elif _DATE_RE.match(line):
            add("date", line)
        else:
            add("signature", line, blank_before=paras[-1].kind == "addressee")
    return paras
