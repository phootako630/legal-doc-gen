# PDF 页文字层的来源判定（#202）：文字层是原文，还是扫描文字层 / 乱码文字层（术语见 GLOSSARY.md「材料形态」）。
#
# 设计意图：
#   扫描仪 OCR 后会把识别出的文字叠在扫描图上（隐形文字，或画在图片下面被盖住）。这层文字按字数看像文字版，
#   值回原文锚定也会命中（锚定比的正是这层文字），认错的数字就以「正常」状态写进起诉状。
#   这里按来源判断，不按质量打分：认错了但读得通的扫描文字层（8 认成 3）靠打分抓不到。
#   乱码文字层（字体编码坏了）看私有区字符 / 替换符的比例。
#   纯确定性、不调用 OCR 或 LLM。阈值按 #202 在真实案卷上的诊断定：扫描文字层页的字 100% 隐形，
#   整页背景图上的电子版文字页只有约 5% 被图（公章）盖住，离 50% 两头都远；乱码阈值没有真实样本，按单测定。
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any, Literal

from app.config import SCANNED_PAGE_TEXT_THRESHOLD

# 图片画过的面积占页面 ≥ 此比例 → 整页图（扫描仪有时把一页切成几条图片：按各图矩形的并集算，重叠处只算一次）
FULL_PAGE_IMAGE_COVERAGE = 0.8
# 没有文字层的页，图片画过的面积 ≥ 此比例就提醒律师「系统没有识别」：宁可多提醒，横着拍的照片放在竖版页上只占
# 一半左右，也要提到；只排除页眉徽标、小印章。与上面认扫描文字层的「整页图」是两回事，不共用阈值
NOTICE_IMAGE_COVERAGE = 0.2
# 隐形 + 被图片盖住的字占全部字数 ≥ 此比例 → 扫描文字层
SCAN_LAYER_SHARE = 0.5
# 私有区字符 / 替换符 / 控制字符占全部字数 ≥ 此比例 → 乱码文字层
GARBLED_SHARE = 0.05
# 文字 bbox 有这么大比例落在后画的不透明图片里，就算被盖住
_COVERED_OVERLAP = 0.8

# texttrace 的 type：3 是隐形文字（PDF 文字渲染模式 3，扫描仪 OCR 层的常见写法）
_INVISIBLE_TEXT_TYPE = 3
# bboxlog 里画图片的两种记录：普通图片、模板蒙版（黑白扫描有时这样画）。两种都算覆盖面积
_IMAGE_KINDS = ("fill-image", "fill-imgmask")

PageKind = Literal["no_text", "scan_layer", "garbled", "text"]


@dataclass(frozen=True)
class PageTextLayer:
    """一页文字层的来源特征。字数都不计空白。"""

    chars: int  # 文字层字数（get_text 的结果，与解析链路用的文字一致）
    image_coverage: float  # 图片画过的面积占页面比例（0–1，各图矩形取并集）
    invisible_chars: int  # 隐形文字字数
    covered_chars: int  # 可见、但被后画的不透明图片盖住的字数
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


def _union_area(rects: list[Any]) -> float:
    """矩形并集的面积：按横条扫描，每条里把横向区间合并后再量长度（重叠处只算一次）。"""
    ys = sorted({y for r in rects for y in (r.y0, r.y1)})
    area = 0.0
    for top, bottom in itertools.pairwise(ys):
        spans = sorted((r.x0, r.x1) for r in rects if r.y0 <= top and r.y1 >= bottom)
        width = 0.0
        left = right = None
        for x0, x1 in spans:
            if right is None or x0 > right:
                if right is not None:
                    width += right - left
                left, right = x0, x1
            else:
                right = max(right, x1)
        if right is not None:
            width += right - left
        area += width * (bottom - top)
    return area


def _opaque_flags(
    page: Any, image_boxes: list[tuple[float, float, float, float]]
) -> list[bool]:
    """
    bboxlog 里每次画图是不是不透明（没有透明蒙版）。半透明的整页水印叠在电子版文字上，字照常可见，
    不能算盖住。get_image_info 也按绘制顺序列图、带 has-mask；两边条数对不上时按图框对应。
    """
    infos = page.get_image_info()
    if len(infos) == len(image_boxes):
        return [not info.get("has-mask") for info in infos]
    masked = {
        tuple(round(v, 1) for v in info["bbox"])
        for info in infos
        if info.get("has-mask")
    }
    return [tuple(round(v, 1) for v in box) not in masked for box in image_boxes]


def is_image_page(page: Any) -> bool:
    """没有文字层的页是扫描图 / 照片，还是真正的空白页（或只有页眉徽标）。同步，调用方放专用线程池里跑。"""
    return page_text_layer(page).image_coverage >= NOTICE_IMAGE_COVERAGE


def page_text_layer(page: Any) -> PageTextLayer:
    """读一页 PyMuPDF Page 的文字层来源特征（同步：调用方放自己的专用线程池里跑）。"""
    import fitz  # PyMuPDF

    page_rect = page.rect
    page_area = _area(page_rect) or 1.0
    # bboxlog 按绘制顺序列出每次绘制；texttrace 每段文字的 seqno 就是它在 bboxlog 里的下标
    drawn = [
        (seq, kind, bbox)
        for seq, (kind, bbox) in enumerate(page.get_bboxlog())
        if kind in _IMAGE_KINDS
    ]
    opaque = _opaque_flags(page, [bbox for _, _, bbox in drawn])
    rects = [fitz.Rect(bbox) & page_rect for _, _, bbox in drawn]
    coverage = min(1.0, _union_area([r for r in rects if not r.is_empty]) / page_area)
    # 能盖住文字的只有不透明的普通图片：模板蒙版只涂黑像素、透明图片透出底下的字
    covering = [
        (seq, r)
        for (seq, kind, _), r, solid in zip(drawn, rects, opaque)
        if kind == "fill-image" and solid
    ]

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
            for seq, r in covering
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


def page_kind(page: Any, text: str | None = None) -> PageKind:
    """
    一页 PyMuPDF Page 的文字层归类：上传解析（file_parser）与审核工作区画框（material_highlight）共用这一个口径，
    「文字页 / 扫描页」不另立判断。字数不到扫描页阈值的页不必细看，直接是 no_text。
    text 是调用方已取到的 page.get_text()，不给则现取。同步：调用方放自己的专用线程池里跑。
    """
    if text is None:
        text = page.get_text()
    if len(text.strip()) < SCANNED_PAGE_TEXT_THRESHOLD:
        return "no_text"
    return classify_page(page_text_layer(page))
