# 本案是哪份合同（#369）：材料里有两份以上「合同」（如买卖、安装各一份）时，按合同编号对照审批表认出本案那一份。
# 全系统只在 `pick_case_contract` 判断，各处共用；判断只看 files 里已有的文字，扫描合同开头几页由
# nodes.ocr_augment_node 先识别好。认错会悄悄写错合同，拿不准的一律算认不准：不做模糊匹配，不看「买卖 / 安装」字样
# （「电梯设备安装合同」两类字都有，维护者定）。
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.services.page_reads import format_page_ranges, is_read, known_pages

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
_APPROVAL_NEXT_RE = re.compile(rf"[\s、,;|和及与]+(?P<no>[A-Za-z]+-?\d{_NO_TAIL}[一-鿿]?)")


@dataclass(frozen=True)
class CaseContract:
    """`pick_case_contract` 的结论。只有一份合同时 case 就是它，没有合同时 contracts 为空。"""

    contracts: list[dict]  # 材料里的全部主合同
    case: dict | None = None  # 本案合同；认不准为 None
    number: str = ""  # 几份合同里认出本案合同所凭的编号（合同上的写法，只去空白）
    why: str = ""  # 认不准的原因，写进出处

    @property
    def several(self) -> bool:
        return len(self.contracts) > 1

    @property
    def unclear(self) -> bool:
        """有几份合同、认不准哪份是本案的。"""
        return self.several and self.case is None

    @property
    def scans_barred(self) -> bool:
        """认不准，且其中有扫描合同：缺的条款可能就在没读的扫描合同里，既不从中取，也不能当「合同未约定」。"""
        return self.unclear and any(f.get("is_scanned") for f in self.contracts)


def _flat(text: object) -> str:
    """全角转半角、统一连字符，去表格标签、加粗符号与页码，接上在连字符处折行的编号。"""
    text = _DASHES_RE.sub("-", unicodedata.normalize("NFKC", str(text or "")))
    text = _TAG_RE.sub("|", text).replace("*", "").replace("#", "")
    return _WRAPPED_DASH_RE.sub("-", _PAGE_MARK_RE.sub("", text))


def normalize_contract_no(value: object) -> str:
    """编号比较用的写法：只归一全角 / 半角、空白、大小写、连字符写法；其余一字不差才算同一个编号。"""
    return re.sub(r"\s+", "", _flat(value)).upper()


def _numbers(matches: list[re.Match[str]]) -> dict[str, str]:
    """归一后的编号 → 原写法（去空白）；没有数字的不算编号。"""
    found = [re.sub(r"\s+", "", m["no"]) for m in matches]
    return {normalize_contract_no(no): no for no in found if re.search(r"\d", no)}


def _named(f: dict) -> str:
    return f"《{f.get('filename', '合同')}》"


def _head_text(f: dict) -> str:
    pages = [p for p in f.get("pages") or [] if is_read(p) and (p.get("page") or 1) <= CONTRACT_HEAD_PAGES]
    return "\n".join(p["text"] for p in pages) if f.get("pages") or f.get("is_scanned") else str(f.get("text") or "")


def contract_numbers(f: dict) -> dict[str, str]:
    """合同开头几页「合同编号」标签处写的编号：归一后 → 原写法。扫描仪自带的文字层不算，认错字较多。"""
    text = _flat(_head_text(f))
    return _numbers([m for m in _OWN_NO_RE.finditer(text) if not text[: m.start()].rstrip().endswith("(")])


def approval_numbers(files: list[dict]) -> dict[str, str]:
    """各份审批表合同号栏写的编号：归一后 → 原写法。不看 fields["contract_no"]：模型可能就是从某份合同里取的，不能自证。"""
    found: list[re.Match[str]] = []
    for f in files:
        if f.get("identified_type") != "审批表":
            continue
        text = _flat("\n".join(p.get("text") or "" for p in f.get("pages") or []) or f.get("text"))
        for label in _APPROVAL_LABEL_RE.finditer(text):
            m = _APPROVAL_NO_RE.match(text, label.end())
            while m:
                found.append(m)
                m = _APPROVAL_NEXT_RE.match(text, m.end())
    return _numbers(found)


def unread_head_pages(f: dict) -> list[int]:
    """开头几页里还没读到文字的页码。扫描件用 `known_pages` 的严格口径：只识别出页码的页可能是没识别好。"""
    pages = f.get("pages") or []
    if not f.get("is_scanned") and not pages:
        return [] if str(f.get("text") or "").strip() else [1]
    read = known_pages(f) if f.get("is_scanned") else {p.get("page") for p in pages if is_read(p)}
    return [n for n in range(1, min(f.get("page_count") or len(pages) or 1, CONTRACT_HEAD_PAGES) + 1) if n not in read]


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
        return CaseContract(contracts, contracts[0] if contracts else None)
    wanted = approval_numbers(files)
    if not wanted:
        return CaseContract(contracts, why="审批表上没读到合同编号")
    if len(wanted) > 1:
        return CaseContract(contracts, why="审批表写了几个合同编号")
    own = [(f, contract_numbers(f)) for f in contracts]
    unnumbered = [f for f, numbers in own if not numbers]
    unread = [
        f"{_named(f)}没读到合同编号，第{format_page_ranges(pages)}页识别出的文字很少或没有识别到"
        for f in unnumbered
        if (pages := unread_head_pages(f))
    ]
    if unread:
        return CaseContract(contracts, why="；".join(unread))
    citing = [f for f in unnumbered if any(no in normalize_contract_no(_head_text(f)) for no in wanted)]
    if citing:
        return CaseContract(contracts, why=f"{'、'.join(map(_named, citing))}没读到自己的合同编号，但写有审批表上的编号")
    matched = [(f, numbers) for f, numbers in own if numbers.keys() & wanted.keys()]
    if not matched:
        return CaseContract(contracts, why="没有一份的合同编号与审批表对得上")
    if len(matched) > 1:
        return CaseContract(contracts, why=f"有{len(matched)}份的合同编号与审批表对得上")
    case, numbers = matched[0]
    if len(numbers) > 1:
        return CaseContract(contracts, why=f"{_named(case)}写有几个合同编号")
    return CaseContract(contracts, case, next(iter(numbers.values())))


def without_other_contracts(files: list[dict]) -> list[dict]:
    """
    认准本案合同时去掉其余合同的材料清单，补条款、回原文核对、把关都用它。认不准时原样返回。几份都是文字版时也
    原样返回：初次抽取时模型都看过，由它自己选（不在 #369 范围）。
    """
    picked = pick_case_contract(files)
    if not picked.several or picked.case is None or not any(f.get("is_scanned") for f in picked.contracts):
        return files
    return [f for f in files if f is picked.case or f.get("identified_type") != "合同"]
