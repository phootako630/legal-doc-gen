# 中文数字条号 / 期限的数字换算：「十二」「二十四」「一百二十」「两」「贰拾肆」→ 整数；大写数字的换算表也只在这里。
# 派生字段（付款期限、质保期）、条款位置细化（clause_location）与条款号解析（clause_no）共用；不依赖其他服务，免得循环导入。
from __future__ import annotations

import re

CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
# 中文数字字符集，放进正则字符类用（「[{CN_NUMERAL_CHARS}]」）：条款号「第四条」、地址续接「三幢」「一单元」
CN_NUMERAL_CHARS = "一二三四五六七八九十两零〇"
# 大写数字换成普通中文数字，逐字对应、不改变位置：「text.translate(CN_UPPER)」
CN_UPPER = str.maketrans("壹贰貳叁叄肆伍陆陸柒捌玖拾佰仟", "一二二三三四五六六七八九十百千")
# 「一百」「一百零五」「一百二十」；「一百五」是一百五十还是一百零五分不清，不认
_HUNDREDS_RE = re.compile(r"([一二两三四五六七八九])百(?:零([一二三四五六七八九])|([一二三四五六七八九]?十[一二三四五六七八九]?))?")


def cn_int(text: str) -> int | None:
    """「30」「三十」「二十四」「一百二十」「两」「贰」→ 整数；认不出返回 None。"""
    text = text.translate(CN_UPPER)
    if text.isdigit():
        return int(text)
    if m := _HUNDREDS_RE.fullmatch(text):
        return CN_DIGITS[m[1]] * 100 + (cn_int(m[2] or m[3] or "零") or 0)
    if text == "十":
        return 10
    if "十" in text:
        tens, _, ones = text.partition("十")
        t = CN_DIGITS.get(tens, None) if tens else 1
        o = CN_DIGITS.get(ones, None) if ones else 0
        return None if t is None or o is None else t * 10 + o
    return CN_DIGITS.get(text) if len(text) == 1 else None


_CN_DECIMAL = str.maketrans("零〇一二两三四五六七八九点", "001223456789.")  # 「零点零三」→「0.03」


def cn_number(text: str) -> float | None:
    """
    金额、比率里的数，比 cn_int 多认小数和千、万：「零点零三」「壹仟」「五千五百」「一千零五十」「一万五千」「1.5万」「1万5千」。
    「一千五」「一万五」分不清，不认；认不出返回 None。
    """
    text = text.translate(CN_UPPER)
    if re.fullmatch(r"\d+(?:\.\d+)?", plain := text.translate(_CN_DECIMAL)):
        return float(plain)
    for unit, scale in (("万", 10000), ("千", 1000)):
        head, found, tail = text.partition(unit)
        if found:
            if tail and not re.search(r"^零|[千百十]|^\d{4}$", tail):
                return None
            high, low = cn_number(head), cn_number(tail.removeprefix("零")) if tail else 0
            return None if high is None or low is None else high * scale + low
    return cn_int(text)
