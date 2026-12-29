# 定稿的字段提示（#454）：哪些字段的取值「可能在 Word 里改过」，哪些【待补充】「可能已补填」。
# 代码按文字判断，只供人工核对，不改标准答案。分不清是哪个字段的就不提示，不能指错；没提示的，差异文件里照样看得到。
#
# 「可能改过」会漏的：
#   - 几处写着同一个值、只改了其中一处，或原来的值在定稿别处还出现；
#   - 在原来的值后面加了字（「某某公司」→「某某公司南京分公司」）；
#   - 审核页不展示的中间字段（三个来源的台数等），律师没有确认过，不看。
# 「可能改过」会多提示的：全半角、千分位、万元、日期补零这类写法之外，只换了写法的也算改过，
#   例如金额、日期写成中文数字，数字中间插了空格，条款号「第2条」写成「第二条」。
# 「可能已补填」会漏的：
#   - 几个字段的【待补充】前面写法相同（两方的「住址：【待补充】」），只少了其中几处；
#   - 有一处还空着、但前面几个字改过（「联系人：【待补充】」→「联系电话：【待补充】」），这时一处都不提示。
# 会认错的：改过的标签恰好与另一处的写法相同，那另一处又同时补上了（被告的「法定代表人：【待补充】」改成
#   「负责人：【待补充】」，原告的「负责人」同时补上）：两份全文里的个数看不出区别。
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from decimal import Decimal
from typing import Any

from app.services.anchoring import anchor_value, field_value_kind
from app.services.complaint_renderer import (
    _base_display,
    placeholder_texts,
    render_complaint,
)
from app.services.validators import DATE_PATTERN, date_from_match
from scripts.case_eval.complaint_diff import strip_marks
from scripts.case_eval.scoring import _TO_FILL, REVIEW_FIELD_KEYS, _blank

# 合同类型是系统归的类，文书里不写它；「安装合同」几个字只是碰巧出现在合同名称里
_KEYS = tuple(key for key in REVIEW_FIELD_KEYS if key != "contract_type")
_AMOUNT_KEYS = tuple(key for key in _KEYS if key.endswith("_amount") or key.startswith("contract_total_"))
_THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_MONEY_RE = re.compile(r"(?<![\d.])(\d{1,15}(?:\.\d{1,6})?)[ \t]*(?:(万)元?|元)整?")
_NUMBER_RE = re.compile(r"(?<![\d.])(?!0\d)\d+(?:\.\d+)?")  # 0 开头的是编号、区号，不是金额
_DATE_RE = re.compile(DATE_PATTERN)
_GAP_RE = re.compile(rf"[^\n】]{{0,4}}{_TO_FILL}")  # 连同一行前面最多 4 个字，用来认是哪一处


def _plain(text: str) -> str:
    """取值与全文比之前都过这一遍，只差写法的变成一样：全角转半角，去千分位，金额写成「…元」，日期写成不补零的年月日。"""
    text = _THOUSANDS_RE.sub("", unicodedata.normalize("NFKC", text))
    text = _MONEY_RE.sub(lambda m: f"{(Decimal(m[1]) * (10000 if m[2] else 1)).normalize():f}元", text)
    text = _DATE_RE.sub(_plain_date, text)
    return re.sub(r"(?<!\d)0(?=\d[月日])", "", text)  # 没写年份的「05月06日」


def _plain_date(m: re.Match[str]) -> str:
    day = date_from_match(m)
    return "{}年{}月{}日".format(*day) if day else m[0]


def _contains(text: str, key: str, value: Any) -> bool:
    """
    全文（已过 _plain）里有没有这个值：先取它写进文书的样子（条款去掉了条目编号等），再过同一个 _plain。
    台数要挨着「台」等字才算；条款位置按字面找，按条号认的话，「第2条」会在「2、判令」里命中。
    金额字段另按数值精确比，「256266.8」与「256266.80」相同；编号、代码不行，「2024.10」与「2024.1」是两个编号。
    不用回原文核对的金额等价：这里调用时没有传字段种类，不是金额的数字也会按数值比，所以金额等价只对 `_AMOUNT_KEYS` 单独做。
    """
    shown = _plain(_base_display(key, value))
    if field_value_kind(key) == "qty":
        # 写进文书的样子不带「台」，补上再找：「一台」只拿「一」去找，会在「一年期」里命中（#561）
        return bool(shown) and anchor_value(f"{shown}台", text, "qty").hit
    if anchor_value(shown, text).literal:
        return True
    if key not in _AMOUNT_KEYS:
        return False
    number = _NUMBER_RE.fullmatch(shown.removeprefix("¥").removesuffix("元"))
    return number is not None and any(Decimal(n) == Decimal(number[0]) for n in _NUMBER_RE.findall(text))


def _values(node: Any) -> list[Any]:
    """字段里要逐个找的值：联系人是各人的姓名、电话，其余就是取值本身；空的不算。"""
    if isinstance(node, list):
        parts = [person.get(sub) for person in node if isinstance(person, dict) for sub in ("name", "phone")]
        return [value for part in parts for value in _values(part)]
    value = node.get("value") if isinstance(node, dict) else node
    return [] if _blank(value) else [value]


def maybe_edited(final: dict[str, Any], system_text: str, draft_text: str) -> list[str]:
    """
    「可能在 Word 里改过」的字段：律师最终确认的取值（final）写在系统全文里，定稿里却没有了。
    联系人有一项不见了就算。
    """
    system, draft = _plain(strip_marks(system_text)), _plain(draft_text)
    out = []
    for key in _KEYS:
        values = _values(final.get(key))
        if (
            values
            and all(_contains(system, key, value) for value in values)
            and not all(_contains(draft, key, value) for value in values)
        ):
            out.append(key)
    return out


def maybe_filled(final: dict[str, Any], system_text: str, draft_text: str) -> list[str]:
    """
    「可能已补填」的字段：系统全文里它的【待补充】在定稿里没有了（整句删掉的也算）；写了几处的，有一处没有了就算。
    每一处用它前面几个字来认，只比两份全文里各有几个，不看位置：删掉一行、调换两行，都不会错认成别的字段。
    是哪个字段要用 final 重推一遍才知道：调用时原告信息表与日期须是生成那天的。重推出来的那几行与全文不同
    （模板后来改过），认不出是哪个字段，不提示。
    """
    if _gap_lines(render_complaint(final)) != _gap_lines(system_text):
        return []
    keys = [key for key, text in placeholder_texts(final) for _ in range(text.count(_TO_FILL))]
    before, left = _gaps(strip_marks(system_text)), Counter(_gaps(draft_text))
    if left - Counter(before):  # 定稿里另有认不出的：别处少掉的一处，可能就是改了前面的字、挪到了这里
        return []
    owners: dict[str, list[str]] = {}
    for gap, key in zip(before, keys):
        owners.setdefault(gap, []).append(key)
    filled: set[str] = set()
    for gap, fields in owners.items():
        if not left[gap] or (left[gap] < len(fields) and len(set(fields)) == 1):
            filled.update(fields)
    return [key for key in dict.fromkeys(keys) if key in filled]


def _gaps(text: str) -> list[str]:
    return _GAP_RE.findall(re.sub(r"[ \t]+", "", unicodedata.normalize("NFKC", text)))


def _gap_lines(text: str) -> list[str]:
    """带【待补充】的各行。不看填空标记 ⟦⟧：哪些地方标黄改过（#409），以前存下的全文文字没变，照样认得出。"""
    return [line for line in re.sub("[⟦⟧]", "", text).splitlines() if _TO_FILL in line]
