# 文书里有没有提到本案：只用来提醒律师是不是传错了案件的定稿（#452）。提醒错了只多问一次，漏了会把别的案件记成本案的。
# 不能用它认本案合同（那是 case_contract.py）：引用别的合同也会提到编号。
#
# 规则：合同编号或被告名称出现，而且前后都是认得的分隔（行首行尾、标点、下面列出的几个词），才算提到；认不得的一律当没提到。
# 编号、名称常是另一个编号、名称的一部分（「XG-2099-1/2」「南京某某公司」「某某公司南京分公司」），写法列不完，所以只列认得的。
# 本案的正常写法被多问了，就往下面的白名单加词；加之前先想它会不会也是别的编号、名称的开头（「和」不能加：「和平分公司」）。
from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.services.case_contract import (
    _DASHES_RE,  # 只共用连字符的写法，匹配规则各管各的
)
from app.services.register_match import strip_invisible

# 字母与数字之间的连字符、空格写不写都行（「AH-9000071」「AH 9000071」）；数字之间的不能省（1-12 与 11-2）
_LETTER_DASH_RE = re.compile(r"(?<=[A-Z])[- ](?=\d)|(?<=\d)-(?=[A-Z])")
# 编号里的字母、数字至少这么多个才单独作依据：「XG-2099-001、12」拆出的「12」在哪份文书里都可能有
_MIN_NO_CHARS = 5
_MIN_NAME_CHARS = 2  # 「无」这样的一个字，哪份文书里都有

# 下面的写法都是 `_squeeze` 之后的：标点已转半角，空格只剩字母、数字之间的，它们不算分隔（「ZJ XG-2099-1」）
_BEFORE = "[:,;。、(“‘「《【]"
_AFTER = "[,;。、)”’」》】]"
_NO_BEFORE = rf"(?:^|\n|{_BEFORE}|号|合同|为|依?据|[和与及]|NO\.? ?)"
# 纯数字的编号会撞上金额、邮编、电话，前面写明是编号才算；写在表格里的，标签在上一格（换行）
_DIGITS_NO_BEFORE = r"(?:编号|合同号)为?:?\n?"
# 「-」后面至少三个汉字的是项目名（「-虚构小区」）；补充、变更的（「-补」「-补充二」）和分标段、分期的（「-第二标段」
# 「-二期工程」）是另一个编号
_PROJECT = r"-(?!补|增补|变更|第?[一二三四五六七八九十\d]+(?:标段|期))[一-鿿]{3}"
_NO_AFTER = rf"号?(?=$|\n|{_AFTER}|《|的|合同|补充协议|\(以下|{_PROJECT})"
# 名称前面隔着换行的，看上一行末尾：「被告」一格、名称一格的表格算，「南京」换行接名称的不算
_NAME_BEFORE = rf"(?:^|{_BEFORE}|(?:被告|被申请人)[一二三四五六七八九十\d]{{0,3}}(?:\([^()]{{1,10}}\))?|名称)\n?"
# 另起一行接「南京分公司」「第二工程分公司」「南京项目部」的，与本公司不是同一个被告；下一行是「原告：……分公司」
# 「……项目部分款项」的不算
_BRANCH_LINE = r"\n(?:(?!公司)[^:,;。]){0,40}(?:分公司|项目部(?!分))"
_NAME_AFTER = rf"(?=$|{_AFTER}|[与及]|签订|统一社会|法定代表|住所|住址|\(以下|(?!{_BRANCH_LINE})\n)"


def _squeeze(text: str) -> str:
    """统一写法：全角转半角、大写、连字符；空白只留换行（含制表符）和字母、数字之间的空格；接上在连字符处折行的编号。"""
    text = _DASHES_RE.sub("-", unicodedata.normalize("NFKC", strip_invisible(text, keep="\n\t"))).upper()
    text = re.sub(r"\s+", lambda m: "\n" if re.search(r"[\n\t]", m[0]) else " ", text)
    text = re.sub(r"(?<![A-Z0-9]) | (?![A-Z0-9])", "", text)
    text = re.sub(r"(?<=[A-Z0-9])\n?-\n?(?=[A-Z0-9])", "-", text)
    return _LETTER_DASH_RE.sub("", text)


def _has_no(text: str, no: str) -> bool:
    if len(re.findall(r"[A-Z0-9]", no)) < _MIN_NO_CHARS or not re.search(r"\d", no):
        return False
    no = no.removesuffix("号")
    before = _DIGITS_NO_BEFORE if no.isdigit() else _NO_BEFORE
    return re.search(before + re.escape(no) + _NO_AFTER, text) is not None


def _has_name(text: str, name: str) -> bool:
    if len(name) < _MIN_NAME_CHARS:
        return False
    return re.search(_NAME_BEFORE + r"\n?".join(map(re.escape, name)) + _NAME_AFTER, text) is not None


def mentions_case(text: str, final: dict[str, Any]) -> bool:
    """文字里有没有本案的合同编号或被告名称，以律师最终确认的字段（final）为准；两项都空的认不出，当没提到。"""
    text = _squeeze(text)

    def parts(key: str) -> list[str]:
        node = final.get(key)
        value = node.get("value") if isinstance(node, dict) else node
        # 几个写在一栏里：有一个就算
        return [_squeeze(part).strip() for part in re.split(r"[、，,；;\n]", str(value or ""))]

    return any(_has_no(text, no) for no in parts("contract_no")) or any(
        _has_name(text, name) for name in parts("defendant_name")
    )
