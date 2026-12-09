# 文字层来源判定（#202）：扫描页上的扫描文字层（隐形文字 / 被图片盖住）、乱码文字层、电子版加整页背景图不误判。
# 材料为虚构数据，PDF 用 PyMuPDF 现场合成。
import fitz
import pytest

from app.services.file_parser import pdf_layout
from app.services.text_layer import (
    PageTextLayer,
    classify_page,
    is_garbled_char,
    page_text_layer,
)
from scripts.text_layer_diagnose import diagnose, render

_TEXT = "第五条 合同总价：人民币叁拾万元整（¥300000元），甲方应于验收合格后三十日内支付至合同总价的95%。"


def _scan_image(page: fitz.Page, rect: fitz.Rect | None = None) -> None:
    """画一张灰色图片（代替扫描图），默认铺满整页。"""
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), False)
    pix.clear_with(220)
    page.insert_image(rect or page.rect, pixmap=pix, keep_proportion=False)


def _text(page: fitz.Page, render_mode: int = 0) -> None:
    page.insert_text(
        (50, 100), _TEXT, fontname="china-s", fontsize=9, render_mode=render_mode
    )


def _layer(build) -> PageTextLayer:
    doc = fitz.open()
    build(doc.new_page())
    return page_text_layer(fitz.open(stream=doc.tobytes(), filetype="pdf")[0])


def test_invisible_text_on_full_page_image_is_scan_layer():
    def build(page):
        _scan_image(page)
        _text(page, render_mode=3)

    layer = _layer(build)
    assert layer.full_page_image
    assert layer.invisible_chars == layer.chars > 0
    assert classify_page(layer) == "scan_layer"


def test_text_drawn_under_the_image_is_scan_layer():
    # 有的扫描软件把识别出的文字画在扫描图下面，可见但被盖住
    def build(page):
        _text(page)
        _scan_image(page)

    layer = _layer(build)
    assert layer.invisible_chars == 0
    assert layer.covered_chars == layer.chars > 0
    assert classify_page(layer) == "scan_layer"


def test_image_split_into_strips_still_counts_as_full_page():
    def build(page):
        r = page.rect
        for i in range(4):
            _scan_image(
                page, fitz.Rect(r.x0, r.height * i / 4, r.x1, r.height * (i + 1) / 4)
            )
        _text(page, render_mode=3)

    assert classify_page(_layer(build)) == "scan_layer"


def test_visible_text_on_background_image_is_original_text():
    # 电子版加整页背景图（信纸、水印）：文字画在图上面、照常可见，不能误判成扫描页
    def build(page):
        _scan_image(page)
        _text(page)

    layer = _layer(build)
    assert layer.full_page_image
    assert layer.covered_chars == 0
    assert classify_page(layer) == "text"


def test_translucent_watermark_over_original_text_is_not_scan_layer():
    # 电子版正文上叠一张整页半透明水印（版权水印、电子签平台水印）：字照常可见，不算被盖住（PR #200 评审 B1）
    def build(page):
        _text(page)
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), True)
        pix.clear_with(200)
        pix.set_alpha(bytes([40]) * (60 * 80))
        page.insert_image(page.rect, pixmap=pix, keep_proportion=False)

    layer = _layer(build)
    assert layer.full_page_image
    assert layer.covered_chars == 0
    assert classify_page(layer) == "text"


def test_overlapping_images_are_not_double_counted():
    # 同一块区域画了十几次（只占页面顶部一成）：覆盖率按并集算，不能加到 100%（PR #200 评审 B2）
    def build(page):
        for _ in range(12):
            _scan_image(page, fitz.Rect(0, 0, page.rect.width, page.rect.height / 10))
        _text(page, render_mode=3)

    layer = _layer(build)
    assert layer.image_coverage == pytest.approx(0.1, abs=0.01)
    assert classify_page(layer) == "text"


