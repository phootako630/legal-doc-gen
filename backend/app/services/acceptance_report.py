# 验收报告的字段提取：批准日期（取最晚）、安装地点（取第一份）等；文字版报告、扫描件 OCR 后的报告都用。确定性代码，可单测。
#
# 律师规则：验收日期取检验报告的批准 / 盖章日期，多份取最晚一批（确认单第 10 题）。
# 文字版报告直接用文字层；扫描报告（常是手机拍照）没有文本层，按需 OCR 后用这里的规则取值，不再交给 LLM 猜。
from __future__ import annotations

import re

from app.services.validators import DATE_PATTERN, date_from_match

# 「批  准：…  日期：2022年12月26日」；OCR 常把表格拆成「| 批准 | … | 日期：… |」
_APPROVED_DATE_RE = re.compile(r"批\s*准[\s\S]{0,40}?" + DATE_PATTERN)
# 「| 安装地点 | 某某市某某路XX号1栋 | 使用登记证编号 | / |」或「安装地点：……」
_INSTALL_ADDRESS_RE = re.compile(r"安装地点[\s|｜:：]*([^|｜\n]{4,60}?)\s*(?:[|｜\n]|使用登记|$)")


# OCR 输出格式不固定：markdown 表格（含 **粗体**）或 HTML 表格。取值前统一成「标签 值」的纯文本
_TAG_RE = re.compile(r"<[^>]+>")
# 每份监督检验报告的首页才有「设备品种」栏（后续页没有）：按首页数报告份数
_FIRST_PAGE_RE = re.compile(r"设备品种")
# 文字版报告里的「设备品种」「设备代码」栏：文字层的字间可能夹空格或换行。只用来认一份文件是不是报告，
# 扫描报告按页计数仍用 _FIRST_PAGE_RE
_REPORT_LABEL_RE = re.compile(r"设\s*备\s*(?:品\s*种|代\s*码)")


def _plain(text: str) -> str:
    # 单元格内换行（<br>）直接拼接；其余标签当作单元格分隔符
    text = re.sub(r"<br\s*/?>", "", text or "", flags=re.IGNORECASE)
    text = _TAG_RE.sub(" | ", text).replace("**", "")
    return re.sub(r"[ \t]+", " ", text)


def has_report_label(pages: list[dict]) -> bool:
    """文字版材料里有没有监督检验报告的「设备品种」或「设备代码」栏；都没有的（如单独的附表）不当作报告。"""
    return any(_REPORT_LABEL_RE.search(_plain(page.get("text") or "")) for page in pages)


# 首页上的设备代码（每台电梯唯一）/ 报告编号：合并版与单份报告同时上传时据此去重
# 编号须读完整：后面紧跟的不能还是编号字符（防止把 TJ2024(001) 截成 TJ2024 当标识，#81 评审）
# 标签与编号之间可能夹引号：OCR 有时把首页返回成 JSON（「"报告编号": "TXSH…"」），读不到编号的首页会被
# 当成另一份报告重复计数（新案卷核对：同一份报告的封面与第 2 页数成两台）
_FIRST_PAGE_DEVICE_RE = re.compile(r"设备代码[\s|｜:：\"'“”‘’]*([0-9A-Za-z]{10,})(?![0-9A-Za-z])")
_FIRST_PAGE_REPORT_NO_RE = re.compile(
    r"报告编号[\s|｜:：\"'“”‘’]*([0-9A-Za-z\-()（）]{6,})(?![0-9A-Za-z\-()（）])"
)


def _balanced(s: str) -> bool:
    return s.count("(") + s.count("（") == s.count(")") + s.count("）")


def report_first_page_ids(pages: list[dict]) -> list[frozenset[str]]:
    """
    每个报告首页的标识集合：设备代码与报告编号都留着（同一份报告的另一张照片可能只拍到其中一个，
    #81 评审），都读不到（照片裁掉）为空集合，照常计数。括号不配对等读不完整的编号不当标识。
    律师新案例：「验收报告.pdf」是 5 份单份报告的合并版，与单份报告同时上传会把首页数成 10 份。
    """
    ids: list[frozenset[str]] = []
    for page in pages:
        text = _plain(page.get("text") or "")
        if not _FIRST_PAGE_RE.search(text):
            continue
        keys = set()
        if m := _FIRST_PAGE_DEVICE_RE.search(text):
            keys.add(f"设备代码:{m.group(1)}")
        if (m := _FIRST_PAGE_REPORT_NO_RE.search(text)) and _balanced(m.group(1)):
            keys.add(f"报告编号:{m.group(1)}")
        ids.append(frozenset(keys))
    return ids


def _approved_dates(page: dict) -> list[tuple[int, int, int]]:
    """一页里「批准」后的各个日期；没有这一天的（2 月 31 日）算没读到。"""
    found = (date_from_match(m) for m in _APPROVED_DATE_RE.finditer(_plain(page.get("text") or "")))
    return [ymd for ymd in found if ymd]


def latest_approved_date(pages: list[dict]) -> tuple[str, int | None] | None:
    """各页「批准」后的日期取最晚一个，返回 (「2022年12月26日」, 页码)；取不到返回 None。"""
    best: tuple[tuple[int, int, int], int | None] | None = None
    for page in pages:
        for ymd in _approved_dates(page):
            if best is None or ymd > best[0]:
                best = (ymd, page.get("page"))
    if best is None:
        return None
    (y, mo, d), page_no = best
    return f"{y}年{mo}月{d}日", page_no


def first_install_address(pages: list[dict]) -> tuple[str, int | None] | None:
    """第一份报告的「安装地点」，返回 (地址, 页码)；取不到返回 None。"""
    for page in pages:
        m = _INSTALL_ADDRESS_RE.search(_plain(page.get("text") or ""))
        if m:
            addr = re.sub(r"\s+", "", m.group(1)).strip("：:")
            if addr and addr != "/":
                return addr, page.get("page")
    return None


def first_pages_without_date(pages: list[dict]) -> int:
    """报告首页里没读到「批准」日期的页数（照片裁边、OCR 截断）：最晚日期可能漏掉这几份。"""
    return sum(
        1
        for page in pages
        if _FIRST_PAGE_RE.search(_plain(page.get("text") or ""))
        and not _approved_dates(page)
    )
