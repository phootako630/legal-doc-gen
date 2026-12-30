# 文字版验收报告的标识：逐页取设备代码、报告编号，归成「一份报告一项」，并指出哪几份文件里有报告没认出标识、
# 或认出的编号可能不是报告编号。扫描报告退回按代码 / 编号计数时也用。
# 扫描首页的标识见 acceptance_report.report_first_page_ids；两边的标识放在一起用
# acceptance_report.count_distinct_reports 数（#615）。设备代码、报告编号在同一页上才算同一份报告的。
# 确定性代码，可单测。
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

from app.services.acceptance_report import (
    REPORT_NO,
    FirstPageIds,
    balanced,
    has_report_label,
    plain,
)

# 每台电梯唯一的设备代码、每台一份的报告编号，紧跟在标签后面的写法；设备代码中间可以隔着表格线（扫描件的表格）。
# 编号里可能带括号，如「WJ-TJ(3110)-2023-01211」（检验机构代号）；多出的空格怎么处理见 acceptance_report.REPORT_NO（#607）
_EQUIPMENT_CODE_RE = re.compile(r"设备代码[\s|｜:：]*([0-9A-Za-z]{10,})")
_REPORT_NO_RE = re.compile(r"报告编号\s*[:：]\s*" + REPORT_NO)

# 有的 PDF 文字层不按版面顺序排，标签和值分开（#611）：紧跟着标签取不到报告编号时，到该页其他位置找；设备代码不找，
# 防伪码、受理号也是 20 位数字，当成设备代码会数错台数。标签字间可能夹空格或换行
_CODE_LABEL_RE = re.compile(r"设\s*备\s*代\s*码")
_NO_LABEL_RE = re.compile(r"报\s*告\s*编\s*号")
_HEAD_RE = re.compile(r"设\s*备\s*品\s*种")  # 每份报告只有首页有这一栏，出现几次就算几份
# 离开标签、像电梯设备代码的 20 位数字（《特种设备目录》电梯类是 3100～3400 几类），前后不能再连着字母、数字。
# 只用来提醒（_same_code_groups），不当设备代码计数
_LONE_CODE_RE = re.compile(r"(?<![0-9A-Za-z])3[1-4][0-9]{18}(?![0-9A-Za-z])")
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
    heads: int  # 这一页有几份报告的首页（「设备品种」栏的个数）；Word 不分页，几份报告会在同一页里
    codes: list[str]  # 紧跟标签取到的
    nos: list[str]  # 紧跟标签取到的
    unlike_no: bool  # 「报告编号」后面取到了值，但不像编号
    found_nos: list[str] = field(default_factory=list)  # 离开标签、在该页其他位置找到的


@dataclass
class ReportGap:
    """
    一份文件里的台数可能不对：filename 是哪份，detail 是依据（多为数量对比，给律师看），以及可能不全的两种原因占哪样；
    都不占的是可能多算了（离开标签找到的编号，写法与其他文件的都不同）。
    """

    filename: str
    detail: str
    without_code: bool = False  # 有报告只认出编号、没认出设备代码（按设备代码数时没算进去，#209；按编号数时可能同一台数了两次，#611）
    without_any: bool = False  # 有报告设备代码、报告编号都没认出，或认出的编号靠不住（#611）


class TextReports(NamedTuple):
    by_code: bool  # 按设备代码计数；为假时按报告编号
    ids: list[FirstPageIds]  # 算进台数的报告，一份一项
    gaps: list[ReportGap]


def _nos_of(page: _Page) -> list[str]:
    return page.nos or page.found_nos


@dataclass
class _File:
    name: str
    pages: list[_Page]

    def codes(self) -> list[str]:
        return list(dict.fromkeys(c for p in self.pages for c in p.codes))

    def nos(self) -> list[str]:
        return list(dict.fromkeys(n for p in self.pages for n in _nos_of(p)))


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


def _read_file(f: dict) -> _File:
    """逐页取紧跟标签的标识，数出首页份数。扫描件的 OCR 文字先统一成纯文本（HTML 表格）。"""
    texts = [p.get("text") or "" for p in f.get("pages") or [f]]
    if f.get("is_scanned"):
        texts = [plain(t) for t in texts]
    pages = []
    for text, following in zip(texts, [*texts[1:], ""]):
        codes = _labelled(_EQUIPMENT_CODE_RE, _CODE_LABEL_RE, text, following)
        values = _labelled(_REPORT_NO_RE, _NO_LABEL_RE, text, following)
        nos = [n for n in values if is_report_no(n)]
        pages.append(_Page(
            text=text,
            heads=len(_HEAD_RE.findall(text)),
            codes=[c for c in codes if _is_labelled_code(c)],
            nos=nos,
            unlike_no=len(nos) < len(values),
        ))
    return _File(f.get("filename", "验收报告"), pages)


