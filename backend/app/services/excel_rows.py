# 读表格文件：取第一个非空工作表的所有行，支持 .xls（WPS / 老版 Excel）与 .xlsx。
# 原告信息表（branch_table.py）与起诉登记表（register_excel.py）的导入共用；认表头、规范化各自做。
from __future__ import annotations

import io
import re


def read_rows(filename: str, content: bytes) -> list[list[object]]:
    """第一个非空工作表的所有行；.xls 里的日期换成 datetime，与 .xlsx 一致。读不出时抛 ValueError（中文原因）。"""
    lower = filename.lower()
    try:
        if lower.endswith(".xls"):
            import xlrd

            book = xlrd.open_workbook(file_contents=content)
            for sheet in book.sheets():
                if sheet.nrows:
                    return [
                        [
                            xlrd.xldate_as_datetime(c.value, book.datemode)
                            if c.ctype == xlrd.XL_CELL_DATE
                            else c.value
                            for c in sheet.row(r)
                        ]
                        for r in range(sheet.nrows)
                    ]
            return []
        if lower.endswith(".xlsx"):
            from openpyxl import load_workbook

            book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            for sheet in book.worksheets:
                rows = [list(r) for r in sheet.iter_rows(values_only=True)]
                if any(any(c not in (None, "") for c in r) for r in rows):
                    return rows
            return []
    except Exception as e:  # 损坏文件、加密文件等：给出明确中文错误，不静默失败
        raise ValueError(f"无法读取表格文件：{e}") from e
    raise ValueError("仅支持 .xls 或 .xlsx 格式的表格")


def cell_text(value: object) -> str:
    text = "" if value is None else str(value).strip()
    # xlrd 把纯数字单元格读成浮点（如电话 83679974.0），去掉多余的 .0
    return text[:-2] if re.fullmatch(r"\d+\.0", text) else text
