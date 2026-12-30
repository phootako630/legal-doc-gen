# 验收报告的字段提取：批准日期（取最晚）、安装地点（取第一份）等；文字版报告、扫描件 OCR 后的报告都用。确定性代码，可单测。
#
# 律师规则：验收日期取检验报告的批准 / 盖章日期，多份取最晚一批（确认单第 10 题）。
# 文字版报告直接用文字层；扫描报告（常是手机拍照）没有文本层，按需 OCR 后用这里的规则取值，不再交给 LLM 猜。
from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NamedTuple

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


def plain(text: str) -> str:
    """OCR 输出统一成纯文本（见 _TAG_RE）。文字层的文字不要用：「<」到「>」之间会被当成标签整段去掉。"""
    # 单元格内换行（<br>）直接拼接；其余标签当作单元格分隔符
    text = re.sub(r"<br\s*/?>", "", text or "", flags=re.IGNORECASE)
    text = _TAG_RE.sub(" | ", text).replace("**", "")
    return re.sub(r"[ \t]+", " ", text)


def has_report_label(pages: list[dict]) -> bool:
    """
    材料里有没有监督检验报告的「设备品种」或「设备代码」栏；都没有的（如单独的附表）不当作报告。
    直接在传入的文字上找：文字层经 plain 会丢掉「<」到「>」之间的栏目名；扫描件由调用方先经 plain 再传入。
    """
    return any(_REPORT_LABEL_RE.search(page.get("text") or "") for page in pages)


# 首页上的设备代码（每台电梯唯一）/ 报告编号：合并版与单份报告同时上传时据此去重
# 编号须读完整：括号也算编号字符（防止把 TJ2024(001) 截成 TJ2024 当标识，#81 评审），横杠旁多出的空格见 REPORT_NO
# 标签与编号之间可能夹引号：OCR 有时把首页返回成 JSON（「"报告编号": "TXSH…"」），读不到编号的首页会被
# 当成另一份报告重复计数（新案卷核对：同一份报告的封面与第 2 页数成两台）
_FIRST_PAGE_DEVICE_RE = re.compile(r"设备代码[\s|｜:：\"'“”‘’]*([0-9A-Za-z]{10,})(?![0-9A-Za-z])")
# 报告编号本身，扫描首页与文字版（text_report_ids._REPORT_NO_RE）共用，接在各自的「报告编号」标签后面，经 find_report_nos 取值。
# 识别时编号末尾的流水号前常多出空格（「XN-TJ-2023 -00036」「XN-TJ-2023 - 69866」），停在空格处的话，几份不同的报告会
# 截成同一个「XN-TJ-2023」（#607）。规则：编号遇到空格就停；只有横杠旁的空格后面是单独一段 4～6 位数字时才接上，只接一次，
# 后面跟「年」或「.6」「/6」的是日期，不接。
# 限 4～6 位：同一行后面的 1～3 位数字多是页码，接进来一份报告会数成几台。
# 代价：一个编号有几处空格、流水号是 1～3 位的仍会截短；后面恰好另有单独的 4～6 位数字（「- 2023」）时会接错。
# 换行处不接：下一行多是下一栏或页码
_GAP = r"[ \t\u3000\xa0]"
_NO_CHAR = r"[0-9A-Za-z\-()（）]"
REPORT_NO = (
    rf"({_NO_CHAR}{{6,}}(?:(?:{_GAP}+-{_GAP}*|(?<=-){_GAP}+)"
    rf"[0-9]{{4,6}}(?!{_NO_CHAR}|{_GAP}*年|[./]\d))?)"
)
# 编号停在年份（「XN-TJ-2023」）：多半是后面的流水号没读到，不同的报告会截成同一个
_YEAR_ONLY_RE = re.compile(r"(?<![0-9])20[0-9]{2}[)）\-]*$")
_FIRST_PAGE_REPORT_NO_RE = re.compile(r"报告编号[\s|｜:：\"'“”‘’]*" + REPORT_NO)


def find_report_nos(pattern: re.Pattern[str], text: str) -> list[str]:
    """按 pattern（标签 + REPORT_NO）取出文本里的报告编号，去掉识别多出的空格。"""
    return [re.sub(r"\s+", "", no) for no in pattern.findall(text)]


