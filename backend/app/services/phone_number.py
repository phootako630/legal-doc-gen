# 手机号归一化：登录、邀请、改手机号都先转成 11 位数字再比较和保存，一个号码只有一种写法。
import re
import unicodedata

# 从通讯录 / 微信复制时常带的分隔符：空白、各种短横线，以及看不见的方向控制符与零宽字符
_NOISE_RE = re.compile(r"[\s\-‐-―−\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_COUNTRY_RE = re.compile(r"(?:\+|00)?86(?=1[0-9]{10}$)")
_PHONE_RE = re.compile(r"1[3-9][0-9]{9}")


def normalize_phone(raw: str) -> str | None:
    """大陆手机号 → 11 位数字（容忍空格、短横线、全角数字、+86）；不是手机号返回 None。"""
    text = _NOISE_RE.sub("", unicodedata.normalize("NFKC", raw))
    text = _COUNTRY_RE.sub("", text)
    return text if _PHONE_RE.fullmatch(text) else None
