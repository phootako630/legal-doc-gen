# 起诉登记表的 Excel 导入与导出（#392）。导入先比对、不保存：没登记过的新增，内容不同的列出差异由管理员确认，
# 从不删除。「状态」等系统自动填的列导出时带上，导入时忽略。
from __future__ import annotations

import asyncio
import io
import re
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Literal

from app.services.excel_rows import cell_text, read_rows
from app.services.register_match import (
    CN_TZ,
    STATUS_LABELS,
    Entry,
    EntryView,
    RegisterView,
    normalize_key,
    strip_invisible,
)
from app.services.register_people import Lawyers
from app.services.register_store import (
    EntryInput,
    RegisterError,
    clean_input,
    list_entries,
)

MAX_IMPORT_ROWS = 2000
# 解析上传的表格是长活，不占登录校验等短请求用的线程；一次解析一份，几份同时传也不叠加内存
_IMPORT_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="register-import")
FIELD_LABELS = {
    "defendant": "被告名称",
    "contract_no": "合同编号",
    "received_on": "收到邮件日期",
    "note": "备注",
    "assignee": "指派律师",
}
# 表头按关键词认：各人的写法略有出入（「买方名称」「合同号」「收件日期」）。排在前面的先找
_HEADER_KEYWORDS: dict[str, tuple[str, ...]] = {
    "defendant": ("被告名称", "被告", "买方", "客户名称", "公司名称"),
    "contract_no": ("合同编号", "合同号"),
    "received_on": ("收到邮件日期", "收到", "收件", "来件", "邮件日期", "邮件时间"),
    "note": ("备注",),
    # 不认「经办律师」：导出的文件里那一列是系统按实际发起案件的人填的
    "assignee": ("指派律师", "承办律师", "分配律师"),
}
# 含这些字样的列不是要找的：「原告公司名称」「被告地址」「原合同编号」「是否收到原件」「收件人」「原承办律师」「变更前承办律师」。
# 指派律师不能只排除「原」：「原告承办律师」要认
_NOT_HEADER: dict[str, tuple[str, ...]] = {
    "defendant": ("原告", "地址", "电话", "代表", "联系"),
    "contract_no": ("原合同",),
    "received_on": ("是否", "原件", "收件人"),
    "note": (),
    "assignee": (
        "原指派", "原承办", "原分配", "前指派", "前承办", "前分配", "变更前", "(原)", "（原）",
        "电话", "联系", "日期", "时间",
    ),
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
    assignee_unclear: bool = False  # 表格里写的指派律师认不准，也不是这条现在指派的人


@dataclass
class ImportRow:
    """
    表格里的一行。add：没登记过；update：同一编号同一天登记过一条、内容不同；same：一模一样，不用动；error：不能导入。
    choose：由管理员选。编号登记过但收到日期不同，可能是日期写错，也可能是再次要求起诉；或同一天登记过几条，
    看不出改的是哪一条。
    assignee_text：表格里写的指派律师认不准是哪个账号（对不上、对上几个，或已停用），要管理员选；空为不用选。
    can_add：可以选「新增一条」；同一编号同一天已有登记的不行，保存时会被拒绝。
    """

    row: int  # Excel 里的行号
    kind: RowKind
    values: EntryInput | None = None
    targets: list[ImportTarget] = field(default_factory=list)
    message: str = ""
    can_add: bool = False
    assignee_text: str | None = None


@dataclass
class _Parsed:
    """读出来的一行。assignee_text 是表格里写的指派律师，能认准的账号已填进 values.assignee。"""

    row: int
    values: EntryInput
    assignee_text: str

    @property
    def content(self) -> tuple[EntryInput, str]:
        """比两行内容是否相同：认不准的名字也要比。"""
        return self.values, "" if self.values.assignee else normalize_key(self.assignee_text)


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
    """
    各字段在第几列；认不全返回 None。先认与列名一字不差的（「被告」旁边还有「被告地址」时取前者），再认含关键词的；
    按关键词的先后找，不按列的左右。「当前承办律师」与「承办律师」一样，先去掉「当前」，免得当成「前承办律师」。
    """
    texts = [re.sub(r"\s+|当前|目前", "", cell_text(c)) for c in row]
    cols: dict[str, int] = {}
    for exact in (True, False):
        for key, words in _HEADER_KEYWORDS.items():
            for word in words:
                fits = (
                    i for i, t in enumerate(texts)
                    if i not in cols.values()
                    and (t == word if exact else word in t and not any(n in t for n in _NOT_HEADER[key]))
                )
                if key not in cols and (idx := next(fits, None)) is not None:
                    cols[key] = idx
    return cols if {"defendant", "contract_no", "received_on"} <= cols.keys() else None


def _changes(entry: Entry, new: EntryInput, lawyers: Lawyers) -> list[tuple[str, str, str]]:
    def shown(key: str, value: object) -> str:
        if key == "assignee":
            return lawyers.label(str(value)) if value else ""
        return str(value)

    return [
        (label, shown(key, getattr(entry, key)), shown(key, getattr(new, key)))
        for key, label in FIELD_LABELS.items()
        if getattr(entry, key) != getattr(new, key)
    ]


def _target(entry: Entry, data: _Parsed, lawyers: Lawyers) -> ImportTarget:
    # 写的就是现在指派的人（含已停用的、与别人同名的），算没改
    kept = entry.assignee is not None and lawyers.is_written_as(entry.assignee, data.assignee_text)
    # 表格里备注、指派律师留空不等于要删掉已有的：导入只补充
    merged = replace(
        data.values,
        note=data.values.note or entry.note,
        assignee=entry.assignee if kept else data.values.assignee or entry.assignee,
    )
    unclear = bool(data.assignee_text) and not kept and data.values.assignee is None
    changes = _changes(entry, merged, lawyers)
    return ImportTarget(entry.id, entry.version, entry.received_on, merged, changes, unclear)


def _compare(data: _Parsed, registered: list[Entry], lawyers: Lawyers) -> ImportRow:
    """registered 是编号相同的已有登记。"""
    row, values = data.row, data.values
    unclear = data.assignee_text if data.assignee_text and values.assignee is None else None
    targets = [_target(e, data, lawyers) for e in registered]
    if not targets:
        return ImportRow(row, "add", values, can_add=True, assignee_text=unclear)
    same_day = [t for t in targets if t.received_on == values.received_on]
    if any(not t.changes and not t.assignee_unclear for t in same_day):
        return ImportRow(row, "same", values)
    if len(same_day) == 1:
        [target] = same_day
        return ImportRow(
            row, "update", values, same_day, assignee_text=unclear if target.assignee_unclear else None
        )
    # 同一天有几条时不按其余的行去猜：备注留空的行对哪条都算没改，猜错了就改到另一条上
    return ImportRow(row, "choose", values, targets, can_add=not same_day, assignee_text=unclear)


def compare_file(
    filename: str, content: bytes, existing: list[Entry], lawyers: Lawyers
) -> list[ImportRow]:
    """逐行与已有登记比对，不保存。认不出表头时抛 ValueError。"""
    rows = read_rows(filename, content)
    for i, header in enumerate(rows[:10]):  # 表头一般在前几行（上面可能有标题行）
        cols = _match_header(header)
        if cols is not None:
            break
    else:
        raise ValueError("未找到表头：表格需包含「被告名称」「合同编号」「收到邮件日期」三列")

    result: list[ImportRow] = []
    parsed: list[_Parsed] = []
    for n, data in enumerate(rows[i + 1 :], start=i + 2):
        cells = {k: data[c] if c < len(data) else None for k, c in cols.items()}
        if not any(cell_text(v) for v in cells.values()):
            continue
        if len(result) + len(parsed) == MAX_IMPORT_ROWS:  # 只计有内容的行：表格后面常有只带格式的空行
            raise ValueError(f"一次最多导入 {MAX_IMPORT_ROWS} 行，请分几次导入")
        assignee_text = strip_invisible(_text(cells.get("assignee"))).strip()
        try:
            values = clean_input(
                EntryInput(
                    _text(cells["defendant"]),
                    _text(cells["contract_no"]),
                    _parse_date(cells["received_on"]),
                    _text(cells.get("note")),
                    lawyers.find(assignee_text),
                )
            )
            parsed.append(_Parsed(n, values, assignee_text))
        except RegisterError as exc:
            result.append(ImportRow(n, "error", message=str(exc)))

    by_no: dict[str, list[Entry]] = defaultdict(list)
    for e in existing:
        by_no[normalize_key(e.contract_no)].append(e)
    keys = {p.row: (normalize_key(p.values.contract_no), p.values.received_on) for p in parsed}
    contents = {p.row: p.content for p in parsed}
    compared = [_compare(p, by_no.get(keys[p.row][0], []), lawyers) for p in parsed]
    # 同一编号同一天可以有几条登记，表格里的行（含没改的）不能比登记多；没登记过的只新增一条。没改的先算
    used: dict[tuple[str, date], list[ImportRow]] = defaultdict(list)
    for r in sorted(compared, key=lambda r: r.kind != "same"):
        rows_before = used[keys[r.row]]
        same_day = sum(e.received_on == r.values.received_on for e in by_no.get(keys[r.row][0], []))
        if r.kind == "same" or len(rows_before) < max(same_day, 1):
            rows_before.append(r)
            result.append(r)
        elif contents[r.row] not in [contents[b.row] for b in rows_before]:
            message = (
                f"合同编号、收到日期相同的登记只有 {same_day} 条，表格里的行更多，请删去多余的"
                if same_day > 1
                else f"与第 {rows_before[0].row} 行的合同编号、收到日期相同，但内容不同，请只留一行"
            )
            result.append(ImportRow(r.row, "error", message=message))
    return sorted(result, key=lambda r: r.row)


async def compare_upload(filename: str, content: bytes) -> list[ImportRow]:
    """compare_file 与登记库里现有的比对，在 _IMPORT_POOL 里跑。"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        _IMPORT_POOL, lambda: compare_file(filename, content, list_entries(), Lawyers.load())
    )


def _time_text(ts: float | None) -> str:
    return datetime.fromtimestamp(ts, CN_TZ).strftime("%Y-%m-%d %H:%M") if ts else ""


def _handler(view: EntryView, lawyers: Lawyers) -> str:
    owner = view.case.owner if view.case else None
    return lawyers.label(owner) if owner else ""


def _assignee(view: EntryView, lawyers: Lawyers) -> str:
    return lawyers.label(view.entry.assignee) if view.entry.assignee else ""


# 导出的列：表头、宽度、取值。FIELD_LABELS 里的几列能再导入，其余是系统填的
EXPORT_COLUMNS: list[tuple[str, int, Callable[[EntryView, Lawyers], str]]] = [
    (FIELD_LABELS["defendant"], 40, lambda v, _: v.entry.defendant),
    (FIELD_LABELS["contract_no"], 20, lambda v, _: v.entry.contract_no),
    (FIELD_LABELS["received_on"], 16, lambda v, _: v.entry.received_on.isoformat()),
    (FIELD_LABELS["assignee"], 14, _assignee),
    ("状态", 16, lambda v, _: STATUS_LABELS[v.status]),
    ("经办律师", 14, _handler),
    ("开始时间", 18, lambda v, _: _time_text(v.case.started_at if v.case else None)),
    ("起诉状生成时间", 18, lambda v, _: _time_text(v.case.generated_at if v.case else None)),
    (FIELD_LABELS["note"], 40, lambda v, _: v.entry.note),
]


def export_rows(view: RegisterView, ids: list[str], lawyers: Lawyers) -> list[list[str]]:
    """ids 这些登记的导出内容，按 ids 的顺序；已删除的跳过。"""
    by_id = {v.entry.id: v for v in view.entries}
    return [[text(by_id[i], lawyers) for _, _, text in EXPORT_COLUMNS] for i in ids if i in by_id]


def to_xlsx(rows: list[list[str]]) -> bytes:
    """
    导出为 .xlsx；rows 的各列与 EXPORT_COLUMNS 对应。单元格里写不进的字符先去掉：openpyxl 遇到会抛异常，
    异常信息带着原文，会随堆栈进容器日志。
    """
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = "起诉登记表"
    sheet.append([label for label, _, _ in EXPORT_COLUMNS])
    for r, row in enumerate(rows, start=2):
        for c, text in enumerate(row, start=1):
            safe = ILLEGAL_CHARACTERS_RE.sub("", strip_invisible(text, keep="\n\t"))
            cell = sheet.cell(row=r, column=c, value=safe)
            cell.data_type = "s"  # 一律按文字写：以 = 开头的内容不当公式执行
    for col, (_, width, _) in enumerate(EXPORT_COLUMNS, start=1):
        sheet.column_dimensions[get_column_letter(col)].width = width
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()
