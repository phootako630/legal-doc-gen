# 文字版验收报告的标识：逐页取设备代码、报告编号，归成「一份报告一项」，并指出哪几份文件里有报告没认出标识。
# 扫描报告退回按代码 / 编号计数时也用。扫描首页的标识见 acceptance_report.report_first_page_ids；
# 两边的标识放在一起用 acceptance_report.count_distinct_reports 数（#615）。确定性代码，可单测。
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

from app.services.acceptance_report import (
    REPORT_NO,
    FirstPageIds,
    balanced,
    has_report_label,
)

# 每台电梯唯一的设备代码、每台一份的报告编号，紧跟在标签后面的写法。
# 编号里可能带括号，如「WJ-TJ(3110)-2023-01211」（检验机构代号）；多出的空格怎么处理见 acceptance_report.REPORT_NO（#607）
_EQUIPMENT_CODE_RE = re.compile(r"设备代码\s*[:：]?\s*([0-9A-Za-z]{10,})")
_REPORT_NO_RE = re.compile(r"报告编号\s*[:：]\s*" + REPORT_NO)

# 有的 PDF 文字层不按版面顺序排，标签和值分开（#611）：标签在、紧跟着取不到时，到该页其他位置找。标签字间可能夹空格或换行
_CODE_LABEL_RE = re.compile(r"设\s*备\s*代\s*码")
_NO_LABEL_RE = re.compile(r"报\s*告\s*编\s*号")
_HEAD_RE = re.compile(r"设\s*备\s*品\s*种")  # 每份报告只有首页有这一栏
# 离开标签找设备代码只认 20 位数字（真实材料的写法），前后不能再连着字母、数字：不从更长的数字里截，
# 也就不会取到 18 位的统一社会信用代码
_LONE_CODE_RE = re.compile(r"(?<![0-9A-Za-z])[0-9]{20}(?![0-9A-Za-z])")
# 离开标签找报告编号：前后不能连着编号字符、「/」「_」或「7588.」这样的小数点，不从标准号、日期里截
_LONE_NO_RE = re.compile(
    r"(?<![0-9A-Za-z\-()（）/_])(?<![0-9]\.)" + REPORT_NO + r"(?![0-9A-Za-z\-()（）_]|[./][0-9A-Za-z])"
)
# 紧挨在别的编号栏后面的是那一栏的值（「产品编号：20G11234」），不当报告编号
_OTHER_LABEL_RE = re.compile(r"(?:编\s*号|代\s*码|号\s*码|型\s*号|证\s*号|合\s*同\s*号)[\s|｜:：]*$")
_OWN_LABEL_RE = re.compile(r"报\s*告\s*编\s*号[\s|｜:：]*$")

# 像编号：有年份，或 5 位以上连续数字，或括号里 4 位的检验机构代号。产品型号（「1000XX-EN」「HGE-1050-CO105」）都没有；
# 年份从 2010 起，免得把载重 2000 当成年份
_NO_LIKE_RE = re.compile(r"20[1-9][0-9]|[0-9]{5}|[(（][0-9]{4}[)）]")
# 整个值是别的东西：统一社会信用代码、手机号
_CREDIT_OR_PHONE_RE = re.compile(r"[159][1239][0-9]{6}[0-9A-Z]{10}|1[3-9][0-9]{9}")
# 整个值是设备代码、日期、检验规程（TSG T7001-2023）、许可证号（TS3310001-2025）的，不是报告编号；
# 规程号、许可证号每份报告都一样，当成编号会把几份数成一份
_NOT_REPORT_NO_RE = re.compile(
    r"[0-9]{20}|20[0-9]{2}-[0-9]{1,2}-[0-9]{1,2}|20[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])"
    r"|(?:TSG)?T[0-9]{4}-[0-9]{4}|TS[0-9]{7}-[0-9]{4}"
)


def is_report_no(no: str) -> bool:
    """标签后面的这个值像不像报告编号（#611：标签后面接的可能是产品型号）。括号不配对的没读完整，也不算。"""
    return bool(
        _NO_LIKE_RE.search(no)
        and balanced(no)
        and not _CREDIT_OR_PHONE_RE.fullmatch(no)
        and not _NOT_REPORT_NO_RE.fullmatch(no)
    )


def _is_labelled_code(code: str) -> bool:
    """标签后面的这个值像不像设备代码：前 4 位是设备基本代码，都是数字；产品型号、信用代码、手机号不算。"""
    return code[:4].isdecimal() and not _CREDIT_OR_PHONE_RE.fullmatch(code)


