# 本案是哪份合同（#369）：材料里有两份以上「合同」（如买卖、安装各一份）时，按合同编号对照审批表认出本案那一份。
# 其中有扫描件时，nodes.case_contract_node 在抽取之前识别各份扫描合同开头几页、判断一次，把结论记在材料上
# （`mark_case_contract`）；之后各步只看 `case_files` 给的材料：认准了，等同于只上传了本案那一份；认不准，等同于扫描合同的
# 内容一概没取。认错会悄悄写错合同，拿不准的一律算认不准：不做模糊匹配，不看「买卖 / 安装」字样（「电梯设备安装合同」
# 两类字都有，维护者定）。
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.services.page_reads import format_page_ranges, is_read, known_pages, text_pages
from app.services.register_match import strip_invisible

# 合同自己的编号只在开头这几页里找（封面、目录、正文首页）；后面各页多是引用别的合同
CONTRACT_HEAD_PAGES = 3

_DASHES_RE = re.compile(r"[‐‑‒–—―−]+")
_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
# 页码：单独一行的「- 1 -」，行末的「 第1页 共6页」。先去掉，免得和编号连成一串
_PAGE_MARK_RE = re.compile(
    r"^[ \t]*-[ \t]*\d+[ \t]*-[ \t]*$|[ \t]第[ \t]*\d+[ \t]*页[ \t,/]*(?:共[ \t]*\d+[ \t]*页)?[ \t]*$", re.M
)
# 编号在连字符处折行：「XX9000050-⏎A」「XX9000050⏎-A」是一个编号，不能只读到前半截
_WRAPPED_DASH_RE = re.compile(r"(?<=[A-Za-z0-9])(?:[ \t]*-[ \t]*|-[ \t]*\n[ \t]*|[ \t]*\n[ \t]*-)(?=[A-Za-z0-9])")
_LABEL = r"合[ \t]*同[ \t]*(?:编[ \t]*)?号"
# 编号里允许夹空格（OCR 常插入），比较前去掉；同一行后面还有数字时会连成一串、对不上，按认不准处理
_NO_TAIL = r"(?:[A-Za-z0-9._/() \t-]*[A-Za-z0-9)])?"
_NO = rf"[A-Za-z0-9]{_NO_TAIL}"
# 合同一侧：标签在行首或表格单元格开头，编号后面就是行尾、下一格或同一行的下一个标签（「 签订日期：」）。
# 「与合同编号：XX9000050 的买卖合同配套」「（合同编号：XX9000050）」是引用别的合同，不算；
# 引用的句子在编号前后折行时，看下一行开头是不是接着说（「的买卖合同」）
_OWN_NO_RE = re.compile(
    rf"(?:^|\|)\s*{_LABEL}[:|\s_]*(?P<no>{_NO})(?:[ \t_]*(?=$|\|)|[ \t_]+(?=[一-鿿]{{2,8}}:))(?!\s*[)的之,;。、])", re.M
)
# 审批表一侧：只收合同号栏的编号，标签在行首、单元格开头或空白之后；沟通说明等正文里顺带提到的（「同项目买卖合同编号：
# XX9000051」）不收：能对上的编号多一个，就多一个认错的机会。编号后紧跟的汉字一并记下（「XX9000050补」不等于「XX9000050」）；
# 后面是连字符加项目名的只取编号（#125，同 extraction._guard_contract_no）
_APPROVAL_LABEL_RE = re.compile(rf"(?<![^\s|]){_LABEL}[:|\s_为是]*(?=[A-Za-z0-9])")
_APPROVAL_NO_RE = re.compile(rf"(?P<no>{_NO}[一-鿿]?)")
# 同一栏里后面还有没有别的编号（`_column_numbers`）：漏读会把写了几个编号的审批表当成只写了一个，悄悄认错本案合同。
# 往后看这么多个字，到「说明」「备注」、句号为止：那里顺带提到的不收
_COLUMN_CHARS = 60
_COLUMN_END_RE = re.compile("说明|备注|。")
# 编号后面不能接着的：还没写完的编号、千分位或小数的金额、带单位的数。「台数」「日期」是下一栏的栏名，不是单位
_UNIT = r"(?:年|月|日(?!期)|台(?!数)|部(?!门)|份(?!数)|层(?!数)|%|(?:号[ \t]*)?[楼栋幢])"
_NOT_NO_AFTER = rf"(?![A-Za-z0-9]|\.\d|,\d{{3}}(?!\d)|[ \t]*万?[ \t]*元|{_UNIT})"
# 台数、楼号、年份最多 4 位，与单位之间可以夹空格（「6 台」）；位数再多的，隔开的是下一栏的字（「9000051 台州」）
_SPACED_UNIT = rf"(?!\d{{1,4}}[ \t]+{_UNIT})"
_TRAILING_HAN_RE = re.compile(r"[一-鿿]$")
# 紧跟着的下一个编号：中间只有括注（「XX9000050(买卖)、」）或项目名（「XX9000050-虚构小区⏎」），再加分隔符
_NEXT_GAP_RE = re.compile(r"(?:[ \t]*\([^()\n|]*\))*(?P<project>[ \t]*-[^\n|;]*(?=[\n|;、,]))?(?P<gap>[\s、,;|和及与&+~/\\]+)")
_LETTER_NO_RE = re.compile(rf"(?P<no>[A-Za-z]+-?\d{_NO_TAIL}[一-鿿]?)")
_DIGIT_NO_RE = re.compile(rf"{_SPACED_UNIT}(?!\d{{4}}[-/.]\d{{1,2}}[-/.]\d)(?P<no>\d(?:[A-Za-z0-9-]*[A-Za-z0-9])?){_NOT_NO_AFTER}")