class FirstPageIds(NamedTuple):
    """一个报告首页上读到的标识（文字版是一份报告的，见 text_report_ids），读不到的为 None。"""

    device_code: str | None
    report_no: str | None


def balanced(s: str) -> bool:
    """括号配对；不配对的编号没读完整。"""
    return s.count("(") + s.count("（") == s.count(")") + s.count("）")


def report_first_page_ids(pages: list[dict]) -> list[FirstPageIds]:
    """
    每个报告首页的标识：设备代码与报告编号都留着（同一份报告的另一张照片可能只拍到其中一个，#81 评审），
    读不到的（照片裁掉）为 None。括号不配对等读不完整的编号不当标识。怎么据此去重见 count_distinct_reports。
    """
    ids: list[FirstPageIds] = []
    for page in pages:
        text = plain(page.get("text") or "")
        if not _FIRST_PAGE_RE.search(text):
            continue
        device = _FIRST_PAGE_DEVICE_RE.search(text)
        no = next(iter(find_report_nos(_FIRST_PAGE_REPORT_NO_RE, text)), None)
        ids.append(FirstPageIds(device.group(1) if device else None, no if no and balanced(no) else None))
    return ids


def count_distinct_reports(files: Sequence[Sequence[FirstPageIds]]) -> list[int]:
    """
    各份材料的标识里有几份此前没数过的报告（与 files 逐份对应，合计就是报告份数）。扫描件一个首页一项，文字版报告、
    认不出首页的扫描件一份报告一项（text_report_ids），放在一起数：同一份报告文字版、扫描件都上传时只算一份（#615）。
    律师新案例：「验收报告.pdf」是 5 份单份报告的合并版，与单份报告同时上传，不去重会数成 10 份。

    - 读到设备代码的按设备代码分：代码不同就是两份，报告编号相同也不算重复（编号可能没读全而截成一样，#607）
    - 只读到报告编号的：编号在某个读到设备代码的首页上出现过，就是那份报告的另一张照片，否则按编号分
    - 两样都没读到的照算一份

    先看完全部标识再分，照片的先后不影响合计：代码 1 + 编号 X、只有编号 X、只有代码 1 三张怎么排都是一份。
    """
    code_of_no: dict[str, str] = {}
    for ids in (ids for pages in files for ids in pages):
        if ids.device_code and ids.report_no:
            code_of_no.setdefault(ids.report_no, ids.device_code)
    seen: set[tuple[str, str]] = set()
    counts: list[int] = []
    for pages in files:
        new = 0
        for code, no in pages:
            code = code or code_of_no.get(no or "")
            key = ("设备代码", code) if code else ("报告编号", no) if no else None
            if key is None or key not in seen:
                new += 1
            if key:
                seen.add(key)
        counts.append(new)
    return counts


def doubtful_duplicates(files: Sequence[Sequence[FirstPageIds]]) -> list[bool]:
    """
    各份材料里有没有靠不住的重复（与 files 逐份对应）：只凭报告编号当成重复，编号又停在年份，可能是没读到流水号的另一份报告。
    count_distinct_reports 照样不计数，由调用方提醒律师。做法：不用这种编号再数一遍，多出来的就是只靠它认的。
    """
    without = [
        [ids._replace(report_no=None) if _YEAR_ONLY_RE.search(ids.report_no or "") else ids for ids in pages]
        for pages in files
    ]
    return [n < m for n, m in zip(count_distinct_reports(files), count_distinct_reports(without))]


def _approved_dates(page: dict) -> list[tuple[int, int, int]]:
    """一页里「批准」后的各个日期；没有这一天的（2 月 31 日）算没读到。"""
    found = (date_from_match(m) for m in _APPROVED_DATE_RE.finditer(plain(page.get("text") or "")))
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
        m = _INSTALL_ADDRESS_RE.search(plain(page.get("text") or ""))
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
        if _FIRST_PAGE_RE.search(plain(page.get("text") or ""))
        and not _approved_dates(page)
    )
