# PDF 页文字层的来源判定（#202）：文字层是原文，还是扫描文字层 / 乱码文字层（术语见 GLOSSARY.md「材料形态」）。
#
# 设计意图：
#   扫描仪 OCR 后会把识别出的文字叠在扫描图上（隐形文字，或画在图片下面被盖住）。这层文字按字数看像文字版，
#   值回原文锚定也会命中（锚定比的正是这层文字），认错的数字就以「正常」状态写进起诉状。
#   这里按来源判断，不按质量打分：认错了但读得通的扫描文字层（8 认成 3）靠打分抓不到。
#   乱码文字层（字体编码坏了）看私有区字符 / 替换符的比例。
#   纯确定性、不调用 OCR 或 LLM。阈值是暂定值，按 #202 在真实案卷上的诊断数据再定。
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app.config import SCANNED_PAGE_TEXT_THRESHOLD

# 图片画过的面积占页面 ≥ 此比例 → 整页图（扫描仪有时把一页切成几条图片，按面积加总）
FULL_PAGE_IMAGE_COVERAGE = 0.8
# 隐形 + 被图片盖住的字占全部字数 ≥ 此比例 → 扫描文字层
SCAN_LAYER_SHARE = 0.5
# 私有区字符 / 替换符 / 控制字符占全部字数 ≥ 此比例 → 乱码文字层
GARBLED_SHARE = 0.05
# 文字 bbox 有这么大比例落在后画的图片里，就算被盖住
_COVERED_OVERLAP = 0.8

# texttrace 的 type：3 是隐形文字（PDF 文字渲染模式 3，扫描仪 OCR 层的常见写法）
_INVISIBLE_TEXT_TYPE = 3

PageKind = Literal["no_text", "scan_layer", "garbled", "text"]


@dataclass(frozen=True)
class PageTextLayer:
    """一页文字层的来源特征。字数都不计空白。"""

    chars: int  # 文字层字数（get_text 的结果，与解析链路用的文字一致）
    image_coverage: float  # 图片画过的面积占页面比例（0–1，多张图按面积加总后截到 1）
    invisible_chars: int  # 隐形文字字数
    covered_chars: int  # 可见、但被后画的图片盖住的字数
    garbled_chars: int  # 私有区字符、替换符、控制字符的个数

    @property
    def full_page_image(self) -> bool:
        return self.image_coverage >= FULL_PAGE_IMAGE_COVERAGE

    @property
    def hidden_share(self) -> float:
        """隐形 + 被盖住的字占全部字数的比例。"""
        return (
            (self.invisible_chars + self.covered_chars) / self.chars
            if self.chars
            else 0.0
        )

    @property
    def garbled_share(self) -> float:
        return self.garbled_chars / self.chars if self.chars else 0.0


def is_garbled_char(ch: str) -> bool:
    """私有区（字体没有正确的 Unicode 映射时常落在这里）、替换符 U+FFFD、除换行 / 制表外的控制字符。"""
    cp = ord(ch)
    return (
        0xE000 <= cp <= 0xF8FF
        or cp >= 0xF0000
        or cp == 0xFFFD
        or (cp < 0x20 and ch not in "\t\n\r")
    )


def _count(text: str) -> tuple[int, int]:
    """（不计空白的字数，乱码字符数）。"""
    chars = [c for c in text if not c.isspace()]
    return len(chars), sum(1 for c in chars if is_garbled_char(c))


def _area(rect: Any) -> float:
    return max(0.0, rect.width) * max(0.0, rect.height)


def page_text_layer(page: Any) -> PageTextLayer:
    """读一页 PyMuPDF Page 的文字层来源特征（同步：调用方放自己的专用线程池里跑）。"""
    import fitz  # PyMuPDF

    page_rect = page.rect
    page_area = _area(page_rect) or 1.0
    # bboxlog 按绘制顺序列出每次绘制；texttrace 每段文字的 seqno 就是它在 bboxlog 里的下标
    images = [
        (seq, fitz.Rect(bbox) & page_rect)
        for seq, (kind, bbox) in enumerate(page.get_bboxlog())
        if kind == "fill-image"
    ]
    coverage = min(1.0, sum(_area(r) for _, r in images) / page_area)

    invisible = covered = 0
    for span in page.get_texttrace():
        n = sum(1 for c in span["chars"] if not chr(c[0]).isspace())
        if span["type"] == _INVISIBLE_TEXT_TYPE:
            invisible += n
            continue
        box = fitz.Rect(span["bbox"])
        box_area = _area(box)
        if box_area and any(
            seq > span["seqno"] and _area(box & r) >= _COVERED_OVERLAP * box_area
            for seq, r in images
        ):
            covered += n

    chars, garbled = _count(page.get_text())
    return PageTextLayer(
        chars=chars,
        image_coverage=coverage,
        invisible_chars=invisible,
        covered_chars=covered,
        garbled_chars=garbled,
    )


def classify_page(layer: PageTextLayer) -> PageKind:
    """
    一页按文字层来源归类：
      no_text    —— 没有文字层（字数不到扫描页阈值），本来就按扫描页处理
      scan_layer —— 扫描文字层：整页图 + 大部分字隐形或被图片盖住
      garbled    —— 乱码文字层
      text       —— 文字层就是原文（整页背景图上照常可见的文字也算这类）
    """
    if layer.chars < SCANNED_PAGE_TEXT_THRESHOLD:
        return "no_text"
    if layer.full_page_image and layer.hidden_share >= SCAN_LAYER_SHARE:
        return "scan_layer"
    if layer.garbled_share >= GARBLED_SHARE:
        return "garbled"
    return "text"