@dataclass(frozen=True)
class CaseContract:
    """`pick_case_contract` 的结论。只有一份合同时 case 就是它；没有合同时 case 为 None、why 为空。"""

    case: dict | None = None  # 本案合同
    why: str = ""  # 有几份合同、认不准哪份是本案的：原因，写进出处


def _flat(text: object) -> str:
    """全角转半角、统一连字符，去表格标签、加粗符号与页码，接上在连字符处折行的编号。"""
    text = _DASHES_RE.sub("-", unicodedata.normalize("NFKC", str(text or "")))
    text = _TAG_RE.sub("|", text).replace("*", "").replace("#", "")
    return _WRAPPED_DASH_RE.sub("-", _PAGE_MARK_RE.sub("", text))


def normalize_contract_no(value: object) -> str:
    """编号比较用的写法：只归一全角 / 半角、空白、大小写、连字符写法；其余一字不差才算同一个编号。"""
    return re.sub(r"\s+", "", _flat(value)).upper()


# 字母与数字之间的连字符（「AH-9000071」），写不写都是同一个编号；数字之间的省了会混（1-12 与 11-2）
_LETTER_DASH_RE = re.compile(r"(?<=[A-Za-z])-(?=\d)|(?<=\d)-(?=[A-Za-z])")
# 编号里的字母、数字至少这么多个才单独作依据：「XG-2099-001、12」拆出的「12」在哪份文书里都可能有
_MIN_NO_CHARS = 5


def mentions_contract_no(text: str, no: str) -> bool:
    """
    文字里有没有提到合同编号 no。只用来提醒律师是不是传错了案件（定稿，#452），比上面认本案合同宽：编号写在哪里都算，
    字母与数字之间的连字符可省、字间可夹空白。认本案合同不能用它：引用别的合同也会提到编号。
    编号前后紧挨着字母、数字或「-」加字母、数字的，是另一个更长的编号；隔着空白的（换行后的「2、」）、挨着汉字的不是。
    """
    wanted = _LETTER_DASH_RE.sub("", normalize_contract_no(strip_invisible(no)))
    if not re.search(r"\d", wanted) or len(re.findall(r"[A-Z0-9]", wanted)) < _MIN_NO_CHARS:
        return False
    # 连续的空格先并成一个，「<」先换掉：_flat 的规则遇到几百万个连着的空格或「<」，耗时按平方增长
    text = unicodedata.normalize("NFKC", strip_invisible(text, keep="\n\t"))
    text = _LETTER_DASH_RE.sub("", _flat(re.sub(r"[ \t]+", " ", text).replace("<", "|")))
    spaced = r"\s*".join(map(re.escape, wanted))
    return bool(re.search(rf"(?<![A-Za-z0-9])(?<![A-Za-z0-9]-){spaced}(?!-?[A-Za-z0-9])", text, re.I))


def _numbers(written: list[str]) -> dict[str, str]:
    """归一后的编号 → 原写法（去空白）；没有数字的不算编号。"""
    found = [re.sub(r"\s+", "", no) for no in written]
    return {normalize_contract_no(no): no for no in found if re.search(r"\d", no)}


def _named(f: dict) -> str:
    return f"《{f.get('filename', '合同')}》"


def _head_text(f: dict) -> str:
    pages = [p for p in text_pages(f) if is_read(p) and (p.get("page") or 1) <= CONTRACT_HEAD_PAGES]
    return "\n".join(p["text"] for p in pages) if f.get("pages") or f.get("is_scanned") else str(f.get("text") or "")