def _heads_without_no(file: _File) -> list[_Page]:
    """
    认出的报告编号比报告份数少的首页；编号可能印在封面等别的页上，只出现在非首页的编号够补上缺数时不算缺，返回空。
    """
    short = [(p, n) for p in file.pages if (n := p.heads - len(set(_nos_of(p)))) > 0]
    on_heads = {i for p in file.pages if p.heads for i in _nos_of(p)}
    elsewhere = {i for p in file.pages if not p.heads for i in _nos_of(p)} - on_heads
    return [p for p, _ in short] if sum(n for _, n in short) > len(elsewhere) else []


def _pages_by_id(found: list[tuple[_Page, list[str]]]) -> Counter[str]:
    """
    每个标识出现在几张内容不同的页上。内容只比字母数字串和其余单字，不计先后和空白：同一份报告重复上传，
    或 PDF 与 Word 只是文字顺序不同，都算同一张。
    """
    content = {(tuple(sorted(re.findall(r"[0-9A-Za-z]+|\S", p.text))), i) for p, ids in found for i in ids}
    return Counter(i for _, i in content)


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


def _shape(no: str) -> str:
    """编号的写法：数字换成 9、字母换成 A、括号统一半角。"""
    return re.sub(r"[A-Za-z]", "A", re.sub(r"[0-9]", "9", unicodedata.normalize("NFKC", no)))


def _letters(no: str) -> str:
    return re.sub(r"[^A-Za-z]", "", no)


def _find_missing_nos(files: list[_File]) -> None:
    """
    首页标签后面取不到报告编号、别的页上也没有的，到该页其他位置找（就地写进 found_nos）。
    只有一个像编号的才取；有几个时，只取别处紧跟标签取到过的那个。
    内容不同的几张首页找到同一个编号时都不取：多半是每份报告都印的证书号之类，当成编号会把几份数成一份。
    同一份文件里的编号写法（_shape）不止一种时，找到的也都不要：可能是封面印的合同号，当成编号会多数一份。
    同一份文件里有紧跟标签取到的编号时，找到的字母部分还要和其中某一个相同：合同号「HT2099000012」与报告编号
    「TJ2099000001」写法一样。没有紧跟标签的可比时不看字母：曳引梯、扶梯合在一份文件里，编号字母本来就不同。
    别处紧跟标签取到过的不受这三条限制，是不是同一份由 _gap 提醒。
    """
    known = {n for f in files for p in f.pages for n in p.nos}
    found: list[tuple[_Page, list[str]]] = []
    for page in (p for f in files for p in _heads_without_no(f) if not p.nos):
        candidates = _candidates(page.text)
        sure = [n for n in candidates if n in known] or candidates
        if len(sure) == 1:
            found.append((page, sure))
    times = _pages_by_id(found)
    for page, nos in found:
        page.found_nos = [n for n in nos if n in known or times[n] == 1]
    for f in files:
        mixed = len({_shape(n) for n in f.nos()}) > 1
        letters = {_letters(n) for p in f.pages for n in p.nos}
        for page in f.pages:
            page.found_nos = [
                n for n in page.found_nos if n in known or (not mixed and (not letters or _letters(n) in letters))
            ]


def _same_code_groups(files: list[_File]) -> list[list[str]]:
    """
    几页印着同一个 20 位设备代码、报告编号却不同的，各是哪些编号：可能是同一台电梯检验了两次。
    离开标签的数字认不准是不是设备代码，只用来提醒，不改台数。
    """
    printed: dict[str, list[list[str]]] = {}
    for page in (p for f in files for p in f.pages if _nos_of(p) and _CODE_LABEL_RE.search(p.text)):
        for code in dict.fromkeys(_LONE_CODE_RE.findall(page.text)):
            printed.setdefault(code, []).append(_nos_of(page))
    groups = []
    for pages in printed.values():
        # 一页有几份报告（Word）时，几个编号里有一个相同就不算不同
        differ = [nos for nos in pages if any(not set(nos) & set(other) for other in pages)]
        if differ:
            groups.append(list(dict.fromkeys(n for nos in differ for n in nos)))
    return groups


def _pair(file: _File) -> list[FirstPageIds]:
    """
    按设备代码计数时，一个代码一项，配上同一份报告的编号：只拍到编号的扫描件靠它认出是哪一份。
    只有同一页上各有一个的才配，同一个印了几遍算一个。代码、编号印在不同页的分不清是不是同一份，配错会把另一份报告的
    扫描件当成重复、悄悄少数一台；不配时，同一份报告只拍到编号的扫描件会多算一台，出处带「请核实」。
    """
    pairs: dict[str, str] = {}
    for page in file.pages:
        if len(set(page.codes)) == 1 and len(set(_nos_of(page))) == 1:
            pairs.setdefault(page.codes[0], _nos_of(page)[0])
    return [FirstPageIds(code, pairs.get(code)) for code in file.codes()]


