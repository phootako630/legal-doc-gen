# 出处文字里的 OCR / 扫描标记（#205）：判断字段是不是扫描识别来的、要不要标待核实。
#
# 只认系统或模型在出处里写的标记（如「（OCR识别，请核实）」「扫描验收报告」），不认《文件名》：
# 文件名本身常含「扫描件」「(OCR)」，文字版材料也会被误标待核实。判断前先去掉书名号括起的文件名。
# 前端同口径见 frontend/src/lib/ocr-source.ts；结构化的 channel == "ocr" 由调用方另行判断。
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
