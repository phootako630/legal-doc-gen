# 中文数字条号 / 期限的数字换算：「十二」「二十四」「两」「贰」→ 整数。
# 派生字段（付款期限、质保期、条款位置细化）与回原文核对条款号（anchoring）共用；放在不依赖其他服务的小模块里，
# anchoring 也能用（derived_fields 依赖 extraction → anchoring，反过来引用会循环导入）。
from __future__ import annotations

CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
# 中文数字字符集，放进正则字符类用（「[{CN_NUMERAL_CHARS}]」）：条款号「第四条」、地址续接「三幢」「一单元」
CN_NUMERAL_CHARS = "一二三四五六七八九十两零〇"


def cn_int(text: str) -> int | None:
    """「30」「三十」「二十四」「两」「贰」→ 整数；认不出返回 None。"""
    text = text.replace("贰", "二").replace("叁", "三")
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if "十" in text:
        tens, _, ones = text.partition("十")
        t = CN_DIGITS.get(tens, None) if tens else 1
        o = CN_DIGITS.get(ones, None) if ones else 0
        return None if t is None or o is None else t * 10 + o
    return CN_DIGITS.get(text) if len(text) == 1 else None