def test_full_page_stencil_mask_counts_as_full_page_image():
    # 黑白扫描有时画成模板蒙版（ImageMask），也算整页图
    doc = fitz.open()
    page = doc.new_page()
    _text(page, render_mode=3)
    xref = page.get_contents()[0]
    stencil = b"q 595 0 0 842 0 0 cm BI /IM true /W 8 /H 1 /BPC 1 ID \xaa EI Q\n"
    doc.update_stream(xref, stencil + doc.xref_stream(xref))
    layer = page_text_layer(fitz.open(stream=doc.tobytes(), filetype="pdf")[0])
    assert layer.full_page_image
    assert classify_page(layer) == "scan_layer"


def test_invisible_text_without_full_page_image_is_not_scan_layer():
    # 只有一张小图（如公章）：隐形文字不是扫描仪叠的，不改判
    def build(page):
        _scan_image(page, fitz.Rect(400, 600, 500, 700))
        _text(page, render_mode=3)

    layer = _layer(build)
    assert not layer.full_page_image
    assert classify_page(layer) == "text"


def test_plain_text_page_and_image_only_page():
    assert classify_page(_layer(_text)) == "text"
    assert classify_page(_layer(_scan_image)) == "no_text"


@pytest.mark.parametrize("ch", ["", "�", "\x07", "\U000f0001"])
def test_garbled_chars(ch):
    assert is_garbled_char(ch)


@pytest.mark.parametrize("ch", ["合", "¥", "％", "（", "A", "5", "\n"])
def test_normal_chars_are_not_garbled(ch):
    assert not is_garbled_char(ch)


def test_garbled_share_decides_garbled_layer():
    # 字体编码坏了的文字版：私有区字符占一成 → 乱码文字层；零星一两个不算
    base = {"image_coverage": 0.0, "invisible_chars": 0, "covered_chars": 0}
    assert (
        classify_page(PageTextLayer(chars=200, garbled_chars=20, **base)) == "garbled"
    )
    assert classify_page(PageTextLayer(chars=200, garbled_chars=2, **base)) == "text"


def test_scan_layer_takes_precedence_over_garbled():
    layer = PageTextLayer(
        chars=200,
        image_coverage=1.0,
        invisible_chars=200,
        covered_chars=0,
        garbled_chars=50,
    )
    assert classify_page(layer) == "scan_layer"


def test_pdf_layout_matches_parser_rules():
    long = _TEXT
    assert pdf_layout(["", "短"]) == "scanned"
    assert pdf_layout(["", "", "", long + long]) == "partial"
    assert pdf_layout([long, long, ""]) == "text"


def test_diagnose_lists_text_pdf_with_scan_layer_as_flipped(tmp_path):
    # 现行判成文字版（字数够）、其实整份是扫描文字层 → 列在「会改判」里
    doc = fitz.open()
    for _ in range(2):
        page = doc.new_page()
        _scan_image(page)
        _text(page, render_mode=3)
    (tmp_path / "案件甲").mkdir()
    doc.save(tmp_path / "案件甲" / "某项目电梯安装合同.pdf")
    plain = fitz.open()
    _text(plain.new_page())
    plain.save(tmp_path / "案件甲" / "审批表.pdf")
    (tmp_path / "案件甲" / "坏文件.pdf").write_bytes(b"not a pdf")

    reports = [diagnose(p, tmp_path) for p in sorted((tmp_path / "案件甲").iterdir())]
    contract = next(r for r in reports if r.path.endswith("安装合同.pdf"))
    assert contract.layout == "text"
    assert contract.count("scan_layer") == 2
    assert next(r for r in reports if r.path.endswith("坏文件.pdf")).error

    out = render(reports, tmp_path, max_rows=20)
    flipped = out.split("== 会改判的文件")[1].split("==\n")[1].split("\n\n")[0]
    assert "案件甲/某项目电梯安装合同.pdf" in flipped
    assert "审批表.pdf" not in flipped
    assert "会改判：1 份" in out