def _gap(
    file: _File, by_code: bool, shared: set[str], same_code: list[list[str]], labelled: set[str]
) -> ReportGap | None:
    """
    这份文件有没有报告没认出标识，或编号可能不是报告编号。没认出的逐份文件比，不把全部报告合起来比：甲文件只认出
    设备代码、乙文件只认出报告编号时，合起来一样多却少数了一台（#209）。
    后三个参数只在按报告编号计数时看；按设备代码计数时，代码不同就是两份，编号相同也不提醒（#607）：
    - shared：印在内容不同的几张首页上的编号，可能是合同号、标准号，也可能是正文提到的另一份报告的编号，几份会数成一份；
    - same_code：见 _same_code_groups，一台会数成几台；
    - labelled：各份文件里紧跟标签的编号写法（_shape）。一份文件的编号都离开标签、写法又不在里面的，可能是单独一个
      文件的封面上印的合同号，会多数一台。
    没有首页栏的文件没有份数可比，看标签后面有没有不像编号的值；有首页栏的不看，续页的标签后面常接着型号。
    """
    codes, nos = file.codes(), file.nos()
    if not codes and not nos:
        is_report = has_report_label([{"text": p.text} for p in file.pages]) or any(
            _NO_LABEL_RE.search(p.text) for p in file.pages
        )
        return ReportGap(file.name, "没认出设备代码和报告编号", without_any=True) if is_report else None
    heads = sum(p.heads for p in file.pages)
    if by_code:
        # 别的页上有代码也算缺：分不清是这份报告的封面，还是另一份报告的续页，当成同一份会悄悄少数一台
        lacking = [p for p in file.pages if p.heads > len(set(p.codes))]
        blank = [p for p in lacking if len(set(_nos_of(p))) < p.heads]
        # 统一全角 / 半角括号后再比：同一编号在封面与首页写法不一不算两份。有设备代码的页上离开标签找到的编号不可靠，不算
        distinct = {
            unicodedata.normalize("NFKC", n) for p in file.pages for n in (p.nos if p.codes else _nos_of(p))
        }
        if len(distinct) > len(codes):
            detail = f"报告编号 {len(distinct)} 个、设备代码 {len(codes)} 个"
            return ReportGap(file.name, detail, without_code=True, without_any=bool(blank))
        if lacking:
            on_heads = {c for p in file.pages if p.heads for c in p.codes}
            detail = f"报告首页 {heads} 份、首页上的设备代码 {len(on_heads)} 个"
            return ReportGap(file.name, detail, without_code=len(lacking) > len(blank), without_any=bool(blank))
    elif _heads_without_no(file):
        return ReportGap(file.name, f"报告首页 {heads} 份、报告编号 {len(nos)} 个", without_any=True)
    elif same := [n for n in nos if n in shared]:
        return ReportGap(file.name, f"报告编号 {'、'.join(same)} 印在不同的报告首页上", without_any=True)
    elif printed := [f"报告编号 {'、'.join(group)} 印着同一个设备代码" for group in same_code if set(group) & set(nos)]:
        return ReportGap(file.name, f"{'，'.join(printed)}，可能是同一台电梯", without_code=True)
    elif labelled and not {_shape(n) for n in nos} & labelled:
        # 文件里自己有紧跟标签的编号时，写法必在 labelled 里，走不到这里
        return ReportGap(file.name, f"报告编号 {'、'.join(nos)} 与其他报告写法不同，可能不是报告编号")
    unlike = 0 if heads else sum(p.unlike_no and not p.codes and not _nos_of(p) for p in file.pages)
    return ReportGap(file.name, f"有 {unlike} 页的报告编号没认出", without_any=True) if unlike else None


def read_text_reports(files: Sequence[dict]) -> TextReports:
    """
    几份带文字的验收报告里算进台数的报告，以及哪几份文件的台数可能不对。
    只要有一个设备代码，就只按设备代码数，只认出报告编号的不加台数、由 gaps 提醒（#209）；一个设备代码都没有才按报告编号。
    一份报告常有好几页（封面、首页、结论页），标识可能只印在其中一页，按去重后的标识数，不按页。
    """
    read = [_read_file(f) for f in files]
    _find_missing_nos(read)
    by_code = any(f.codes() for f in read)
    ids = [i for f in read for i in (_pair(f) if by_code else [FirstPageIds(None, n) for n in f.nos()])]
    on_heads = _pages_by_id([(p, _nos_of(p)) for f in read for p in f.pages if p.heads])
    shared = {n for n, times in on_heads.items() if times > 1}
    same_code = _same_code_groups(read)
    labelled = {_shape(n) for f in read for p in f.pages for n in p.nos}
    return TextReports(by_code, ids, [g for f in read if (g := _gap(f, by_code, shared, same_code, labelled))])