@dataclass
class _Page:
    text: str
    is_head: bool  # 报告首页
    codes: list[str]
    nos: list[str]  # 紧跟标签取到的
    found_no: str | None = None  # 离开标签、在该页其他位置找到的


@dataclass
class ReportGap:
    """一份文件里有报告没认出标识：filename 是哪份，detail 是数量对比（给律师看），缺的是设备代码还是两样都缺。"""

    filename: str
    detail: str
    without_code: bool  # 有报告只认出编号、没认出设备代码（台数按设备代码数，这份没算进去，#209）
    without_any: bool  # 有报告设备代码、报告编号都没认出（#611）


class TextReports(NamedTuple):
    by_code: bool  # 按设备代码计数；为假时按报告编号
    ids: list[FirstPageIds]  # 算进台数的报告，一份一项
    gaps: list[ReportGap]


@dataclass
class _File:
    name: str
    pages: list[_Page] = field(default_factory=list)

    def codes(self) -> list[str]:
        return list(dict.fromkeys(c for p in self.pages for c in p.codes))

    def nos(self) -> list[str]:
        return list(dict.fromkeys(n for p in self.pages for n in _nos_of(p)))


def _nos_of(page: _Page) -> list[str]:
    return [*page.nos, *([page.found_no] if page.found_no else [])]


def _squeezed(m: re.Match[str]) -> str:
    """取到的值，去掉识别多出的空格（同 acceptance_report.find_report_nos）。"""
    return "".join(m[1].split())


def _labelled(value_re: re.Pattern[str], label_re: re.Pattern[str], text: str, following: str) -> list[str]:
    """
    紧跟标签的值。标签在页末、值在下一页开头的也算，但下一页自己有这个标签的不接：
    文字层乱序时标签常排在页末，下一页开头是另一份报告的编号。
    """
    whole = text if label_re.search(following) else f"{text}\n{following}"
    return [_squeezed(m) for m in value_re.finditer(whole) if m.start() < len(text)]


def _page_codes(text: str, following: str) -> list[str]:
    """
    一页上的设备代码。紧跟标签的先要 20 位数字；没有时在该页找 20 位数字，个数不超过该页的报告份数才取
    （多出来的可能是防伪码，分不清哪个是），再没有才用标签后面其他写法的。
    """
    labelled = [c for c in _labelled(_EQUIPMENT_CODE_RE, _CODE_LABEL_RE, text, following) if _is_labelled_code(c)]
    if any(_LONE_CODE_RE.fullmatch(c) for c in labelled) or not _CODE_LABEL_RE.search(text):
        return labelled
    lone = list(dict.fromkeys(_LONE_CODE_RE.findall(text)))
    return lone if 0 < len(lone) <= max(1, len(_HEAD_RE.findall(text))) else labelled


def _read_file(f: dict) -> _File:
    texts = [p.get("text") or "" for p in f.get("pages") or []] or [f.get("text") or ""]
    return _File(
        f.get("filename", "验收报告"),
        [
            _Page(
                text,
                bool(_HEAD_RE.search(text)),
                _page_codes(text, following),
                [n for n in _labelled(_REPORT_NO_RE, _NO_LABEL_RE, text, following) if is_report_no(n)],
            )
            for text, following in zip(texts, [*texts[1:], ""])
        ],
    )


def _unexplained_heads(file: _File, ids_of: Callable[[_Page], list[str]]) -> list[_Page]:
    """
    没有标识的首页；标识可能印在封面等别的页上，只出现在非首页的标识够数时不算缺，返回空。
    ids_of 取一页的标识（设备代码或报告编号，看按哪样计数）。
    """
    lacking = [p for p in file.pages if p.is_head and not ids_of(p)]
    on_heads = {i for p in file.pages if p.is_head for i in ids_of(p)}
    elsewhere = {i for p in file.pages if not p.is_head for i in ids_of(p)} - on_heads
    return lacking if len(lacking) > len(elsewhere) else []


def _candidates(text: str) -> list[str]:
    """该页里像报告编号的写法。没有标签作依据，比标签后面的要求更严：还要带字母、至少 7 位数字，不紧挨在别的编号栏后面。"""
    if not _NO_LABEL_RE.search(text):
        return []
    out = []
    for m in _LONE_NO_RE.finditer(text):
        no, before = _squeezed(m), text[: m.start()]
        if (
            is_report_no(no)
            and re.search(r"[A-Za-z]", no)
            and len(re.findall(r"[0-9]", no)) >= 7
            and (_OWN_LABEL_RE.search(before) or not _OTHER_LABEL_RE.search(before))
        ):
            out.append(no)
    return list(dict.fromkeys(out))


