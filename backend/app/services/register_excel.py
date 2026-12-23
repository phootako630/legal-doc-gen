# 起诉登记表的 Excel 导入与导出（#392）。导入先比对、不保存：没登记过的新增，内容不同的列出差异由管理员确认，
# 从不删除。「状态」等系统自动填的列导出时带上，导入时忽略。
from __future__ import annotations

import io
import re
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Literal

from app.services.excel_rows import cell_text, read_rows
from app.services.register_match import Entry, normalize_key, strip_invisible
from app.services.register_store import EntryInput, RegisterError, clean_input

MAX_IMPORT_ROWS = 2000
# 导出的列（表头 → 宽度）。前三列和备注能再导入，其余是系统填的
EXPORT_COLUMNS: list[tuple[str, int]] = [
    ("被告名称", 40),
    ("合同编号", 20),
    ("收到邮件日期", 16),
    ("状态", 16),
    ("经办律师", 14),
    ("开始时间", 18),
    ("生成时间", 18),
    ("备注", 40),
]
FIELD_LABELS = {
    "defendant": "被告名称",
    "contract_no": "合同编号",
    "received_on": "收到邮件日期",
    "note": "备注",
}
# 表头按关键词认：各人的写法略有出入（「买方名称」「合同号」「收件日期」）
_HEADER_KEYWORDS: dict[str, tuple[str, ...]] = {
    "defendant": ("被告", "买方", "客户名称", "公司名称"),
    "contract_no": ("合同编号", "合同号"),
    "received_on": ("收到", "收件", "来件", "邮件日期", "邮件时间"),
    "note": ("备注",),
}
_DATE_RE = re.compile(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?")

# .xlsx 里的控制字符写成 _x000B_ 这样，读出来仍是这串文字
_ESCAPED_CONTROL_RE = re.compile(r"_x00([01][0-9A-Fa-f])_")

RowKind = Literal["add", "update", "choose", "same", "error"]


@dataclass
class ImportTarget:
    """可以更新的已有登记，以及更新后会改什么（字段, 原值, 新值）。"""

    entry_id: str
    version: int
    received_on: date
    values: EntryInput
    changes: list[tuple[str, str, str]]


@dataclass
class ImportRow:
    """
    表格里的一行。add：没登记过；update：同一编号同一天登记过、内容不同；choose：编号登记过但收到日期不同，
    可能是日期写错，也可能是再次要求起诉，由管理员选；same：一模一样，不用动；error：不能导入。
    """

    row: int  # Excel 里的行号
    kind: RowKind
    values: EntryInput | None = None
    targets: list[ImportTarget] = field(default_factory=list)
    message: str = ""


def _text(value: object) -> str:
    """单元格文字；转义的控制字符还原成原字符，交给 clean_input 一并去掉。"""
    return _ESCAPED_CONTROL_RE.sub(lambda m: chr(int(m[1], 16)), cell_text(value))


def _parse_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = cell_text(value)
    if not text:
        raise RegisterError("缺少收到邮件日期")
    m = _DATE_RE.fullmatch(text)
    if m:
        with suppress(ValueError):  # 2 月 30 日这类不存在的日期
            return date(*map(int, m.groups()))
    raise RegisterError(f"收到邮件日期「{text}」看不懂，请写成 2026-12-23 这样")


def _match_header(row: list[object]) -> dict[str, int] | None:
    cols: dict[str, int] = {}
    for idx, cell in enumerate(row):
        text = re.sub(r"\s+", "", cell_text(cell))
        for key, words in _HEADER_KEYWORDS.items():
            if key not in cols and any(w in text for w in words):
                cols[key] = idx
                break
    return cols if {"defendant", "contract_no", "received_on"} <= cols.keys() else None


def _changes(entry: Entry, new: EntryInput) -> list[tuple[str, str, str]]:
    return [
        (label, str(getattr(entry, key)), str(getattr(new, key)))
        for key, label in FIELD_LABELS.items()
        if getattr(entry, key) != getattr(new, key)
    ]


def _target(entry: Entry, values: EntryInput) -> ImportTarget:
    # 表格里备注留空不等于要删掉已有的备注：导入只补充
    merged = replace(values, note=values.note or entry.note)
    return ImportTarget(entry.id, entry.version, entry.received_on, merged, _changes(entry, merged))


def _compare(row: int, values: EntryInput, existing: list[Entry]) -> ImportRow:
    key = normalize_key(values.contract_no)
    targets = [_target(e, values) for e in existing if normalize_key(e.contract_no) == key]
    if not targets:
        return ImportRow(row, "add", values)
    same_day = [t for t in targets if t.received_on == values.received_on]
    if any(not t.changes for t in same_day):
        return ImportRow(row, "same", values)
    if len(same_day) == 1:
        return ImportRow(row, "update", values, same_day)
    return ImportRow(row, "choose", values, targets)


def compare_file(filename: str, content: bytes, existing: list[Entry]) -> list[ImportRow]:
    """逐行与已有登记比对，不保存。认不出表头时抛 ValueError。"""
    rows = read_rows(filename, content)
    for i, header in enumerate(rows[:10]):  # 表头一般在前几行（上面可能有标题行）
        cols = _match_header(header)
        if cols is not None:
            break
    else:
        raise ValueError("未找到表头：表格需包含「被告名称」「合同编号」「收到邮件日期」三列")
    if len(rows) - i - 1 > MAX_IMPORT_ROWS:
        raise ValueError(f"一次最多导入 {MAX_IMPORT_ROWS} 行，请分几次导入")

    result: list[ImportRow] = []
    seen: dict[tuple[str, date], tuple[int, EntryInput]] = {}
    for n, data in enumerate(rows[i + 1 :], start=i + 2):
        cells = {k: data[c] if c < len(data) else None for k, c in cols.items()}
        if not any(cell_text(v) for v in cells.values()):
            continue
        try:
            values = clean_input(
                EntryInput(
                    _text(cells["defendant"]),
                    _text(cells["contract_no"]),
                    _parse_date(cells["received_on"]),
                    _text(cells.get("note")),
                )
            )
        except RegisterError as exc:
            result.append(ImportRow(n, "error", message=str(exc)))
            continue
        key = (normalize_key(values.contract_no), values.received_on)
        if key in seen:
            first, before = seen[key]
            if before != values:
                message = f"与第 {first} 行的合同编号、收到日期相同，但内容不同，请只留一行"
                result.append(ImportRow(n, "error", message=message))
            continue
        seen[key] = (n, values)
        result.append(_compare(n, values, existing))
    return result


def to_xlsx(rows: list[list[str]]) -> bytes:
    """
    导出为 .xlsx；rows 的各列与 EXPORT_COLUMNS 对应。单元格里写不进的字符先去掉：openpyxl 遇到会抛异常，
    异常信息带着原文，会随堆栈进容器日志。
    """
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    book = Workbook()
    sheet = book.active
    sheet.title = "起诉登记表"
    sheet.append([label for label, _ in EXPORT_COLUMNS])
    for r, row in enumerate(rows, start=2):
        for c, text in enumerate(row, start=1):
            safe = ILLEGAL_CHARACTERS_RE.sub("", strip_invisible(text, keep="\n\t"))
            cell = sheet.cell(row=r, column=c, value=safe)
            cell.data_type = "s"  # 一律按文字写：以 = 开头的内容不当公式执行
    for col, (_, width) in zip("ABCDEFGH", EXPORT_COLUMNS):
        sheet.column_dimensions[col].width = width
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()
