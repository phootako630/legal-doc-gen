# 出处文字里的 OCR / 扫描标记（#205）：判断字段是不是扫描识别来的、要不要标待核实。
#
# 只认系统或模型在出处里写的标记（如「（OCR识别，请核实）」「扫描验收报告」），不认《文件名》：
# 文件名本身常含「扫描件」「(OCR)」，文字版材料也会被误标待核实。判断前先去掉书名号括起的文件名。
# 前端 frontend/src/lib/ocr-source.ts 的 isOcrSource 只对应 is_ocr_src（审核页标待核实；「查看原件」不看出处文字，
# 按 CaseState.source_page_filenames 判断，#217）；前端没有 has_ocr_mark 的对应函数，通道和补标都在后端做。
# 结构化的 channel == "ocr" 由调用方另行判断。
#
# 两个函数分工不同，不能互换（#211 评审）：
# - is_ocr_src：查「OCR」或「扫描」（不分大小写），用于标待核实——审核页、起诉状、派生名称的风险提示、
#   签约日期 OCR 比对、eval 的状态判定。这些地方改动前就同时认「扫描」。
# - has_ocr_mark：只查「OCR」（区分大小写，同改动前），用于判断字段是否已带 OCR 标记、是否走 OCR 通道
#   （补标「（OCR识别，请核实）」、验收台数通道、签章页复核、run_log 的 ocr_keys）。系统自己写的
#   「扫描验收报告未识别」「扫描识别页数已达上限」「条款号按扫描页列表顺序推算」等提示含「扫描」二字，
#   意思是扫描件没读到、值其实来自文字版材料，不能当成 OCR 识别。
from __future__ import annotations

import re

# 书名号括起的文件名引用「《某合同.pdf》」；没闭合的书名号不当文件名，原样保留
_CITED_FILE_RE = re.compile(r"《[^》]*》")
_OCR_MARK_RE = re.compile(r"OCR|扫描", re.IGNORECASE)


def strip_cited_filenames(src: object) -> str:
    """去掉出处里的《文件名》，只留位置描述与系统标记。"""
    return _CITED_FILE_RE.sub("", str(src or ""))


def is_ocr_src(src: object) -> bool:
    """出处在《文件名》之外写了 OCR / 扫描（不分大小写）：字段来自扫描识别，待核实。"""
    return bool(_OCR_MARK_RE.search(strip_cited_filenames(src)))


def has_ocr_mark(src: object) -> bool:
    """出处在《文件名》之外带「OCR」标记（区分大小写）：已标 OCR 识别；只写了「扫描」的不算。"""
    return "OCR" in strip_cited_filenames(src)