def _find_missing_nos(files: list[_File]) -> None:
    """
    首页标签后面取不到报告编号、别的页上也没有的，到该页其他位置找（就地写进 found_no）。
    只有一个像编号的才取；有几个时，只取别处紧跟标签取到过的那个。
    文字不同的几张首页找到同一个编号时都不取：多半是每份报告都印的证书号之类，当成编号会把几份数成一份。
    """
    known = {n for f in files for p in f.pages for n in p.nos}
    found: list[tuple[_Page, str]] = []
    for page in (p for f in files for p in _unexplained_heads(f, lambda p: p.nos)):
        candidates = _candidates(page.text)
        sure = [n for n in candidates if n in known] or candidates
        if len(sure) == 1:
            found.append((page, sure[0]))
    texts = {("".join(page.text.split()), no) for page, no in found}
    times = Counter(no for _, no in texts)
    for page, no in found:
        if no in known or times[no] == 1:
            page.found_no = no


def _pair(file: _File) -> list[FirstPageIds]:
    """
    按设备代码计数时，一个代码一项，配上同一份报告的编号：只拍到编号的扫描件靠它认出是哪一份。
    同一页上各有一个的配成一对；代码、编号印在不同页的，剩下的编号不比剩下的代码多时按先后配
    （这些编号都属于已计数的报告，配错了次序不影响台数）；编号更多时说不清哪个编号的报告没认出代码，不配。
    """
    pairs: dict[str, str] = {}
    for page in file.pages:
        if len(page.codes) == 1 and len(_nos_of(page)) == 1:
            pairs.setdefault(page.codes[0], _nos_of(page)[0])
    codes = [c for c in file.codes() if c not in pairs]
    nos = [n for n in file.nos() if n not in pairs.values()]
    if len(nos) <= len(codes):
        pairs.update(zip(codes, nos))
    return [FirstPageIds(code, pairs.get(code)) for code in file.codes()]


def _gap(file: _File, by_code: bool, is_report: bool) -> ReportGap | None:
    """
    这份文件有没有报告没认出标识。逐份文件比，不把全部报告合起来比：甲文件只认出设备代码、乙文件只认出报告编号时，
    合起来一样多却少数了一台（#209）。
    """
    codes, nos = file.codes(), file.nos()
    if not codes and not nos:
        return ReportGap(file.name, "没认出设备代码和报告编号", False, True) if is_report else None
    heads = sum(p.is_head for p in file.pages)
    if not by_code:
        if not _unexplained_heads(file, _nos_of):
            return None
        return ReportGap(file.name, f"报告首页 {heads} 页、报告编号 {len(nos)} 个", False, True)
    # 统一全角 / 半角括号后再比：同一编号在封面与首页写法不一不算两份。有设备代码的页上离开标签找到的编号不可靠，不算
    distinct = {
        unicodedata.normalize("NFKC", n) for p in file.pages for n in (p.nos if p.codes else _nos_of(p))
    }
    lacking = _unexplained_heads(file, lambda p: p.codes)
    blank = [p for p in lacking if not _nos_of(p)]
    if len(distinct) > len(codes):
        detail = f"报告编号 {len(distinct)} 个、设备代码 {len(codes)} 个"
        return ReportGap(file.name, detail, True, bool(blank))
    if not lacking:
        return None
    detail = f"报告首页 {heads} 页、设备代码 {len(codes)} 个"
    return ReportGap(file.name, detail, len(lacking) > len(blank), bool(blank))


def read_text_reports(files: Sequence[dict]) -> TextReports:
    """
    几份带文字的验收报告里算进台数的报告，以及哪几份文件有报告没认出标识。
    只要有一个设备代码，就只按设备代码数，只认出报告编号的不加台数、由 gaps 提醒（#209）；一个设备代码都没有才按报告编号。
    一份报告常有好几页（封面、首页、结论页），标识可能只印在其中一页，按去重后的标识数，不按页。
    """
    read = [_read_file(f) for f in files]
    _find_missing_nos(read)
    by_code = any(f.codes() for f in read)
    ids = [i for f in read for i in (_pair(f) if by_code else [FirstPageIds(None, n) for n in f.nos()])]
    gaps = [
        _gap(file, by_code, has_report_label(f.get("pages") or [{"text": f.get("text")}])) for file, f in zip(read, files)
    ]
    return TextReports(by_code, ids, [g for g in gaps if g])