def contract_numbers(f: dict) -> dict[str, str]:
    """合同开头几页「合同编号」标签处写的编号：归一后 → 原写法。扫描仪自带的文字层不算，认错字较多。"""
    text = _flat(_head_text(f))
    return _numbers([m["no"] for m in _OWN_NO_RE.finditer(text) if not text[: m.start()].rstrip().endswith("(")])


def _alike_re(first: str) -> re.Pattern[str]:
    """与第一个编号写法相同的编号：字母、符号一样，数字任意；或省略了字母、数字部分位数相同且前一半相同。字间可夹空格。"""
    first = _TRAILING_HAN_RE.sub("", first)

    def spaced(chars: str, fixed: int = 0) -> str:
        digits = 0
        parts = []
        for ch in chars:
            digits += ch.isdigit()
            parts.append(r"\d" if ch.isdigit() and digits > fixed else re.escape(ch))
        return r"[ \t]*".join(parts)

    shapes = [spaced(first)] if re.search(r"[A-Za-z]", first) else []
    tail = re.search(r"\d[\d-]*$", first)
    if tail and _digits(tail[0]) >= 5:
        shapes.append(spaced(tail[0], _digits(tail[0]) // 2))
    return re.compile(rf"(?<![A-Za-z0-9])(?P<no>(?:{'|'.join(shapes) or '(?!)'}){_NOT_NO_AFTER}[一-鿿]?)", re.I)


def _column_numbers(text: str, first: re.Match[str]) -> list[str]:
    """
    合同号栏里写的各个编号，第一个是 first。后面的两种都算：
    - 紧跟着的下一个编号，一个接一个往后看，写法不同也算。只写数字的：用「、」等连着写的都算；只隔换行或单元格、隔着项目名的，
      可能是下一栏的总额、台数，数字位数与第一个编号相同才算。隔着项目名、带字母的至少 4 位数字（「-虚构小区A1、A2栋」不是编号）；
    - 后面 `_COLUMN_CHARS` 个字内与第一个编号写法相同的（`_alike_re`），中间隔着什么字都算。
    下一栏的流程名称又写了一遍同一个编号的（「XX9000050虚构小区」）不算；直接连着写的「XX9000050、XX9000050补」是两个。
    """
    listed, others = [first["no"]], []
    m: re.Match[str] | None = first
    while m and (gap := _NEXT_GAP_RE.match(text, m.end())):
        project, pos = gap["project"], gap.end()
        punctuated = not project and re.search(r"[^\s|]", gap["gap"])
        if (m := _LETTER_NO_RE.match(text, pos)) and (not project or _digits(m["no"]) >= 4):
            if project:
                others.append(_without_name(text, m))
            else:
                listed.append(m["no"])
        elif (m := _DIGIT_NO_RE.match(text, pos)) and (punctuated or _digits(m["no"]) == _digits(first["no"])):
            others.append(m["no"])
        else:
            break
    stop = _COLUMN_END_RE.search(text, first.end(), first.end() + _COLUMN_CHARS)
    end = stop.start() if stop else first.end() + _COLUMN_CHARS
    others += [_without_name(text, m) for m in _alike_re(first["no"]).finditer(text, first.end(), end)]
    known = [normalize_contract_no(no) for no in listed]
    return listed + [no for no in others if not any(k.endswith(normalize_contract_no(no)) for k in known)]


def _without_name(text: str, m: re.Match[str]) -> str:
    """编号后面接着写名称的（「XX9000050虚构小区」），去掉误带上的头一个字；「补」是编号的一部分，留着。"""
    named = m["no"][-1] != "补" and re.match(r"[一-鿿]", text[m.end():m.end() + 1])
    return _TRAILING_HAN_RE.sub("", m["no"]) if named else m["no"]


def _digits(no: str) -> int:
    return len(re.findall(r"\d", no))


def approval_numbers(files: list[dict]) -> dict[str, str]:
    """各份审批表合同号栏写的编号：归一后 → 原写法。不看 fields["contract_no"]：模型可能就是从某份合同里取的，不能自证。"""
    found: list[str] = []
    for f in files:
        if f.get("identified_type") != "审批表":
            continue
        text = _flat("\n".join(p.get("text") or "" for p in f.get("pages") or []) or f.get("text"))
        for label in _APPROVAL_LABEL_RE.finditer(text):
            if first := _APPROVAL_NO_RE.match(text, label.end()):
                found += _column_numbers(text, first)
    return _numbers(found)


def unread_head_pages(f: dict) -> list[int]:
    """开头几页里还没读到文字的页码。扫描件用 `known_pages` 的严格口径：只识别出页码的页可能是没识别好。"""
    pages = f.get("pages") or []
    if not f.get("is_scanned") and not pages:
        return [] if str(f.get("text") or "").strip() else [1]
    read = known_pages(f) if f.get("is_scanned") else {p.get("page") for p in pages if is_read(p)}
    return [n for n in range(1, min(f.get("page_count") or len(pages) or 1, CONTRACT_HEAD_PAGES) + 1) if n not in read]


def _unread_note(f: dict, unread: list[int]) -> str:
    """开头几页没读全的原因：识别过、但文字很少的页，与没识别到的页分开写。"""
    few = [n for n in unread if any(p["page"] == n for p in text_pages(f) if is_read(p))]
    parts = (few, "识别出的文字很少"), ([n for n in unread if n not in few], "没有识别到")
    return f"{_named(f)}没读到合同编号，" + "、".join(f"第{format_page_ranges(p)}页{said}" for p, said in parts if p)


def pick_case_contract(files: list[dict]) -> CaseContract:
    """
    认出本案合同：恰好一份的编号与审批表原文里的编号整号相等，才算认准。下列都算认不准（维护者定，2026-12-23）：
    - 审批表合同号栏没读到编号，或写了几个不同的编号（含几份审批表编号不同）；
    - 没有一份合同对得上（OCR 认错字也在内）；
    - 对得上两份以上，即使编号相同；
    - 对得上的那份开头几页写了几个不同的编号；
    - 另有合同没读到编号、开头几页又没读全（识别失败、页数用完）：它可能也对得上；
    - 另有合同没读到编号、开头几页却出现了审批表的编号：它可能才是本案合同，只是编号的写法没认出来（「安装合同编号：」），
      对得上的那份只是另起一行引用了它。
    """
    contracts = [f for f in files if f.get("identified_type") == "合同"]
    if len(contracts) <= 1:
        return CaseContract(contracts[0] if contracts else None)
    wanted = approval_numbers(files)
    if len(wanted) != 1:
        return CaseContract(why="审批表写了几个合同编号" if wanted else "审批表上没读到合同编号")
    own = [(f, contract_numbers(f)) for f in contracts]
    unnumbered = [f for f, numbers in own if not numbers]
    if unread := [_unread_note(f, pages) for f in unnumbered if (pages := unread_head_pages(f))]:
        return CaseContract(why="；".join(unread))
    citing = [f for f in unnumbered if any(no in normalize_contract_no(_head_text(f)) for no in wanted)]
    if citing:
        return CaseContract(why=f"{'、'.join(map(_named, citing))}没读到自己的合同编号，但写有审批表上的编号")
    matched = [(f, numbers) for f, numbers in own if numbers.keys() & wanted.keys()]
    if len(matched) != 1:
        some = f"有{len(matched)}份的合同编号与审批表对得上"
        return CaseContract(why=some if matched else "没有一份的合同编号与审批表对得上")
    case, numbers = matched[0]
    return CaseContract(why=f"{_named(case)}写有几个合同编号") if len(numbers) > 1 else CaseContract(case)


def mark_case_contract(files: list[dict], more: str = "") -> None:
    """认本案合同，把结论记在各份合同上，供 `case_files` 用：认准的，其余合同不看；认不准的，都记上原因（more 接在后面）。"""
    picked = pick_case_contract(files)
    for f in files:
        if f.get("identified_type") != "合同" or f is picked.case:
            continue
        f.update({"contract_unclear": f"{picked.why}{more}"} if picked.why else {"other_contract": True})


def unclear_reason(files: list[dict]) -> str:
    """有几份合同、其中有扫描件、认不准哪份是本案的：原因；不是这种情况返回空串。"""
    return next((f["contract_unclear"] for f in files if f.get("contract_unclear")), "")


def case_files(files: list[dict]) -> list[dict]:
    """
    抽取、回原文核对、把关和之后各步看的材料。认准本案合同的，去掉其余合同；认不准的，扫描合同只留名字、没有文字
    （同还没识别的扫描件），战略合同也不给（不拿它代替）。只有一份合同、或几份都是文字版（初次抽取由模型自己选，不在 #369
    范围）时原样返回。留下的是原对象，可以就地更新。
    """
    if not unclear_reason(files):
        return [f for f in files if not f.get("other_contract")]
    blank = {"text": "", "pages": [], "head_pages": [], "scan_layer_pages": []}
    return [
        {**f, **blank} if f.get("contract_unclear") and f.get("is_scanned") else f
        for f in files
        if f.get("identified_type") != "战略合同"
    ]
